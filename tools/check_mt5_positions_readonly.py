import MetaTrader5 as mt5
path=r"C:\Path\To\terminal64.exe"
if not mt5.initialize(path=path, timeout=10000):
    print("MT5_READONLY_INIT_FAILED", mt5.last_error())
    raise SystemExit(1)
try:
    account=mt5.account_info()
    rows=mt5.positions_get(symbol="BTCUSD")
    print("SERVER", account.server if account else "NA")
    print("POSITION_COUNT", 0 if rows is None else len(rows))
    if rows:
        for p in rows:
            print("POSITION", p.type, p.volume, p.price_open, p.sl, p.profit)
finally:
    mt5.shutdown()
