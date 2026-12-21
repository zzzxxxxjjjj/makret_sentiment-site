"""Exact-date iFind fallback for SW industry main-money flow.

Used only when the AKShare current-session collector cannot label a completed
session. Membership comes from the validated SW2021 cache; no secret is stored.
"""
import json
import math
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ifind_client import Client
from public_recovery import read, save

ROOT = Path(__file__).resolve().parent
OUTPUT = "sw-industry-flow.json"
MEMBERSHIP = "sw-flow-members.json"


def main():
    target = os.environ.get("DAILY_TARGET_DATE")
    if not target:
        raise ValueError("DAILY_TARGET_DATE is required")

    old = read(OUTPUT)
    if old.get("asOf") == target and any(p.get("date") == target for p in old.get("snapshots", [])):
        print("SW industry flow already current", target, flush=True)
        return

    membership = read(MEMBERSHIP)
    members = membership.get("members", [])
    if len(members) != 30 or len({m["code"] for m in members}) != 30:
        raise ValueError("Validated SW2021 membership cache is incomplete")

    label = target.replace("-", "年", 1).replace("-", "月", 1) + "日"
    tag = "[" + target.replace("-", "") + "]"
    response = Client().post("smart_stock_picking", {
        "searchstring": label + "A股主力资金流向", "searchtype": "stock"})
    values = {}
    for item in response.get("tables", []):
        table = item["table"]
        codes = table.get("股票代码", [])
        flows = table.get("主力资金流向" + tag, [])
        if len(codes) != len(flows):
            raise ValueError("Dated iFind flow table has mismatched columns")
        for code, value in zip(codes, flows, strict=True):
            code = str(code).split(".")[0].zfill(6)
            try:
                value = float(value)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value):
                continue
            if code in values:
                raise ValueError("Duplicate dated stock: " + code)
            values[code] = value

    rows = []
    for member in members:
        codes = set(member["stocks"])
        observed = codes & values.keys()
        if not codes or len(observed) / len(codes) < .90:
            raise ValueError("Insufficient coverage: " + member["name"] + " " +
                             str(len(observed)) + "/" + str(len(codes)))
        rows.append(dict(code=member["code"], name=member["name"],
                         covered=len(observed), total=len(codes),
                         value=sum(values[c] for c in sorted(observed)) / 1e8))

    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    snapshot = dict(date=target, time="收盘快照", rows=rows,
                    completedSession=True, source="iFind问财主力资金流向",
                    membershipDate=membership.get("date"))
    snapshots = [p for p in old.get("snapshots", []) if p.get("date") != target]
    snapshots.append(snapshot)
    days = sorted({p["date"] for p in snapshots})[-20:]
    snapshots = [p for p in snapshots if p["date"] in days]

    value = dict(available=True, asOf=target, collectedAt=now.isoformat(),
                 classification="申万2021一级行业（剔除综合）",
                 source="iFind问财主力资金流向", snapshots=snapshots,
                 note="同花顺 iFind 问财指定交易日个股主力资金净流向；按固定申万2021一级成分股汇总，剔除综合；按采集当日成分股等金额求和，不使用指数权重。")
    save(OUTPUT, value)
    print("SW industry fallback", target, "industries=" + str(len(rows)), flush=True)


if __name__ == "__main__":
    main()
