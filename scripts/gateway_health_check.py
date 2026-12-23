import pathlib,re,urllib.request
root=pathlib.Path(r"C:\Users\YOUR_USER\Desktop\SmartFlow_TickHFT\BTC_VELA_BRIDGE")
p=(root/"src/execution_gateway.py").read_text(errors="ignore")
m=re.search(r'TOKEN\s*=\s*"([^"]+)"',p)
h={"X-Bridge-Key":m.group(1)} if m else {}
for u in ["http://127.0.0.1:8788/health","http://127.0.0.1:8788/basket-status"]:
    try:
        q=urllib.request.Request(u,headers=h)
        with urllib.request.urlopen(q,timeout=4) as r:
            print(u,r.status,r.read().decode()[:1800])
    except Exception as e: print(u,"ERROR",e)
