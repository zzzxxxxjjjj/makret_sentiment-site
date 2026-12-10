import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from types import SimpleNamespace

import pandas as pd

from position_inputs import etf_units, if_member_position, option_iv, quote_field, require_tail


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

    def test_etf_exchange_units_backfill_and_reuse(self):
        days = pd.bdate_range("2026-12-07", periods=3)
        def sh(date):
            day = pd.Timestamp(date).date()
            return pd.DataFrame({
                "基金代码": ["510300", "510300"], "统计日期": [day, days[0].date()],
                "基金份额": [123456, 1],
            }).drop_duplicates(["基金代码", "统计日期"])

        ak = SimpleNamespace(fund_etf_scale_sse=Mock(side_effect=sh),
                             fund_scale_daily_szse=Mock(return_value=pd.DataFrame({
                                 "日期": days, "基金代码": ["159915"] * 3, "基金份额": [105, 110, 115],
                             })))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            first = etf_units(ak, root, ["510300.XSHG", "159915.XSHE"], days)
            self.assertEqual(first["510300.XSHG"].tolist(), [123456] * 3)
            self.assertEqual(first["159915.XSHE"].tolist(), [105, 110, 115])
            self.assertEqual(ak.fund_etf_scale_sse.call_count, 3)
            ak.fund_scale_daily_szse.assert_called_once()
            pd.testing.assert_frame_equal(first, etf_units(ak, root, list(first), days))
            self.assertEqual(ak.fund_etf_scale_sse.call_count, 3)
            ak.fund_scale_daily_szse.assert_called_once()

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
