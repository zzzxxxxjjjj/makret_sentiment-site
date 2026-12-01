"""Refresh exact-date market statistics using the verified iFind queries."""
import math
import os
from ifind_client import Client
from public_recovery import read, save

INDEX = {"000300.SH": ("hs300-turnover", "沪深300换手率"),
         "000852.SH": ("csi1000-turnover", "中证1000换手率"),
         "000688.SH": ("star50-turnover", "科创50换手率")}

def append(series, sid, name, unit, target, value, source):
    old = series.get(sid, {})
    points = {p["date"]: p for p in old.get("points", [])}
    points[target] = {"date": target, "value": value}
    series[sid] = {**old, "id": sid, "name": name, "unit": unit,
                   "source": source, "points": [points[d] for d in sorted(points)]}

def stocks(client, target):
    label = target.replace("-", "年", 1).replace("-", "月", 1) + "日"
    response = client.post("smart_stock_picking", {
        "searchstring": label + "A股成交额、换手率", "searchtype": "stock"})
    tag = "[" + target.replace("-", "") + "]"
    rows = {}
    for item in response.get("tables", []):
        table = item["table"]
        columns = [table[k] for k in ("股票代码", "成交额"+tag, "换手率"+tag)]
        for code, amount, turn in zip(*columns, strict=True):
            code = str(code).split(".")[0].zfill(6)
            if code in rows:
                raise ValueError("Duplicate dated stock: " + code)
            if amount is None or turn is None:
                continue
            amount, turn = float(amount), float(turn)
            if not (math.isfinite(amount) and amount >= 0 and math.isfinite(turn) and turn >= 0):
                raise ValueError("Invalid dated observations")
            rows[code] = amount, turn
    active = [(a, t) for a, t in rows.values() if a > 0]
    shsz = [a for c, (a, t) in rows.items() if c.startswith(("60", "68", "00", "30")) and a > 0]
    if len(shsz) < 5000 or len(active)-len(shsz) < 300:
        raise ValueError("Incomplete SH/SZ/BJ coverage")
    amounts = sorted((a for a, t in active), reverse=True)
    return sum(shsz)/1e8, sum(t for a,t in active)/len(active), sum(amounts[:math.ceil(len(active)*.05)])/sum(amounts)*100

def main():
    target = os.environ["DAILY_TARGET_DATE"]
    client = Client()
    failures = []
    try:
        total, turnover, concentration = stocks(client, target)
        path = "akshare-public-inputs.json"
        payload = read(path)
        series = {s["id"]: s for s in payload.get("series", [])}
        for sid, name, unit, value in [
            ("alla-turnover-amount", "两市成交额", "亿元", total),
            ("market-turnover", "全A等权换手率", "%", turnover),
            ("windall-turnover", "全A等权换手率", "%", turnover),
            ("top5-concentration", "成交额前5%占比", "%", concentration),
        ]:
            append(series, sid, name, unit, target, value,
                   "iFind问财日期快照；沪深A股成交额" if sid=="alla-turnover-amount" else "iFind问财日期快照；沪深北有成交A股")
        payload["series"] = list(series.values())
        save(path, payload)
        print("Verified stock metrics", target, total, turnover, concentration)
    except Exception as exc:
        failures.append("stock metrics: "+str(exc))
        try:
            from focused_market_refresh import amount
            saved = read("akshare-public-inputs.json")
            if not any(p["date"] == target for s in saved.get("series", []) if s["id"]=="alla-turnover-amount" for p in s["points"]):
                print("BaoStock turnover fallback", amount(target))
        except Exception as fallback:
            failures.append("BaoStock: "+str(fallback))
    try:
        result = client.post("cmd_history_quotation", {
            "codes": ",".join(INDEX), "indicators": "turnoverRatio",
            "startdate": target, "enddate": target, "functionpara": {"Fill": "Omit"}})
        path = "ifind-index-turnover.json"
        series = {s["id"]: s for s in read(path).get("series", [])}
        seen = set()
        for table in result.get("tables", []):
            code = table.get("thscode")
            if code not in INDEX or table.get("time") != [target]:
                continue
            values = table["table"]["turnoverRatio"]
            if len(values)!=1 or not isinstance(values[0], (int,float)) or not 0 < values[0] <= 100:
                continue
            sid, name = INDEX[code]
            append(series, sid, name, "%", target, values[0], "iFind / 历史日换手率")
            seen.add(code)
            print("Verified index turnover", target, code, values[0])
        save(path, {"series": list(series.values())})
        if seen != INDEX.keys():
            failures.append("Missing index turnover: "+",".join(sorted(INDEX.keys()-seen)))
    except Exception as exc:
        failures.append("index turnover: "+str(exc))
    if failures:
        raise SystemExit("; ".join(failures))

if __name__ == "__main__":
    main()
