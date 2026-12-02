"""Every tunable of the strategy engine, in one place.

Each value cites the rule ID from docs/PHASE1_BLUEPRINT.md. Values that are
not stated in the PDF are marked [CAL] = default measured from the PDF charts,
to be calibrated by backtest/calibrate.py.
"""
from __future__ import annotations

from dataclasses import dataclass

from .entities import TF


@dataclass(frozen=True, slots=True)
class EngineParams:
    # ---- Candle scoring (C1–C8) -------------------------------------------
    control_threshold: float = 50.0       # C4/C6: must CLEAR 50% to be in control
    rejection_min_score: float = 60.0     # C6 [CAL]: rejection must score > 50; default 60
    rejection_min_wick: float = 30.0      # E2 [CAL]: "long" lower/upper wick, % of range
    full_control_pct: float = 90.0        # C5: "~100%" candle

    # ---- Structure (S1–S5) ------------------------------------------------
    atr_period: int = 14
    swing_k_atr: float = 1.0              # zigzag reversal threshold in ATR [CAL]

    # ---- Zones (Z1–Z14) ---------------------------------------------------
    min_touches_valid: int = 3            # Z1
    min_touches_to_trade: int = 3         # a reaction fires only if it is the 3rd touch or later
    cluster_tol_atr: float = 0.35         # pivots within this belong to one level [CAL]
    cluster_by: str = "band"              # "band" = wick-anchored band (bodies widen it; needed for the
                                          #   reference chart's 4,127–4,150 level); "wick" = wick prices only
    cluster_merge: bool = False           # v5.7 merged same-area groups (bands within tol) into ONE level. REVERTED:
                                          #   on real bars it pulled a 3,834.80 wick into the 1h support (broke the
                                          #   3,841–3,853 row that v5.6 matched) and did not change the 1h resistance.
                                          #   Kept as an opt-in so zone-truth can still compare it.
    # swing size for ZONE swings per timeframe, in that TF's ATR (structure/trend/patterns keep swing_k_atr).
    # v5.6: 1.0 on every TF. v5.7: smaller on 4h/D/W, where 1 ATR is $25–$150 and hides the touches.
    zone_swing_k: tuple = (("M30", 1.0), ("H1", 1.0), ("H4", 0.6), ("D1", 0.3), ("W1", 0.5))
    # how bounds are built from the latest 3 touches. "body_wick" = your rule (support: lowest wick → median
    # body bottom). Weekly bodies are $100–$250, so on W1 the bounds come from the 3 touches' REACTION
    # EXTREMES (wick-to-wick: lowest → highest of the 3 lows; mirror for highs), at your request (v5.7).
    zone_build: tuple = (("W1", "wick_wick"), ("D1", "wick_wick"))   # v5.17 approved: daily wick-to-wick
    zone_touches: tuple = (("D1", 4),)   # v5.17 approved: latest 4 touches on daily (4h tried: NOT FOUND, so it stays 3)
    min_bars_between_touches: int = 1   # v5.23.2 (was 3): rapid retests 1 bar apart can join one cluster
    width_max_atr: float = 3.00            # clustering guard only (stops unrelated levels chaining); zones are not clamped
    merge_overlap: float = 0.0            # v5.14: ONE zone per price area: any overlap on the same TF is a duplicate
    nest_overlap: float = 0.5             # Z6: child inside parent >= 50%
    approach_atr: float = 1.0             # APPROACHING_ZONE distance
    display_per_tf: int = 3               # UI: strongest zones per timeframe (+ nearest S/R)...
    display_range_atr: float = 8.0        # ...within this many structure-TF ATRs of price

    # ---- Patterns (P1–P5) -------------------------------------------------
    equal_tol_atr: float = 0.35           # "roughly equal" tops/bottoms/shoulders [CAL]
    head_min_atr: float = 0.5             # head must exceed shoulders by this
    neckline_retest_atr: float = 0.3
    # Pattern rules (patterns.py): two peaks are "the same level" only within the SMALLER of pattern_equal_tol_atr × that TF's
    # ATR and pattern_equal_tol_pct % of price. v5.13: 0.25 ATR / 0.10 % (~$3.3 on H1: $14 apart was never equal).
    # v5.25.6 (user request): 1.20 ATR / 0.45 % (~$16 on H1 at ATR 13.4 and price 3,600), so a double top whose peaks are ~$14 apart
    # is the same level. Applies to double top/bottom and to the two head-and-shoulders shoulders. The neckline close rule
    # (closed candle beyond neckline +- clean_close_buffer_usd) and the FORMING/CONFIRMED/FALSE lifecycle are unchanged.
    pattern_equal_tol_atr: float = 1.20
    pattern_equal_tol_pct: float = 0.45
    pattern_neck_depth_atr: float = 1.0   # the swing low between the peaks is at least 1 ATR below the lower peak
    pattern_stale_hours: float = 24.0     # a broken pattern with no pullback entry within 24 h is stale (not shown)

    # ---- Triggers (E1, E2', E7, E8) -------------------------------------------
    trigger_lookback_bars: int = 6        # an ACTIVE setup lives this many trigger bars
    zone_touch_pad_atr: float = 0.15      # rejection wick must reach the zone (+pad)
    rejection_min_wick_pct: float = 50.0  # v5.25.7 F4: the canonical pin wick (50%, also >= 2x the other wick and body <= 35%: engine/pin.py); was 70%
    rejection_strong_wick_pct: float = 80.0
    full_candle_body_pct: float = 70.0    # MOMENTUM trigger: trade-colour body >= 70% of the range…
    momentum_max_far_wick_pct: float = 10.0  # …and it closes near its high (BUY) / low (SELL): far wick <= 10%
    rejection_max_gap: int = 3            # confirming close must come within N bars of the rejection
    clean_close_buffer_usd: float = 0.50  # "small pip buffer": 5 gold pips beyond the zone edge
    clean_close_body_frac: float = 0.60   # "most of the body" completely outside the zone
    # E13 neckline pullback entry: after a P1–P4 neckline break, price pulls back to the neckline and a CLOSED
    # 5m AND a closed 15m candle confirm beyond it: 70/30 rejection (any colour) or a full-bodied candle.
    neckline_entry: bool = True
    # the neckline confirmation uses the SAME two trigger shapes as zone entries (confirmation.trigger_shape)
    neck_confirm_bars: int = 3            # the confirming candle closed within the last N bars of that TF
    neck_pullback_atr: float = 1.0        # "price near the neckline": within this × M15 ATR
    anchor_refine_zones: bool = True      # 3-touch zones on the refine TFs (M30/M15 scalp, H1/M30 intraday,
                                          # H4/H1 swing) can anchor a setup, not only structure-TF zones

    # ---- Open-trade book (one trade per mode, tracked until it resolves) ----
    trade_max_hold_hours: float = 72.0    # an open trade that hits nothing expires (INVALIDATED)
    invalidate_on_close_inside: bool = False  # True = exit early if a candle closes back inside the zone
                                              # before TP1; False (default, your rule) = the stop manages risk
    resolved_hold_bars: int = 3           # keep showing a resolved trade this many execution bars

    # ---- Risk (R1–R6) -----------------------------------------------------
    sl_min_usd: float = 10.0              # R5 floor ($10–15 move, confirmed earlier)
    sl_warn_usd: float = 15.0             # $15–$17: setup flagged "wide stop"
    sl_max_usd: float = 17.0              # R5': hard cap: skip the trade if risk exceeds $17
    sl_buffer_usd: float = 0.50           # "just beyond" the rejection wick: spread + 5 pips
    spread_usd: float = 0.30              # used until live bid/ask spread is known
    min_rr_tp1: float = 2.0               # R4
    rr_gate: str = "strict"               # strict: RR < min_rr_tp1 = no plan (mode engine). warn: plan + rr_warning badge
    sl_over_cap: str = "skip"             # skip: stop > sl_max_usd = no plan. clamp: stop set to sl_max_usd + metadata
    # Level / pin-candle signals (level_signals.py) use these instead, so the mode engine stays strict:
    level_rr_gate: str = "warn"           # sub-2:1 signals are shown as `extra` with an RR badge (never take COUNTS)
    level_sl_over_cap: str = "clamp"      # wide structural stop is clamped to $17 (visible in sl_structural_usd)
    tp1_max_rr: float = 0.0               # R6: TP1 = the next opposing zone (no R cap); >0 caps TP1 at this R
    rr_full_score_until: float = 3.0      # rr component: full credit up to 3R …
    rr_zero_score_at: float = 6.0         # … fading to 0 at 6R (backtest: far TP1 rarely reached)
    engulf_trigger_weight: float = 0.6    # engulfing triggers scored at 60% (backtest: +0.04R vs +0.45R)
    projected_tp1_r: float = 2.0          # if no opposing zone exists
    projected_tp2_r: float = 3.0
    # Position size (Muse AI): ounces so a full stop loss = risk_pct % of equity. 0 equity = off.
    account_equity_usd: float = 0.0
    risk_pct: float = 1.0

    # ---- Execution guards (adopted from Muse AI; never touch SL/TP) --------
    max_spread_usd: float = 0.50          # live spread above this → new entries suppressed (0 = off)
    low_liq_start_utc: int = 22           # 22:00–02:00 UTC liquidity vacuum: confidence penalty + warning
    low_liq_end_utc: int = 2
    w_low_liq_penalty: float = 5.0
    max_trades_per_day: int = 1           # ALL modes together: at most this many new trades per UTC day (0 = off)
    mtf_confirm_tfs: tuple = ("M5", "M15")  # zone entries need a closed confirmation candle on EACH of these
    daily_loss_pause_r: float = 3.0       # per mode: pause new entries for the UTC day after −2R (0 = off)
    max_consec_losses: int = 3            # …or after this many consecutive stop-outs that day (0 = off)
    w_htf_pin: float = 5.0                # cross-TF candle printed the same rejection at the zone (boost)

    # ---- Confidence weights (blueprint §3.4) ------------------------------
    w_structure: float = 25.0
    w_zone: float = 25.0
    w_trigger: float = 20.0
    w_pattern: float = 15.0
    w_rr: float = 15.0
    # Z17 (dev notes, "Round Figure Theory"): $50 levels act as S/R. Confidence boost only, never a gate.
    round_step_usd: float = 100.0         # 4200, 4300, 4400 …
    round_pad_usd: float = 1.0
    w_round: float = 5.0
    # P6 (dev notes): "Head & shoulders is most dangerous on 5 min: in a buying zone, stay away."
    # A bearish H&S on M5 suppresses new BUY signals when the execution TF is M5 (scalp).
    m5_hns_blocks_buy: bool = True        # P6 enabled
    m5_hns_hard_block: bool = False       # 12-month test: blocking removed winners (9 trades, +1.27R avg) →
    w_m5_hns_penalty: float = 10.0        # default is a confidence penalty + warning, not a blocker
    # Z18 supply/demand base (Rally-Base-Rally → demand, Drop-Base-Drop → supply), boost only
    sd_leg_atr: float = 1.0               # leg-in / leg-out candle body ≥ this × ATR
    sd_base_body_atr: float = 0.5         # each base candle body ≤ this × ATR
    sd_max_base: int = 3                  # 1–3 base candles
    w_sd_base: float = 5.0
    # Z19: H1/H4 zone with ≥3 touches + engulfing confirmation + intact RBR/DBD base being retested
    w_htf_combo: float = 5.0
    # E10 "Hack" candle: big impulse + small follow-through within 1–2 bars. Boost/annotation only.
    hack_enabled: bool = True
    # Any of M5…D1 are supported. Default = where the 12-month XAUUSD test (Sep 2025–Aug 2026,
    # backtest/pattern_stats.py) did not show continuation below the base rate. The engine also limits it to
    # the mode's trigger…structure TFs.
    hack_tfs: tuple = ("H4", "D1")
    hack_impulse_atr: float = 1.0          # impulse body ≥ this × ATR (of that TF)
    hack_impulse_body_frac: float = 0.60   # impulse body / range ≥ this
    hack_follow_max_frac: float = 0.40     # follow-through body ≤ this × impulse body (doji allowed)
    hack_doji_body_frac: float = 0.10      # body / range ≤ this counts as a doji, any colour
    hack_window: int = 2                   # follow-through within this many bars of the impulse
    hack_recent_bars: int = 3              # hack must have completed ≤ this many bars before the trigger
    w_hack: float = 3.0                    # small: no significant edge measured yet
    # E11 X-setup / Equilibrium (xpattern.py). Engine: boost/annotation only; backtest simulates the trades.
    x_enabled: bool = True
    x_tfs: tuple = ("M5", "M15", "M30", "H1", "H4")   # engine backtest: with X +1.05R vs +0.20R (n=41)
    x_max_span_bars: int = 80             # R1…S2 must fit in this many bars
    x_min_height_atr: float = 1.5         # triangle height R1 − S1 ≥ this × ATR
    x_apex_ratio: float = 1.5             # apex no further than this × pattern span past the last pivot
    x_break_atr: float = 0.10             # breakout close beyond the line by ≥ this × ATR
    x_post_apex_bars: int = 3             # breakout allowed up to this many bars after the apex
    x_retest_tol_atr: float = 0.10        # pullback counts within this × ATR of the X level
    x_retest_bars: int = 12               # pullback must come within this many bars of the breakout
    x_sl_anchor: str = "recent"           # recent = beyond R2/S2 wick; extreme = beyond R1/S1
    x_confirm_bars: int = 3               # engine boost: trigger within this many bars after the retest
    w_x: float = 10.0
    # P1–P4 on the execution TF too (boost only); Z7/Z10 RBS/SBR: flipped zone being retested (boost only)
    patterns_on_trigger_tf: bool = True
    w_flip: float = 0.0                   # backtest: flip-retest trades +0.10R vs +0.37R → no extra boost
    news_penalty_high: float = 30.0
    news_penalty_medium: float = 10.0


@dataclass(frozen=True, slots=True)
class ModeConfig:
    name: str
    structure_tf: TF          # trend + main zones
    refine_tfs: tuple[TF, ...]  # shells, outer → inner
    trigger_tf: TF            # execution candle
    cross_tf: TF              # E8 lenient cross-check: must not close back inside the zone


MODES: dict[str, ModeConfig] = {
    # Zones anchored on 1H/4H/D1 (W1 adds shell depth); closes checked on 5m/15m/30m/1H.
    "scalp": ModeConfig("scalp", TF.H1, (TF.M30, TF.M15), TF.M5, TF.M15),
    "intraday": ModeConfig("intraday", TF.H4, (TF.H1, TF.M30), TF.M15, TF.M30),
    "swing": ModeConfig("swing", TF.D1, (TF.H4, TF.H1), TF.H1, TF.H4),
}

ENGINE_TFS: tuple[TF, ...] = (TF.W1, TF.D1, TF.H4, TF.H1, TF.M30, TF.M15, TF.M5)

DEFAULT_PARAMS = EngineParams()
