from datetime import datetime,timedelta
import MetaTrader5 as mt5
p=r"C:\Path\To\terminal64.exe"
print("init",mt5.initialize(path=p),mt5.last_error())
try:
 a=mt5.account_info(); print("server",getattr(a,"server",None),"trade_mode",getattr(a,"trade_mode",None))
 print("symbol_select",mt5.symbol_select("BTCUSD",True),mt5.last_error())
 print("info",mt5.symbol_info("BTCUSD"))
 for label,call in [
  ("pos5000",lambda:mt5.copy_rates_from_pos("BTCUSD",mt5.TIMEFRAME_M1,0,5000)),
  ("range_naive_30d",lambda:mt5.copy_rates_range("BTCUSD",mt5.TIMEFRAME_M1,datetime.utcnow()-timedelta(days=30),datetime.utcnow())),
  ("range_naive_120d",lambda:mt5.copy_rates_range("BTCUSD",mt5.TIMEFRAME_M1,datetime.utcnow()-timedelta(days=120),datetime.utcnow())),
 ]:
  x=call(); print(label,"none" if x is None else len(x),"error",mt5.last_error(), "first", (x[0]["time"] if x is not None and len(x) else None))
finally:
 mt5.shutdown()
