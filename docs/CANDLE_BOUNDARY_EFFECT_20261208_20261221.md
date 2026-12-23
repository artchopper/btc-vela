# BTC 15-minute Candle-Boundary Effect Replay — 2026-12-08 to 2026-12-21 UTC

- Hypothesis from Shanaev et al. (Heliyon, Mar 2023): positive returns cluster around 15-minute candle turns (minutes 00/15/30/45).
- Proxy: enter at M1 open of boundary minute; exit at next contiguous M1 open, one-minute hold. Compare all other minute starts.
- Both directions tested separately; marketable Bid/Ask pricing using recorded broker spread; fixed 0.03 lot; 1bp round-trip commission assumption.
- Consecutive M1 pairs only; 29 missing bars mean those pairs are excluded. No SL/TP, no optimization, no look-ahead.
- M1 OHLC/open-only proxy is not exchange tick-by-tick replication.

| Group | Side | Trades | Win% | PF | Avg net USD | Net USD | Gross USD | Commission USD |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| BOUNDARY | BUY | 1342 | 29.5% | 0.326 | -0.6036 | -810.02 | -622.38 | 187.64 |
| BOUNDARY | SELL | 1342 | 27.5% | 0.274 | -0.6924 | -929.21 | -741.63 | 187.57 |
| OTHER_MINUTES | BUY | 18782 | 23.3% | 0.227 | -0.6550 | -12302.07 | -9675.87 | 2626.20 |
| OTHER_MINUTES | SELL | 18782 | 24.4% | 0.230 | -0.6410 | -12039.53 | -9414.28 | 2625.25 |
| EARLY_BOUNDARY | BUY | 672 | 29.0% | 0.311 | -0.6273 | -421.53 | -325.35 | 96.18 |
| EARLY_BOUNDARY | SELL | 672 | 27.4% | 0.287 | -0.6753 | -453.81 | -357.67 | 96.14 |
| LATE_BOUNDARY | BUY | 670 | 30.0% | 0.342 | -0.5798 | -388.50 | -297.03 | 91.47 |
| LATE_BOUNDARY | SELL | 670 | 27.6% | 0.260 | -0.7095 | -475.39 | -383.96 | 91.43 |