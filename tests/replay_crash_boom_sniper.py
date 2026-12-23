import json
from pathlib import Path
from src.brain.crash_boom_sniper import CrashBoomSniper, SniperConfig
root=Path(r'C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN')
data=json.loads((root/'tests/data/replay_btc_20261218_losing_trade.json').read_text(encoding='utf-8-sig'))
bars=[{'time':row[0],'open':row[1],'high':row[2],'low':row[3],'close':row[4]} for row in data['bars']]
for mult in (2.0,2.5,3.0):
    brain=CrashBoomSniper(SniperConfig(atr_period=20,impulse_bars=3,impulse_atr=mult,reclaim_fraction=.35,max_wait_bars=12))
    signals=[]
    for i in range(24,len(bars)+1):
        signal=brain.evaluate(bars[:i])
        if signal.action in ('BUY','SELL'):
            entry=float(bars[i-1]['close'])
            future=bars[i:min(len(bars),i+6)]
            if future:
                side=1 if signal.action=='BUY' else -1
                end=float(future[-1]['close'])
                best=max(((float(x['high'])-entry) if side > 0 else (entry-float(x['low']))) for x in future)
                worst=min(((float(x['low'])-entry) if side > 0 else (entry-float(x['high']))) for x in future)
                signals.append((i-1,signal.action,entry,round((end-entry)*side,2),round(best,2),round(worst,2),signal.reason))
            else:
                signals.append((i-1,signal.action,entry,None,None,None,signal.reason))
    print(f'ATR_MULT={mult} signals={len(signals)}')
    for row in signals: print(row)
