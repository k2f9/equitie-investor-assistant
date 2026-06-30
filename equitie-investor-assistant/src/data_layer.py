"""
data_layer.py — The only place numbers are computed. No LLM calls here.

Design principles:
- Read stored derived values (contributed_amount, units, effective_share_price) instead of
  recomputing them — the CSVs already encode edge cases like Pending=0 contributed.
- All FX conversion goes via USD as the single pivot.
- MOIC is always weighted-sum / weighted-sum, never an average of individual MOICs.
- resolve_company is scoped to the investor's actual holdings, handles disambiguation.
"""

from __future__ import annotations

import os
import pandas as pd


class EquitieDataLayer:
    REPORT_DATE = pd.Timestamp("2026-06-25")

    def __init__(self, data_dir: str = "data"):
        self.data_dir = data_dir
        self._load_all()
        self._build_indexes()

    # ─── Loading ────────────────────────────────────────────────────────────

    def _load_all(self):
        def csv(name):
            path = os.path.join(self.data_dir, name)
            if not os.path.exists(path):
                raise RuntimeError(f"Missing required data file: {path}")
            return pd.read_csv(path)

        self.investors = csv("investors.csv")
        self.portfolio_companies = csv("portfolio_companies.csv")
        self.deals = csv("deals.csv")
        self.allocations = csv("allocations.csv")
        self.valuations = csv("valuations.csv")
        self.capital_calls = csv("capital_calls.csv")
        self.fees = csv("fees.csv")
        self.distributions = csv("distributions.csv")
        self.statement_lines = csv("statement_lines.csv")
        fx_df = csv("fx_rates.csv")
        self.fx_rates: dict[str, float] = fx_df.set_index("currency")["to_usd"].to_dict()

    def _build_indexes(self):
        # Parse dates
        self.valuations["valuation_date"] = pd.to_datetime(self.valuations["valuation_date"])
        self.capital_calls["due_date"] = pd.to_datetime(self.capital_calls["due_date"])
        self.fees["due_date"] = pd.to_datetime(self.fees["due_date"])

        # Latest mark per deal — always by most recent valuation_date
        self.latest_marks = (
            self.valuations.sort_values("valuation_date")
            .groupby("deal_id")
            .last()
            .reset_index()
        )

    # ─── Helper 1: FX Conversion ────────────────────────────────────────────

    def convert(self, amount: float, from_curr: str, to_curr: str) -> float:
        """Convert amount between any two currencies via USD."""
        if from_curr == to_curr or amount == 0:
            return float(amount)
        usd = float(amount) * self.fx_rates.get(from_curr, 1.0)
        return usd / self.fx_rates.get(to_curr, 1.0)

    # ─── Helper 2: Entity Resolution ────────────────────────────────────────

    def resolve_company(self, investor_id: str, company_name_query: str) -> dict:
        """
        Maps a user's company name query to company records, scoped to what the
        investor actually holds.

        Returns:
          {"status": "found",    "matches": [{"company_id": ..., "company_name": ...}]}
          {"status": "ambiguous","matches": [{"company_id": ..., "company_name": ...}, ...]}
          {"status": "not_found","matches": []}
        """
        # What does this investor hold?
        investor_allocs = self.allocations[self.allocations["investor_id"] == investor_id]
        held_deals = investor_allocs.merge(self.deals[["deal_id", "company_id", "company_name"]], on="deal_id")
        held_companies = held_deals[["company_id", "company_name"]].drop_duplicates()

        # Case-insensitive partial match
        q = company_name_query.strip().lower()
        matches = held_companies[
            held_companies["company_name"].str.lower().str.contains(q, regex=False, na=False)
        ]

        unique_companies = matches[["company_id", "company_name"]].drop_duplicates("company_id")
        rows = unique_companies.to_dict("records")

        if len(rows) == 0:
            return {"status": "not_found", "matches": []}
        elif len(rows) == 1:
            return {"status": "found", "matches": rows}
        else:
            return {"status": "ambiguous", "matches": rows}

    # ─── Helper 3: Core Metrics for One Allocation ──────────────────────────

    def compute_allocation_metrics(self, allocation: pd.Series, rep_curr: str) -> dict:
        """
        Compute financial metrics for a single allocation row.

        Uses stored derived values (contributed_amount, units, effective_share_price)
        rather than recomputing — the CSVs already encode edge cases (Pending = 0 contributed).
        MOIC = (current_value + net_distributions) / contributed_amount.
        Current value = remaining_units × latest_share_price in reporting currency.
        Written-off: mark.share_price = 0 → current_value = 0 automatically.
        Exited with full distribution: remaining_units = 0 → current_value = 0.
        Partial secondary: fraction_of_units < 1 → remaining portion still valued.
        """
        deal_id = allocation["deal_id"]
        alloc_id = allocation["allocation_id"]
        deal_curr = allocation["deal_currency"]

        # Committed and contributed — read stored values, never recompute
        committed = self.convert(float(allocation["commitment_amount"]), deal_curr, rep_curr)
        contributed = self.convert(float(allocation["contributed_amount"]), deal_curr, rep_curr)

        # Distributions for this specific allocation
        alloc_dists = self.distributions[self.distributions["allocation_id"] == alloc_id]

        # Remaining units after any realised fraction (exits/secondaries)
        realized_fraction = float(alloc_dists["fraction_of_units"].sum()) if not alloc_dists.empty else 0.0
        realized_fraction = min(realized_fraction, 1.0)  # guard: can't exceed 100%
        remaining_units = float(allocation["units"]) * (1.0 - realized_fraction)

        # Current value: remaining_units × latest mark price
        mark_rows = self.latest_marks[self.latest_marks["deal_id"] == deal_id]
        current_value = 0.0
        if not mark_rows.empty and remaining_units > 0:
            mark_price = float(mark_rows.iloc[0]["share_price"])
            current_value = self.convert(remaining_units * mark_price, deal_curr, rep_curr)

        # Net distributions (already net of performance fee in the CSV)
        net_dists = sum(
            self.convert(float(row["net_amount"]), str(row["currency"]), rep_curr)
            for _, row in alloc_dists.iterrows()
        )

        # MOIC = (current_value + net_distributions) / contributed
        moic = (current_value + net_dists) / contributed if contributed > 0 else 0.0
        dpi = net_dists / contributed if contributed > 0 else 0.0
        rvpi = current_value / contributed if contributed > 0 else 0.0

        return {
            "allocation_id": alloc_id,
            "deal_id": deal_id,
            "committed": round(committed, 2),
            "contributed": round(contributed, 2),
            "outstanding_commitment": round(committed - contributed, 2),
            "current_value": round(current_value, 2),
            "net_distributions": round(net_dists, 2),
            "moic": round(moic, 4),
            "dpi": round(dpi, 4),
            "rvpi": round(rvpi, 4),
            "realized_fraction": round(realized_fraction, 4),
            "remaining_units": round(remaining_units, 4),
            "allocation_status": allocation.get("allocation_status", "Active"),
        }

    # ─── Profile ────────────────────────────────────────────────────────────

    def get_investor_profile(self, investor_id: str) -> dict | None:
        """
        Returns investor profile plus derived signals (deal count, top sectors).
        Computed once per session and embedded in the system prompt.
        """
        row = self.investors[self.investors["investor_id"] == investor_id]
        if row.empty:
            return None
        inv = row.iloc[0]

        allocs = self.allocations[self.allocations["investor_id"] == investor_id]
        deal_count = len(allocs)

        # Top sectors: allocations → deals → companies.sector
        if deal_count > 0:
            enriched = (
                allocs.merge(self.deals[["deal_id", "company_id"]], on="deal_id")
                .merge(self.portfolio_companies[["company_id", "sector"]], on="company_id")
            )
            top_sectors = enriched["sector"].value_counts().head(2).index.tolist()
        else:
            top_sectors = []

        return {
            "investor_id": investor_id,
            "name": str(inv["investor_name"]),
            "investor_type": str(inv.get("investor_type", "Individual")),
            "reporting_currency": str(inv["reporting_currency"]),
            "age": inv.get("age", None),
            "tech_savviness": str(inv.get("tech_savviness", "Medium")),
            "kyc_status": str(inv.get("kyc_status", "Verified")),
            "deal_count": deal_count,
            "top_sectors": top_sectors,
        }

    # ─── Investor existence check ────────────────────────────────────────────

    def investor_exists(self, investor_id: str) -> bool:
        return not self.investors[self.investors["