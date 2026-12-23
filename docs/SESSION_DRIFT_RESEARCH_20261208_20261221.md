# BTC UTC Session-Drift Proxy â€” 2026-12-08 to 2026-12-21 UTC

- Hypothesis: direction of the first 30-minute return in a fixed 8-hour UTC session predicts continuation for the remainder of that session.
- This is a transparent proxy inspired by the Asia-drift strategy family reported on GitHub; it is NOT a reproduction of that private strategy.
- Sessions: 00:00â€“08:00 UTC (Asia), 08:00â€“16:00 UTC (Europe), 16:00â€“24:00 UTC (US).
- Entry: next M1 open after 30 completed minutes, BUY at Ask / SELL at Bid. Exit at session end.
- Risk: fixed individual stop at 2.0 ATR14, stop-market slippage USD 1.00; no profit target or re-entry.
- Costs: historical PU Prime spread; round-trip commission assumption 1.0 bp; fixed lot 0.03, contract 1.0.
- M1 OHLC replay, stop-first where ambiguous; no tick sequencing, latency or impact. Missing/incomplete sessions omitted.
- No parameters were optimized; research only; production code/config/EA untouched.

| Session | Trades | Win% | PF | Net USD | Avg USD | Stops | Avg hold min |
|---|---:|---:|---:|---:|---:|---:|---:|
| ASIA | 13 | 30.8% | 3.541 | +81.64 | +6.280 | 9 | 152.2 |
| EUROPE | 14 | 7.1% | 1.273 | +10.89 | +0.778 | 13 | 85.1 |
| US | 12 | 0.0% | 0.000 | -43.08 | -3.590 | 12 | 49.6 |

- ALL sessions: 39 trades, win 12.8%, PF 1.430, net USD +49.45, avg USD/trade +1.268.
- Chronological split: Dec 8â€“14 vs Dec 15â€“21:

| Split | Session | Trades | Win% | PF | Net USD | Avg USD |
|---|---|---:|---:|---:|---:|---:|
| EARLY | ASIA | 7 | 28.6% | 4.211 | +58.12 | +8.303 |
| EARLY | EUROPE | 7 | 0.0% | 0.000 | -22.09 | -3.156 |
| EARLY | US | 6 | 0.0% | 0.000 | -22.02 | -3.670 |
| LATE | ASIA | 6 | 33.3% | 2.676 | +23.52 | +3.920 |
| LATE | EUROPE | 7 | 14.3% | 2.851 | +32.98 | +4.712 |
| LATE | US | 6 | 0.0% | 0.000 | -21.06 | -3.509 |

## Trade log

- 2026-12-08 ASIA SELL: -5.29 USD (STOP, 120 min)
- 2026-12-08 EUROPE SELL: -4.66 USD (STOP, 15 min)
- 2026-12-08 US BUY: -4.34 USD (STOP, 4 min)
- 2026-12-09 ASIA BUY: -2.59 USD (STOP, 4 min)
- 2026-12-09 EUROPE SELL: -3.02 USD (STOP, 1 min)
- 2026-12-09 US BUY: -6.37 USD (STOP, 62 min)
- 2026-12-10 ASIA SELL: +48.92 USD (SESSION_CLOSE, 449 min)
- 2026-12-10 EUROPE SELL: -3.77 USD (STOP, 251 min)
- 2026-12-10 US BUY: -3.95 USD (STOP, 6 min)
- 2026-12-11 ASIA SELL: -4.09 USD (STOP, 8 min)
- 2026-12-11 EUROPE BUY: -3.73 USD (STOP, 27 min)
- 2026-12-12 ASIA BUY: -2.97 USD (STOP, 18 min)
- 2026-12-12 EUROPE BUY: -1.67 USD (STOP, 0 min)
- 2026-12-12 US BUY: -2.09 USD (STOP, 0 min)
- 2026-12-13 ASIA BUY: +27.30 USD (SESSION_CLOSE, 449 min)
- 2026-12-13 EUROPE SELL: -2.01 USD (STOP, 5 min)
- 2026-12-13 US SELL: -1.96 USD (STOP, 49 min)
- 2026-12-14 ASIA BUY: -3.16 USD (STOP, 1 min)
- 2026-12-14 EUROPE SELL: -3.23 USD (STOP, 407 min)
- 2026-12-14 US BUY: -3.31 USD (STOP, 3 min)
- 2026-12-15 ASIA SELL: -3.78 USD (STOP, 0 min)
- 2026-12-15 EUROPE SELL: -4.52 USD (STOP, 0 min)
- 2026-12-15 US SELL: -5.31 USD (STOP, 17 min)
- 2026-12-16 ASIA BUY: -3.86 USD (STOP, 21 min)
- 2026-12-16 EUROPE SELL: +50.80 USD (SESSION_CLOSE, 449 min)
- 2026-12-16 US SELL: -4.46 USD (STOP, 17 min)
- 2026-12-17 ASIA BUY: +29.79 USD (SESSION_CLOSE, 449 min)
- 2026-12-17 EUROPE SELL: -2.51 USD (STOP, 5 min)
- 2026-12-17 US BUY: -3.82 USD (STOP, 397 min)
- 2026-12-18 ASIA BUY: -4.64 USD (STOP, 7 min)
- 2026-12-18 EUROPE SELL: -2.47 USD (STOP, 0 min)
- 2026-12-19 EUROPE BUY: -2.80 USD (STOP, 4 min)
- 2026-12-19 US SELL: -1.78 USD (STOP, 24 min)
- 2026-12-20 ASIA SELL: -1.75 USD (STOP, 4 min)
- 2026-12-20 EUROPE BUY: -1.58 USD (STOP, 14 min)
- 2026-12-20 US BUY: -2.74 USD (STOP, 1 min)
- 2026-12-21 ASIA SELL: +7.76 USD (SESSION_CLOSE, 449 min)
- 2026-12-21 EUROPE SELL: -3.94 USD (STOP, 13 min)
- 2026-12-21 US SELL: -2.95 USD (STOP, 15 min)