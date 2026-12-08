"""Build one-year public fund-raising series for the capital-flow charts."""
import json
import math
import os
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
STOCK = {"股票型", "指数型-股票"}
EQUITY = STOCK | {"混合型-偏股"}
SOURCE = "AKShare / 天天基金新成立基金表"


def aggregate(frame, end, trading_dates):
    try:
        start = end.replace(year=end.year - 1)
        comparison_start = end.replace(year=end.year - 5)
    except ValueError:
        start = end.replace(year=end.year - 1, day=28)
        comparison_start = end.replace(year=end.year - 5, day=28)
    trading_days = {day for day in trading_dates if comparison_start <= day <= end}
    sessions = sorted(trading_days)[-260:]
    if len(sessions) != 260 or sessions[-1] != end:
        raise ValueError("Target requires 260 verified trading sessions")
    funds = defaultdict(list)
    for row in frame.to_dict("records"):
        category = row["基金类型"]
        found = row["成立日期"]
        if category not in EQUITY or not isinstance(found, date) or not comparison_start <= found <= end:
            continue
        period = str(row["集中认购期"])
        match = re.fullmatch(r"(\d{2}/\d{2}/\d{2})[～~](\d{2}/\d{2}/\d{2})", period.strip())
        issued = datetime.strptime(match[1], "%y/%m/%d").date() if match else None
        name = re.sub(r"[ABCDEFHIY]类?$", "", row["基金简称"])
        key = (row["发行公司"], name, category, found, period, issued)
        value = row["募集份额"]
        if isinstance(value, (int, float)) and math.isfinite(value) and value > 0:
            funds[key].append(value)
        else:
            funds[key]
    if len(funds) < 100:
        raise ValueError("Too few fund records for the one-year window")
    specifications = (
        ("equity-fund-newly-established-shares", "新成立偏股型基金份额", EQUITY, False),
        ("stock-fund-newly-issued-shares", "新发行股票基金份额", STOCK, True),
    )
    series = []
    for key, name, categories, by_issue in specifications:
        window_start = start if by_issue else sessions[0]
        data_start = start if by_issue else comparison_start
        daily = defaultdict(list)
        incomplete = set()
        excluded = 0
        for (_, _, kind, found, _, issued), values in funds.items():
            if kind not in categories:
                continue
            day = issued if by_issue else found
            if day is not None and (not data_start <= day <= end or (not by_issue and day not in trading_days)):
                continue
            if day is None or len(set(values)) != 1:
                excluded += 1
                if day is not None:
                    incomplete.add(day)
                continue
            daily[day].append(values[0])
        points = [{"date": day.isoformat(), "value": round(math.fsum(daily[day]), 4)}
                  for day in sorted(daily.keys() - incomplete)]
        if len(points) < 30:
            raise ValueError(f"Insufficient verified dates for {key}")
        series.append({"id": key, "name": name, "unit": "亿份", "source": SOURCE, "points": points,
                       "windowStart": window_start.isoformat(), "windowEnd": end.isoformat(),
                       "excludedFunds": excluded, "incompleteDates": sorted(day.isoformat() for day in incomplete)})
    return {"asOf": max(item["points"][-1]["date"] for item in series),
            "windowStart": start.isoformat(), "windowEnd": end.isoformat(), "series": series}


def main():
    import akshare as ak
    from akshare_request_policy import install

    install()
    target = date.fromisoformat(os.environ["DAILY_TARGET_DATE"])
    calendar = (getattr(ak, "calendar_trade_date_hist_sina", None) or ak.tool_trade_date_hist_sina)()
    payload = aggregate(ak.fund_new_found_em(), target, calendar["trade_date"])
    path = ROOT / "fund-raising.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    for item in payload["series"]:
        print(item["id"], len(item["points"]), item["points"][-1]["date"], item["excludedFunds"])


if __name__ == "__main__":
    main()
