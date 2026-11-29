"""Focused SH/SZ equity turnover and broad ETF flow recovery."""
import os,subprocess,sys,json
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from public_recovery import read,save
from completed_session import completed_target
def amount(target):
 import baostock as bs
 login=bs.login()
 if login.error_code!="0":raise ValueError("BaoStock login failed")
 try:
  q=bs.query_all_stock(day=target);master={}
  while q.error_code=="0" and q.next():
   r=dict(zip(q.fields,q.get_row_data()));c=r["code"]
   if c.startswith(("sh.60","sh.68","sz.00","sz.30")):master[c]=r.get("tradeStatus")
  if q.error_code!="0" or len(master)<5000:raise ValueError("Incomplete SH/SZ universe")
  q=bs.query_daily_history_k_AStock(date=target);values={}
  while q.error_code=="0" and q.next():
   r=dict(zip(q.fields,q.get_row_data()));c=r.get("code")
   if c in master and r.get("date")==target:
    try:v=float(r["amount"])
    except (ValueError,TypeError):continue
    if v>=0:values[c]=v
  if q.error_code!="0":raise ValueError("BaoStock dated batch failed")
  for c,status in master.items():
   if status=="0":
    if values.get(c,0)>0:raise ValueError("Suspension inconsistency")
    values[c]=0.
  missing=set(master)-values.keys()
  if missing:raise ValueError("Missing SH/SZ turnover: "+str(len(missing)))
  value=sum(values.values())/1e8
  if value<=0:raise ValueError("Invalid turnover total")
  data=read("akshare-public-inputs.json");series={s["id"]:s for s in data.get("series",[])}
  item=series.setdefault("alla-turnover-amount",{"id":"alla-turnover-amount","points":[]})
  points={p["date"]:p for p in item["points"]};points[target]={"date":target,"value":value}
  item.update(name="两市A股成交额",unit="亿元",source="BaoStock沪深A股日期整批成交额；不含北交所；停牌经交易状态核实为0",points=[points[d] for d in sorted(points)])
  data["series"]=list(series.values());save("akshare-public-inputs.json",data)
  return {"asOf":target,"value":value,"stocks":len(values)}
 finally:bs.logout()
def main():
 target=completed_target(datetime.now(ZoneInfo("Asia/Shanghai")),read("data-freshness.json")["tradingCalendar"])
 os.environ["DAILY_TARGET_DATE"]=target;os.environ["DEFER_DASHBOARD_BUILD"]="1"
 status={"targetDate":target,"scope":["market-amount","broad-etf-flow"],"results":{}}
 try:status["results"]["market-amount"]={"ok":True,**amount(target)}
 except Exception as e:status["results"]["market-amount"]={"ok":False,"error":str(e)}
 try:
  r=subprocess.run([sys.executable,"etf_share_public_recovery.py"],timeout=600)
  etf=read("public-etf-flow.json")
  status["results"]["broad-etf-flow"]={"ok":etf.get("asOf")==target,"asOf":etf.get("asOf"),"returncode":r.returncode}
 except subprocess.TimeoutExpired:status["results"]["broad-etf-flow"]={"ok":False,"error":"ETF collector exceeded 10 minutes"}
 save("focused-update-status.json",status)
 for cmd in (["rebuild_saved_page.py","--target",target],["build_static_site.py"]):
  subprocess.run([sys.executable,*cmd],timeout=300,check=True)
 print(status,flush=True)
 if not all(r["ok"] for r in status["results"].values()):raise SystemExit(1)
if __name__=="__main__":main()
