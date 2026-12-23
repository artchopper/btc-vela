import urllib.request, pathlib, re, json
import MetaTrader5 as mt5
root=pathlib.Path(r"C:\Users\YOUR_USER\Desktop\SmartFlow_TickHFT\BTC_VELA_BRIDGE")
src=(root/"src/execution_gateway.py").read_text(errors="ignore")
m=re.search(r'TOKEN\s*=\s*"([^"]+)"',src)
token=m.group(1) if m else ""
def get(url, headers=None):
    try:
        req=urllib.request.Request(url,headers=headers or {})
        with urllib.request.urlopen(req,timeout=4) as r:
            return {"status":r.status,"body":r.read().decode()[:1500]}
    except Exception as e:
        return {"error":str(e)}
print("WEBHOOK_HEALTH",get("http://127.0.0.1:8787/health"))
print("BRAIN",get("http://127.0.0.1:8787/brain?thesis=-1"))
print("GATEWAY_HEALTH",get("http://127.0.0.1:8788/health"))
print("BASKET",get("http://127.0.0.1:8788/basket-status",{"X-Bridge-Key":token}))
ok=mt5.initialize()
print("MT5_INIT",ok,"LAST_ERROR",mt5.last_error())
if ok:
    print("ACCOUNT",mt5.account_info())
    print("POSITIONS",mt5.positions_get(symbol="BTCUSD"))
    print("ORDERS",mt5.orders_get(symbol="BTCUSD"))
    mt5.shutdown()
