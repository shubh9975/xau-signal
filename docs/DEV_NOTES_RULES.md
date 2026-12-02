# Forex-Trading-dev notes → xau-signal rule mapping (19 Nov)

Source: `Forex-Trading-dev.docx`. Its text is English plus Hinglish (Hindi written in Latin letters); there is no Devanagari script. It contains 104 images, which were checked for the rule sections.

Status values:
- **Covered**: already implemented.
- **Added**: implemented in this change.
- **Conflict**: contradicts one of your stated rules or a current default, so not applied.
- **Ambiguous**: needs numbers or a definition before it can be coded.

| # | Normalized rule | Status | Where |
|---|---|---|---|
| 1 | BUY only at support/demand and SELL only at resistance/supply. Never sell near support or buy near resistance unless that level has broken | Covered | `strategy_engine._candidate` (E4: zone side), `risk.build_plan` (TP1 = next opposing zone, needs R:R ≥ 2, so a sell into nearby support is rejected) |
| 2 | Wait for price to return to the zone. Once there, wait for one candle of the trade colour before entering | Covered (stricter) | `confirmation.find_confirmations` (E7: a rejection wick of the trade colour, then a clean close) |
| 3 | A zone that breaks flips role: demand becomes supply (SBR) and supply becomes demand (RBS). Trade the pullback after the break | Covered | `zones.mark_zones` (BROKEN/RETESTED, `flipped`), chart tag "Broken support · H1" |
| 4 | A trendline or level needs 2 touches; trade the 3rd. Falling wedge: enter at the 3rd support | Covered for horizontal zones | `min_touches_to_trade=3` (Z1). Diagonal trendlines and wedges are not modelled (see 14) |
| 5 | TP1 at the nearest opposite S/R; TP2 at the next | Covered | `risk.build_plan` R3 |
| 6 | SL slightly beyond the longest wick of the pattern ("2–3 points", "10–20 pips per your risk") | Covered; the size is a **Conflict/Ambiguous** | `risk.build_plan` places the SL at the wick ± (spread + $0.50). The $10 floor, $15–17 wide-stop warning and $17 cap stay. In the notes "point" isn't defined (MT5 point = $0.01) and "10–20 pips" (pip = $0.10) is $1–2, below the $10 floor, so it isn't applied |
| 7 | Double top/bottom, H&S, inverse H&S, SBR/RBS confirm a zone trade | Covered as confidence | `patterns.detect` P1–P5 boosts confidence. The notes say "only then make a trade plan", which would make structure **mandatory**. That conflicts with the locked confirmation flow (E7 alone can signal), so it isn't made a gate |
| 8 | **Round Figure Theory**: round figures act as S/R. "4th confirmation" | **Added (Z17)**, $100 steps (4200, 4300…) as of 19 Nov | `confluence.round_level`, `round_step_usd=100`; `w_round=5` boost only, never blocks; explanation sentence |
| 9 | **H&S is most dangerous on 5 min**: in a buying zone, stay away | **Added (P6)** | `strategy_engine._m5_hns_before`: in scalp mode (M5 execution) a bearish H&S whose right shoulder formed by the trigger candle suppresses new BUY signals. No look-ahead. Toggle `m5_hns_blocks_buy` |
| 9b | …and close an open buy | **Conflict** | Closing early contradicts "early exit OFF, the stop manages risk". Not applied |
| 10a | RBR / DBD base inside a 3-touch zone, intact and being retested | **Added (Z18)**, boost only | `supply_demand.py` (leg ≥ 1 ATR, 1–3 base candles with body ≤ 0.5 ATR, leg-out closes beyond the base; base = the base candles' bodies; no look-ahead; a close through the far edge voids it), `w_sd_base=5` |
| 10b | H1/H4 zone with ≥3 touches + engulfing confirmation + RBR/DBD retest | **Added (Z19)**, boost only | `w_htf_combo=5` |
| 10c | Engulfing reaction at a zone: mark the body and use its 50% | **Added (E1)** | `Trigger.engulf_top/bottom/mid`; `plan.limit_alt` = engulfing 50% (otherwise the zone mid); setup text, signal card, chart box + dashed 50% line. Both BUY and SELL |
| 10 | Zones from candle patterns: bullish engulfing / Rally-Base-Rally make a demand zone at the red (base) candle's body; bearish engulfing / Drop-Base-Drop make a supply zone at the green candle's body | **Conflict** as a zone *source* | The locked zones are still 3-touch swing clusters. Bases only add confluence (10a/10b) |
| 11 | Bullish/bearish **hack**: a big impulse candle followed by a small same-colour candle (or doji) | **Added (E10)** as a boost and annotation only, 19 Nov | `engine/hack.py`. Defaults (all `hack_*` in `params.py`):<br>• impulse body ≥ 1.0 ATR and ≥ 60% of its range<br>• follow-through body ≤ 40% of the impulse (a doji ≤ 10% of its range counts in any colour)<br>• within 2 bars, with no close back through the impulse's 50%<br>• completed ≤ 3 bars before the trigger<br>• scans H1/H4/D1/W1; `w_hack=5`<br>It never creates an entry. "Not near resistance" is handled by the R:R ≥ 2 gate. Toggle: `hack_enabled` / `--hack off` |
| 12 | **Phase trading** I/II/III + "bonus" + "trap"; skip if no pullback | **Ambiguous** | No objective definition of the phase boundaries |
| 13 | **X-setup / Equilibrium**: resistance trendline R1→R2 (falling) and support trendline S1→S2 (rising) converge. Breakout either way, enter only on the pullback to the X level (the apex price), SL beyond the R2/S2 wick, TP at the next S/R | **Added (E11)**, 19 Nov | `engine/xpattern.py`. Engine: boost/annotation only (`w_x=5`, default TFs M15/M30). TP1 2R, TP2 measured move. Locked $10 floor / $20 cap (skip). No pullback → skip. Backtest: `backtest/pattern_stats.py` |
| 14 | Diagonal trendlines (2 dots → 3rd touch; break → SBR/RBS) | **Ambiguous** | The engine only models horizontal zones |
| 15 | Any timeframe; bars per hour (1m 60, 5m 12, 15m 4, 30m 2, 1H 1) | Covered | Modes scalp, intraday and swing |
| 16 | Days 1–3 (brokers, mindset, fundamental/sentiment analysis) | No engine rule | No change |

**Chart:** the notes ask for zones marked per timeframe, which the chart already does. The locked "no touch-count badges" rule is kept: Z17 and P6 appear only in the setup text and rule chips.

## 12-month evaluation (Sep 2025 – Aug 2026, Dukascopy-derived XAUUSD M5, 68k bars)

Run: `make pattern-stats CSV=data/xau_m5_duka.csv`, written to `backend/backtest/pattern_report.json`. The X simulation includes a $0.30 spread, counts one trade per breakout, and treats a same-bar SL/TP as SL. A 2R target breaks even at a 33.3% win rate.

| X-setup, 12 m | trades | win % | avg R | total R |
|---|---|---|---|---|
| M5 | 2053 | 30.3 | −0.04 | −83 |
| M15 | 580 | 36.0 | +0.06 | +35 |
| M30 | 249 | 36.9 | +0.08 | +20 |
| H1 | 71 | 31.0 | −0.10 | −7 |
| H4 | 7 | 0 | −1.02 | −7 (36 of 73 setups skipped: stop > $20) |
| D1 | 0 | – | – | all 13 skipped: stop > $20 |

- M15/M30 are about 1.5 standard errors above break-even: suggestive, not proven.
- In the 6-month window M15/M30 were +0.04 and +0.06 R, and M5/H1 negative.
- Sensitivity: a wider retest tolerance (0.25 ATR) helps; a higher minimum height (2.5 ATR) hurts. No setting turns M5 or H1 positive.

**Hack, 12 m:** continuation is within ±3 points of the base rate on M5–H1. Examples: M15 buy 50.3 vs 49.7, M15 sell 44.8 vs 50.3, H1 sell 54.3 vs 49.3. H4 buy is 59.1 vs 52.2 (n = 45) and D1 is n ≤ 10, both too small to trust.

**Defaults set from this test** (all configurable):
- X boost on M15/M30, weight 5.
- Hack boost on H4/D1, weight 3.

Both stay boosts only, so the trades are identical with them on or off.

**Full engine, same 12 months** (`backtest.runner`, early exit off; the boosts don't change trades):

| mode | trades | win % | avg R | TP1 | TP2 | SL | EXP |
|---|---|---|---|---|---|---|---|
| scalp | 168 | 31 | +0.50 | 12 | 40 | 116 | 0 |
| intraday | 114 | 25 | +0.08 | 12 | 16 | 85 | 1 |
| swing | 28 | 21 | +0.17 | 3 | 3 | 22 | 0 |

These are before spread and slippage. Engine time: p50 14 ms, p99 33 ms.

**Data source:** the third-party GitHub repo `Sai310421/xauusd-duka-feed` (`books/xauusd_mtf.json`, Dukascopy-derived). It was spot-checked against published daily prices (Jan 2026 high ≈ $5,597) and has no invalid OHLC rows. Use it for research; re-run on your Twelve Data download (`make download`) before relying on any figure. To recreate the CSV:

```bash
git clone --depth 1 https://github.com/Sai310421/xauusd-duka-feed /tmp/duka
python3 -I -c "import json,csv;d=json.load(open('/tmp/duka/books/xauusd_mtf.json'))['tfs']['M5'];w=csv.writer(open('data/xau_m5_duka.csv','w',newline=''));w.writerow('tohlc');w.writerows([[b[k] for k in 'tohlc'] for b in d])"
```

## Pattern status (all confluence only: no entry blocker, no early exit, no chart touch badges)

| Rule | Code | Where | Timeframes |
|---|---|---|---|
| Double Top / Double Bottom | P1 / P2 | `patterns.py` → `confluence` (`w_pattern=15`) | structure + refine TFs; execution TF added (`patterns_on_trigger_tf`) → 5m…4h (D1 in swing) |
| Head & Shoulders / Inverse H&S | P3 / P4 | same | same |
| M5 bearish H&S vs scalp BUY | P6 | `strategy_engine._m5_hns_before` | M5. Now **−10 confidence + warning** by default (`m5_hns_hard_block=False`) |
| RBS / SBR (flipped zone retest) | Z7 / Z9 / Z10 | `zones.py` (+10 zone strength) + `flip` component | all zone TFs |
| $100 round numbers | Z17 | `confluence.round_level` | all |
| Engulfing body + 50% | E1 | `confirmation.py`, `risk.py` (limit at 50%) | execution TF |
| RBR / DBD retest; H1/H4 3-touch + engulfing + base | Z18 / Z19 | `supply_demand.py` | zone TF |
| Hack | E10 | `hack.py` | `hack_tfs` (default H4/D1) |
| X-setup | E11 | `xpattern.py` | `x_tfs` (default M5…H4) |
| Higher-TF agreement (same rejection on the cross TF at the zone) | E12 | `strategy_engine._htf_pin` (`w_htf_pin=5`) | cross TF per mode (M15 / M30 / H4) |
| Low-liquidity window 22:00–02:00 UTC | G1 | `strategy_engine._low_liquidity` (−5 + warning) | all |
| Spread guard / daily loss guard (−2R or 3 losses → pause day) | — | `strategy_engine._candidate`, `_day_guard` | per mode, new entries only |

## Tuning from the 12-month real-data engine backtest (19 Nov)

**Baseline (A):** 310 trades, +0.32 R/trade; the raw score didn't separate winners from losers. What the per-component analysis found:

| Finding | Change |
|---|---|
| TP1 R:R 2–3 → +0.52–0.56 R; 3–4 → −0.15 R; > 6 → 6% wins, −0.62 R | **R6:** TP1 capped at 4R and the far zone becomes TP2 (`tp1_max_rr=4`). The rr score gets full credit to 3R, fading to 0 at 6R |
| Engulfing triggers +0.04 R vs rejection-close +0.45 R | Engulfing scored at 60% (`engulf_trigger_weight=0.6`). Still a valid confirmation |
| X-setup present: +1.05 R vs +0.20 R (n = 41) | `w_x` 5 → 10; X boost on 5m…4h |
| Flip-retest (RBS/SBR) +0.10 R vs +0.37 R | `w_flip=0`. The rule stays active through zone strength (Z10) |
| M5 H&S hard block removed 9 trades that averaged +1.27 R | P6 becomes a penalty (−10) plus a warning; `m5_hns_hard_block=True` restores the block |
| Chart patterns +0.40 vs +0.20 R; round numbers +0.43 vs +0.29 R; Hack (broad TFs) +0.25 vs +0.34 R | Weights unchanged (Hack stays H4/D1, w = 3) |
| H1/H4 combo (Z19) never fired; RBR base n = 8 | Unchanged. Too rare to tune |

**After tuning (C):**
- 318 trades, **+0.41 R/trade**, total +130 R (vs +98 R).
- By mode: scalp +0.53, intraday +0.27 (was +0.08), swing +0.21.
- The TP1 cap alone gives +0.34 → +0.41 (run D, cap off).
- Score quartiles now separate outcomes: Q1/Q2 ≈ 0 R, Q3 +1.05 R, Q4 +0.50 R.
- **In-sample:** the same year was used to tune and to test. Confirm on new data (your Twelve Data download, or the next months) before relying on it. Costs (spread and slippage) aren't included.
