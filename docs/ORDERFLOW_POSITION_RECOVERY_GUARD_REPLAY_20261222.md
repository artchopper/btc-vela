# Orderflow position recovery / exposure guard replay

- Window: 2026-12-18 to 2026-12-21 UTC; PU Prime BTCUSD M1, Binance USD-M Futures signals.
- Fixed lot 0.03; assumed round-trip commission 1 bp; unchanged $50 approximate price-basis gate.
- Each existing ticket is managed independently using current dynamic_exit.py. A ticket is never closed unless modeled net PnL is positive.
- Guards below affect only NEW entries; they never close or modify an existing position.
- This is a bar-level replay, not tick execution or broker margin/liquidation simulation.
- Entry is next available broker M1 open; BUY at Ask, SELL at Bid.
- Dynamic exits checked once per completed M1 bar; positions are re-marked at Bid/Ask.
- Same-side spacing uses prior 14-bar ATR and distance from nearest open same-side entry. Opposite direction is independent.
- Pause rules use aggregate floating PnL at each minute close; entries resume after float recovers above the specified resume level.
- Diagnostic caps are not recommended settings; they are included to quantify the exposure trade-off.

- Raw signals: 1544; eligible after basis gate: 1541; blocked by basis gate: 3.

| Scenario | Opened | Closed | Open end | Peak concurrent | Realized USD | End floating USD | End marked USD | Worst floating USD | Worst marked USD | Max DD USD | Block spacing | Block cap | Block pause |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BASELINE | 1541 | 1479 | 62 | 146 | +3996.56 | -2360.41 | +1636.15 | -4395.83 | -1125.06 | 2369.51 | 0 | 0 | 0 |
| SPACING_0.2_ATR | 957 | 924 | 33 | 79 | +2418.83 | -1190.48 | +1228.35 | -2140.44 | -918.20 | 1408.86 | 584 | 0 | 0 |
| SPACING_0.5_ATR | 707 | 683 | 24 | 52 | +1798.42 | -831.16 | +967.27 | -1585.07 | -630.01 | 1033.23 | 834 | 0 | 0 |
| SPACING_1.0_ATR | 517 | 498 | 19 | 35 | +1283.93 | -653.99 | +629.93 | -1195.13 | -477.07 | 776.38 | 1024 | 0 | 0 |
| CAP_20_DIAGNOSTIC | 412 | 404 | 8 | 20 | +1090.39 | -261.07 | +829.32 | -1028.11 | -385.22 | 803.44 | 0 | 1129 | 0 |
| CAP_40_DIAGNOSTIC | 670 | 654 | 16 | 40 | +1864.43 | -553.90 | +1310.53 | -2039.15 | -1006.55 | 1692.84 | 0 | 871 | 0 |
| PAUSE_AT_-250_RESUME_-150 | 260 | 260 | 0 | 39 | +509.47 | +0.00 | +509.47 | -1030.30 | -676.97 | 990.98 | 0 | 0 | 1281 |
| PAUSE_AT_-500_RESUME_-250 | 436 | 433 | 3 | 49 | +1165.70 | -52.45 | +1113.25 | -1384.63 | -614.96 | 1392.79 | 0 | 0 | 1105 |
| SPACING_0.5_PLUS_PAUSE_-250 | 285 | 284 | 1 | 22 | +762.65 | -17.48 | +745.17 | -720.18 | -294.59 | 725.19 | 219 | 0 | 1037 |
| SPACING_0.2_PLUS_PAUSE_-250 | 355 | 355 | 0 | 28 | +793.41 | +0.00 | +793.41 | -1009.63 | -548.10 | 995.28 | 141 | 0 | 1045 |
| SPACING_0.2_PLUS_PAUSE_-500 | 419 | 416 | 3 | 31 | +1143.44 | -56.56 | +1086.88 | -1044.08 | -350.19 | 964.01 | 179 | 0 | 943 |
| SPACING_0.5_PLUS_PAUSE_-500 | 314 | 308 | 6 | 29 | +840.01 | -197.10 | +642.91 | -1120.61 | -581.12 | 984.34 | 250 | 0 | 977 |
| SPACING_0.3_PLUS_PAUSE_-250 | 322 | 322 | 0 | 25 | +747.33 | +0.00 | +747.33 | -890.14 | -430.39 | 868.09 | 185 | 0 | 1034 |

## Interpretation notes

- Positive realized PnL does not mean all positions recovered; open floating exposure must be considered alongside realized PnL.
- The no-loss-close constraint means any losing position can remain open beyond the replay window.
- A pause on new entries limits further accumulation but cannot guarantee existing positions recover or prevent margin liquidation.
- A spacing rule reduces clustered same-direction entries but does not solve adverse movement or opposite-side accumulation by itself.
- The diagnostic cap changes trade frequency materially and is not enabled in production.
- No live settings were changed; no live orders were submitted.

CSV: C:\Users\YOUR_USER\Desktop\BTC_VELA_BRIDGE_CLEAN\research_cache\orderflow_portfolio_guard_replay_20261218_20261221.csv

## Candidate balance after expanded parameter sweep

The expanded replay added 0.2/0.3/0.5 ATR spacing combined with the -$250 pause / -$150 resume hysteresis. A balanced candidate from this four-day sample is:

- Same-direction adaptive spacing: 0.30 × prior 14-bar ATR from the nearest open same-side entry.
- Aggregate floating-loss pause: stop submitting NEW entries once aggregate open floating PnL reaches -$250.
- Resume new entries only after aggregate floating PnL recovers to -$150 or better (hysteresis latch).
- BUY and SELL remain independent; opposite-side positions do not block each other.
- Existing tickets remain individually managed by dynamic_exit.py and are never closed while net PnL is negative.
- No fixed maximum-position cap and no Martingale.

Result on 2026-12-18 to 2026-12-21:

| Metric | Baseline | Candidate 0.30 ATR + pause |
|---|---:|---:|
| Signals opened | 1,541 | 322 |
| Signals blocked by same-side spacing | 0 | 185 |
| Signals blocked while paused | 0 | 1,034 |
| Peak concurrent positions | 146 | 25 |
| Positions closed positive | 1,479 | 322 |
| Positions still open at end | 62 | 0 |
| Realized PnL (1 bp assumed commission) | +$3,996.56 | +$747.33 |
| End floating PnL | -$2,360.41 | $0.00 |
| End marked PnL | +$1,636.15 | +$747.33 |
| Worst aggregate floating PnL | -$4,395.83 | -$890.14 |
| Worst marked PnL vs zero | -$1,125.06 | -$430.39 |
| Max peak-to-trough drawdown | $2,369.51 | $868.09 |

The candidate reduced peak concurrency by about 83%, worst aggregate floating loss by about 80%, and max drawdown by about 63% versus the baseline in this sample. It also reduced the number of entries and the final marked PnL. This is a trade-off, not proof of future performance.

The 0.50 ATR + pause -$250 variant had lower max drawdown ($725.19) and only 22 peak concurrent positions, but left one position open at the end. The 0.20 ATR + pause variant closed all positions too, with higher marked PnL (+$793.41), but higher max drawdown ($995.28) and 28 peak concurrent positions. The 0.30 ATR candidate is the middle ground among these tested settings.

## Important no-loss-close limitation

No entry guard can guarantee every losing position will eventually recover. Under the absolute rule that a losing position must never be closed, the only way to guarantee no open positions is to assume every position eventually revisits positive PnL before the test ends. That is not guaranteed by market behavior. The candidate closed all positions in this historical window, but a future position can remain open indefinitely and still consume margin. The pause guard controls accumulation; it does not impose a hard risk ceiling on existing tickets.

## Decision / deployment status

This is a research candidate only. No config, controller, EA, or production strategy setting was changed. Do not activate it live until a longer multi-week / multi-regime replay with realistic tick/spread/commission and broker margin-stopout simulation confirms the behavior. The four-day sample is too short to treat the parameters as validated.
