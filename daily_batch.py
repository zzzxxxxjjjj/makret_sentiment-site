"""One post-close batch, persistent stage checkpoints, at most one retry."""
import hashlib
import json
import os
import subprocess
import sys
import time
import random
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STATE = ROOT / ".daily-cache"
BATCH_DEADLINE = None
STAGE_TIMEOUTS = {"etf-shares": 300, "industry-flow": 240, "public": 240, "index-financing": 240}

def read(path):
    try: return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError): return {}
def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=True), encoding="utf-8")
    temporary.replace(path)
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
def series_current(path, ids, target):
    payload = read(ROOT / path)
    have = {s.get("id") for s in payload.get("series", [])
            if any(p.get("date") == target for p in s.get("points", []))}
    return all(item in have for item in ids)
def run_stage(name, command, target, outputs=()):
    marker = STATE / target / (name + ".json")
    previous = read(marker)
    code = hashlib.sha256("".join(str(digest(p)) for p in ([ROOT/command[0],ROOT/"requirements-daily.txt"] if name not in {"build","page-rebuild"} else sorted(ROOT.glob("*.py")))).encode()).hexdigest()
    if command[0] in {"akshare_public_refresh.py","akshare_medium_inputs.py","akshare_margin_risk.py","akshare_options_refresh.py","etf_market_refresh.py","etf_weekly_relative_flow.py","sw_flow_refresh.py","sw_rotation_refresh.py"}:
        code=hashlib.sha256((code+str(digest(ROOT/"akshare_request_policy.py"))).encode()).hexdigest()
    if name=="etf-shares":
        code=hashlib.sha256((code+str(digest(ROOT/"szse_etf_units_refresh.py"))+str(digest(ROOT/"akshare_request_policy.py"))+str(digest(ROOT/"rqdata_refresh.py"))).encode()).hexdigest()
    if name=="industry-flow-history":
        code=hashlib.sha256((code+str(digest(ROOT/"sw-industry-flow.json"))+str(digest(ROOT/"sw-flow-members.json"))).encode()).hexdigest()
    hashes = {p: digest(ROOT / p) for p in outputs}
    if name in {"build", "page-rebuild"}:
        hashes["inputs"] = hashlib.sha256("".join(str(digest(p)) for p in sorted(ROOT.glob("*.json")) if p.name != "daily-update-status.json").encode()).hexdigest()
    if previous.get("code")==code and previous.get("ok") and previous.get("outputs") == hashes and all(hashes.values()):
        print("Already complete: " + name, flush=True)
        return True
    if name=="industry-flow" and previous.get("code")==code and previous.get("attempts",0)>=2:
        print("Daily SW retry budget exhausted; retaining previous data",flush=True)
        return False
    attempts = previous.get("attempts",0) if name=="industry-flow" and previous.get("code")==code else 0
    limit=min(attempts+1,2) if name=="industry-flow" else 2
    while attempts < limit:
        remaining = BATCH_DEADLINE-time.monotonic() if BATCH_DEADLINE is not None else 600
        if name not in {"build","page-rebuild"} and remaining < 30:
            print("Collection budget exhausted; deferring "+name,flush=True)
            return False
        timeout = 300 if name in {"build","page-rebuild"} else min(STAGE_TIMEOUTS.get(name,180),max(1,int(remaining)))
        attempts += 1
        print(f"{name}: attempt {attempts}/2", flush=True)
        try:
            result = subprocess.run([sys.executable, *command], cwd=ROOT, timeout=timeout)
            ok = result.returncode == 0 and all((ROOT / p).is_file() for p in outputs)
        except subprocess.TimeoutExpired:
            ok = False
        write(marker, dict(ok=ok, attempts=attempts, code=code,
                          outputs={**{p: digest(ROOT / p) for p in outputs}, **({"inputs": hashes["inputs"]} if name in {"build", "page-rebuild"} else {})}))
        if ok: return True
        if attempts<limit:
            print("Cooling down before stage retry: "+name,flush=True)
            time.sleep(30+random.uniform(0,5))
    return False
def trading_day(now):
    import akshare as ak
    path = STATE / "calendar.json"
    calendar = read(path)
    year = str(now.year)
    if calendar.get("year") != year:
        dates = sorted(str(d)[:10] for d in (getattr(ak, 'calendar_trade_date_hist_sina', None) or ak.tool_trade_date_hist_sina)()["trade_date"])
        if not any(d.startswith(year) for d in dates):
            raise ValueError("Trading calendar does not cover current year")
        calendar = dict(year=year, dates=dates)
        write(path, calendar)
    return now.date().isoformat() in calendar["dates"]
def main():
    global BATCH_DEADLINE
    BATCH_DEADLINE=time.monotonic()+40*60
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    from completed_session import completed_target
    target=os.environ.get("DAILY_TARGET_DATE")
    if not target:
        trading_day(now)  # Populate the verified exchange calendar cache.
        target=completed_target(now,read(STATE/"calendar.json").get("dates",[]))
    os.environ["DAILY_TARGET_DATE"] = target
    os.environ["RQDATA_AS_OF"] = target
    os.environ["DEFER_DASHBOARD_BUILD"] = "1"
    tasks = [
        ("etf-shares", ["etf_share_public_recovery.py"], ["etf-net-subscription.json", "etf-shares-history.json", "public-etf-flow.json", "etf-share-recovery-status.json"]),
        ("fund-raising", ["fund_raising_refresh.py"], ["fund-raising.json"]),
        ("options", ["akshare_options_refresh.py"], ["akshare-options-pcr.json"]),
        ("cffex-options", ["option_gap_recovery.py"], ["akshare-options-pcr.json", "option-gap-recovery-status.json"]),
        ("akshare-turnover", ["akshare_index_turnover_refresh.py"], ["akshare-index-turnover.json", "akshare-index-turnover-status.json"]),

        ("public", ["akshare_public_refresh.py", "--sources-only"], ["akshare-public-inputs.json"]),
        ("index-financing", ["index_public_recovery.py", "--daily"], ["public-index-inputs.json", "index-recovery-status.json"]),
        ("public-flows", ["public_recovery.py", "--flows-only"], ["flows-recovery-status.json", "akshare-public-inputs.json"]),
        ("medium", ["akshare_medium_inputs.py", "--as-of", target], ["akshare-medium-inputs.json"]),
        ("medium-matching-inputs", ["public_recovery.py", "--medium-only"], ["medium-input-audit.json", "cloud-market-inputs.json"]),
        ("margin", ["akshare_margin_risk.py"], ["akshare-margin-risk.json"]),
        ("etf", ["etf_market_refresh.py"], ["etf-market.json"]),
        ("etf-weekly", ["etf_weekly_relative_flow.py"], ["etf-weekly-relative-flow.json"]),
        ("industry-flow", ["sw_flow_refresh.py"], ["sw-industry-flow.json"]),
        ("industry-flow-history", ["sw_history_sync.py"], ["sw-industry-history.json", "sw-industry-history-archive.json", "sw-industry-history-status.json"]),
        ("industry-rotation", ["sw_rotation_refresh.py"], ["akshare-sw-industry-rotation.json"]),
        ("akshare-medium-bond", ["akshare_medium_bond_refresh.py"], ["akshare-medium-bond.json"]),
        ("macro-monthly", ["macro_tracking_refresh.py"], ["macro-tracking.json"]),
    ]
    if os.environ.get("AIDO_API_KEY"):
        tasks += [
            ("fund", ["rqdata_fund_exposure_refresh.py", "--output", "rqdata-fund-exposure.json", "--timeout", "20"], ["rqdata-fund-exposure.json"]),
            ("crowding", ["aido_style_crowding_refresh.py"], ["style-crowding.json"]),
        ]
    tasks=[task for task in tasks if task[0] not in {"macro-monthly"}]
    tasks.sort(key=lambda task: task[0] in {"etf-shares","industry-flow"})
    failures = [name for name, command, outputs in tasks if not run_stage(name, command, target, outputs)]
    if "industry-flow" in failures and run_stage("industry-flow-ifind", ["sw_flow_ifind_refresh.py"], target, ["sw-industry-flow.json"]):
        failures.remove("industry-flow")
    if not run_stage("ifind-market-turnover", ["ifind_market_turnover_sync.py"], target, ["akshare-public-inputs.json", "ifind-index-turnover.json"]):
        failures.append("ifind-market-turnover")
    else:
        index_ids = ("hs300-turnover", "csi1000-turnover", "star50-turnover")
        public_ids = ("alla-turnover-amount", "market-turnover", "windall-turnover", "top5-concentration")
        if "akshare-turnover" in failures and series_current("ifind-index-turnover.json", index_ids, target):
            print("AKShare turnover covered by verified iFind fallback", flush=True)
            failures.remove("akshare-turnover")
        if "public" in failures and series_current("akshare-public-inputs.json", public_ids, target):
            print("Public market metrics covered by verified iFind fallback", flush=True)
            failures.remove("public")
    write(ROOT / "daily-update-status.json", dict(targetDate=target, ok=not failures, failedStages=failures))
    if not run_stage("page-rebuild", ["rebuild_saved_page.py", "--target", target], target, ["broad-sentiment-page-cache.json", "data-freshness.json"]):
        failures.append("page-rebuild")
    # Build once after all collectors, including partial results with actual source dates.
    if not run_stage("build", ["build_static_site.py"], target, ["dist/index.html"]):
        failures.append("build")
    write(ROOT / "daily-update-status.json", dict(targetDate=target, ok=not failures, failedStages=failures))
    if failures: raise SystemExit("Failed stages: " + ", ".join(failures))
if __name__ == "__main__": main()
