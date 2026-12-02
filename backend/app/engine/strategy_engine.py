"""Orchestrator: closed candles per timeframe → one ModeResult per app mode.

Order of evaluation follows the course (S4): structure → zones → shells →
patterns → trigger → risk → confidence → explanation.

Per-timeframe analysis is cached by the last closed bar, so a new 5m close only
recomputes the 5m timeframe; higher timeframes are reused until they close.
"""
from __future__ import annotations

import logging

import time
from collections import deque
from dataclasses import dataclass, replace

from . import confluence, explain
from .candle_score import score
from .mtf import nest, refine
from .params import DEFAULT_PARAMS, ENGINE_TFS, MODES, EngineParams, ModeConfig
from .patterns import detect as detect_patterns, potential as potential_patterns
from .radar_patterns import build_radar_patterns
from .risk import build_plan
from .supply_demand import retested_base
from .hack import Hack, recent_hack
from .xpattern import XSetup, detect_x
from .structure import atr_series, read_structure, reference_atr
from .confirmation import cross_tf_check, find_confirmations, rejection_seen, rejection_wick, closed_back_inside
from .entities import (Candle, ModeResult, Pattern, SDBase, SetupState, Side, StructureRead, TF,
                       TradePlan, Trend, Trigger, Zone, ZoneRole, ZoneState)
from .ict import scan_ict
from .sweeps import SweepParams, annotate_signals, scan_pools, scan_sweeps
from .sweep_signals import build_sweep_signals
from .channels import CHANNEL_TFS, scan_channels
from .pattern_view import PATTERN_TFS, build_patterns_by_tf, build_potential_rows
from .tf_radar import build_tf_radar
from .structure import atr_series, reference_atr
from .zones import CONTEXT_TFS, ZONE_TFS, mark_zones, pending_levels, zone_pivots, zone_swing_k
from .level_signals import (SCAN_TFS as LS_TFS, live_signals, pattern_conflict_find, pattern_conflict_note,
                            scan_level_signals)
from .neckline import breakout_index, find_neck_confirmation

_STATE_RANK = {
    SetupState.ACTIVE: 8, SetupState.TP1_HIT: 7, SetupState.TP2_HIT: 6, SetupState.STOPPED: 5,
    SetupState.INVALIDATED: 4, SetupState.REJECTION_SEEN: 3,
    SetupState.AT_ZONE_AWAITING_CONFIRMATION: 2, SetupState.APPROACHING_ZONE: 1, SetupState.NO_SETUP: 0,
}


_MATURITY = {SetupState.NO_SETUP: 0.6, SetupState.APPROACHING_ZONE: 0.8,
             SetupState.AT_ZONE_AWAITING_CONFIRMATION: 0.9, SetupState.REJECTION_SEEN: 0.95,
             SetupState.INVALIDATED: 0.5}

log = logging.getLogger("engine")


@dataclass(slots=True)
class TFAnalysis:
    tf: TF
    key: tuple
    candles: list[Candle]
    atrs: list[float]
    atr: float
    structure: StructureRead
    zones: list[Zone]


@dataclass(slots=True)
class Context:
    news_level: str | None = None       # HIGH | MEDIUM | None (from context.news)
    news_block_from: int | None = None  # unix ts: triggers at/after this are suppressed
    spread: float | None = None
    data_block: str | None = None       # live feed stale/delayed: no NEW entries (set by the worker)
    max_trigger_delay_s: float | None = None   # live only: never act on a trigger candle that closed long ago
    now: int | None = None


@dataclass(slots=True)
class _Candidate:
    side: Side
    zone: Zone
    refined: Zone
    trigger: Trigger | None
    plan: TradePlan | None
    pattern: Pattern | None
    state: SetupState
    reject: str | None
    distance: float
    comps: dict[str, float]
    raw: float
    exec_zone: Zone | None = None        # zone the confirmation closed beyond (invalidation reference)
    sd_base: SDBase | None = None
    hack: Hack | None = None
    xset: XSetup | None = None


@dataclass(slots=True)
class OpenTrade:
    """A signal that went ACTIVE, tracked bar by bar until it resolves (never dropped by the lookback)."""
    id: str
    mode: str
    cand: _Candidate                     # frozen at entry
    opened_at: int
    last_ts: int                         # last execution-TF candle already evaluated
    tp1_hit: bool = False
    status: SetupState = SetupState.ACTIVE
    closed_at: int | None = None
    exit_price: float | None = None
    note: str | None = None
    exit_reason: str | None = None       # sl | tp1_sl | tp2 | early_exit | expired
    mae_usd: float = 0.0                 # max adverse excursion from entry, $ (was the stop too tight?)

    @property
    def open(self) -> bool:
        return self.closed_at is None


# Display only: which timeframes each detector runs on, taken from the engine's own constants (snapshot.tf_coverage), lowest first.
TF_COVERAGE: dict[str, list[str]] = {
    "signals": sorted((tf.value for tf in LS_TFS), key=lambda v: TF(v).seconds),     # zone / marked-level candle signals + live ladder
    "channels": [tf.value for tf in CHANNEL_TFS],
    "patterns": [tf.value for tf in reversed(PATTERN_TFS)],
}


class StrategyEngine:
    def __init__(self, params: EngineParams = DEFAULT_PARAMS,
                 calibrator: confluence.Calibrator | None = None):
        self.p = params
        self.cal = calibrator or confluence.Calibrator()
        self._cache: dict[TF, TFAnalysis] = {}
        self.book: dict[str, OpenTrade] = {}                     # mode → open (or just-resolved) trade
        self.closed_ids: dict[str, deque[str]] = {}              # mode → recently closed trade ids
        self.closed_trades: deque[OpenTrade] = deque(maxlen=5000)  # for backtests / reporting
        self.pending: list[dict] = []                            # 2-touch levels (display only)
        self._pend_cache: dict[TF, tuple] = {}                   # per TF: (analysis, its bars, levels BEFORE the live-price filter)
        self.ladder: list[Zone] = []                             # per-TF nearest above/below/inside (display only)
        self._ctx_cache: dict[TF, tuple] = {}
        self.sr: list[dict] = []                                 # display-only swing SR fallback (never a zone)
        self.marked: list[dict] = []                             # the user's marked levels (read-only, set by the runner)
        self.level_signals: list[dict] = []                      # zone/marked-level + closed-candle confirmations (paper)
        self.live_signals: list[dict] = []                       # v5.22: LIVE ladder (5m -> 15m -> 30m -> 1h) at the area price visits
        self._ls_cache: tuple | None = None
        self.sweeps: list[dict] = []                             # v5.25: liquidity sweeps, EVERY TF (context only, never a trade)
        self.sweep_params: SweepParams = SweepParams.from_env()
        self._sw_cache: tuple | None = None
        self.pools: list[dict] = []                              # v5.25.7: resting liquidity pools, every TF (context only, never a trade)
        self.fvgs: list[dict] = []                               # v5.25.8: fair value gaps, every TF (context only)
        self.bos: list[dict] = []                                # v5.25.8: breaks of structure, every TF (context only)
        self._ict_cache: tuple | None = None
        self._pool_cache: tuple | None = None
        self.tf_patterns: list[Pattern] = []                     # v5.25.6: FORMING + CONFIRMED M5..D1 (display + the gate's source)
        self.patterns_by_tf: dict[str, list[dict]] = {}          # v5.25.6: the UI payload built from tf_patterns
        self.potential_by_tf: dict[str, list[dict]] = {}         # early radar only: the detector's POTENTIAL stage M5..D1
        self.radar_patterns: dict[str, list[dict]] = {}          # early radar only: every forming / testing pattern M5..W1
        self.tf_radar: dict = {}                                 # v5.25.8: per-timeframe structure / block reasons (display only)
        self.gate_patterns: list[Pattern] = []                   # v5.25.6: CONFIRMED M15..D1 patterns used by the pattern-conflict gate
        self.sweep_signals: list[dict] = []                      # v5.25.4: M1 sweep signals, SHADOW ONLY (never COUNTS)
        self.m1_cache_age_s: float | None = None                 # set by the runner: age of the newest backfilled M1 bar
        self.channels: list[dict] = []                           # channel (parallel trendline) detection M5..W1 (display + audit)
        self.channel_signals: list[dict] = []                    # channel breakout-pullback signals, SHADOW ONLY (never COUNTS)
        self._ch_cache: tuple | None = None

    # ------------------------------------------------------------------ per TF
    def analyze_tf(self, tf: TF, candles: list[Candle], h1: list[Candle] | None = None) -> TFAnalysis | None:
        if len(candles) < 30:
            return None
        h1 = h1 if h1 else None
        key = (len(candles), candles[-1].ts, candles[-1].c, candles[0].ts,
               (len(h1), h1[-1].ts, h1[-1].c) if h1 else None)
        hit = self._cache.get(tf)
        if hit is not None and hit.key == key:
            return hit
        atrs = atr_series(candles, self.p.atr_period)
        st = read_structure(candles, self.p, atrs)
        zones = mark_zones(candles, tf, atrs, zone_pivots(candles, atrs, tf, self.p, st.pivots), self.p, h1)     # 30m–W1 only; break = 1h close
        a = TFAnalysis(tf, key, candles, atrs, reference_atr(atrs), st, zones)
        self._cache[tf] = a
        return a

    def _pending_for(self, tf: TF, a: TFAnalysis) -> list[dict]:
        """`pending_levels` of one timeframe. It reads only that timeframe's closed bars (its ATRs and swings come from them), so it is
        recomputed only when those bars differ: a new bar or a corrected one. The live price never enters here (run_all filters)."""
        hit = self._pend_cache.get(tf)
        if hit is not None and (hit[0] is a or hit[1] == a.candles):     # `a` is rebuilt on every H1 bar too: compare the bars
            if hit[0] is not a:
                self._pend_cache[tf] = (a, hit[1], hit[2])
            return hit[2]
        levels = pending_levels(a.candles, tf, a.atrs, zone_pivots(a.candles, a.atrs, tf, self.p, a.structure.pivots), self.p)
        self._pend_cache[tf] = (a, list(a.candles), levels)
        return levels

    # ---------------------------------------------------------------- all modes
    def run_all(self, candles_by_tf: dict[TF, list[Candle]], price: float, now: int | None = None,
                ctx: Context | None = None) -> dict[str, ModeResult]:
        t0 = time.perf_counter()
        now = now or int(time.time())
        ctx = ctx or Context()
        ctx.now = now
        analyses: dict[TF, TFAnalysis] = {}
        h1 = candles_by_tf.get(TF.H1, [])
        for tf in ENGINE_TFS:
            a = self.analyze_tf(tf, candles_by_tf.get(tf, []), h1)
            if a is not None:
                analyses[tf] = a
        zones_by_tf = {tf: a.zones for tf, a in analyses.items()}
        # 2-touch levels near price (side panel only: "waiting for 3rd touch"; never a zone, never a setup)
        self.pending = [dict(lv) for lv in sorted(
            (lv for tf, a in analyses.items() if tf in ZONE_TFS for lv in self._pending_for(tf, a)
             if abs((lv["top"] + lv["bottom"]) / 2 - price) <= 8 * a.atr),                 # live price: every pass
            key=lambda lv: abs((lv["top"] + lv["bottom"]) / 2 - price))[:8]]
        for zs in zones_by_tf.values():                       # roles vs the LIVE price
            for z in zs:
                z.role = (ZoneRole.SUPPORT if price > z.top else
                          ZoneRole.RESISTANCE if price < z.bottom else ZoneRole.IN_ZONE)
        nest(zones_by_tf, self.p)
        self.ladder = self._ladder_zones(analyses, zones_by_tf, h1, price)
        self.tf_patterns = self._tf_patterns(analyses, zones_by_tf)
        self.gate_patterns = [pt for pt in self.tf_patterns if pt.status == "CONFIRMED"]
        self.level_signals = self._level_signals(candles_by_tf, analyses, zones_by_tf, now)
        try:                                                  # v5.25 context only: never creates / changes a signal's class
            self.sweeps = self._sweeps(candles_by_tf, analyses, zones_by_tf, now)
            self.level_signals = annotate_signals(self.level_signals, self.sweeps)
        except Exception:
            log.exception("liquidity sweep scan failed; sweeps cleared for this pass (display only, signals unaffected)")
            self.sweeps = []
        try:                                                  # v5.25.7: resting (un-swept) liquidity: display only
            self.pools = self._pools(candles_by_tf, analyses, now)
        except Exception:
            log.exception("liquidity pool scan failed; pools cleared for this pass (display only, signals unaffected)")
            self.pools = []
        try:                                                  # v5.25.8: FVG / BOS: context only, nothing reads them back
            self.fvgs, self.bos = self._ict(candles_by_tf, analyses, now)
        except Exception:
            log.exception("FVG / BOS scan failed; cleared for this pass (display only, signals unaffected)")
            self.fvgs, self.bos = [], []
        try:                                                  # v5.25.4: M1 sweep at a 1h zone / marked level -> SHADOW signal
            m1 = candles_by_tf.get(TF.M1) or []
            atr1 = self._m1_atr(m1)
            self.sweep_signals = build_sweep_signals(self.sweeps, m1, [z for zs in zones_by_tf.values() for z in zs], self.marked,
                                                     atr1, now, self.p, self.m1_cache_age_s) if m1 and atr1 > 0 else []
        except Exception:
            log.exception("M1 sweep signal build failed; none this pass (shadow only, nothing else affected)")
            self.sweep_signals = []
        try:                                                  # channel breakout-pullback: SHADOW signals only, never COUNTS
            self.channels, self.channel_signals = self._channels(candles_by_tf, analyses, zones_by_tf, now)
        except Exception:
            log.exception("channel scan failed; none this pass (shadow only, nothing else affected)")
            self.channels, self.channel_signals = [], []
        try:
            self.live_signals = live_signals(candles_by_tf, {tf: a.atr for tf, a in analyses.items()},
                                             [z for zs in zones_by_tf.values() for z in zs], self.marked, price, now,
                                             self.level_signals, self.p, self.gate_patterns)
        except Exception:                                    # display only: never break the engine pass
            log.exception("live signal ladder failed; none this pass (display only, ledger signals unaffected)")
            self.live_signals = []
        try:                                                  # v5.25.6 display only: every FORMING / CONFIRMED pattern per timeframe
            self.patterns_by_tf = build_patterns_by_tf(self.tf_patterns, price, [z for zs in zones_by_tf.values() for z in zs],
                                                       self.level_signals, self.live_signals, now,
                                                       {tf.value: a.atr for tf, a in analyses.items()})
        except Exception:
            log.exception("patterns_by_tf build failed; none this pass (display only)")
            self.patterns_by_tf = {}
        try:                                                  # early radar, display only: nothing else reads potential_by_tf
            self.potential_by_tf = self._potential_by_tf(analyses, zones_by_tf)
        except Exception:
            log.exception("potential pattern scan failed; none this pass (display only)")
            self.potential_by_tf = {}
        try:                                                  # early radar, display only: nothing else reads radar_patterns
            self.radar_patterns = build_radar_patterns({tf: (a.candles, a.structure.pivots, a.atr) for tf, a in analyses.items()},
                                                       price, self.p)
        except Exception:
            log.exception("early radar pattern list failed; none this pass (display only)")
            self.radar_patterns = {}
        try:                                                  # v5.25.8 display only: reads the results above, changes none of them
            m5 = analyses.get(TF.M5)
            zones = {**zones_by_tf, **{tf: hit[1] for tf, hit in self._ctx_cache.items()}}    # 5m / 15m context zones
            self.tf_radar = build_tf_radar(price, now, m5.atr if m5 else 0.0, self.live_signals, self.level_signals, self.channels,
                                           self.channel_signals, self.patterns_by_tf, zones, self.p)
        except Exception:
            log.exception("tf_radar build failed; none this pass (display only)")
            self.tf_radar = {}
        t_tf = (time.perf_counter() - t0) * 1000

        out: dict[str, ModeResult] = {}
        for name, cfg in MODES.items():
            t1 = time.perf_counter()
            res = self._run_mode(cfg, analyses, zones_by_tf, price, now, ctx)
            if res is not None:
                res.timings_ms = {"timeframes": round(t_tf, 2),
                                  "mode": round((time.perf_counter() - t1) * 1000, 2)}
                out[name] = res
        return out

    def _gate_patterns(self, analyses: dict[TF, TFAnalysis], zones_by_tf: dict[TF, list[Zone]]) -> list[Pattern]:
        """The CONFIRMED subset of `_tf_patterns` (what the pattern-conflict gate uses)."""
        return [pt for pt in self._tf_patterns(analyses, zones_by_tf) if pt.status == "CONFIRMED"]

    def _tf_patterns(self, analyses: dict[TF, TFAnalysis], zones_by_tf: dict[TF, list[Zone]]) -> list[Pattern]:
        """FORMING + CONFIRMED double top / bottom / H&S / inverse H&S on M5..D1 (the engine's own detector and lifecycle), independent
        of the mode engine. CONFIRMED ones demote an opposing level signal to shadow (level_signals.pattern_conflict_find); all of them
        are shown by the UI. FALSE (invalidated) ones are dropped here. M5 is a gate source too: a CONFIRMED M5 pattern gates an M5
        signal, the same rule as every other timeframe. On a detector failure the LAST GOOD gate is kept: returning no
        patterns would silently lift the gate for a pass."""
        zones = [z for zs in zones_by_tf.values() for z in zs]
        out: list[Pattern] = []
        try:
            for tf in reversed(PATTERN_TFS):                    # M5, M15, M30, H1, H4, D1
                a = analyses.get(tf)
                if a is not None:
                    out.extend(pt for pt in detect_patterns(a.candles, tf, a.structure.pivots, a.atr, zones, self.p)
                               if pt.status in ("FORMING", "CONFIRMED"))
        except Exception:
            log.exception("pattern-conflict gate patterns failed; keeping the last good gate this pass")
            return list(self.gate_patterns)
        return out

    def _potential_by_tf(self, analyses: dict[TF, TFAnalysis], zones_by_tf: dict[TF, list[Zone]]) -> dict[str, list[dict]]:
        """The detector's existing `potential` stage on M5..D1 for the early radar (no W1: no chart-pattern detection there). A kind that
        already has a FORMING / CONFIRMED pattern on that timeframe is not repeated. DISPLAY ONLY: never in tf_patterns / gate_patterns."""
        zones = [z for zs in zones_by_tf.values() for z in zs]
        have = {(pt.type, pt.tf) for pt in self.tf_patterns}
        found: list[Pattern] = []
        for tf in reversed(PATTERN_TFS):
            a = analyses.get(tf)
            if a is not None:
                found.extend(pt for pt in potential_patterns(a.candles, tf, a.structure.pivots, a.atr, zones, self.p)
                             if (pt.type, pt.tf) not in have)
        return build_potential_rows(found, {tf.value: a.atr for tf, a in analyses.items()})

    @staticmethod
    def _m1_atr(m1: list[Candle]) -> float:
        return reference_atr(atr_series(m1)) if len(m1) >= 15 else 0.0

    def _sweeps(self, candles_by_tf: dict[TF, list[Candle]], analyses: dict[TF, TFAnalysis],
                zones_by_tf: dict[TF, list[Zone]], now: int) -> list[dict]:
        """Liquidity sweeps on EVERY timeframe M5…W1, each from its own closed candles. Recomputed only when a
        timeframe closes a new bar or the zone set changes."""
        zones = [z for zs in zones_by_tf.values() for z in zs]
        key = (tuple((candles_by_tf.get(tf) or [None])[-1].ts if candles_by_tf.get(tf) else 0 for tf in (*ENGINE_TFS, TF.M1)),
               now // 60, tuple(sorted(z.id for z in zones)), len(self.marked))
        if self._sw_cache is not None and self._sw_cache[0] == key:
            return self._sw_cache[1]
        atrs = {tf: a.atr for tf, a in analyses.items()}
        m1 = candles_by_tf.get(TF.M1) or []
        if m1:                                                # M1 has no TFAnalysis (not an engine TF): its ATR comes from its own bars
            atrs[TF.M1] = self._m1_atr(m1)
        out = scan_sweeps(candles_by_tf, atrs, zones, self.marked, now, self.sweep_params)
        self._sw_cache = (key, out)
        return out

    def _ict(self, candles_by_tf: dict[TF, list[Candle]], analyses: dict[TF, TFAnalysis], now: int) -> tuple[list[dict], list[dict]]:
        """Fair value gaps and breaks of structure M5..W1 (ict.scan_ict). Recomputed when a bar closes or the minute changes."""
        key = (tuple((candles_by_tf.get(tf) or [None])[-1].ts if candles_by_tf.get(tf) else 0 for tf in ENGINE_TFS), now // 60)
        if self._ict_cache is not None and self._ict_cache[0] == key:
            return self._ict_cache[1]
        out = scan_ict(candles_by_tf, {tf: a.atr for tf, a in analyses.items()}, now, self.sweep_params)
        self._ict_cache = (key, out)
        return out

    def _pools(self, candles_by_tf: dict[TF, list[Candle]], analyses: dict[TF, TFAnalysis], now: int) -> list[dict]:
        """Resting liquidity pools M5..W1 (sweeps.scan_pools). Recomputed only when a timeframe closes a bar or the active sweeps change."""
        key = (tuple((candles_by_tf.get(tf) or [None])[-1].ts if candles_by_tf.get(tf) else 0 for tf in ENGINE_TFS),
               tuple(sorted(s["id"] for s in self.sweeps)))
        if self._pool_cache is not None and self._pool_cache[0] == key:
            return self._pool_cache[1]
        out = scan_pools(candles_by_tf, {tf: a.atr for tf, a in analyses.items()}, self.sweeps, now, self.sweep_params)
        self._pool_cache = (key, out)
        return out

    def _channels(self, candles_by_tf: dict[TF, list[Candle]], analyses: dict[TF, TFAnalysis],
                  zones_by_tf: dict[TF, list[Zone]], now: int) -> tuple[list[dict], list[dict]]:
        """Channels on M5..W1 (channels.CHANNEL_TFS) + their breakout-pullback shadow signals (M5/M15 confirmation). Recomputed only when one of those
        timeframes closes a bar, the zone set or the CONFIRMED gate patterns change."""
        zones = [z for zs in zones_by_tf.values() for z in zs]
        key = (tuple(candles_by_tf.get(tf)[-1].ts if candles_by_tf.get(tf) else 0 for tf in (*CHANNEL_TFS, TF.M15, TF.M5)),
               tuple(sorted(z.id for z in zones)),
               tuple((pt.type, pt.tf.value, pt.status, pt.neckline) for pt in self.gate_patterns))
        if self._ch_cache is not None and self._ch_cache[0] == key:
            return self._ch_cache[1]
        structure = {}
        for tf in CHANNEL_TFS:
            a = analyses.get(tf)
            if a is not None:
                structure[tf] = (a.candles, a.atrs, zone_pivots(a.candles, a.atrs, tf, self.p, a.structure.pivots), a.atr,
                                 zone_swing_k(tf, self.p))
        m5 = analyses.get(TF.M5)
        out = scan_channels(structure, {tf: candles_by_tf.get(tf) or [] for tf in (TF.M15, TF.M5)}, m5.atr if m5 else 0.0,
                            zones, now, self.p, self.gate_patterns)
        self._ch_cache = (key, out)
        return out

    def _level_signals(self, candles_by_tf: dict[TF, list[Candle]], analyses: dict[TF, TFAnalysis],
                       zones_by_tf: dict[TF, list[Zone]], now: int) -> list[dict]:
        """Zone/marked level + CLOSED candle confirmations on 1h/30m/15m/5m (display + paper alerts only).
        Recomputed only when a scan timeframe closes a new candle or the set of levels changes."""
        zones = [z for zs in zones_by_tf.values() for z in zs]
        key = (tuple(candles_by_tf.get(tf)[-1].ts if candles_by_tf.get(tf) else 0 for tf in LS_TFS),
               tuple(sorted(z.id for z in zones)), len(self.marked),
               tuple((pt.type, pt.tf.value, pt.status, pt.neckline) for pt in self.gate_patterns))
        if self._ls_cache is not None and self._ls_cache[0] == key:
            return self._ls_cache[1]
        atrs = {tf: a.atr for tf, a in analyses.items()}
        out = scan_level_signals(candles_by_tf, atrs, zones, self.marked, now, self.p, self.gate_patterns)
        self._ls_cache = (key, out)
        return out

    def _ladder_zones(self, analyses: dict[TF, TFAnalysis], zones_by_tf: dict[TF, list[Zone]],
                      h1: list[Candle], price: float) -> list[Zone]:
        """Display only (v5.18): for EVERY timeframe 5m…W, its nearest zone above, nearest below and the one price
        is inside: no cross-timeframe dedupe, no per-mode range limit. 5m/15m zones use the same 3-touch rule as 1h
        but are context only: they never reach a setup, a target or a risk rule."""
        out: list[Zone] = []
        self.sr = []
        for tf in (*CONTEXT_TFS, *ZONE_TFS):
            a = analyses.get(tf)
            if a is None:
                continue
            if tf in CONTEXT_TFS:
                hit = self._ctx_cache.get(tf)
                if hit is None or hit[0] != a.key:
                    zs = mark_zones(a.candles, tf, a.atrs, zone_pivots(a.candles, a.atrs, tf, self.p, a.structure.pivots),
                                    self.p, h1 or None, context=True)
                    self._ctx_cache[tf] = hit = (a.key, zs)
                live = hit[1]
                for z in live:
                    z.role = (ZoneRole.SUPPORT if price > z.top else
                              ZoneRole.RESISTANCE if price < z.bottom else ZoneRole.IN_ZONE)
            else:
                live = zones_by_tf.get(tf, [])
            live = [z for z in live if z.state is not ZoneState.RETIRED]
            below = max((z for z in live if z.top < price), key=lambda z: z.top, default=None)
            above = min((z for z in live if z.bottom > price), key=lambda z: z.bottom, default=None)
            inside = next((z for z in live if z.bottom <= price <= z.top), None)
            out.extend(z for z in (below, inside, above) if z is not None)
            # SR fallback (display only): nearest structural swing high above / low below on this timeframe. It is NOT
            # a zone (never "3x"), is never read by a setup, entry, SL/TP or backtest, and is only sent to the screen.
            hi = min((pv.price for pv in a.structure.pivots if pv.kind == "H" and pv.price > price), default=None)
            lo = max((pv.price for pv in a.structure.pivots if pv.kind == "L" and pv.price < price), default=None)
            if hi is not None:
                self.sr.append({"tf": tf.value, "kind": "RESISTANCE", "price": round(hi, 3)})
            if lo is not None:
                self.sr.append({"tf": tf.value, "kind": "SUPPORT", "price": round(lo, 3)})
        return out

    # ----------------------------------------------------------------- one mode
    def _run_mode(self, cfg: ModeConfig, analyses: dict[TF, TFAnalysis],
                  zones_by_tf: dict[TF, list[Zone]], price: float, now: int,
                  ctx: Context) -> ModeResult | None:
        sa = analyses.get(cfg.structure_tf)
        ta = analyses.get(cfg.trigger_tf)
        if sa is None or ta is None:
            return None
        p = self.p
        st = sa.structure
        trend = st.trend

        # patterns on the refine TFs, the structure TF and M15 (P1–P5). M15 is a first-class pattern TF in
        # every mode: the active 15m chart's structures are evaluated directly from 15m candles, not only
        # via the trigger-TF confluence path below. A CONFIRMED pattern still never creates a trade on its
        # own — sides/entries still need the zone + closed-candle trigger + SL/RR/1-day rules.
        pat_tfs = (cfg.structure_tf, *cfg.refine_tfs)
        if TF.M15 not in pat_tfs:
            pat_tfs = (*pat_tfs, TF.M15)
        pat_zones = [z for tf in pat_tfs for z in zones_by_tf.get(tf, [])]
        patterns: list[Pattern] = []
        for tf in pat_tfs:
            a = analyses.get(tf)
            if a is not None:
                patterns.extend(detect_patterns(a.candles, tf, a.structure.pivots, a.atr, pat_zones, p))
        # P1–P4 also on the execution TF (M5/M15/H1 by mode): confluence only — never used to unlock a
        # counter-trend side (that stays with structure/refine TF patterns below)
        exec_patterns: list[Pattern] = []
        ea = analyses.get(cfg.trigger_tf)
        if p.patterns_on_trigger_tf and ea is not None:
            exec_patterns = detect_patterns(ea.candles, cfg.trigger_tf, ea.structure.pivots, ea.atr, pat_zones, p)

        # display only: everything detected on the mode's TFs + patterns still forming their last leg.
        # One entry per (type, TF): a CONFIRMED pattern wins over a FORMING one (the gate needs it visible).
        shown: list[Pattern] = []
        have: dict[tuple, Pattern] = {}
        for pt in patterns + exec_patterns:
            cur = have.get((pt.type, pt.tf))
            if cur is None or (cur.status != "CONFIRMED" and pt.status == "CONFIRMED"):
                have[(pt.type, pt.tf)] = pt
        shown = list(have.values())
        for tf in (*pat_tfs, cfg.trigger_tf):
            a = analyses.get(tf)
            if a is not None:
                for pt in potential_patterns(a.candles, tf, a.structure.pivots, a.atr, pat_zones, p):
                    if (pt.type, pt.tf) not in have:
                        shown.append(pt)
                        have[(pt.type, pt.tf)] = pt

        # E4 / S5: which sides are allowed
        sides: list[Side] = []
        if trend in (Trend.UP, Trend.RANGE):
            sides.append(Side.BUY)
        if trend in (Trend.DOWN, Trend.RANGE):
            sides.append(Side.SELL)
        for pt in patterns:                                   # counter-trend only via reversal at a zone
            if pt.at_zone and pt.status == "CONFIRMED" and pt.direction not in sides:
                sides.append(pt.direction)

        # TP = the next opposing zone in price order, from EVERY marked TF (30m–W1): never skip one in between
        target_pool = [z for zs in zones_by_tf.values() for z in zs if z.state is not ZoneState.RETIRED]

        cands: list[_Candidate] = []
        for side in sides:
            c = self._candidate(cfg, side, trend, sa, ta, analyses, zones_by_tf, target_pool,
                                patterns + exec_patterns, price, ctx)
            if c is not None:
                cands.append(c)

        if p.neckline_entry:                                  # E13: neckline pullback entries
            cands += self._neck_candidates(cfg, trend, analyses, target_pool, patterns + exec_patterns, price, ctx,
                                           zones_by_tf)

        def aligned(c: _Candidate) -> bool:
            return (trend is Trend.UP and c.side is Side.BUY) or (trend is Trend.DOWN and c.side is Side.SELL)
        # trend side wins ties; a counter-trend idea needs a more advanced state to lead
        best = max(cands, key=lambda c: (_STATE_RANK[c.state], aligned(c), c.raw, -c.distance)) if cands else None
        if best is not None and best.trigger is not None and best.plan is not None:
            # v5.25.6 pattern-conflict gate, extended to the mode engine: a CONFIRMED opposing pattern on a TF >=
            # the trigger TF with its neckline within $30 of the zone demotes the setup to a watch (never a live
            # BUY/SELL card, never booked, never alerted) — the same rule the live ladder already applies, so the
            # mode card can no longer contradict it. An already-booked open trade is untouched (SL/TP manage it).
            pt_c = pattern_conflict_find(best.side.value, best.trigger.tf.value,
                                         best.zone.top, best.zone.bottom, self.gate_patterns)
            if pt_c is not None:
                why_p = pattern_conflict_note(best.side.value, best.trigger.tf.value,
                                              best.zone.top, best.zone.bottom, [pt_c])
                best = replace(best, plan=None, state=SetupState.AT_ZONE_AWAITING_CONFIRMATION, reject=why_p)
        best = self._book_step(cfg, best, ta, now)
        rules: list[str] = ["S4", {Trend.UP: "S1", Trend.DOWN: "S2", Trend.RANGE: "S5"}[trend]]
        last_trig = ta.candles[-1]
        read = score(last_trig, p)

        if best is None:
            direction = {Trend.UP: "BULLISH", Trend.DOWN: "BEARISH", Trend.RANGE: "NEUTRAL"}[trend]
            why = explain.build(cfg.structure_tf, st, None, None, None, None, None, None,
                                SetupState.NO_SETUP, None)
            conf = 50 if trend is Trend.RANGE else 40
            return ModeResult(cfg.name, now, price, direction, conf, st,
                              self._display_zones(cfg, zones_by_tf, price, sa.atr),
                              None, shown, None, None, SetupState.NO_SETUP, 0.0, 0, rules, why, read)

        rules += _rules_for(best)
        if best.state in (SetupState.ACTIVE, SetupState.TP1_HIT, SetupState.TP2_HIT, SetupState.STOPPED):
            conf_raw = best.raw
            direction = "BULLISH" if best.side is Side.BUY else "BEARISH"
        else:
            conf_raw = confluence.bias_score(best.comps, p)
            with_trend = (trend is Trend.UP and best.side is Side.BUY) or (trend is Trend.DOWN and best.side is Side.SELL)
            if trend is Trend.RANGE and best.state is SetupState.NO_SETUP:
                direction = "NEUTRAL"
            else:
                direction = "BULLISH" if best.side is Side.BUY else "BEARISH"
            if not with_trend and trend is not Trend.RANGE:
                conf_raw *= 0.8
            conf_raw *= _MATURITY[best.state]               # confidence grows as the setup matures
        confidence = int(round(self.cal(conf_raw)))
        why = explain.build(cfg.structure_tf, st, best.side, best.zone, best.refined, best.trigger,
                            best.pattern, best.plan, best.state, best.reject,
                            best.sd_base, bool(best.comps.get("htf_combo")), best.hack, best.xset,
                            bool(best.comps.get("m5_hns")))
        if best.comps.get("htf_pin"):
            why += f" The {cfg.cross_tf.value} candle printed the same rejection at this zone: higher-timeframe agreement (E12)."
        if best.comps.get("low_liq"):
            why += (f" Warning: trigger formed in the {p.low_liq_start_utc:02d}:00–{p.low_liq_end_utc:02d}:00 UTC "
                    "low-liquidity window; expect wider spreads and stop hunts (G1).")
        return ModeResult(cfg.name, now, price, direction, confidence, st,
                          self._display_zones(cfg, zones_by_tf, price, sa.atr, (best.zone, best.refined)),
                          best.refined, shown, best.trigger,
                          best.plan, best.state, round(best.raw, 2), confidence, rules, why, read,
                          reject_reason=best.reject)

    def _candidate(self, cfg: ModeConfig, side: Side, trend: Trend, sa: TFAnalysis, ta: TFAnalysis,
                   analyses: dict[TF, TFAnalysis], zones_by_tf: dict[TF, list[Zone]], target_pool: list[Zone],
                   patterns: list[Pattern], price: float, ctx: Context) -> _Candidate | None:
        p = self.p
        # E4: BUY only at support (zone at/below price), SELL only at resistance
        pool = []
        anchors = list(sa.zones)
        if p.anchor_refine_zones:
            anchors += [z for tf in cfg.refine_tfs for z in zones_by_tf.get(tf, [])
                        if len(z.touches) >= p.min_touches_valid]
        for z in anchors:
            if z.state is ZoneState.RETIRED:
                continue
            if len(z.touches) < p.min_touches_valid:      # a 2-touch level is not a zone: never a setup
                continue
            if side is Side.BUY and z.bottom <= price + p.zone_touch_pad_atr * sa.atr:
                pool.append((max(0.0, price - z.top), z))
            elif side is Side.SELL and z.top >= price - p.zone_touch_pad_atr * sa.atr:
                pool.append((max(0.0, z.bottom - price), z))
        if not pool:
            return None
        pool.sort(key=lambda t: (t[0], -t[1].strength))
        distance, zone = pool[0]
        refined = refine(zone, zones_by_tf, cfg.refine_tfs, p.min_touches_to_trade)

        # P5: a pattern only counts for this setup if it formed at THIS zone (or its refinement).
        # A CONFIRMED pattern wins over a FORMING one at the same zone (a FORMING pattern never shadows
        # a confirmed one for the confluence read); a FALSE pattern never counts.
        ids = {zone.id, refined.id}
        pad = p.zone_touch_pad_atr * sa.atr
        _at_zone = [pt for pt in patterns if pt.direction is side and pt.status in ("CONFIRMED", "FORMING") and
                    (pt.at_zone in ids or zone.contains(pt.neckline, pad))]
        pattern = next((pt for pt in _at_zone if pt.status == "CONFIRMED"), None) or (_at_zone[0] if _at_zone else None)

        # E7/E1': confirmed entries on the execution TF, at the refined zone first (Z6)
        exec_zone = refined
        triggers = find_confirmations(ta.candles, cfg.trigger_tf, refined, side, ta.atr, p)
        if not triggers and refined is not zone:
            triggers = find_confirmations(ta.candles, cfg.trigger_tf, zone, side, ta.atr, p)
            exec_zone = zone if triggers else refined
        closed = self.closed_ids.get(cfg.name, ())
        triggers = [t for t in triggers if f"{cfg.name}:{t.candle.ts}" not in closed]
        trigger = triggers[-1] if triggers else None

        ca = analyses.get(cfg.cross_tf)
        inval_zone = exec_zone if p.invalidate_on_close_inside else None   # early-exit toggle

        def nth_touch(at_ts: int) -> int:
            return touch_number(zone, at_ts)

        def tradable_at(at_ts: int) -> bool:
            return zone.state is not ZoneState.RETIRED and nth_touch(at_ts) >= p.min_touches_to_trade

        rej_ts = (trigger.rejection.ts if trigger and trigger.rejection else trigger.candle.ts) if trigger else None
        tradable = tradable_at(rej_ts) if rej_ts is not None else False

        plan, reject, state = None, None, SetupState.NO_SETUP
        hns = None
        htf_pin = False
        if trigger is not None and tradable:
            hns = _m5_hns_before(ta, trigger, side, p) if cfg.trigger_tf is TF.M5 else None
            reject = self._entry_block(cfg.name, trigger.candle.ts + cfg.trigger_tf.seconds, trigger.candle.ts, ctx,
                                       f"{cfg.name}:{trigger.candle.ts}")
            if reject is not None:
                pass
            elif hns is not None and p.m5_hns_hard_block:
                reject = (f"Head & shoulders on M5 (neckline {hns.neckline:,.2f}): no buying here, "
                          "stay away until it resolves (P6).")
            else:
                # signal stability: an earlier setup at this zone that is still open stays on screen
                for older in triggers[:-1]:
                    op, _ = build_plan(side, older, exec_zone, target_pool, ta.atr, ctx.spread, p)
                    if op is not None and _outcome(op, ta.candles, older.idx, inval_zone) in (
                            SetupState.ACTIVE, SetupState.TP1_HIT):
                        trigger, plan = older, op
                        break
                if plan is None:
                    plan, reject = build_plan(side, trigger, exec_zone, target_pool, ta.atr, ctx.spread, p)
            if plan is not None:
                # E8 lenient cross-timeframe check
                exec_close = trigger.candle.ts + cfg.trigger_tf.seconds
                chk = cross_tf_check(ca.candles if ca else [], cfg.cross_tf, exec_zone, side, exec_close)
                trigger.cross_tf = [chk]
                trigger.touch_n = nth_touch(rej_ts or trigger.candle.ts)
                mtf_ok, later, missing = self._mtf_confirm(cfg, analyses, exec_zone, side, trigger, ta)
                if not chk["ok"]:
                    plan, reject = None, f"Signal cancelled: {chk['note']} (E8)."
                    state = SetupState.INVALIDATED
                elif not mtf_ok:
                    plan, state = None, SetupState.AT_ZONE_AWAITING_CONFIRMATION
                    reject = (f"{cfg.trigger_tf.value} confirmed at the zone; waiting for a closed "
                              f"{' and '.join(missing)} confirmation candle too (M5 + M15 rule).")
                else:
                    if later is not None:                     # the last of the M5/M15 closes is the entry
                        trigger = later
                        plan, reject = build_plan(side, trigger, exec_zone, target_pool, ta.atr, ctx.spread, p)
                        if reject is None:
                            reject = self._entry_block(cfg.name, trigger.candle.ts + trigger.tf.seconds,
                                                       trigger.candle.ts, ctx, f"{cfg.name}:{trigger.candle.ts}")
                            if reject is not None:
                                plan = None
                    state = (_outcome(plan, ta.candles, trigger.idx, inval_zone) if plan is not None
                             else SetupState.AT_ZONE_AWAITING_CONFIRMATION)
                    htf_pin = _htf_pin(ca.candles if ca else [], cfg.cross_tf, exec_zone, side,
                                       exec_close, ca.atr if ca else ta.atr, p)
            else:
                state = SetupState.AT_ZONE_AWAITING_CONFIRMATION
        else:
            last = ta.candles[-1]
            pad = p.zone_touch_pad_atr * ta.atr
            seen = rejection_seen(ta.candles, refined, side, ta.atr, p) or \
                (rejection_seen(ta.candles, zone, side, ta.atr, p) if refined is not zone else None)
            if seen is not None and tradable_at(seen[0].ts):
                state = SetupState.REJECTION_SEEN
                kind = "lower" if side is Side.BUY else "upper"
                edge = "above" if side is Side.BUY else "below"
                reject = (f"Rejection candle printed ({seen[1]:.0f}% {kind} wick). Waiting for a candle "
                          f"to close cleanly {edge} the zone before signalling (E7).")
            elif refined.contains(price, pad) or zone.contains(price, pad) or \
                    (last.l <= zone.top + pad and last.h >= zone.bottom - pad):
                state = SetupState.AT_ZONE_AWAITING_CONFIRMATION
            elif distance <= p.approach_atr * sa.atr:
                state = SetupState.APPROACHING_ZONE
            if trigger is not None and not tradable:
                n = nth_touch(rej_ts or 0)
                reject = (f"Confirmed reaction, but it is only the {n}{'nd' if n == 2 else 'st'} touch of this zone. "
                          f"Signals need the {p.min_touches_to_trade}rd touch or later (Z1).")
                trigger = None

        # Z18/Z19: intact RBR/DBD base inside the zone being retested; H1/H4 3-touch + engulfing combo
        sd_base = None
        if trigger is not None:
            za = analyses.get(zone.tf)
            at = trigger.rejection.ts if trigger.rejection else trigger.candle.ts
            if za is not None:
                sd_base = retested_base(za.candles, za.atr, zone, side, at, p)
        combo = (sd_base is not None and trigger is not None and trigger.kind == "ENGULFING"
                 and zone.tf in (TF.H1, TF.H4) and len(zone.touches) >= 3)
        # E10 hack candle / E11 X-setup (boost/annotation only), on the mode's trigger…structure TFs
        hack, xset = None, None
        if trigger is not None:
            lo, hi = ENGINE_TFS.index(cfg.trigger_tf), ENGINE_TFS.index(cfg.structure_tf)
            mode_tfs = [t for t in ENGINE_TFS[hi:lo + 1]][::-1]               # low → high
            if p.hack_enabled:
                for tf in mode_tfs:
                    ha = analyses.get(tf)
                    if tf.value in p.hack_tfs and ha is not None:
                        hack = recent_hack(ha.candles, tf, ha.atr, side, trigger.candle.ts, p)
                        if hack is not None:
                            break
            if p.x_enabled:
                xset = _x_at_trigger(analyses, mode_tfs, side, trigger, p)
        comps = confluence.components(trend, side, zone, trigger, pattern, plan, p,
                                      sd_base=sd_base is not None, htf_combo=combo, hack=hack is not None,
                                      xset=xset is not None,
                                      flip=zone.flipped and zone.state is ZoneState.RETESTED,
                                      m5_hns=hns is not None and not p.m5_hns_hard_block,
                                      htf_pin=htf_pin,
                                      low_liq=trigger is not None and _low_liquidity(trigger.candle.ts, p))
        raw = confluence.raw_score(comps, ctx.news_level, p) if plan else 0.0
        return _Candidate(side, zone, refined, trigger, plan, pattern, state, reject, distance, comps, raw,
                          exec_zone if trigger is not None else None, sd_base, hack, xset)

    def _trades_on_day(self, day: int, exclude: str | None) -> int:
        """Trades (any mode, open or closed) whose trigger candle is on this UTC day."""
        def day_of(t: OpenTrade) -> int:
            return (t.cand.trigger.candle.ts if t.cand.trigger else t.opened_at) // 86400
        seen = {t.id for t in self.closed_trades if t.id != exclude and day_of(t) == day}
        seen |= {t.id for t in self.book.values() if t.id != exclude and day_of(t) == day}
        return len(seen)

    def _entry_block(self, mode: str, close_ts: int, trig_ts: int, ctx: Context,
                     trade_id: str | None = None) -> str | None:
        """Stale data, late trigger, daily trade cap, news, spread, daily loss: shared by every entry type."""
        p = self.p
        if ctx.data_block:
            return ctx.data_block
        if p.max_trades_per_day > 0 and self._trades_on_day(trig_ts // 86400, trade_id) >= p.max_trades_per_day:
            return (f"Daily cap reached: {p.max_trades_per_day} trade{'s' if p.max_trades_per_day > 1 else ''} "
                    "per day across all modes. No new entries until 00:00 UTC.")
        if ctx.max_trigger_delay_s and ctx.now is not None and ctx.now - close_ts > ctx.max_trigger_delay_s:
            return (f"Trigger candle closed {(ctx.now - close_ts) / 60:.0f} min ago: too late to act, "
                    "never chase a delayed signal.")
        if ctx.news_block_from is not None and max(trig_ts, close_ts) >= ctx.news_block_from:
            # judged on the entry time (trigger close), so a candle that opened just before the window
            # but closes inside it is still blocked
            return "High-impact USD news window (±30 min): new entries suppressed."
        if p.max_spread_usd > 0 and ctx.spread is not None and ctx.spread > p.max_spread_usd:
            return (f"Spread ${ctx.spread:.2f} is above the ${p.max_spread_usd:.2f} maximum: "
                    "new entries suppressed until it narrows.")
        return self._day_guard(mode, close_ts)

    def _mtf_confirm(self, cfg: ModeConfig, analyses: dict[TF, TFAnalysis], zone: Zone, side: Side,
                     trigger: Trigger, ta: TFAnalysis) -> tuple[bool, Trigger | None, list[str]]:
        """Zone entries need a CLOSED confirmation candle at the zone on every TF in mtf_confirm_tfs (M5 and
        M15), close to the mode's trigger. Returns (ok, later_trigger_to_use_or_None, missing_tf_names)."""
        p = self.p
        exec_close = trigger.candle.ts + trigger.tf.seconds
        window = 3 * TF.M15.seconds                      # 45 min for every mode (scalp, intraday, swing)
        closed = self.closed_ids.get(cfg.name, ())
        latest: Trigger | None = None
        missing: list[str] = []
        for name in p.mtf_confirm_tfs:
            tf = TF(name)
            if tf is trigger.tf:
                continue
            a = analyses.get(tf)
            got = None
            if a is not None:
                for t in find_confirmations(a.candles, tf, zone, side, a.atr, p):
                    c_close = t.candle.ts + tf.seconds
                    if abs(c_close - exec_close) <= window and f"{cfg.name}:{t.candle.ts}" not in closed:
                        got = t
            if got is None:
                missing.append(name)
            elif got.candle.ts + tf.seconds > exec_close and (
                    latest is None or got.candle.ts + tf.seconds > latest.candle.ts + latest.tf.seconds):
                latest = got
        if missing:
            return False, None, missing
        if latest is None:
            return True, None, []
        # re-index the later trigger on the mode's execution candles (outcome tracking runs on those)
        close = latest.candle.ts + latest.tf.seconds
        idx = max((i for i, c in enumerate(ta.candles) if c.ts + cfg.trigger_tf.seconds <= close), default=trigger.idx)
        return True, replace(latest, idx=idx, touch_n=trigger.touch_n, cross_tf=trigger.cross_tf), []

    def _neck_candidates(self, cfg: ModeConfig, trend: Trend, analyses: dict[TF, TFAnalysis],
                         target_pool: list[Zone], pats: list[Pattern], price: float, ctx: Context,
                         zones_by_tf: dict[TF, list[Zone]] | None = None) -> list[_Candidate]:
        """E13: P1–P4 whose neckline has broken. Waiting for the pullback → watch state; pullback + a closed
        5m AND 15m confirming candle beyond the neckline → entry (normal stop/target rules)."""
        p = self.p
        m5, m15 = analyses.get(TF.M5), analyses.get(TF.M15)
        if m5 is None or m15 is None:
            return []
        out: list[_Candidate] = []
        seen: set[tuple] = set()
        closed = self.closed_ids.get(cfg.name, ())
        for pt in pats:
            if pt.status != "CONFIRMED" or (pt.type, pt.tf) in seen:
                continue
            seen.add((pt.type, pt.tf))
            side, level = pt.direction, pt.neckline
            pad = max(0.5, p.zone_touch_pad_atr * m15.atr)
            sell = side is Side.SELL
            zone = Zone(f"neck-{pt.type}-{pt.tf.value}", pt.tf, level + pad, level - pad, ZoneState.VALID, [], 0, 0,
                        0, 0, role=ZoneRole.RESISTANCE if sell else ZoneRole.SUPPORT)
            # the breakout candle (and everything before it) is never part of the pullback window
            after = pt.pivot_ts[-1] if pt.pivot_ts else 0
            # the neckline must sit in a 3-touch zone (any marked TF)
            at3 = next((z for zs in (zones_by_tf or {}).values() for z in zs
                        if z.state is not ZoneState.RETIRED and len(z.touches) >= p.min_touches_to_trade
                        and z.contains(level, pad)), None)
            # zone + closed-candle rule: the confirming 5m/15m candles close strictly beyond that zone too
            beyond = level if at3 is None else (min(level, at3.bottom) if sell else max(level, at3.top))
            b5 = breakout_index(m5.candles, level, side, after, p)
            b15 = breakout_index(m15.candles, level, side, after, p)
            c5 = find_neck_confirmation(m5.candles, level, pad, side, p, b5, beyond) if b5 is not None else None
            c15 = find_neck_confirmation(m15.candles, level, pad, side, p, b15, beyond) if b15 is not None else None
            pt.m5_ok, pt.m15_ok = c5 is not None, c15 is not None
            near = abs(price - level) <= p.neck_pullback_atr * m15.atr
            retest = pt.at_neckline and near
            trig = plan = reject = None
            state = SetupState.AT_ZONE_AWAITING_CONFIRMATION if near else SetupState.APPROACHING_ZONE
            if c5 and c15 and retest and at3 is None:
                pt.entry_state = "AT_NECKLINE"
                pt.note = (f"Neckline {level:,.2f} retested and confirmed, but it is not at a 3-touch zone: "
                           "watch only, no entry.")
                reject = pt.note
            elif c5 and c15 and retest and f"{cfg.name}:{m15.candles[c15[0]].ts}" not in closed:
                i, shape, wick = c15
                tc = m15.candles[i]
                trig = Trigger("NECKLINE_RETEST", TF.M15, side, tc, i, score(tc, p),
                               0.85 if shape == "WICK_70_30" else 0.75, rejection=tc, rejection_idx=i,
                               wick_pct=wick, strong_wick=wick >= p.rejection_strong_wick_pct)
                reject = self._entry_block(cfg.name, tc.ts + TF.M15.seconds, tc.ts, ctx, f"{cfg.name}:{tc.ts}")
                if reject is None:
                    plan, reject = build_plan(side, trig, zone, target_pool, m15.atr, ctx.spread, p)
                if plan is not None:
                    state = _outcome(plan, m15.candles, i)
                    pt.entry_state, pt.note = "ENTRY_CONFIRMED", "5m and 15m closed beyond the neckline"
                else:
                    pt.entry_state, pt.note = "AT_NECKLINE", reject or ""
                    trig = None
            else:
                edge = "below" if sell else "above"
                if near:
                    pt.entry_state = "AT_NECKLINE"
                    pt.note = (f"Pullback at the neckline {level:,.2f}: waiting for a closed 5m "
                               f"({'ok' if pt.m5_ok else 'not yet'}) and 15m ({'ok' if pt.m15_ok else 'not yet'}) "
                               f"candle {edge} it (70/30 wick or full candle).")
                else:
                    pt.entry_state = "WAIT_PULLBACK"
                    pt.note = f"Neckline {level:,.2f} broken: waiting for the pullback, never chase the break."
                reject = pt.note
            comps = confluence.components(trend, side, zone, trig, pt, plan, p)
            raw = confluence.raw_score(comps, ctx.news_level, p) if plan else 0.0
            out.append(_Candidate(side, zone, zone, trig, plan, pt, state, reject, abs(price - level), comps, raw,
                                  zone if trig is not None else None))
        return out

    # ------------------------------------------------------------ open-trade book
    def _book_step(self, cfg: ModeConfig, best: _Candidate | None, ta: TFAnalysis, now: int) -> _Candidate | None:
        """One trade per mode: a fresh ACTIVE setup opens a trade; an open trade is advanced on every
        new closed execution candle and overrides any new candidate until it resolves."""
        ot = self.book.get(cfg.name)
        if ot is None and best is not None and best.state is SetupState.ACTIVE and best.trigger and best.plan:
            tid = f"{cfg.name}:{best.trigger.candle.ts}"
            ot = OpenTrade(tid, cfg.name, best, now, best.trigger.candle.ts)
            self.book[cfg.name] = ot
        if ot is None:
            return best
        if ot.open:
            self._advance(ot, ta.candles, now)
        if not ot.open and now - (ot.closed_at or now) >= self.p.resolved_hold_bars * cfg.trigger_tf.seconds:
            self.closed_ids.setdefault(cfg.name, deque(maxlen=200)).append(ot.id)
            del self.book[cfg.name]
            return best if best is None or best.trigger is None or \
                f"{cfg.name}:{best.trigger.candle.ts}" != ot.id else None
        return replace(ot.cand, state=ot.status, reject=ot.note)

    def _advance(self, ot: OpenTrade, candles: list[Candle], now: int) -> None:
        plan, zone = ot.cand.plan, ot.cand.exec_zone
        assert plan is not None
        for c in candles:
            if c.ts <= ot.last_ts:
                continue
            buy = plan.side is Side.BUY
            adverse = max(0.0, plan.entry - min(c.l, plan.entry) if buy else max(c.h, plan.entry) - plan.entry)
            ot.mae_usd = round(max(ot.mae_usd, min(adverse, abs(plan.entry - plan.sl))), 2)
            hit_sl = c.l <= plan.sl if buy else c.h >= plan.sl
            hit_tp2 = c.h >= plan.tp2 if buy else c.l <= plan.tp2
            hit_tp1 = c.h >= plan.tp1 if buy else c.l <= plan.tp1
            if hit_sl:                                            # stop checked first (conservative)
                if ot.tp1_hit:
                    self._close(ot, SetupState.TP1_HIT, plan.sl, c.ts, "Closed: stop hit after TP1 (TP1 kept).", "tp1_sl")
                else:
                    self._close(ot, SetupState.STOPPED, plan.sl, c.ts, "Stop loss hit.", "sl")
                return
            if hit_tp2:
                self._close(ot, SetupState.TP2_HIT, plan.tp2, c.ts, "TP2 reached: trade complete.", "tp2")
                return
            if hit_tp1 and not ot.tp1_hit:
                ot.tp1_hit, ot.status = True, SetupState.TP1_HIT
                ot.note = "TP1 reached; trade running to TP2."
            if self.p.invalidate_on_close_inside and not ot.tp1_hit and zone is not None \
                    and closed_back_inside(c, zone, plan.side):
                self._close(ot, SetupState.INVALIDATED, c.c, c.ts,
                            "Invalidated: a candle closed back inside the zone before TP1.", "early_exit")
                return
            ot.last_ts = c.ts
        if now - ot.opened_at > self.p.trade_max_hold_hours * 3600:
            last = candles[-1].c if candles else plan.entry
            hrs = f"{self.p.trade_max_hold_hours:.0f} h"
            if ot.tp1_hit:                                        # expiry must never erase a TP1 win
                self._close(ot, SetupState.TP1_HIT, last, now,
                            f"Closed after {hrs}: TP1 kept, TP2 not reached.", "expired")
            else:
                self._close(ot, SetupState.INVALIDATED, last, now,
                            f"Expired after {hrs} without reaching TP or SL.", "expired")

    def _day_guard(self, mode: str, at_ts: int) -> str | None:
        """Drawdown guard: pause new entries for the rest of the UTC day after −daily_loss_pause_r or
        max_consec_losses straight stop-outs in this mode. Open trades are unaffected."""
        p = self.p
        if p.daily_loss_pause_r <= 0 and p.max_consec_losses <= 0:
            return None
        day = at_ts // 86400
        rs: list[float] = []
        for t in reversed(self.closed_trades):
            if t.closed_at is None or t.closed_at > at_ts or t.mode != mode:
                continue
            if t.closed_at // 86400 != day:
                break
            rs.append(trade_r(t))
        if not rs:
            return None
        total = sum(rs)
        streak = next((i for i, r in enumerate(rs) if r >= 0), len(rs))   # rs is newest first
        if p.daily_loss_pause_r > 0 and total <= -p.daily_loss_pause_r:
            return f"Daily loss guard: {total:.1f}R today (limit −{p.daily_loss_pause_r:g}R). No new entries until tomorrow (UTC)."
        if p.max_consec_losses > 0 and streak >= p.max_consec_losses:
            return f"Daily loss guard: {streak} losses in a row today. No new entries until tomorrow (UTC)."
        return None

    def _close(self, ot: OpenTrade, status: SetupState, price: float, ts: int, note: str,
               reason: str | None = None) -> None:
        ot.status, ot.exit_price, ot.closed_at, ot.note, ot.exit_reason = status, price, ts, note, reason
        self.closed_trades.append(ot)

    def _display_zones(self, cfg: ModeConfig, zones_by_tf: dict[TF, list[Zone]], price: float,
                       atr: float, keep: tuple[Zone | None, ...] = ()) -> list[Zone]:
        """Strongest zones near price per TF, always including the zones the setup uses."""
        rng = self.p.display_range_atr * atr
        out: list[Zone] = []
        for tf in ZONE_TFS:                                  # chart: 30m, 1h, 4h, daily, weekly in every mode
            live = [z for z in zones_by_tf.get(tf, []) if z.state is not ZoneState.RETIRED]
            near = [z for z in live if (z.bottom - rng) <= price <= (z.top + rng)]
            near.sort(key=lambda z: z.strength, reverse=True)
            pick = near[: self.p.display_per_tf]
            # always show the nearest zone below price (support) and above price (resistance), even if forming
            below = max((z for z in live if z.top < price), key=lambda z: z.top, default=None)
            above = min((z for z in live if z.bottom > price), key=lambda z: z.bottom, default=None)
            for z in (below, above):
                if z is not None and z not in pick:
                    pick.append(z)
            out.extend(z for z in pick if z.id not in {o.id for o in out})
        ids = {z.id for z in out}
        for z in keep:                       # setup zones always shown, each exactly once
            if z is not None and z.id not in ids and not z.id.startswith("neck-"):
                out.append(z)
                ids.add(z.id)
        return sorted(one_per_area(out, keep), key=lambda z: z.mid)


# which timeframe's zone is drawn when zones from several TFs overlap: the 1h zone first (5m/15m use it and
# the break rule is a 1h close), then the higher the TF the stronger, 30m last
AREA_PRIORITY = {TF.H1: 0, TF.W1: 1, TF.D1: 2, TF.H4: 3, TF.M30: 4}


def one_per_area(zones: list[Zone], first: tuple[Zone | None, ...] = ()) -> list[Zone]:
    """ONE zone per price area on the chart (v5.14): overlapping zones from different timeframes are never
    stacked. The zones the setup uses win, then AREA_PRIORITY, then the zone that formed first."""
    lead = {z.id for z in first if z is not None}
    order = sorted(zones, key=lambda z: (z.id not in lead, AREA_PRIORITY.get(z.tf, 9),
                                       z.touches[-1].ts if z.touches else 0))
    kept: list[Zone] = []
    for z in order:
        if all(min(z.top, k.top) <= max(z.bottom, k.bottom) for k in kept):
            kept.append(z)
    return kept


def touch_number(zone: Zone, at_ts: int) -> int:
    """Which touch of `zone` a reaction starting at `at_ts` is: completed touches whose zone-TF bar
    closed before the reaction began, plus this one. Exact across timeframes (a 15m reaction at a 4H zone)."""
    return sum(1 for t in zone.touches if t.ts + zone.tf.seconds <= at_ts) + 1


def trade_r(t: OpenTrade) -> float:
    """Result of a closed trade in R, using the backtest's convention (TP1 hit = TP1 counted)."""
    p = t.cand.plan
    if p is None:
        return 0.0
    if t.status is SetupState.TP2_HIT:
        return p.rr_tp2
    if t.status is SetupState.TP1_HIT:
        return p.rr_tp1
    if t.status is SetupState.STOPPED:
        return -1.0
    risk = abs(p.entry - p.sl) or 1e-9
    sign = 1 if p.side is Side.BUY else -1
    return sign * ((t.exit_price or p.entry) - p.entry) / risk


def _low_liquidity(ts: int, p: EngineParams) -> bool:
    """22:00–02:00 UTC by default (window may wrap midnight). Equal start/end = off."""
    a, b = p.low_liq_start_utc, p.low_liq_end_utc
    if a == b:
        return False
    h = (ts // 3600) % 24
    return a <= h < b if a < b else (h >= a or h < b)


def _htf_pin(cross: list[Candle], cross_tf: TF, zone: Zone, side: Side, exec_close_ts: int,
             atr: float, p: EngineParams) -> bool:
    """A closed cross-TF candle (closing by the execution close, within rejection_max_gap bars) is itself a
    rejection candle at the same zone in the same direction. Boost only, never a gate."""
    pad = p.zone_touch_pad_atr * atr
    done = [c for c in cross if c.ts + cross_tf.seconds <= exec_close_ts][-p.rejection_max_gap:]
    return any(rejection_wick(c, zone, side, pad, p) is not None for c in done)


def _outcome(plan: TradePlan, candles: list[Candle], trig_idx: int, zone: Zone | None = None) -> SetupState:
    """Walk bars after the execution candle. Stop is checked first within a bar (conservative).
    Before TP1, a candle CLOSING back inside the zone invalidates the signal (E8 lenient rule)."""
    tp1_hit = False
    for c in candles[trig_idx + 1:]:
        if plan.side is Side.BUY:
            if c.l <= plan.sl:
                return SetupState.TP1_HIT if tp1_hit else SetupState.STOPPED
            if c.h >= plan.tp2:
                return SetupState.TP2_HIT
            if c.h >= plan.tp1:
                tp1_hit = True
        else:
            if c.h >= plan.sl:
                return SetupState.TP1_HIT if tp1_hit else SetupState.STOPPED
            if c.l <= plan.tp2:
                return SetupState.TP2_HIT
            if c.l <= plan.tp1:
                tp1_hit = True
        if not tp1_hit and zone is not None and closed_back_inside(c, zone, plan.side):
            return SetupState.INVALIDATED
    return SetupState.TP1_HIT if tp1_hit else SetupState.ACTIVE


def _m5_hns_before(ta: TFAnalysis, trigger: Trigger, side: Side, p: EngineParams) -> Pattern | None:
    """P6: a bearish head & shoulders on M5 whose right shoulder formed by the trigger candle (no look-ahead).
    A FORMING one counts on purpose: the rule is a -10 confidence penalty for a pattern that is dangerous
    while it forms, not a gate (the hard block stays off by default — it removed winners in the 12-month test)."""
    if side is not Side.BUY or not p.m5_hns_blocks_buy:
        return None
    upto = trigger.candle.ts
    for pt in detect_patterns(ta.candles[:trigger.idx + 1], TF.M5, [v for v in ta.structure.pivots
                                                                    if v.ts <= upto], ta.atr, [], p):
        if pt.type == "HEAD_SHOULDERS":
            return pt
    return None


def _x_at_trigger(analyses: dict, mode_tfs: list, side: Side, trigger: Trigger, p: EngineParams) -> XSetup | None:
    """E11: an X setup on one of the mode's TFs that broke out in this direction and was retested at the
    X level shortly before (or on) the trigger candle."""
    for tf in mode_tfs:
        a = analyses.get(tf)
        if tf.value not in p.x_tfs or a is None or not a.structure.pivots:
            continue
        upto = max((i for i, c in enumerate(a.candles) if c.ts <= trigger.candle.ts), default=-1)
        if upto < 0:
            continue
        atrs = a.atrs
        for x in reversed(detect_x(a.candles, tf, a.structure.pivots, atrs, p, upto)):
            if x.side is side and x.state == "RETEST" and 0 <= upto - x.retest_idx <= p.x_confirm_bars:
                return x
    return None


def _rules_for(c: _Candidate) -> list[str]:
    if c.zone.id.startswith("neck-"):
        r = ["E13"] if c.trigger is None else []
        if c.pattern is not None:
            r.append({"DOUBLE_TOP": "P1", "DOUBLE_BOTTOM": "P2", "HEAD_SHOULDERS": "P3",
                      "INV_HEAD_SHOULDERS": "P4"}[c.pattern.type])
        if c.trigger is not None:
            r += ["C8", "E13"]
        if c.plan is not None:
            r += ["R1", "R2", "R3", "R4", "R5"]
        return r
    r = ["Z1" if len(c.zone.touches) >= 3 else "Z14", "Z2"]
    if c.zone.nest_depth > 1:
        r.append("Z6")
    if c.zone.state is ZoneState.RETESTED or c.zone.state is ZoneState.BROKEN:
        r += ["Z9", "Z10"]
    if c.zone.flipped:
        r.append("Z7")
    r.append("E4")
    if c.trigger is not None and c.trigger.kind == "NECKLINE_RETEST":
        r += ["C8", "E13"]
    elif c.trigger is not None:
        r += ["C8", {"ENGULFING": "E1", "FULL_CANDLE": "E14"}.get(c.trigger.kind, "E7"), "E8"]
    elif c.state is SetupState.REJECTION_SEEN:
        r += ["C8", "E2"]
    if c.pattern is not None:
        r.append({"DOUBLE_TOP": "P1", "DOUBLE_BOTTOM": "P2", "HEAD_SHOULDERS": "P3",
                  "INV_HEAD_SHOULDERS": "P4"}[c.pattern.type])
        if c.pattern.at_zone:
            r.append("P5")
    if c.plan is not None:
        r += ["R1", "R2", "R3", "R4", "R5"]
    if c.comps.get("round"):
        r.append("Z17")
    if c.comps.get("sd_base"):
        r.append("Z18")
    if c.comps.get("htf_combo"):
        r.append("Z19")
    if c.comps.get("hack"):
        r.append("E10")
    if c.comps.get("xset"):
        r.append("E11")
    if c.comps.get("htf_pin"):
        r.append("E12")
    if c.comps.get("low_liq"):
        r.append("G1")
    if (c.reject and "(P6)" in c.reject) or c.comps.get("m5_hns"):
        r.append("P6")
    return r
