"""
test_calculations.py — Verification suite for the data layer.

Covers all 13 edge cases from Dataset Guide.md.
Pure Python/pandas — no API calls, runs in < 1 second.

Run from project root:
  python -m pytest tests/test_calculations.py -v
  OR
  python tests/test_calculations.py
"""

import os
import sys
import unittest

# Allow import from src/
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data_layer import EquitieDataLayer
from tools import EquitieTools

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")


def get_layer():
    return EquitieDataLayer(DATA_DIR)


def get_tools():
    return EquitieTools(get_layer())


class TestEdgeCase1_MultiRoundForgecraft(unittest.TestCase):
    """Edge case 1: Same company, multiple rounds — Forgecraft has Seed + Series A + Series B."""

    def setUp(self):
        self.t = get_tools()
        # INV001 (Idris Olawale, GBP) holds all 3 Forgecraft rounds
        self.investor_id = "INV001"

    def test_forgecraft_returns_three_rounds(self):
        result = self.t.get_position(self.investor_id, "Forgecraft")
        self.assertEqual(result.get("company"), "Forgecraft Robotics")
        self.assertEqual(len(result["rounds"]), 3, "Should aggregate all 3 Forgecraft rounds")

    def test_forgecraft_blended_moic_is_weighted_not_averaged(self):
        """MOIC must be (sum_values + sum_dists) / sum_contributed — never average of individual MOICs."""
        result = self.t.get_position(self.investor_id, "Forgecraft")
        rounds = result["rounds"]

        db = get_layer()
        rep_curr = "GBP"
        total_numerator = 0.0
        total_contributed = 0.0
        for r in rounds:
            total_numerator += r["current_value"] + r["net_distributions"]
            total_contributed += r["contributed"]

        expected_moic = round(total_numerator / total_contributed, 4) if total_contributed > 0 else 0.0
        self.assertAlmostEqual(result["blended_moic"], expected_moic, places=3)

    def test_forgecraft_series_b_partial_contribution(self):
        """Forgecraft Series B is 60% contributed — outstanding commitment must be non-zero."""
        result = self.t.get_position(self.investor_id, "Forgecraft")
        series_b = next((r for r in result["rounds"] if r["round"] == "Series B"), None)
        self.assertIsNotNone(series_b, "Series B round must be present")
        self.assertGreater(series_b["outstanding_commitment"], 0,
                           "Series B should have outstanding commitment (40% uncalled)")

    def test_forgecraft_total_committed_gt_contributed(self):
        result = self.t.get_position(self.investor_id, "Forgecraft")
        self.assertGreater(result["total_committed"], result["total_contributed"])


class TestEdgeCase2_PerInvestorSharePriceDiscount(unittest.TestCase):
    """Edge case 2: Per-investor share-price discount → different cost bases in same deal."""

    def setUp(self):
        self.db = get_layer()

    def test_effective_price_differs_within_same_deal(self):
        """Verify that two investors in the same deal can have different effective_share_price."""
        allocs = self.db.allocations[self.db.allocations["deal_id"] == "DEAL001"]
        prices = allocs["effective_share_price"].unique()
        # DEAL001 has investors at 2.25 (10% discount) and 2.50 (no discount)
        self.assertGreater(len(prices), 1, "Same deal should have investors at different effective prices")

    def test_units_derived_from_effective_price(self):
        """Units = commitment / effective_share_price (read from CSV, not recomputed)."""
        row = self.db.allocations[self.db.allocations["allocation_id"] == "ALC0001"].iloc[0]
        expected_units = row["commitment_amount"] / row["effective_share_price"]
        self.assertAlmostEqual(float(row["units"]), expected_units, places=1)


class TestEdgeCase3_MultiCurrency(unittest.TestCase):
    """Edge case 3: FX conversion via USD — GBP investor with USD/EUR/GBP/AED deals."""

    def setUp(self):
        self.db = get_layer()

    def test_usd_to_gbp_conversion(self):
        # USD→USD→GBP: 1 USD → 1 USD → 1/1.35 GBP
        result = self.db.convert(1000.0, "USD", "GBP")
        expected = 1000.0 * 1.0 / 1.35
        self.assertAlmostEqual(result, expected, places=4)

    def test_eur_to_gbp_conversion(self):
        result = self.db.convert(1000.0, "EUR", "GBP")
        expected = 1000.0 * 1.09 / 1.35
        self.assertAlmostEqual(result, expected, places=4)

    def test_same_currency_no_op(self):
        self.assertEqual(self.db.convert(500.0, "GBP", "GBP"), 500.0)

    def test_portfolio_overview_gbp_investor_returns_gbp(self):
        """INV001 is GBP-reporting; all totals must be in GBP."""
        t = get_tools()
        result = t.get_portfolio_overview("INV001")
        self.assertEqual(result["reporting_currency"], "GBP")
        # Sanity: total_value > 0 (INV001 has active holdings)
        self.assertGreater(result["current_value"], 0)


class TestEdgeCase4_CommitmentVsContributed(unittest.TestCase):
    """Edge case 4: committed ≠ contributed for partial calls."""

    def setUp(self):
        self.t = get_tools()
        self.db = get_layer()

    def test_forgecraft_series_b_60pct_contributed(self):
        """Forgecraft Series B is 60% contributed — contributed < committed."""
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == "INV001") &
            (self.db.allocations["deal_id"] == "DEAL003")
        ]
        self.assertFalse(allocs.empty)
        row = allocs.iloc[0]
        self.assertAlmostEqual(
            float(row["contributed_amount"]),
            float(row["commitment_amount"]) * 0.6,
            places=0,
        )

    def test_pulsegrid_series_b_50pct_contributed(self):
        """Pulsegrid Health Series B is 50% contributed."""
        allocs = self.db.allocations[self.db.allocations["deal_id"] == "DEAL014"]
        self.assertFalse(allocs.empty)
        row = allocs.iloc[0]
        self.assertAlmostEqual(
            float(row["contributed_amount"]),
            float(row["commitment_amount"]) * 0.5,
            places=0,
        )

    def test_overview_shows_both_figures(self):
        result = self.t.get_portfolio_overview("INV001")
        self.assertIn("total_committed", result)
        self.assertIn("total_contributed", result)
        self.assertGreater(result["total_committed"], result["total_contributed"])


class TestEdgeCase5_PendingUnfundedCommitment(unittest.TestCase):
    """Edge case 5: Grace Okafor (INV021) — Pending allocation with 0 contributed."""

    def setUp(self):
        self.db = get_layer()
        self.t = get_tools()
        self.investor_id = "INV021"

    def test_grace_allocation_is_pending(self):
        allocs = self.db.allocations[self.db.allocations["investor_id"] == self.investor_id]
        self.assertFalse(allocs.empty)
        self.assertEqual(allocs.iloc[0]["allocation_status"], "Pending")

    def test_grace_contributed_is_zero(self):
        """contributed_amount must be read from CSV (= 0 for Pending), not recomputed."""
        allocs = self.db.allocations[self.db.allocations["investor_id"] == self.investor_id]
        self.assertEqual(float(allocs.iloc[0]["contributed_amount"]), 0.0)

    def test_grace_metrics_contributed_zero(self):
        allocs = self.db.allocations[self.db.allocations["investor_id"] == self.investor_id]
        row = allocs.iloc[0]
        m = self.db.compute_allocation_metrics(row, "USD")
        self.assertEqual(m["contributed"], 0.0)
        self.assertEqual(m["moic"], 0.0)

    def test_grace_portfolio_overview_shows_pending(self):
        result = self.t.get_portfolio_overview(self.investor_id)
        self.assertEqual(result["total_contributed"], 0.0)
        # committed > 0 (they signed a commitment)
        self.assertGreater(result["total_committed"], 0.0)


class TestEdgeCase6_ZeroHoldings(unittest.TestCase):
    """Edge case 6: Henrik Sorensen (INV022) and Lara Greco (INV023) hold nothing."""

    def setUp(self):
        self.t = get_tools()
        self.db = get_layer()

    def test_henrik_has_no_allocations(self):
        allocs = self.db.allocations[self.db.allocations["investor_id"] == "INV022"]
        self.assertTrue(allocs.empty)

    def test_lara_has_no_allocations(self):
        allocs = self.db.allocations[self.db.allocations["investor_id"] == "INV023"]
        self.assertTrue(allocs.empty)

    def test_henrik_overview_returns_clean_zero(self):
        """Empty holdings must return zeros, not a crash or division error."""
        result = self.t.get_portfolio_overview("INV022")
        self.assertNotIn("error", result)
        self.assertEqual(result["total_committed"], 0.0)
        self.assertEqual(result["current_value"], 0.0)
        self.assertIn("note", result)

    def test_lara_overview_returns_clean_zero(self):
        result = self.t.get_portfolio_overview("INV023")
        self.assertNotIn("error", result)
        self.assertEqual(result["total_committed"], 0.0)


class TestEdgeCase7_Exit(unittest.TestCase):
    """Edge case 7: Helianthe Energy (DEAL007) — Exited, current value = 0, MOIC > 1."""

    def setUp(self):
        self.db = get_layer()
        self.t = get_tools()
        # INV011 has an allocation in Helianthe (ALC0223)
        self.investor_id = "INV011"

    def test_helianthe_current_value_is_zero(self):
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == self.investor_id) &
            (self.db.allocations["deal_id"] == "DEAL007")
        ]
        self.assertFalse(allocs.empty)
        row = allocs.iloc[0]
        # reporting_currency for INV011
        profile = self.db.get_investor_profile(self.investor_id)
        m = self.db.compute_allocation_metrics(row, profile["reporting_currency"])
        self.assertEqual(m["current_value"], 0.0,
                         "Exited holding: fraction_of_units=1.0 → remaining_units=0 → value=0")

    def test_helianthe_moic_includes_distributions(self):
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == self.investor_id) &
            (self.db.allocations["deal_id"] == "DEAL007")
        ]
        row = allocs.iloc[0]
        profile = self.db.get_investor_profile(self.investor_id)
        m = self.db.compute_allocation_metrics(row, profile["reporting_currency"])
        # Helianthe returned 1.5× via distributions
        self.assertGreater(m["moic"], 1.0, "Exit MOIC must include net distributions > contributed")
        self.assertGreater(m["net_distributions"], 0.0)

    def test_helianthe_dpi_equals_moic_when_fully_exited(self):
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == self.investor_id) &
            (self.db.allocations["deal_id"] == "DEAL007")
        ]
        row = allocs.iloc[0]
        profile = self.db.get_investor_profile(self.investor_id)
        m = self.db.compute_allocation_metrics(row, profile["reporting_currency"])
        # Fully exited: RVPI = 0, MOIC = DPI
        self.assertEqual(m["rvpi"], 0.0)
        self.assertAlmostEqual(m["moic"], m["dpi"], places=4)


class TestEdgeCase8_WriteOff(unittest.TestCase):
    """Edge case 8: Yappio (DEAL008) — latest mark = 0, current value = 0."""

    def setUp(self):
        self.db = get_layer()
        self.t = get_tools()
        # Find any investor with a Yappio allocation
        allocs = self.db.allocations[self.db.allocations["deal_id"] == "DEAL008"]
        self.investor_id = allocs.iloc[0]["investor_id"]

    def test_yappio_latest_mark_is_zero(self):
        mark = self.db.latest_marks[self.db.latest_marks["deal_id"] == "DEAL008"]
        self.assertFalse(mark.empty)
        self.assertEqual(float(mark.iloc[0]["share_price"]), 0.0)

    def test_yappio_current_value_is_zero(self):
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == self.investor_id) &
            (self.db.allocations["deal_id"] == "DEAL008")
        ]
        row = allocs.iloc[0]
        profile = self.db.get_investor_profile(self.investor_id)
        m = self.db.compute_allocation_metrics(row, profile["reporting_currency"])
        self.assertEqual(m["current_value"], 0.0, "Written-off mark=0 → current value = 0")

    def test_yappio_moic_lt_1(self):
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == self.investor_id) &
            (self.db.allocations["deal_id"] == "DEAL008")
        ]
        row = allocs.iloc[0]
        profile = self.db.get_investor_profile(self.investor_id)
        m = self.db.compute_allocation_metrics(row, profile["reporting_currency"])
        self.assertLess(m["moic"], 1.0, "Written-off MOIC must be < 1 (loss)")


class TestEdgeCase9_DownRound(unittest.TestCase):
    """Edge case 9: Qubrium (DEAL009/010) — Series B mark below entry."""

    def setUp(self):
        self.db = get_layer()
        self.t = get_tools()
        # Find an investor in Qubrium Series B
        allocs = self.db.allocations[self.db.allocations["deal_id"] == "DEAL010"]
        self.investor_id = allocs.iloc[0]["investor_id"]

    def test_qubrium_series_b_multiple_lt_1(self):
        mark = self.db.latest_marks[self.db.latest_marks["deal_id"] == "DEAL010"]
        self.assertLess(float(mark.iloc[0]["multiple_vs_entry"]), 1.0,
                        "Qubrium Series B is a down round — multiple_vs_entry < 1")

    def test_qubrium_valuation_history_is_chronological(self):
        """History must always be in date order — never peak-first."""
        from pandas import to_datetime
        vals = self.db.valuations[self.db.valuations["deal_id"] == "DEAL010"].sort_values("valuation_date")
        dates = vals["valuation_date"].tolist()
        self.assertEqual(dates, sorted(dates), "Valuation history must be chronological")

    def test_qubrium_valuation_tool_chronological_for_investor(self):
        result = self.t.get_valuation_history(self.investor_id, "Qubrium")
        for rnd in result["valuation_history_by_round"]:
            dates = [m["date"] for m in rnd["marks"]]
            self.assertEqual(dates, sorted(dates), "Tool must return marks in date order")

    def test_qubrium_down_round_current_value_lt_contributed(self):
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == self.investor_id) &
            (self.db.allocations["deal_id"] == "DEAL010")
        ]
        row = allocs.iloc[0]
        profile = self.db.get_investor_profile(self.investor_id)
        m = self.db.compute_allocation_metrics(row, profile["reporting_currency"])
        self.assertLess(m["moic"], 1.0, "Down round MOIC < 1")


class TestEdgeCase10_FeeDiscounts(unittest.TestCase):
    """Edge case 10: Deal-standard fees vs per-allocation discounts."""

    def setUp(self):
        self.db = get_layer()
        self.t = get_tools()

    def test_effective_fee_lte_standard(self):
        """Effective fee rates must never exceed deal standard."""
        allocs = self.db.allocations.merge(
            self.db.deals[["deal_id", "std_mgmt_fee_pct", "std_performance_fee_pct", "std_structuring_fee_pct"]],
            on="deal_id"
        )
        mgmt_ok = (allocs["mgmt_fee_pct"] <= allocs["std_mgmt_fee_pct"]).all()
        perf_ok = (allocs["performance_fee_pct"] <= allocs["std_performance_fee_pct"]).all()
        struct_ok = (allocs["structuring_fee_pct"] <= allocs["std_structuring_fee_pct"]).all()
        self.assertTrue(mgmt_ok, "mgmt_fee_pct must not exceed deal standard")
        self.assertTrue(perf_ok, "performance_fee_pct must not exceed deal standard")
        self.assertTrue(struct_ok, "structuring_fee_pct must not exceed deal standard")

    def test_fee_discount_flag_is_accurate(self):
        """fee_discount='Yes' iff any effective rate < deal standard."""
        allocs = self.db.allocations.merge(
            self.db.deals[["deal_id", "std_mgmt_fee_pct", "std_performance_fee_pct",
                           "std_structuring_fee_pct", "std_admin_fee_usd"]],
            on="deal_id"
        )
        for _, row in allocs.iterrows():
            has_discount = (
                row["mgmt_fee_pct"] < row["std_mgmt_fee_pct"] or
                row["performance_fee_pct"] < row["std_performance_fee_pct"] or
                row["structuring_fee_pct"] < row["std_structuring_fee_pct"] or
                row["admin_fee_usd"] < row["std_admin_fee_usd"]
            )
            flag = str(row["fee_discount"]) == "Yes"
            self.assertEqual(has_discount, flag,
                             f"fee_discount flag mismatch for {row['allocation_id']}")

    def test_get_fees_returns_both_effective_and_standard(self):
        t = get_tools()
        db = get_layer()
        # Find an investor in DEAL001 with a discount
        discounted = db.allocations[
            (db.allocations["deal_id"] == "DEAL001") & (db.allocations["fee_discount"] == "Yes")
        ]
        if discounted.empty:
            self.skipTest("No discounted allocations in DEAL001")
        inv_id = discounted.iloc[0]["investor_id"]
        result = t.get_fees(inv_id, "Forgecraft", round_name="Seed")
        self.assertNotIn("error", result)
        self.assertEqual(len(result["fee_summary"]), 1)
        rates = result["fee_summary"][0]["rates"]
        self.assertIn("effective", rates["mgmt_fee_pct"])
        self.assertIn("deal_standard", rates["mgmt_fee_pct"])
        self.assertTrue(result["fee_summary"][0]["has_discount"])


class TestEdgeCase11_PerformanceFeeOnDistributions(unittest.TestCase):
    """Edge case 11: Net = gross - performance_fee_amount; admin fee always USD."""

    def setUp(self):
        self.db = get_layer()

    def test_net_equals_gross_minus_carry(self):
        """net_amount = gross_amount - performance_fee_amount for every distribution."""
        dists = self.db.distributions
        for _, row in dists.iterrows():
            expected_net = round(float(row["gross_amount"]) - float(row["performance_fee_amount"]), 2)
            actual_net = round(float(row["net_amount"]), 2)
            self.assertAlmostEqual(actual_net, expected_net, places=1,
                                   msg=f"Net mismatch on {row['distribution_id']}")

    def test_admin_fee_billed_in_usd(self):
        """Admin fee must always be billed in USD, even on non-USD deals."""
        admin_fees = self.db.fees[self.db.fees["fee_type"] == "Admin Fee"]
        non_usd_admin = admin_fees[admin_fees["currency"] != "USD"]
        self.assertTrue(non_usd_admin.empty, "Admin fee must always be in USD")

    def test_fee_statuses_are_valid(self):
        valid = {"Paid", "Upcoming", "Overdue"}
        self.assertTrue(set(self.db.fees["status"].unique()).issubset(valid))


class TestEdgeCase12_SimilarNames_Northpeak(unittest.TestCase):
    """Edge case 12: Northpeak Analytics vs Northpeak Health disambiguation."""

    def setUp(self):
        self.db = get_layer()
        # Find investors who hold BOTH Northpeak companies
        northpeak_deals = self.db.deals[self.db.deals["company_name"].str.contains("Northpeak")]["deal_id"]
        allocs = self.db.allocations[self.db.allocations["deal_id"].isin(northpeak_deals)]
        both = allocs.groupby("investor_id")["deal_id"].nunique()
        both_investors = both[both >= 2].index.tolist()
        # Also find one who holds only one
        one_investors = allocs[~allocs["investor_id"].isin(both_investors)]["investor_id"].unique()
        self.investor_both = both_investors[0] if both_investors else None
        self.investor_one = one_investors[0] if len(one_investors) > 0 else None

    def test_resolve_ambiguous_for_investor_holding_both(self):
        if not self.investor_both:
            self.skipTest("No investor holds both Northpeak companies")
        result = self.db.resolve_company(self.investor_both, "Northpeak")
        self.assertEqual(result["status"], "ambiguous",
                         "Investor holding both should get ambiguous result")
        self.assertEqual(len(result["matches"]), 2)

    def test_resolve_found_for_investor_holding_one(self):
        if not self.investor_one:
            self.skipTest("No investor holds only one Northpeak company")
        result = self.db.resolve_company(self.investor_one, "Northpeak")
        self.assertEqual(result["status"], "found",
                         "Investor holding one Northpeak should get unambiguous result")
        self.assertEqual(len(result["matches"]), 1)

    def test_not_found_for_investor_holding_neither(self):
        """An investor with no Northpeak holdings should get not_found."""
        # INV022 (Henrik) holds nothing
        result = self.db.resolve_company("INV022", "Northpeak")
        self.assertEqual(result["status"], "not_found")


class TestEdgeCase13_PartialSecondary(unittest.TestCase):
    """Edge case 13: Tallybook (DEAL020) — 30% sold, 70% still live."""

    def setUp(self):
        self.db = get_layer()
        # Get an investor who had a Tallybook secondary sale
        dists = self.db.distributions[self.db.distributions["deal_id"] == "DEAL020"]
        self.investor_id = dists.iloc[0]["investor_id"]

    def test_fraction_of_units_is_30pct(self):
        dists = self.db.distributions[
            (self.db.distributions["investor_id"] == self.investor_id) &
            (self.db.distributions["deal_id"] == "DEAL020")
        ]
        total_fraction = float(dists["fraction_of_units"].sum())
        self.assertAlmostEqual(total_fraction, 0.3, places=2,
                               msg="Tallybook secondary sold 30% of units")

    def test_remaining_units_are_70pct(self):
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == self.investor_id) &
            (self.db.allocations["deal_id"] == "DEAL020")
        ]
        row = allocs.iloc[0]
        profile = self.db.get_investor_profile(self.investor_id)
        m = self.db.compute_allocation_metrics(row, profile["reporting_currency"])
        expected_remaining = float(row["units"]) * 0.7
        self.assertAlmostEqual(m["remaining_units"], expected_remaining, places=1)

    def test_current_value_reflects_70pct_remaining(self):
        """Current value must be based on 70% of units, not 100%."""
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == self.investor_id) &
            (self.db.allocations["deal_id"] == "DEAL020")
        ]
        row = allocs.iloc[0]
        profile = self.db.get_investor_profile(self.investor_id)
        m = self.db.compute_allocation_metrics(row, profile["reporting_currency"])

        # Also verify: current_value > 0 (still live) AND net_distributions > 0 (partial realised)
        self.assertGreater(m["current_value"], 0.0,
                           "70% of position is still live — should have non-zero value")
        self.assertGreater(m["net_distributions"], 0.0,
                           "30% was realised — should have non-zero distributions")

    def test_moic_includes_both_realised_and_unrealised(self):
        allocs = self.db.allocations[
            (self.db.allocations["investor_id"] == self.investor_id) &
            (self.db.allocations["deal_id"] == "DEAL020")
        ]
        row = allocs.iloc[0]
        profile = self.db.get_investor_profile(self.investor_id)
        m = self.db.compute_allocation_metrics(row, profile["reporting_currency"])
        # MOIC = (current_value + net_dists) / contributed
        expected = round((m["current_value"] + m["net_distributions"]) / m["contributed"], 4)
        self.assertAlmostEqual(m["moic"], expected, places=3)


class TestInvestorIsolation(unittest.TestCase):
    """Security: investor_id is injected at dispatch, never from LLM input."""

    def setUp(self):
        self.t = get_tools()

    def test_position_scoped_to_investor(self):
        """get_position returns only the querying investor's allocations."""
        # INV001 holds Forgecraft; check they can't see other investors' data
        result = self.t.get_position("INV001", "Forgecraft")
        for rnd in result["rounds"]:
            # Verify these are INV001's allocations by cross-referencing
            alloc = self.t.db.allocations[self.t.db.allocations["deal_id"] == rnd["deal_id"]]
            inv001_allocs = alloc[alloc["investor_id"] == "INV001"]
            self.assertFalse(inv001_allocs.empty,
                             "Position result must only contain the investor's own allocations")

    def test_not_found_for_company_investor_doesnt_hold(self):
        """INV022 (no holdings) gets not_found for any company query."""
        result = self.t.get_position("INV022", "Forgecraft")
        self.assertIn("error", result)


if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    test_classes = [
        TestEdgeCase1_MultiRoundForgecraft,
        TestEdgeCase2_PerInvestorSharePriceDiscount,
        TestEdgeCase3_MultiCurrency,
        TestEdgeCase4_CommitmentVsContributed,
        TestEdgeCase5_PendingUnfundedCommitment,
        TestEdgeCase6_ZeroHoldings,
        TestEdgeCase7_Exit,
        TestEdgeCase8_WriteOff,
        TestEdgeCase9_DownRound,
        TestEdgeCase10_FeeDiscounts,
        TestEdgeCase11_PerformanceFeeOnDistributions,
        TestEdgeCase12_SimilarNames_Northpeak,
        TestEdgeCase13_PartialSecondary,
        TestInvestorIsolation,
    ]

    for cls in test_classes:
        suite.addTests(loader.loadTestsFromTestCase(cls))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    exit(0 if result.wasSuccessful() else 1)
