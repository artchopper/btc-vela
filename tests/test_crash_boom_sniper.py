from src.brain.crash_boom_sniper import CrashBoomSniper, SniperConfig

def bars_with_impulse(direction):
    rows=[]; price=100.0
    for i in range(30):
        rows.append({'time':i,'open':price,'high':price+1,'low':price-1,'close':price})
    if direction < 0:
        rows += [
          {'time':30,'open':100,'high':100,'low':95,'close':96},
          {'time':31,'open':96,'high':97,'low':91,'close':92},
          {'time':32,'open':92,'high':93,'low':88,'close':89},
        ]
    else:
        rows += [
          {'time':30,'open':100,'high':105,'low':100,'close':104},
          {'time':31,'open':104,'high':109,'low':103,'close':108},
          {'time':32,'open':108,'high':113,'low':107,'close':112},
        ]
    return rows

def test_crash_waits_then_buy_after_rebound():
    s=CrashBoomSniper(SniperConfig(atr_period=20, impulse_bars=3, impulse_atr=2.0, reclaim_fraction=.25))
    rows=bars_with_impulse(-1)
    assert s.evaluate(rows).action == 'WAIT'
    rows.append({'time':33,'open':89,'high':99,'low':89,'close':98})
    assert s.evaluate(rows).action == 'BUY'

def test_boom_waits_then_sell_after_rejection():
    s=CrashBoomSniper(SniperConfig(atr_period=20, impulse_bars=3, impulse_atr=2.0, reclaim_fraction=.25))
    rows=bars_with_impulse(1)
    assert s.evaluate(rows).action == 'WAIT'
    rows.append({'time':33,'open':112,'high':112,'low':101,'close':102})
    assert s.evaluate(rows).action == 'SELL'

def test_no_signal_without_exceptional_impulse():
    s=CrashBoomSniper()
    rows=bars_with_impulse(-1)[:30] + [
      {'time':30,'open':100,'high':101,'low':99,'close':100},
      {'time':31,'open':100,'high':101,'low':99,'close':100},
      {'time':32,'open':100,'high':101,'low':99,'close':100},
    ]
    assert s.evaluate(rows).reason == 'no_exceptional_impulse'

def test_armed_impulse_expires_after_wait_window():
    s=CrashBoomSniper(SniperConfig(atr_period=20, impulse_bars=3, impulse_atr=2.0, reclaim_fraction=.25, max_wait_bars=2))
    rows=bars_with_impulse(-1)
    assert s.evaluate(rows).reason == 'crash_detected_wait_rebound'
    rows.append({'time':33,'open':89,'high':90,'low':89,'close':89})
    assert s.evaluate(rows).action == 'WAIT'
    rows.append({'time':34,'open':89,'high':90,'low':89,'close':89})
    assert s.evaluate(rows).action == 'WAIT'
    rows.append({'time':35,'open':89,'high':90,'low':89,'close':89})
    assert s.evaluate(rows).reason == 'impulse_expired'

def test_boom_extension_updates_impulse_size():
    s=CrashBoomSniper(SniperConfig(atr_period=20, impulse_bars=3, impulse_atr=2.0, reclaim_fraction=.25))
    rows=bars_with_impulse(1)
    s.evaluate(rows)
    rows.append({'time':33,'open':112,'high':116,'low':111,'close':115})
    signal=s.evaluate(rows)
    assert signal.reason == 'boom_still_extending'
    assert signal.impulse_size >= 16
