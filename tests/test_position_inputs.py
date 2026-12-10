import unittest
from types import SimpleNamespace

import pandas as pd

from position_inputs import if_member_position, option_iv, quote_field, require_tail


class PositionInputsTest(unittest.TestCase):
    def test_ifind_response_keeps_symbol_and_session(self):
        def post(endpoint, request):
            self.assertEqual(endpoint, "cmd_history_quotation")
            self.assertEqual(request["codes"], "399006.SZ")
            self.assertEqual(request["functionpara"], {"Fill": "Omit"})
            return {"tables": [{"thscode": "399006.SZ", "time": ["2026-12-09"],
                                "table": {"pe_ttm_index": [26.4]}}]}

        out = quote_field(SimpleNamespace(post=post), ["399006.XSHE"], "pe_ttm_index",
                          "2026-01-01", "2026-12-09")
        self.assertEqual(out["399006.XSHE"].loc["2026-12-09"], 26.4)

    def test_missing_sessions_do_not_get_counted(self):
        days = pd.bdate_range("2026-12-01", periods=5)
        values = pd.Series([1, 2, 4, 5], index=days.delete(2))
        with self.assertRaisesRegex(ValueError, "only 2 consecutive"):
            require_tail(values, days, 3, "ETF申赎资金流")
        with self.assertRaisesRegex(ValueError, "only 0 consecutive"):
            require_tail(values.iloc[:-1], days, 1, "ETF申赎资金流")

    def test_options_use_nearest_valid_expiry_and_two_atm_sides(self):
        day = "2026-12-04"
        frame = pd.DataFrame([
            (day, "510050C2612A03100", "50ETF购12月3000A", "1", .21),
            (day, "510050P2612M03000", "50ETF沽12月3000", "2", .23),
            (day, "510050C2612M03200", "50ETF购12月3200", "3", .51),
            (day, "510050P2701M03000", "50ETF沽1月3000", "4", .55),
            ("2026-12-03", "510050P2612M03100", "50ETF沽12月3100", "5", .57),
        ], columns=["TRADE_DATE", "CONTRACT_ID", "CONTRACT_SYMBOL", "SECURITY_ID", "IMPLC_VOLATLTY"])
        ak = SimpleNamespace(option_risk_indicator_sse=lambda **_: frame)
        self.assertAlmostEqual(option_iv(ak, day, pd.bdate_range(day, "2027-02-01"), 3.02).iloc[0], .22)

    def test_if_uses_top_twenty_and_same_contract_open_interest(self):
        daily = pd.DataFrame({"symbol": ["IF2612", "IF2701"], "open_interest": [20000, 10000],
                              "date": ["20261204", "20261204"]})
        ranks = pd.DataFrame({"rank": list(range(1, 21)) + [999],
                              "long_open_interest": [150] * 20 + [3000],
                              "short_open_interest": [125] * 20 + [2500]})
        ak = SimpleNamespace(futures_hist_daily_cffex=lambda **_: daily,
                             get_cffex_rank_table=lambda **_: {"IF2612": ranks})
        self.assertAlmostEqual(if_member_position(ak, "2026-12-04").iloc[0], .025)


if __name__ == "__main__":
    unittest.main()
