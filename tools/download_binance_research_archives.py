from pathlib import Path
from datetime import date, timedelta
from urllib.request import urlopen
from urllib.error import HTTPError

root = Path(r"C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN\research_cache\binance_aggtrades")
root.mkdir(parents=True, exist_ok=True)
for n in range(1, 15):
    day = (date(2026, 12, 22) - timedelta(days=n)).isoformat()
    name = f"BTCUSDT-aggTrades-{day}.zip"
    path = root / name
    if path.exists():
        print("EXISTS", name, path.stat().st_size, flush=True)
        continue
    url = f"https://data.binance.vision/data/futures/um/daily/aggTrades/BTCUSDT/{name}"
    try:
        with urlopen(url, timeout=60) as response, path.open("wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        print("DOWNLOADED", name, path.stat().st_size, flush=True)
    except HTTPError as exc:
        if path.exists():
            path.unlink()
        print("HTTP", exc.code, name, flush=True)
    except Exception as exc:
        if path.exists():
            path.unlink()
        print("ERROR", name, str(exc), flush=True)
