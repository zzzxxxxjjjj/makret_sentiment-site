"""Dated market inputs for the position model, using the project's public and iFind feeds."""
import json
import re

import numpy as np
import pandas as pd

from akshare_public_refresh import apply_public_inputs
from ifind_client import Client
from public_recovery import resolve


def read_snapshot(root, name):
    path = root / name
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}


def series(dates, values):
    days = pd.to_datetime(pd.Series(dates, dtype="object").astype(str), format="mixed").dt.normalize()
    result = pd.Series(pd.to_numeric(pd.Series(values, dtype="object"), errors="coerce").to_numpy(),
                       index=pd.DatetimeIndex(days))
    if result.index.has_duplicates:
        raise ValueError("Duplicate trading date")
    return result.sort_index()


def quote_field(client, codes, field, start, target, *, adjustment=None):
    symbols = {code.replace(".XSHG", ".SH").replace(".XSHE", ".SZ"): code for code in codes}
    params = {"Fill": "Omit"}
    if adjustment is not None:
        params.update(CPS=adjustment, BaseDate=target)
    payload = client.post("cmd_history_quotation", {
        "codes": ",".join(symbols), "indicators": field,
        "startdate": start, "enddate": target, "functionpara": params,
    })
    result = {}
    for table in payload.get("tables", []):
        code = symbols.get(table.get("thscode"))
        if code is None:
            continue
        if code in result:
            raise ValueError("Duplicate iFind symbol")
        result[code] = series(table["time"], table["table"][field])
    return result


def continuous(frame, days):
    """Keep the contiguous tail ending on the requested session; preserve interior gaps."""
    result = frame.reindex(days)
    valid = np.isfinite(result.to_numpy())
    missing = np.flatnonzero(~valid.all(axis=1) if valid.ndim == 2 else ~valid)
    return result.iloc[missing[-1] + 1:] if len(missing) else result


def require_tail(frame, days, minimum, label):
    tail = continuous(frame, days)
    if len(tail) < minimum:
        raise ValueError(f"{label}: only {len(tail)} consecutive complete sessions through {days[-1].date()}, need {minimum}")
    return tail


ETF_UNITS_FILE = "position-etf-units.json"


def etf_units(ak, root, codes, days):
    """Backfill missing exchange observations and retain a small restartable cache."""
    market_codes = {code.split(".")[0]: code for code in codes}
    records = {code: {} for code in market_codes}
    cached = read_snapshot(root, ETF_UNITS_FILE)
    history = read_snapshot(root, "etf-shares-history.json").get("entries", [])

    def remember(code, day, shares):
        stamp = pd.Timestamp(day).date().isoformat()
        amount = float(shares)
        if np.isfinite(amount) and amount > 0:
            records[code][stamp] = amount

    for code, observations in cached.get("units", {}).items():
        if code in records:
            for stamp, value in observations.items():
                remember(code, stamp, value)
    for entry in history:
        for code, provider in entry.get("verifiedUnits", {}).items():
            if code in records and provider.startswith(("SSE ", "SZSE ")):
                if entry["date"] not in records[code]:
                    remember(code, entry["date"], entry["shares"][code])

    stamps = days.strftime("%Y-%m-%d").tolist()
    window = set(stamps)
    sh = {code for code, symbol in market_codes.items() if symbol.endswith(".XSHG")}
    sz = set(market_codes) - sh
    errors = []
    for offset in range(0, len(stamps), 90):
        section = stamps[offset:offset + 90]
        missing = [day for day in section if any(day not in records[code] for code in sz)]
        if not missing:
            continue
        try:
            frame = resolve(ak, "fund_scale_daily_szse")(
                start_date=missing[0].replace("-", ""), end_date=missing[-1].replace("-", ""), symbol="ETF")
            for day, code, shares in frame[["日期", "基金代码", "基金份额"]].itertuples(index=False, name=None):
                code = str(code).zfill(6)
                if code in sz and str(day)[:10] in window and pd.notna(shares):
                    remember(code, day, shares)
        except Exception as exc:
            errors.append(f"SZSE {missing[0]}..{missing[-1]} {type(exc).__name__}")

    for day in reversed(stamps):
        if all(day in records[code] for code in sh):
            continue
        try:
            frame = resolve(ak, "fund_etf_scale_sse")(date=day.replace("-", ""))
            for code, stamp, shares in frame[["基金代码", "统计日期", "基金份额"]].itertuples(index=False, name=None):
                code = str(code).zfill(6)
                if code in sh and str(stamp)[:10] == day and pd.notna(shares):
                    remember(code, stamp, shares)
        except Exception as exc:
            errors.append(f"SSE {day} {type(exc).__name__}")

    if records != cached.get("units"):
        path = root / ETF_UNITS_FILE
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({
            "source": "AKShare / SSE and SZSE dated ETF units (shares)", "units": records,
        }, allow_nan=False, sort_keys=True), encoding="utf-8")
        temporary.replace(path)
    if errors:
        print(f"ETF units exchange requests failed: {len(errors)}; {', '.join(errors[:5])}", flush=True)
    print("ETF units coverage: " + ", ".join(
        f"{code}={len(window & observations.keys())}/{len(window)}"
        for code, observations in records.items()), flush=True)
    return pd.DataFrame({market_codes[code]: series(list(obs), list(obs.values()))
                         for code, obs in records.items()})


def pe_history(ak, client, codes, start, target):
    try:
        quotes = quote_field(client, codes, "pe_ttm_index", start, target)
    except (RuntimeError, ValueError, KeyError, TypeError):
        quotes = {}
    for code in codes:
        current = quotes.get(code)
        if current is not None and pd.Timestamp(target) in current.dropna().index and current.count() >= 126:
            continue
        if code.endswith(".XSHE"):
            raise ValueError(f"指数市盈率: iFind pe_ttm_index unavailable for {code} through {target}")
        try:
            frame = resolve(ak, "stock_zh_index_hist_csindex")(
                symbol=code.split(".")[0], start_date=start.replace("-", ""), end_date=target.replace("-", ""))
            quotes[code] = series(frame["日期"], frame["滚动市盈率"])
        except Exception as exc:
            raise ValueError(f"指数市盈率: AKShare unavailable for {code} ({type(exc).__name__})") from exc
    return pd.DataFrame(quotes, columns=codes)


def option_iv(ak, decision, calendar, spot):
    frame = resolve(ak, "option_risk_indicator_sse")(date=decision.replace("-", ""))
    frame = frame.rename(columns={
        "交易日期": "TRADE_DATE", "合约编码": "SECURITY_ID",
        "合约交易代码": "CONTRACT_ID", "合约简称": "CONTRACT_SYMBOL",
        "隐含波动率": "IMPLC_VOLATLTY",
    })
    point = pd.Timestamp(decision)
    choices = []
    for row in frame.itertuples(index=False):
        contract = re.fullmatch(r"510050([CP])(\d{4})([A-Z])\d{5}", str(row.CONTRACT_ID))
        strike = re.fullmatch(r"50ETF[购沽]\d{1,2}月(\d{4,5})[A-Z]?", str(row.CONTRACT_SYMBOL))
        if not contract or not strike or pd.Timestamp(row.TRADE_DATE) != point:
            continue
        side, month, _ = contract.groups()
        start = pd.to_datetime(month + "01", format="%y%m%d")
        wednesday = pd.date_range(start, periods=4, freq="W-WED")[-1]
        expiry = calendar[calendar >= wednesday]
        if len(expiry) and expiry[0] >= point + pd.Timedelta(days=7):
            choices.append((expiry[0], side, abs(int(strike[1]) / 1000 - spot),
                            str(row.SECURITY_ID), row.IMPLC_VOLATLTY))
    if not choices:
        raise ValueError("50ETF期权隐波: no dated standard near-month contracts")
    first = min(row[0] for row in choices)
    pair = []
    for side in ("C", "P"):
        candidates = [row for row in choices if row[:2] == (first, side)]
        if not candidates:
            raise ValueError("50ETF期权隐波: incomplete call and put pair")
        pair.append(min(candidates)[-1])
    if not all(np.isfinite(value) and .01 < value < 3 for value in pair):
        raise ValueError("50ETF期权隐波: invalid implied volatility")
    return pd.Series([np.mean(pair)], index=[point])


def if_member_position(ak, decision):
    stamp = decision.replace("-", "")
    daily = resolve(ak, "futures_hist_daily_cffex")(date=stamp)
    contracts = daily[daily["symbol"].astype(str).str.fullmatch(r"IF\d{4}") &
                      (daily["date"].astype(str).str.replace("-", "") == stamp)].copy()
    contracts["open_interest"] = pd.to_numeric(contracts["open_interest"], errors="coerce")
    if contracts.empty or not (contracts["open_interest"] > 0).all():
        raise ValueError("IF会员持仓: incomplete CFFEX open interest")
    lead = contracts.sort_values(["open_interest", "symbol"], ascending=[False, True]).iloc[0]
    rank_table = getattr(ak, "futures_rank_table_cffex", None)
    if rank_table is None:
        ranks = ak.get_cffex_rank_table(date=stamp, vars_list=["IF"])
        table = (ranks or {}).get(lead["symbol"])
    else:
        ranks = rank_table(date=stamp, symbols="IF")
        table = ranks.loc[ranks["symbol"] == lead["symbol"]]
    if table is None or table.empty:
        raise ValueError("IF会员持仓: missing CFFEX ranks for the leading contract")
    rank = pd.to_numeric(table["rank"], errors="coerce")
    rows = table.loc[rank.between(1, 20), ["long_open_interest", "short_open_interest"]]
    values = rows.apply(pd.to_numeric, errors="coerce").to_numpy()
    if sorted(rank[rank.between(1, 20)]) != list(range(1, 21)) or not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("IF会员持仓: incomplete top 20 long and short rankings")
    net = (values[:, 0].sum() - values[:, 1].sum()) / lead.open_interest
    return pd.Series([net], index=[pd.Timestamp(decision)])


def closes(ak, client, codes, days, minimum, *, adjusted):
    start, target = (day.date().isoformat() for day in (days[0], days[-1]))
    try:
        quotes = quote_field(client, codes, "close", start, target,
                             adjustment="2" if adjusted else "1")
    except (RuntimeError, ValueError, KeyError, TypeError):
        quotes = {}
    hist = resolve(ak, "fund_etf_hist_em")
    prices = {}
    for code in codes:
        price = quotes.get(code)
        if price is not None and len(continuous(price.where(price > 0), days)) >= minimum:
            prices[code] = price.where(price > 0)
            continue
        if not adjusted:
            market = "sh" if code.endswith(".XSHG") else "sz"
            try:
                frame = resolve(ak, "fund_etf_hist_sina")(symbol=market + code.split(".")[0])
                raw = series(frame["date"], frame["close"])
                if len(continuous(raw.where(raw > 0), days)) >= minimum:
                    prices[code] = raw.where(raw > 0)
                    continue
            except Exception:
                pass
        try:
            frame = hist(symbol=code.split(".")[0], period="daily",
                         start_date=start.replace("-", ""), end_date=target.replace("-", ""),
                         adjust="qfq" if adjusted else "")
            price = series(frame["日期"], frame["收盘"])
            prices[code] = price.where(price > 0)
        except Exception as exc:
            raise ValueError(f"ETF收盘价: {code} ({type(exc).__name__})") from exc
    return require_tail(pd.DataFrame(prices), days, minimum, "ETF收盘价")


TURNOVER_FILE = "position-market-turnover.json"


def market_turnover(root, client, saved, days):
    from ifind_market_turnover_sync import stocks

    path = root / TURNOVER_FILE
    cache = read_snapshot(root, TURNOVER_FILE).get("values", {})
    verified = series(list(cache), list(cache.values())).combine_first(saved)
    for day in days[-10:].difference(verified.dropna().index):
        stamp = day.date().isoformat()
        try:
            _, rate, _ = stocks(client, stamp)
            cache[stamp] = rate
            print(f"Verified market turnover {stamp}: {rate:.8f}%", flush=True)
        except Exception as exc:
            print(f"Could not verify market turnover {stamp}: {type(exc).__name__}", flush=True)
    if cache:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({
            "source": "iFind dated snapshot / SH, SZ and BJ traded A-shares, equal weight (%)",
            "values": cache,
        }, allow_nan=False, sort_keys=True), encoding="utf-8")
        temporary.replace(path)
    repaired = series(list(cache), list(cache.values())).combine_first(saved).reindex(days)
    # The turnover factor ranks valid observations. It does not use a rolling
    # daily change, so older unrelated missing dates may be skipped.
    history = repaired.where(np.isfinite(repaired)).dropna()
    if len(history) < 126 or history.index[-1] != days[-1]:
        raise ValueError("市场换手率: missing decision-session data or fewer than 126 valid observations")
    return history


def fetch(ak, root, etfs, indices, calendar, target, decision, *, reuse_weekly=False):
    start = (pd.Timestamp(target) - pd.Timedelta(days=1600)).date().isoformat()
    days = calendar[(calendar >= start) & (calendar <= target)]
    client = Client()
    # Allow enough history for both today's and the prior completed week's decision.
    need = days[-155:]
    units = require_tail(etf_units(ak, root, etfs[:5], need), days, 147, "ETF申赎资金流")
    # PE uses a rank of valid observations, not a rolling daily change.
    pe = pe_history(ak, client, indices, start, target).reindex(days)
    pe = pe.where(np.isfinite(pe)).dropna()
    for session in ([target] if reuse_weekly else [target, decision]):
        history = pe.loc[:session]
        if len(history) < 126 or history.index[-1] != pd.Timestamp(session):
            raise ValueError(f"指数市盈率: incomplete PE or fewer than 126 valid sessions through {session}")


    prices = closes(ak, client, etfs, days, 253, adjusted=True)
    unit_days = units.index
    plain = closes(ak, client, etfs[:5], unit_days, 147, adjusted=False)
    flows = require_tail(units.diff() * plain, days, 146, "ETF申赎资金流")
    result = dict(prices=prices, pe=pe, flows=flows)
    if reuse_weekly:
        return result

    payload = apply_public_inputs(read_snapshot(root, "broad-sentiment-page-cache.json")["payload"], root)
    def points(items, sid):
        rows = next((item["points"] for item in items if item["id"] == sid), [])
        return series([row["date"] for row in rows], [row["value"] for row in rows])

    weekly_days = days[days <= decision]
    items = payload["series"]
    breadth = require_tail(points(items, "rqdata-above-ma20-breadth"), weekly_days, 1, "市场广度")
    turnover = market_turnover(root, client, points(items, "market-turnover"), weekly_days)
    funding = require_tail(points(items, "financing-net"), weekly_days, 146, "融资净流入")
    pcr = points(read_snapshot(root, "akshare-options-pcr.json").get("series", []), "pcr-oi-sz50")
    raw_pcr = pcr.combine_first(points(items, "pcr-oi-sz50"))
    pcr = require_tail(raw_pcr.reindex(weekly_days).rolling(3).mean(), weekly_days, 126, "50ETF持仓PCR")
    etf50_code = "510050.XSHG"
    etf50 = closes(ak, client, [etf50_code], weekly_days, 61, adjusted=True)[etf50_code]
    spot = closes(ak, client, [etf50_code], weekly_days[-1:], 1, adjusted=False)[etf50_code].iloc[-1]
    return dict(**result, breadth=breadth.tail(1), turnover=turnover, funding=funding, pcr=pcr,
                etf50=etf50, iv=option_iv(ak, decision, calendar, spot), positions=if_member_position(ak, decision))
