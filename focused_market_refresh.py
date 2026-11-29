"""Focused SH/SZ equity turnover and broad ETF flow recovery."""
import os,subprocess,sys,json,time,math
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
    if math.isfinite(v) and v>=0:values[c]=v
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
def amount_worker(target):
 try:result={"ok":True,**amount(target)}
 except Exception as e:result={"ok":False,"error":type(e).__name__+": "+str(e)}
 save("focused-amount-result.json",result)
 if not result["ok"]:raise SystemExit(1)
def main():
 target=os.environ.get("DAILY_TARGET_DATE") or completed_target(datetime.now(ZoneInfo("Asia/Shanghai")),read("data-freshness.json")["tradingCalendar"])
 os.environ["DAILY_TARGET_DATE"]=target;os.environ["DEFER_DASHBOARD_BUILD"]="1"
 status={"targetDate":target,"scope":["market-amount","broad-etf-flow"],"results":{}}
 save("focused-update-status.json",status)
 jobs={}
 for name,command,seconds in [
  ("market-amount",[sys.executable,__file__,"--amount",target],120),
  ("broad-etf-flow",[sys.executable,"etf_share_public_recovery.py"],600)]:
  jobs[name]=(subprocess.Popen(command),time.monotonic()+seconds)
  status["results"][name]={"ok":False,"state":"running","timeoutSeconds":seconds}
 save("focused-update-status.json",status)
 while jobs:
  for name,(process,deadline) in list(jobs.items()):
   timedout=process.poll() is None and time.monotonic()>=deadline
   if timedout:process.kill();process.wait()
   if process.poll() is None:continue
   if name=="market-amount":
    result=read("focused-amount-result.json") if not timedout else {}
    if result.get("asOf")!=target and result.get("ok"):result={}
   else:
    data=read("public-etf-flow.json")
    point=next((p for s in data.get("series",[]) if s["id"]=="broad-etf-flow" for p in s.get("points",[]) if p["date"]==target),None)
    result={"ok":point is not None,"asOf":data.get("asOf"),"value":point.get("value") if point else None}
   if not result:result={"ok":False}
   result.update(state="completed",returncode=process.returncode,timedOut=timedout)
   if timedout:result["error"]="Source request exceeded independent time limit; previous data retained"
   status["results"][name]=result;del jobs[name]
   save("focused-update-status.json",status);print(name,result,flush=True)
  if jobs:time.sleep(1)
 for cmd in (["rebuild_saved_page.py","--target",target],["build_static_site.py"]):
  subprocess.run([sys.executable,*cmd],timeout=180,check=True)
 print(status,flush=True)
 if not all(r["ok"] for r in status["results"].values()):raise SystemExit(1)
if __name__=="__main__":
 if len(sys.argv)>1 and sys.argv[1]=="--amount":amount_worker(sys.argv[2])
 else:main()
