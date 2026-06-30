"""
tools.py — The 7 tool functions + Anthropic-format schemas.

Security boundary: investor_id is NEVER a parameter in the schemas exposed to the LLM.
The dispatcher injects it from the authenticated session before any data access.
"""

from __future__ import annotations

import json
from data_layer import EquitieDataLayer


class EquitieTools:
    def __init__(self, data_layer: EquitieDataLayer):
        self.db = data_layer

    # ── 1. Portfolio Overview ────────────────────────────────────────────────

    def get_portfolio_overview(self, investor_id: str) -> dict:
        """Holdings, total committed/contributed, current value, blended MOIC/DPI/RVPI."""
        profile = self.db.get_investor_profile(investor_id)
        if not profile:
            return {"error": "Investor not found."}

        rep_curr = profile["reporting_currency"]
        allocs = self.db.allocations[self.db.allocations["investor_id"] == investor_id]

        if allocs.empty:
            return {
                "reporting_currency": rep_curr,
                "total_committed": 0.0,
                "total_contributed": 0.0,
                "current_value": 0.0,
                "net_distributions": 0.0,
                "blended_moic": 0.0,
                "blended_dpi": 0.0,
                "blended_rvpi": 0.0,
                "holdings": [],
                "note": "No investments on record yet.",
            }

        holdings = []
        totals = {"committed": 0.0, "contributed": 0.0, "value": 0.0, "dists": 0.0}

        for _, alloc in allocs.iterrows():
            m = self.db.compute_allocation_metrics(alloc, rep_curr)
            deal_row = self.db.deals[self.db.deals["deal_id"] == alloc["deal_id"]]
            company_name = deal_row.iloc[0]["company_name"] if not deal_row.empty else "Unknown"
            rnd = deal_row.iloc[0]["round"] if not deal_row.empty else ""

            totals["committed"] += m["committed"]
            totals["contributed"] += m["contributed"]
            totals["value"] += m["current_value"]
            totals["dists"] += m["net_distributions"]

            holdings.append({
                "company": company_name,
                "round": rnd,
                "deal_id": alloc["deal_id"],
                "status": m["allocation_status"],
                "committed": m["committed"],
                "contributed": m["contributed"],
                "current_value": m["current_value"],
                "net_distributions": m["net_distributions"],
                "moic": m["moic"],
            })

        tc = totals["contributed"]
        blended_moic = round((totals["value"] + totals["dists"]) / tc, 4) if tc > 0 else 0.0
        blended_dpi = round(totals["dists"] / tc, 4) if tc > 0 else 0.0
        blended_rvpi = round(totals["value"] / tc, 4) if tc > 0 else 0.0

        return {
            "reporting_currency": rep_curr,
            "total_committed": round(totals["committed"], 2),
            "total_contributed": round(totals["contributed"], 2),
            "outstanding_commitment": round(totals["committed"] - totals["contributed"], 2),
            "current_value": round(totals["value"], 2),
            "net_distributions": round(totals["dists"], 2),
            "blended_moic": blended_moic,
            "blended_dpi": blended_dpi,
            "blended_rvpi": blended_rvpi,
            "holdings": holdings,
        }

    # ── 2. Position Detail ───────────────────────────────────────────────────

    def get_position(self, investor_id: str, company_name: str) -> dict:
        """
        Current value, cost basis, per-round breakdown for a company.
        Handles multi-round positions (e.g. Forgecraft across Seed/A/B).
        """
        resolved = self.db.resolve_company(investor_id, company_name)
        if resolved["status"] == "not_found":
            return {"error": f"No holdings found matching '{company_name}' for this investor."}
        if resolved["status"] == "ambiguous":
            names = [m["company_name"] for m in resolved["matches"]]
            return {
                "error": f"'{company_name}' matches multiple companies: {names}. Please be more specific.",
                "options": names,
            }

        company_id = resolved["matches"][0]["company_id"]
        company_display = resolved["matches"][0]["company_name"]

        profile = self.db.get_investor_profile(investor_id)
        rep_curr = profile["reporting_currency"]

        # All deals for this company
        company_deals = self.db.deals[self.db.deals["company_id"] == company_id]
        # Investor's allocations in those deals
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == investor_id) &
            (self.db.allocations["deal_id"].isin(company_deals["deal_id"]))
        ]

        rounds = []
        totals = {"committed": 0.0, "contributed": 0.0, "value": 0.0, "dists": 0.0}

        for _, alloc in allocs.iterrows():
            m = self.db.compute_allocation_metrics(alloc, rep_curr)
            deal_row = company_deals[company_deals["deal_id"] == alloc["deal_id"]].iloc[0]
            totals["committed"] += m["committed"]
            totals["contributed"] += m["contributed"]
            totals["value"] += m["current_value"]
            totals["dists"] += m["net_distributions"]
            rounds.append({
                "deal_id": alloc["deal_id"],
                "round": deal_row["round"],
                "deal_currency": deal_row["deal_currency"],
                "entry_share_price_deal_curr": float(deal_row["entry_share_price"]),
                "effective_share_price_paid_deal_curr": float(alloc["effective_share_price"]),
                "price_discount_pct": float(alloc["price_discount_pct"]),
                "units": float(alloc["units"]),
                "remaining_units": m["remaining_units"],
                "committed": m["committed"],
                "contributed": m["contributed"],
                "outstanding_commitment": m["outstanding_commitment"],
                "current_value": m["current_value"],
                "net_distributions": m["net_distributions"],
                "moic": m["moic"],
                "dpi": m["dpi"],
                "rvpi": m["rvpi"],
                "allocation_status": m["allocation_status"],
            })

        tc = totals["contributed"]
        blended_moic = round((totals["value"] + totals["dists"]) / tc, 4) if tc > 0 else 0.0

        return {
            "company": company_display,
            "company_id": company_id,
            "reporting_currency": rep_curr,
            "rounds": rounds,
            "total_committed": round(totals["committed"], 2),
            "total_contributed": round(totals["contributed"], 2),
            "total_current_value": round(totals["value"], 2),
            "total_net_distributions": round(totals["dists"], 2),
            "blended_moic": blended_moic,
        }

    # ── 3. Obligations ───────────────────────────────────────────────────────

    def get_obligations(self, investor_id: str) -> dict:
        """Upcoming capital calls + upcoming/overdue fees, sorted by due date."""
        calls = self.db.capital_calls[
            (self.db.capital_calls["investor_id"] == investor_id) &
            (self.db.capital_calls["status"] == "Upcoming")
        ].copy()

        fees = self.db.fees[
            (self.db.fees["investor_id"] == investor_id) &
            (self.db.fees["status"].isin(["Upcoming", "Overdue"]))
        ].copy()

        # Enrich capital calls with company name
        call_records = []
        for _, row in calls.sort_values("due_date").iterrows():
            deal_row = self.db.deals[self.db.deals["deal_id"] == row["deal_id"]]
            company = deal_row.iloc[0]["company_name"] if not deal_row.empty else "Unknown"
            call_records.append({
                "type": "Capital Call",
                "company": company,
                "deal_id": row["deal_id"],
                "call_number": int(row["call_number"]),
                "amount": float(row["amount"]),
                "currency": row["currency"],
                "due_date": str(row["due_date"].date()),
                "status": row["status"],
            })

        # Enrich fees
        fee_records = []
        for _, row in fees.sort_values("due_date").iterrows():
            deal_row = self.db.deals[self.db.deals["deal_id"] == row["deal_id"]]
            company = deal_row.iloc[0]["company_name"] if not deal_row.empty else "Unknown"
            fee_records.append({
                "type": row["fee_type"],
                "company": company,
                "deal_id": row["deal_id"],
                "period": row["period"],
                "amount": float(row["amount"]),
                "currency": row["currency"],
                "due_date": str(row["due_date"].date()),
                "status": row["status"],
            })

        return {
            "upcoming_capital_calls": call_records,
            "outstanding_fees": fee_records,
            "total_obligations_count": len(call_records) + len(fee_records),
        }

    # ── 4. Distributions ────────────────────────────────────────────────────

    def get_distributions(self, investor_id: str, company_name: str | None = None) -> dict:
        """
        Realised proceeds: gross, performance fee withheld, net per distribution.
        Optionally filtered to one company.
        """
        dists = self.db.distributions[self.db.distributions["investor_id"] == investor_id].copy()

        if company_name:
            resolved = self.db.resolve_company(investor_id, company_name)
            if resolved["status"] == "not_found":
                return {"error": f"No holdings found matching '{company_name}'."}
            if resolved["status"] == "ambiguous":
                names = [m["company_name"] for m in resolved["matches"]]
                return {"error": f"Ambiguous: {names}. Please specify.", "options": names}
            company_id = resolved["matches"][0]["company_id"]
            company_deals = self.db.deals[self.db.deals["company_id"] == company_id]["deal_id"]
            dists = dists[dists["deal_id"].isin(company_deals)]

        if dists.empty:
            return {"distributions": [], "note": "No distributions found."}

        records = []
        for _, row in dists.sort_values("distribution_date").iterrows():
            deal_row = self.db.deals[self.db.deals["deal_id"] == row["deal_id"]]
            company = deal_row.iloc[0]["company_name"] if not deal_row.empty else "Unknown"
            records.append({
                "distribution_id": row["distribution_id"],
                "company": company,
                "deal_id": row["deal_id"],
                "date": str(row["distribution_date"]),
                "type": row["distribution_type"],
                "gross_amount": float(row["gross_amount"]),
                "performance_fee_pct": float(row["performance_fee_pct"]),
                "performance_fee_amount": float(row["performance_fee_amount"]),
                "net_amount": float(row["net_amount"]),
                "currency": row["currency"],
                "fraction_of_units_realised": float(row["fraction_of_units"]),
            })

        total_gross = sum(r["gross_amount"] for r in records)
        total_fees_withheld = sum(r["performance_fee_amount"] for r in records)
        total_net = sum(r["net_amount"] for r in records)

        return {
            "distributions": records,
            "summary": {
                "total_gross": round(total_gross, 2),
                "total_performance_fee_withheld": round(total_fees_withheld, 2),
                "total_net_received": round(total_net, 2),
                "currency_note": "Amounts in deal currency (may be mixed if multiple deals)",
            },
        }

    # ── 5. Fees ─────────────────────────────────────────────────────────────

    def get_fees(self, investor_id: str, company_name: str, round_name: str | None = None) -> dict:
        """
        This investor's effective fee rates vs. deal standard, plus actual amounts billed.
        Reads effective rates from allocations, deal standard from deals for comparison.
        """
        resolved = self.db.resolve_company(investor_id, company_name)
        if resolved["status"] == "not_found":
            return {"error": f"No holdings matching '{company_name}'."}
        if resolved["status"] == "ambiguous":
            names = [m["company_name"] for m in resolved["matches"]]
            return {"error": f"Ambiguous: {names}. Please specify.", "options": names}

        company_id = resolved["matches"][0]["company_id"]
        company_deals = self.db.deals[self.db.deals["company_id"] == company_id]

        if round_name:
            company_deals = company_deals[
                company_deals["round"].str.lower() == round_name.lower()
            ]

        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == investor_id) &
            (self.db.allocations["deal_id"].isin(company_deals["deal_id"]))
        ]

        if allocs.empty:
            return {"error": "No allocation found for that deal."}

        deal_results = []
        for _, alloc in allocs.iterrows():
            deal_row = company_deals[company_deals["deal_id"] == alloc["deal_id"]].iloc[0]
            # Actual fee rows for this allocation
            fee_rows = self.db.fees[self.db.fees["allocation_id"] == alloc["allocation_id"]]

            fee_detail = []
            for _, fr in fee_rows.sort_values("due_date").iterrows():
                fee_detail.append({
                    "fee_type": fr["fee_type"],
                    "period": fr["period"],
                    "amount": float(fr["amount"]),
                    "currency": fr["currency"],
                    "due_date": str(fr["due_date"].date()),
                    "status": fr["status"],
                })

            deal_results.append({
                "deal_id": alloc["deal_id"],
                "company": deal_row["company_name"],
                "round": deal_row["round"],
                "deal_currency": deal_row["deal_currency"],
                "has_discount": str(alloc["fee_discount"]) == "Yes",
                "rates": {
                    "mgmt_fee_pct": {
                        "effective": float(alloc["mgmt_fee_pct"]),
                        "deal_standard": float(deal_row["std_mgmt_fee_pct"]),
                    },
                    "performance_fee_pct": {
                        "effective": float(alloc["performance_fee_pct"]),
                        "deal_standard": float(deal_row["std_performance_fee_pct"]),
                    },
                    "structuring_fee_pct": {
                        "effective": float(alloc["structuring_fee_pct"]),
                        "deal_standard": float(deal_row["std_structuring_fee_pct"]),
                    },
                    "admin_fee_usd": {
                        "effective": float(alloc["admin_fee_usd"]),
                        "deal_standard": float(deal_row["std_admin_fee_usd"]),
                    },
                },
                "fee_line_items": fee_detail,
            })

        return {"fee_summary": deal_results}

    # ── 6. Valuation History ─────────────────────────────────────────────────

    def get_valuation_history(self, investor_id: str, company_name: str) -> dict:
        """
        Full valuation time series for a company's deals, in date order.
        Includes both up and down moves — shows down rounds correctly.
        """
        resolved = self.db.resolve_company(investor_id, company_name)
        if resolved["status"] == "not_found":
            return {"error": f"No holdings matching '{company_name}'."}
        if resolved["status"] == "ambiguous":
            names = [m["company_name"] for m in resolved["matches"]]
            return {"error": f"Ambiguous: {names}. Please specify.", "options": names}

        company_id = resolved["matches"][0]["company_id"]
        company_display = resolved["matches"][0]["company_name"]
        company_deals = self.db.deals[self.db.deals["company_id"] == company_id]

        history_by_round = []
        for _, deal_row in company_deals.sort_values("deal_date").iterrows():
            marks = (
                self.db.valuations[self.db.valuations["deal_id"] == deal_row["deal_id"]]
                .sort_values("valuation_date")  # always chronological, never peak-first
            )
            mark_records = []
            for _, m in marks.iterrows():
                mark_records.append({
                    "date": str(m["valuation_date"].date()),
                    "share_price": float(m["share_price"]),
                    "company_valuation_m": float(m["company_valuation_m"]),
                    "multiple_vs_entry": float(m["multiple_vs_entry"]),
                    "mark_source": m["mark_source"],
                })

            # Include investor's cost basis for this round if they hold it
            alloc = self.db.allocations[
                (self.db.allocations["investor_id"] == investor_id) &
                (self.db.allocations["deal_id"] == deal_row["deal_id"])
            ]
            investor_entry_price = float(alloc.iloc[0]["effective_share_price"]) if not alloc.empty else None

            history_by_round.append({
                "deal_id": deal_row["deal_id"],
                "round": deal_row["round"],
                "deal_currency": deal_row["deal_currency"],
                "entry_share_price": float(deal_row["entry_share_price"]),
                "investor_effective_price": investor_entry_price,
                "marks": mark_records,
            })

        return {
            "company": company_display,
            "valuation_history_by_round": history_by_round,
        }

    # ── 7. Account Statement ─────────────────────────────────────────────────

    def get_account_statement(self, investor_id: str) -> dict:
        """
        Statement lines grouped by type, with totals.
        Negative = cash out by investor; Positive = cash in.
        """
        stmts = self.db.statement_lines[
            self.db.statement_lines["investor_id"] == investor_id
        ].copy().sort_values("date")

        if stmts.empty:
            return {"statement": [], "note": "No statement lines on record."}

        records = []
        for _, row in stmts.iterrows():
            deal_row = self.db.deals[self.db.deals["deal_id"] == row["deal_id"]]
            company = deal_row.iloc[0]["company_name"] if not deal_row.empty else "Unknown"
            records.append({
                "date": str(row["date"]),
                "type": row["type"],
                "company": company,
                "deal_id": row["deal_id"],
                "amount": float(row["amount"]),
                "currency": row["currency"],
                "reference_id": row["reference_id"],
            })

        # Grouped totals
        by_type = {}
        for r in records:
            t = r["type"]
            by_type.setdefault(t, {"total": 0.0, "count": 0})
            by_type[t]["total"] += r["amount"]
            by_type[t]["count"] += 1

        return {
            "statement_lines": records,
            "totals_by_type": {k: {"total": round(v["total"], 2), "count": v["count"]} for k, v in by_type.items()},
            "note": "Amounts in deal currency (signed: negative = cash out, positive = cash in).",
        }


# ─── Anthropic-format Tool Schemas ─────────────────────────────────────────
# investor_id is intentionally absent from all schemas — injected by dispatcher.

TOOL_SCHEMAS = [
    {
        "name": "get_portfolio_overview",
        "description": (
            "Get a high-level overview of the investor's entire portfolio: "
            "all holdings, total committed vs contributed, current value, and "
            "blended MOIC/DPI/RVPI in their reporting currency. "
            "Use for questions like 'how is my portfolio doing?'"
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_position",
        "description": (
            "Get detailed metrics for one company holding: current value, cost basis, "
            "share price paid, per-round breakdown. Correctly aggregates across multiple "
            "rounds (e.g. Forgecraft Seed + Series A + Series B). "
            "Use for 'how is my position in [company]?' questions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "company_name": {
                    "type": "string",
                    "description": "Company name or partial match (e.g. 'Forgecraft', 'Inferna').",
                }
            },
            "required": ["company_name"],
        },
    },
    {
        "name": "get_obligations",
        "description": (
            "Get upcoming capital calls and outstanding/overdue fees, sorted by due date. "
            "Use for 'what do I owe?', 'upcoming commitments', or 'overdue fees' questions."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_distributions",
        "description": (
            "Get realised distributions: gross amount, performance fee withheld, and net received. "
            "Optionally filter to one company. Use for 'what have I received?', 'exit proceeds', "
            "or 'what did I get from [company]?' questions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "company_name": {
                    "type": "string",
                    "description": "Optional: filter to a specific company.",
                }
            },
            "required": [],
        },
    },
    {
        "name": "get_fees",
        "description": (
            "Get the fee schedule for a deal: this investor's effective rates vs the deal standard, "
            "plus actual fee amounts billed. Use for 'what fees am I paying on [company]?' questions. "
            "Optionally filter by round (e.g. 'Series A')."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "company_name": {
                    "type": "string",
                    "description": "Company name.",
                },
                "round_name": {
                    "type": "string",
                    "description": "Optional: round name to filter (e.g. 'Seed', 'Series A').",
                },
            },
            "required": ["company_name"],
        },
    },
    {
        "name": "get_valuation_history",
        "description": (
            "Get the full mark history for a company's deals, in chronological order. "
            "Shows both up and down moves. Use for 'how has [company] moved?', "
            "'what is the current mark?', or down-round questions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "company_name": {
                    "type": "string",
                    "description": "Company name or partial match.",
                }
            },
            "required": ["company_name"],
        },
    },
    {
        "name": "get_account_statement",
        "description": (
            "Get the investor's account statement: capital contributions, fees, and distributions "
            "in chronological order, with totals by type. Use for 'show my statement', "
            "'account summary', or cash-flow questions."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]
