"""Zone + candle confirmation signals (v5.19). PAPER / display only.

A signal needs TWO things: (1) price at a level: a live 3-touch zone OR one of the user's marked levels, and (2) a
CLOSED candle that confirms from it. Nothing here is new risk logic:
  * the confirming candle is judged PIN-FIRST (candle_direction): a buying/selling pin's rejection decides the
    direction even against the close; full-body candles go with their body; otherwise the plain close decides.
    The candle must have touched the level. (User-approved 2026-11-20; replaces the 70/30 + $0.50 + 60% checks here.)
  * entry / SL / TP1 / TP2 / RR come from risk.build_plan  (SL $10 floor, > $17 = no setup, TP1 = next opposing
    zone, TP2 = the one after, RR >= 2 else no signal).
Longer timeframe = stronger: 1h > 30m > 15m > 5m, and a confirmation on any of them counts. One signal per UTC day
is the one that counts toward the 1 trade/day rule; later ones are listed but flagged `counts: false`.

v5.20 (display only, no rule changed):
  * EVERY confirmed candle is listed. When the locked risk rules refuse the trade (RR < 2 to the next opposing zone,
    stop > $17) the confirmation is still shown with `tradeable: false` and `blocked` = the exact build_plan reason;
    its entry/SL/TP numbers are what the plan WOULD be (display only, never a trade, never counts).
  * Window = the current UTC day + the previous UTC day (24-48 h), so yesterday's signals stay visible all day.
  * `counts` (1 trade per UTC day) is decided over the WHOLE UTC day, and only a tradeable signal can count.

v5.21 (user instruction 2026-11-21): REJECTION CANDLES ONLY. A signal is a closed 5m/15m/30m/1h PIN at a level
(buying pin -> BUY, selling pin -> SELL, thresholds unchanged). Full-body / plain-close candles are no longer
signals. Pins on the same level, same side, inside the same UTC hour are ONE signal: the highest timeframe wins,
then the earliest close.

v5.23.2 (user-approved 2026-11-21): (1) close-side gate is BANDS ONLY — pin-first stands on marked levels again.
(2) True momentum candles (body >= 70%) now signal in scan as well as the live ladder; plain closes stay
rejection-only in scan. Risk rules unchanged (SL $10-17, RR >= 2, 1 trade/day).
"""
from __future__ import annotations

import math

import logging
from dataclasses import replace

from .candle_score import score
from .entities import Candle, Pattern, Side, TF, Trigger, Zone, ZoneRole, ZoneState
from .params import DEFAULT_PARAMS, EngineParams
from .risk import build_plan

SCAN_TFS: tuple[TF, ...] = (TF.H1, TF.M30, TF.M15, TF.M5)
TF_STRENGTH = {TF.H1: 4, TF.M30: 3, TF.M15: 2, TF.M5: 1}
LOOKBACK_S = 24 * 3600                      # minimum on-screen history; see window_start (today + yesterday, UTC)

log = logging.getLogger("level_signals")


def window_start(now: int) -> int:
    """Start of the display window: 00:00 UTC of the PREVIOUS UTC day (so 24-48 h of signals are on screen)."""
    return (now // 86400) * 86400 - 86400


from .pin import PIN_BODY, PIN_WICK, PIN_WICK_X                              # the ONE canonical pin (v5.25.7 F4), shared with the mode engine
MOMENTUM_BODY = 0.70                                                          # user-approved momentum body (unchanged)
REJECTION_ONLY = True                       # v5.21: only pins (REJECTION_CLOSE) are signals in scan…
# v5.23.2: …EXCEPT true momentum (body >= 70%), which now signals in BOTH scan and live ladder under
# the same gates (closed candle, close-side for bands, pin-first for marked, SL $10-17, RR >= 2, 1/day).
# Plain closes beyond a level (small body, also labelled FULL_CANDLE) stay blocked in scan, as v5.21 intended.


def candle_direction(c: Candle, zone: Zone) -> tuple[Side, str] | None:
    """PIN-FIRST direction of a closed candle at a level (the pin's rejection wins over the plain close):
    buying pin  = lower wick >= 50% of range, >= 2x upper wick, body <= 35%  -> BUY
    selling pin = upper wick >= 50% of range, >= 2x lower wick, body <= 35%  -> SELL
    momentum    = body >= 70% of range                                       -> body direction
    otherwise   = plain close (above the zone -> BUY, below -> SELL; inside = no signal).
    v5.23 (v12/v15 close-outside rule, band zones only): a pin/momentum candle that closes INSIDE a real
    zone band is a false consideration, no signal — BUY needs a close above the band top, SELL a close
    below the band bottom. Marked levels are zero-width lines, so the user-approved pin-first rule stands
    there unchanged (a pin's rejection decides even if the close is a fraction past the line).
    v5.23.2 restores that marked-level pin-first behaviour after v5.23.1 wrongly applied the close-side
    gate to marked lines too."""
    rng = c.h - c.l
    if rng <= 0:
        return None
    band = zone.top > zone.bottom
    above = c.c >= zone.top if band else c.c > zone.top           # F6: inclusive at a band edge; a zero-width marked line stays strict
    below = c.c <= zone.bottom if band else c.c < zone.bottom
    body = abs(c.c - c.o) / rng
    up = (c.h - c.body_top) / rng
    lo = (c.body_bottom - c.l) / rng
    if lo >= PIN_WICK and lo >= PIN_WICK_X * up and body <= PIN_BODY:
        d: tuple[Side, str] = (Side.BUY, "REJECTION_CLOSE")
    elif up >= PIN_WICK and up >= PIN_WICK_X * lo and body <= PIN_BODY:
        d = (Side.SELL, "REJECTION_CLOSE")
    elif body >= MOMENTUM_BODY and c.c != c.o:
        d = ((Side.BUY if c.c > c.o else Side.SELL), "FULL_CANDLE")
    elif above:
        d = (Side.BUY, "FULL_CANDLE")
    elif below:
        d = (Side.SELL, "FULL_CANDLE")
    else:
        return None
    # v5.23.2: the close-side gate applies to BAND zones only (top > bottom). Marked levels are
    # zero-width lines (top == bottom), so pin-first stands there: a selling pin signals SELL even
    # if it closes a fraction above the line, a buying pin BUY even if it closes below it.
    # v5.25.7 (REVIEW F6, approved): on a band the edge is INCLUSIVE: a close exactly at the band top counts as at/above it
    # (BUY) and a close exactly at the band bottom as at/below it (SELL). Inside the band (strictly between) is still no signal.
    if band:
        if d[0] is Side.BUY and not above:
            return None
        if d[0] is Side.SELL and not below:
            return None
        # v5.25.7 (REVIEW F8, approved): OPEN-SIDE rule, band zones only, for pins and plain closes (momentum is exempt, see below). A BUY at a support band must OPEN at/above the band top, a SELL at a
        # resistance band at/below the band bottom (inclusive at the edge, like F6). A candle that opens on the wrong side (e.g. opened below
        # the support and rallied through it) is a break, not a bounce: no signal even if its close is outside the band. Marked levels
        # (zero-width, and the channel trendline zones built on them) are untouched.
        # Momentum exception (approved): a true momentum candle (FULL_CANDLE, body >= 70%) is exempt and confirms on the close-outside rule alone.
        if not (d[1] == "FULL_CANDLE" and _is_momentum(c)):
            if d[0] is Side.BUY and c.o < zone.top:
                return None
            if d[0] is Side.SELL and c.o > zone.bottom:
                return None
    return d


def _is_momentum(c: Candle) -> bool:
    """True momentum candle: body >= 70% of range (MOMENTUM_BODY). Distinguishes a real full-body
    breakdown/rally from a plain close beyond a level (small body, also labelled FULL_CANDLE)."""
    rng = c.h - c.l
    return rng > 0 and c.c != c.o and abs(c.c - c.o) / rng >= MOMENTUM_BODY


def _only_closed(cs: list[Candle], tf: TF, now: int) -> list[Candle]:
    """Guard: drop any candle that has not closed at `now` (the engine already passes closed candles only)."""
    k = len(cs)
    while k and cs[k - 1].ts + tf.seconds > now:
        k -= 1
    return cs if k == len(cs) else cs[:k]


def pin_first_triggers(candles: list[Candle], tf: TF, zone: Zone, side: Side, atr: float,
                       lookback: int, p: EngineParams = DEFAULT_PARAMS) -> list[Trigger]:
    """A CLOSED candle that touched the level (range reaches the zone within the touch pad) whose pin-first
    direction (candle_direction) equals `side`. SL anchors on the candle's own wick extreme (build_plan)."""
    n = len(candles)
    pad = p.zone_touch_pad_atr * atr
    out: list[Trigger] = []
    for i in range(max(1, n - lookback), n):
        c = candles[i]
        if not (c.l <= zone.top + pad and c.h >= zone.bottom - pad):
            continue
        d = candle_direction(c, zone)
        if d is None or d[0] is not side:
            continue
        out.append(Trigger(d[1], tf, side, c, i, score(c, p), 0.6, rejection=c, rejection_idx=i))
    return out


def load_marked(path: str) -> list[dict]:
    """The user's marked levels (marked_levels.json), read-only. Missing file = no levels; a malformed file is
    logged (it used to silently delete every marked level) and also yields no levels."""
    import json
    from pathlib import Path
    p = Path(path)
    if not p.is_absolute():
        p = Path(__file__).resolve().parents[2] / p
    try:
        rows = json.loads(p.read_text())
    except OSError as e:
        log.warning("marked levels unreadable (%s): no marked levels", e)
        return []
    except ValueError as e:
        log.warning("marked levels malformed JSON (%s): no marked levels", e)
        return []
    if not isinstance(rows, list):
        log.warning("marked levels malformed (not a list): no marked levels")
        return []
    def usable(r) -> bool:                      # a non-numeric price used to raise inside every engine pass
        try:
            return math.isfinite(float(r["price"]))
        except (KeyError, TypeError, ValueError):
            return False
    out = [r for r in rows if isinstance(r, dict) and usable(r)]
    if len(out) != len(rows):
        log.warning("marked levels: %d of %d rows dropped (not a dict with a numeric price)", len(rows) - len(out), len(rows))
    return out


def marked_zone(price: float, tf: TF = TF.H1) -> Zone:
    """A marked level treated as a zero-width zone (top == bottom). Never stored or drawn as a zone."""
    return Zone(id=f"marked-{price:.3f}", tf=tf, top=price, bottom=price, state=ZoneState.VALID, touches=[],
                pokes=0, breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.IN_ZONE)


def _rank(s: dict) -> tuple:
    """Dedup order inside one (level, side, UTC hour): a tradeable setup beats a sub-2:1 / no-trade one, then the
    higher timeframe, then the earliest close (v5.24.1: a valid M15 RR 2.07 is no longer hidden behind an H1 extra)."""
    return (-int(bool(s.get("tradeable"))), -float(s.get("strength", 0.0)), s.get("close_ts"))


CLAMP_SHADOW_NOTE = "Stop clamped to ${cap:.0f} (the wick needed ${need:.2f}): shadow only, never COUNTS (strict)"


def clamp_shadow_note(plan, p: EngineParams) -> str | None:
    """v5.25.4 Option A, ONE definition for the scan and the live ladder: a stop that was clamped to the cap (the wick needed
    more than `sl_max_usd`) is shadow only, never COUNTS. Returns the badge text, or None when the stop was not clamped over the cap."""
    if plan is None or plan.sl_structural_usd is None or plan.sl_structural_usd <= p.sl_max_usd + 1e-9:
        return None
    return CLAMP_SHADOW_NOTE.format(cap=p.sl_max_usd, need=plan.sl_structural_usd)

# ---- v5.25.4 scan -> ingest gate -------------------------------------------------------------------------------------------
# A scan signal is judged ONCE, when the paper book first sees it. Signals that fired while the server was down (restart
# replay) or inside a high-impact news window are tracked in the SHADOW book (never COUNTS, never dropped).
# Staleness = age of the signal's candle CLOSE at first sight. v15 limits: 5m 1 h, 15m 3 h. M30 / H1 have no v15 value; they
# follow the same "12 closed bars" rule (6 h / 12 h); the user confirmed all four limits (v5.25.4).
STALE_AFTER_S: dict[str, int] = {"M1": 720, "M5": 3600, "M15": 3 * 3600, "M30": 6 * 3600, "H1": 12 * 3600}
NEWS_EMBARGO_S = 1800                 # +-30 min around a HIGH-impact USD event (CPI / NFP / FOMC), same as news_block_window_min


def stale_reason(sig: dict, now: float) -> str | None:
    limit = STALE_AFTER_S.get(str(sig.get("tf")))
    close_ts = sig.get("close_ts")
    if limit is None or close_ts is None or now - close_ts <= limit:
        return None
    return f"stale: candle closed {(now - close_ts) / 3600:.1f} h ago (limit {limit / 3600:g} h for {sig.get('tf')})"


def embargo_reason(sig: dict, events: list, block_s: int = NEWS_EMBARGO_S) -> str | None:
    """`events` = [(unix_ts, impact)]. Judged on the entry time (the candle close), like the engine's own news block."""
    close_ts = sig.get("close_ts")
    if close_ts is None:
        return None
    for ts, impact in events or ():
        if str(impact).upper() == "HIGH" and abs(close_ts - ts) <= block_s:
            return f"news embargo: high-impact event at {ts} (+-{block_s // 60} min)"
    return None


def gate_for_ingest(signals: list[dict], now: float, events: list | None = None, block_s: int = NEWS_EMBARGO_S) -> list[dict]:
    """Copies of the scan signals ready for `PaperTracker.ingest`. A tradeable signal that is stale or inside a news embargo
    gets counts=False (tradeable stays True, so the tracker files it in the SHADOW book with `gate` saying why). A tradeable
    signal that passes is offered as COUNTS: the tracker's own cap (ledger-aware, 1/UTC day) decides which one takes the slot.
    Sub-2:1 / clamped / no-trade signals are untouched (they were never COUNTS)."""
    out = []
    for s in signals:
        if not s.get("tradeable"):
            out.append(s)
            continue
        why = stale_reason(s, now) or embargo_reason(s, events or [], block_s)
        if s.get("shadow_only"):         # v5.25.4 sweep signals: SHADOW ONLY, the gate may annotate them but never offers COUNTS
            warn = f"{s['rr_warning']} · {why}" if why and s.get("rr_warning") else (why or s.get("rr_warning"))
            out.append({**s, "counts": False, **({"gate": why, "rr_warning": warn} if why else {})})
            continue
        if why:   # the reason rides in `gate` AND in rr_warning, which the ledger / shadow audit already persist and show
            warn = f"{s['rr_warning']} · {why}" if s.get("rr_warning") else why
            out.append({**s, "counts": False, "gate": why, "rr_warning": warn})
        else:
            out.append({**s, "counts": True})
    return out


# ---- v5.25.6 pattern-conflict gate -------------------------------------------------------------------------------------------
# A CONFIRMED opposing chart pattern (Double Top / Head & Shoulders against a BUY, Double Bottom / Inverse H&S against a SELL) on
# a timeframe >= the signal's, with its neckline within $30 of the signal's zone band, turns the signal into a SHADOW / extra row
# (counts=False, tracked in the ledger with the note) and takes it off the live card as a BUY/SELL. Zones, risk and RR rules are not
# touched; this only demotes, it never creates or promotes a signal.
PATTERN_NECK_BAND_USD = 30.0
_PATTERN_NAME = {"DOUBLE_TOP": "Double Top", "DOUBLE_BOTTOM": "Double Bottom", "HEAD_SHOULDERS": "Head & Shoulders",
                 "INV_HEAD_SHOULDERS": "Inverse Head & Shoulders"}


def pattern_conflict_find(side: str, sig_tf: str, zone_top: float, zone_bottom: float,
                          patterns: list[Pattern] | None) -> Pattern | None:
    """The CONFIRMED opposing pattern that gates this signal (highest timeframe, then nearest neckline), or None."""
    if not patterns:
        return None
    try:
        sig_s = TF(sig_tf).seconds
    except ValueError:
        return None
    best: tuple[float, Pattern] | None = None
    for pt in patterns:
        if pt.status != "CONFIRMED" or pt.type not in _PATTERN_NAME or pt.direction.value == side:
            continue                                            # only a CONFIRMED pattern that points the OTHER way
        if pt.tf.seconds < sig_s:
            continue                                            # pattern timeframe >= signal timeframe
        gap = 0.0 if zone_bottom <= pt.neckline <= zone_top else min(abs(pt.neckline - zone_top), abs(pt.neckline - zone_bottom))
        if gap <= PATTERN_NECK_BAND_USD and (best is None or (pt.tf.seconds, -gap) > (best[1].tf.seconds, -best[0])):
            best = (gap, pt)                                    # the highest-timeframe, then nearest, conflicting pattern
    return best[1] if best else None


def pattern_conflict_note(side: str, sig_tf: str, zone_top: float, zone_bottom: float,
                          patterns: list[Pattern] | None) -> str | None:
    """"pattern conflict: Double Top H1 confirmed, neckline 3,620.56" or None. `side` is the signal's side (BUY / SELL)."""
    pt = pattern_conflict_find(side, sig_tf, zone_top, zone_bottom, patterns)
    return None if pt is None else f"pattern conflict: {_PATTERN_NAME[pt.type]} {pt.tf.value} confirmed, neckline {pt.neckline:,.2f}"


def _pattern_ref(pt: Pattern) -> dict:
    return {"type": pt.type, "tf": pt.tf.value, "neckline": round(pt.neckline, 2)}

def _join_note(old: str | None, note: str) -> str:
    return f"{old} · {note}" if old else note


def scan_level_signals(candles_by_tf: dict[TF, list[Candle]], atr_by_tf: dict[TF, float], zones: list[Zone],
                       marked: list[dict], now: int, p: EngineParams = DEFAULT_PARAMS,
                       patterns: list[Pattern] | None = None) -> list[dict]:
    """`candles_by_tf` holds CLOSED candles only. Returns signal dicts, newest first."""
    candles_by_tf = {tf: _only_closed(cs or [], tf, now) for tf, cs in candles_by_tf.items()}
    levels: list[tuple[Zone, str]] = [(z, "ZONE") for z in zones if z.state is not ZoneState.RETIRED and len(z.touches) >= 3]
    for m in marked:
        try:
            tf = TF(str(m.get("tf") or "H1"))
        except ValueError:
            log.warning("marked level %r has an unknown timeframe %r: treated as H1", m.get("price"), m.get("tf"))
            tf = TF.H1
        price = float(m.get("price", m.get("top", 0.0)))
        if price > 0:
            levels.append((marked_zone(price, tf), "MARKED"))
    targets = [z for z in zones if z.state is not ZoneState.RETIRED]       # TP = next opposing 3-touch zone

    # display-only copy of the params, used ONLY to show what a refused plan would look like. The real decision
    # (tradeable / blocked reason) always comes from build_plan with the locked params `p`.
    # p_show only runs when build_plan REFUSES under the level params: never with the defaults (warn + clamp), but it is
    # reachable with LEVEL_RR_GATE=strict or LEVEL_SL_OVER_CAP=skip, so it stays.
    p_show = replace(p, min_rr_tp1=0.0, sl_max_usd=1e9)
    p_lvl = _lvl_params(p)
    start = window_start(now)
    found: dict[tuple, dict] = {}
    for tf in SCAN_TFS:
        candles = candles_by_tf.get(tf) or []
        atr = atr_by_tf.get(tf, 0.0)
        if len(candles) < 5 or atr <= 0:
            continue
        window = int(max(now - start, LOOKBACK_S) // tf.seconds) + 2
        pw = replace(p, trigger_lookback_bars=window)
        for zone, source in levels:
            for side in (Side.BUY, Side.SELL):
                for trig in pin_first_triggers(candles, tf, zone, side, atr, window, pw):
                    c = trig.candle
                    if c.ts + tf.seconds < start:
                        continue
                    if REJECTION_ONLY and trig.kind != "REJECTION_CLOSE" and not _is_momentum(c):
                        continue
                    plan, why = build_plan(side, trig, zone, targets, atr, p=p_lvl)
                    tradeable = plan is not None and plan.rr_warning is None   # only RR>=min can take COUNTS
                    if plan is not None and plan.rr_warning:
                        why = plan.rr_warning
                    # v5.25.4 Option A (strict COUNTS): a stop that had to be CLAMPED to the $17 cap (the wick needed more) is
                    # never a COUNTS trade, whatever its structural RR: no COUNTS trade carries a stop inside its own rejection wick.
                    # The clamp note is JOINED to an RR failure instead of hiding it (a sub-2:1 AND clamped row names both reasons).
                    clamp_note = clamp_shadow_note(plan, p)
                    clamp_shadow = clamp_note is not None
                    if clamp_shadow:
                        tradeable, why = False, _join_note(why, clamp_note) if why else clamp_note
                    if plan is None:
                        plan, _ = build_plan(side, trig, zone, targets, atr, p=p_show)
                        if plan is None:
                            continue
                    key = (tf, c.ts, side)
                    dist = abs((c.l if side is Side.BUY else c.h) - (zone.top if side is Side.BUY else zone.bottom))
                    sig = {
                        "id": f"{side.value}-{tf.value}-{c.ts}", "side": side.value, "source": source,
                        "zone_id": zone.id, "zone_top": round(zone.top, 3), "zone_bottom": round(zone.bottom, 3),
                        "zone_tf": zone.tf.value, "tf": tf.value, "ts": c.ts, "close_ts": c.ts + tf.seconds,
                        "o": c.o, "h": c.h, "l": c.l, "c": c.c, "kind": trig.kind, "strength": TF_STRENGTH[tf],
                        "entry": plan.entry, "sl": plan.sl, "tp1": plan.tp1, "tp2": plan.tp2,
                        "rr1": plan.rr_tp1, "rr2": plan.rr_tp2, "note": plan.sl_note, "counts": False,
                        "tradeable": tradeable, "blocked": None if tradeable else why, "_d": (not tradeable, dist),
                        "trigger_type": trigger_type(trig.kind, source), **risk_meta(plan, side.value),
                    }
                    if not tradeable and plan.rr_warning is None and not clamp_shadow:
                        sig["class"] = "no_trade"
                        sig["extra"] = False
                    if clamp_shadow:                                        # shadow book, with the badge saying why
                        sig.update({"extra": True, "rr_warning": why, "class": "extra"})
                    if key not in found or sig["_d"] < found[key]["_d"]:     # one level per candle: a tradeable one
                        found[key] = sig                                    # first, then the one it tagged closest
    # one signal per level + side + UTC hour: the highest-timeframe pin, then the earliest close (v5.21)
    best: dict[tuple, dict] = {}
    for s in found.values():
        g = (s["zone_id"], s["side"], s["ts"] // 3600)
        b = best.get(g)
        if b is None or _rank(s) < _rank(b):
            best[g] = s
    out = sorted(best.values(), key=lambda s: (s["close_ts"], s["strength"]))
    per_day: dict[int, int] = {}
    cap = p.max_trades_per_day            # default 1 trade per UTC day (0 = no cap): the first TRADEABLE ones count
    for s in out:
        day = s["close_ts"] // 86400
        if s.get("class") != "no_trade":                       # v5.25.6: opposing CONFIRMED pattern -> shadow, never COUNTS
            pt_c = pattern_conflict_find(s["side"], s["tf"], s["zone_top"], s["zone_bottom"], patterns)
            if pt_c:
                why_p = pattern_conflict_note(s["side"], s["tf"], s["zone_top"], s["zone_bottom"], [pt_c])
                s.update({"tradeable": False, "blocked": why_p, "extra": True, "class": "extra", "shadow_only": True,
                          "pattern_conflict": why_p, "pattern_ref": _pattern_ref(pt_c),
                          "rr_warning": _join_note(s.get("rr_warning"), why_p)})
        # A stale confirmation never takes TODAY's slot here either: gate_for_ingest demotes it to shadow at ingest,
        # so the scan must not offer the slot to it (the live card reads these counts for its cap accounting).
        # Yesterday's rows keep their counts (the ledger already decided them at ingest time).
        stale = stale_reason(s, now) if day == now // 86400 else None
        s["counts"] = s["tradeable"] and stale is None and (cap <= 0 or per_day.get(day, 0) < cap)
        s["daily_cap"] = cap
        if s["counts"]:
            per_day[day] = per_day.get(day, 0) + 1
        s.pop("_d", None)
    return list(reversed(out))


# ---------------------------------------------------------------------------------------------------- v5.22 LIVE
# User instruction 2026-11-21: show only the LIVE signal at the area price is visiting, read as a ladder:
#   5m closes with a pin or a clean close beyond the area -> signal. If not, wait for the 15m close, then 30m, then 1h.
#   Higher timeframes that agree (above all with a PIN) raise the confidence; an opposite higher-TF pin lowers it
#   (and can flip the direction: longer timeframe = stronger). Risk numbers still come from the locked build_plan.
LADDER_TFS: tuple[TF, ...] = (TF.M5, TF.M15, TF.M30, TF.H1)
TOUCH_GAP_S = 3600            # touches less than 1 h apart = one visit to the area
WAIT_HOLD_S = 3600            # an unconfirmed visit stays live 1 h after the last touch (time for the 1h candle)
CONFIRMED_HOLD_S = 4 * 3600   # a confirmed signal stays live until SL / TP1 is hit, at most 4 h after it confirmed
VISIT_MAX_S = 6 * 3600        # a visit never reaches back more than 6 h
CONF_BASE = {TF.M5: 40, TF.M15: 50, TF.M30: 60, TF.H1: 70}
CONF_PIN_BONUS, CONF_AGREE_PIN, CONF_AGREE_CLOSE, CONF_OPP_PIN, CONF_OPP_CLOSE = 10, 15, 8, -25, -10
TF_LABEL = {TF.M5: "5m", TF.M15: "15m", TF.M30: "30m", TF.H1: "1h"}


def _lvl_params(p: EngineParams) -> EngineParams:
    """Level / pin-candle signals: sub-2:1 -> plan + RR badge (`extra`), stop over the cap -> clamped to the cap."""
    return replace(p, rr_gate=p.level_rr_gate, sl_over_cap=p.level_sl_over_cap)


def trigger_type(kind: str, source: str) -> str:
    """Pin-Candle (wick rejection) / Zone (close or momentum at a zone or marked level)."""
    return "Pin-Candle" if kind == "REJECTION_CLOSE" else "Zone"


def risk_meta(plan, side: str) -> dict:
    risk = round(abs(plan.entry - plan.sl), 2)
    return {"risk_usd": risk, "sl_structural_usd": plan.sl_structural_usd, "sl_clamped": plan.sl_clamped,
            "rr_structural": plan.rr_structural, "rr_warning": plan.rr_warning, "extra": plan.rr_warning is not None,
            "class": "extra" if plan.rr_warning else "counts"}


def conf_label(score: int) -> str:
    return "HIGH" if score >= 75 else "MEDIUM" if score >= 50 else "LOW"


def level_areas(zones: list[Zone], marked: list[dict]) -> list[tuple[Zone, list[tuple[Zone, str]]]]:
    """Live 3-touch zones + marked levels; levels that overlap (or sit within $1) are ONE area."""
    levels: list[tuple[Zone, str]] = [(z, "ZONE") for z in zones if z.state is not ZoneState.RETIRED and len(z.touches) >= 3]
    for m in marked:
        try:
            tf = TF(str(m.get("tf") or "H1"))
        except ValueError:
            log.warning("marked level %r has an unknown timeframe %r: treated as H1", m.get("price"), m.get("tf"))
            tf = TF.H1
        price = float(m.get("price", m.get("top", 0.0)))
        if price > 0:
            levels.append((marked_zone(price, tf), "MARKED"))
    levels.sort(key=lambda zs: zs[0].bottom)
    groups: list[list[tuple[Zone, str]]] = []
    for zs in levels:
        if groups and zs[0].bottom <= max(z.top for z, _ in groups[-1]) + 1.0:
            groups[-1].append(zs)
        else:
            groups.append([zs])
    out = []
    for g in groups:
        bottom, top = min(z.bottom for z, _ in g), max(z.top for z, _ in g)
        lead = max(g, key=lambda zs: zs[0].tf.seconds)[0]
        area = Zone(id=f"area-{bottom:.2f}-{top:.2f}", tf=lead.tf, top=top, bottom=bottom, state=ZoneState.VALID,
                    touches=[], pokes=0, breaks=0, first_touch_ts=0, last_touch_idx=0, role=ZoneRole.IN_ZONE)
        out.append((area, g))
    return out


def _touches(c: Candle, z: Zone, pad: float) -> bool:
    return c.l <= z.top + pad and c.h >= z.bottom - pad


def _confirming_member(members: list[tuple[Zone, str]], c: Candle, side: Side) -> Zone | None:
    """The MEMBER zone a confirmation candle actually confirmed from (the merged area band can be far wider than it).
    The nearest member band the candle closed outside of and whose pin-first read agrees with `side` (BUY: the highest
    top at/below the close; SELL: the lowest bottom at/above it). None when no member qualifies: the caller falls
    back to the merged area band."""
    best: Zone | None = None
    for z, _ in members:
        d = candle_direction(c, z)
        if d is None or d[0] is not side:
            continue
        if side is Side.BUY and (best is None or z.top > best.top):
            best = z
        elif side is Side.SELL and (best is None or z.bottom < best.bottom):
            best = z
    return best


def live_signals(candles_by_tf: dict[TF, list[Candle]], atr_by_tf: dict[TF, float], zones: list[Zone],
                 marked: list[dict], price: float, now: int, history: list[dict] | None = None,
                 p: EngineParams = DEFAULT_PARAMS, patterns: list[Pattern] | None = None) -> list[dict]:
    """The LIVE ladder reads for the areas price is visiting now (or confirmed within the hold time and not yet
    stopped / at TP1). `candles_by_tf` = CLOSED candles only. Confirmed first (highest confidence), then waiting."""
    candles_by_tf = {tf: _only_closed(cs or [], tf, now) for tf, cs in candles_by_tf.items()}
    base_tf = next((tf for tf in LADDER_TFS if len(candles_by_tf.get(tf) or []) >= 5 and atr_by_tf.get(tf, 0) > 0), None)
    if base_tf is None:
        return []
    base = candles_by_tf[base_tf]
    bsec = base_tf.seconds
    targets = [z for z in zones if z.state is not ZoneState.RETIRED]
    p_show = replace(p, min_rr_tp1=0.0, sl_max_usd=1e9)
    p_lvl = _lvl_params(p)
    horizon = now - WAIT_HOLD_S - CONFIRMED_HOLD_S - VISIT_MAX_S
    recent = [c for c in base if c.ts >= horizon]
    out: list[dict] = []
    for area, members in level_areas(zones, marked):
        pad = p.zone_touch_pad_atr * atr_by_tf[base_tf]
        at_now = area.bottom - pad <= price <= area.top + pad
        hits = [c.ts for c in recent if _touches(c, area, pad)]
        if not hits and not at_now:
            continue
        last_end = now if at_now else hits[-1] + bsec
        first = hits[-1] if hits else now
        for t in reversed(hits[:-1]):                                   # walk back through this visit's touches
            if first - (t + bsec) > TOUCH_GAP_S or last_end - t > VISIT_MAX_S:
                break
            first = t
        if not hits:
            first = now
        if now - last_end > WAIT_HOLD_S + CONFIRMED_HOLD_S:
            continue
        last_start = hits[-1] if hits else now
        # one ladder row per timeframe: the LATEST closed candle of that TF in this visit that touched the area
        rows, cand = [], {}
        for tf in LADDER_TFS:
            cs, atr = candles_by_tf.get(tf) or [], atr_by_tf.get(tf, 0.0)
            sec, tpad = tf.seconds, p.zone_touch_pad_atr * atr_by_tf.get(tf, 0.0)
            row = {"tf": tf.value, "status": "WAITING", "side": None, "kind": None, "ts": None,
                   "next_close": (last_start // sec + 1) * sec}
            pick = None
            for i in range(len(cs) - 1, -1, -1):
                c = cs[i]
                if c.ts + sec <= first:
                    break
                if c.ts >= last_end or not _touches(c, area, tpad):
                    continue
                # the direction is read off the MEMBER zones, not the merged area band: a pin off the H1 band
                # that closes inside a wider H4 band is a confirmation from the H1 band (F2). Members of one
                # area overlap, so a pin/momentum candle reads one side everywhere; mixed reads = no signal.
                ds = {d for z, _ in members if (d := candle_direction(c, z)) is not None}
                d = ds.pop() if len(ds) == 1 else None
                # v5.21 REJECTION_ONLY, same as the scan: a plain close beyond the area is NOT a confirmation
                # (only a pin or a true-momentum candle is). It stays the display row, never the trigger.
                if d is not None and d[1] != "REJECTION_CLOSE" and not _is_momentum(c):
                    d = None
                if pick is None:
                    pick = (i, c, d)
                if d is not None:
                    pick = (i, c, d)
                    break
            if pick is not None and atr > 0:
                i, c, d = pick
                rng = (c.h - c.l) or 1e-9
                row.update(upper_pct=round(100 * (c.h - c.body_top) / rng), lower_pct=round(100 * (c.body_bottom - c.l) / rng),
                           body_pct=round(100 * abs(c.c - c.o) / rng), o=c.o, h=c.h, l=c.l, c=c.c)
                rng = (c.h - c.l) or 1e-9
                row.update(upper_pct=round(100 * (c.h - c.body_top) / rng), body_pct=round(100 * abs(c.c - c.o) / rng),
                           lower_pct=round(100 * (c.body_bottom - c.l) / rng), close=c.c, green=c.c >= c.o)
                row.update(ts=c.ts, next_close=None, status="NONE" if d is None else
                           ("PIN" if d[1] == "REJECTION_CLOSE" else "CLOSE"),
                           side=None if d is None else d[0].value, kind=None if d is None else d[1])
                if d is not None:
                    cand[tf] = (i, c, d, atr)
            rows.append(row)
        best = None
        for side in (Side.BUY, Side.SELL):
            trig_tf = next((tf for tf in LADDER_TFS if tf in cand and cand[tf][2][0] is side), None)
            if trig_tf is None:
                continue
            sc = CONF_BASE[trig_tf] + (CONF_PIN_BONUS if cand[trig_tf][2][1] == "REJECTION_CLOSE" else 0)
            for tf, (_, _, d, _) in cand.items():
                if tf is trig_tf:
                    continue
                pin = d[1] == "REJECTION_CLOSE"
                sc += (CONF_AGREE_PIN if pin else CONF_AGREE_CLOSE) if d[0] is side else (CONF_OPP_PIN if pin else CONF_OPP_CLOSE)
            sc = max(0, min(100, sc))
            if best is None or sc > best[1]:
                best = (side, sc, trig_tf)
        conflict = len({d[0] for (_, _, d, _) in cand.values()}) > 1
        sig = {"id": f"live-{area.id}-{first}", "area_id": area.id, "zone_top": round(area.top, 3),
               "zone_bottom": round(area.bottom, 3), "zone_tf": area.tf.value,
               "members": [{"source": s, "tf": z.tf.value, "top": round(z.top, 3), "bottom": round(z.bottom, 3)}
                           for z, s in members],
               "source": "MARKED" if all(s == "MARKED" for _, s in members) else "ZONE",
               "first_touch_ts": first, "last_touch_ts": last_end, "at_zone_now": at_now, "ladder": rows,
               "conflict": conflict, "live": True}
        if best is None:                                               # touched, nothing confirmed yet
            if now - last_end > WAIT_HOLD_S:
                continue
            nxt = next((r for r in rows if r["status"] == "WAITING"), None)
            # waiting_until is the NEXT close of that timeframe after now: the row's own next_close can
            # already be in the past once its candle has closed without confirming.
            if nxt is not None:
                wsec = TF(nxt["tf"]).seconds
                wait_until = (now // wsec + 1) * wsec
            else:
                wait_until = None
            sig.update(state="WAITING", side=None, confidence=0, conf_label="NONE",
                       waiting_for=nxt["tf"] if nxt else None, waiting_until=wait_until)
            out.append(sig)
            continue
        side, sc, trig_tf = best
        i, c, d, atr = cand[trig_tf]
        trig = Trigger(d[1], trig_tf, side, c, i, score(c, p), 0.6, rejection=c, rejection_idx=i)
        own = [z for z, _ in members]
        tg = [z for z in targets if all(z is not m for m in own)]
        # the gate + plan run off the MEMBER zone the candle confirmed from, not the merged area band: a pin
        # off the H1 band inside a wider H4 band must not be judged against the H4 top (SL/TP/pattern gate).
        gate_zone = _confirming_member(members, c, side) or area
        plan, why = build_plan(side, trig, gate_zone, tg, atr, p=p_lvl)
        tradeable = plan is not None and plan.rr_warning is None
        if plan is not None and plan.rr_warning:
            why = plan.rr_warning
        clamp_note = clamp_shadow_note(plan, p)   # Option A: same helper + threshold as the scan
        if clamp_note:
            tradeable, why = False, _join_note(why, clamp_note) if why else clamp_note
        if plan is None:
            plan, _ = build_plan(side, trig, gate_zone, tg, atr, p=p_show)
            if plan is None:
                continue
        close_ts = c.ts + trig_tf.seconds
        if now - close_ts > CONFIRMED_HOLD_S:
            continue
        # a stale confirmation never takes the day's slot (same rule as the scan; the live card reads this).
        stale = stale_reason({"tf": trig_tf.value, "close_ts": close_ts}, now)
        done, hit_ts = None, None
        for b in base:                                                  # stopped or at TP1 since it confirmed?
            if b.ts < close_ts:
                continue
            if (side is Side.SELL and b.h >= plan.sl) or (side is Side.BUY and b.l <= plan.sl):
                done, hit_ts = "SL", b.ts
                break
            if (side is Side.SELL and b.l <= plan.tp1) or (side is Side.BUY and b.h >= plan.tp1):
                done, hit_ts = "TP1", b.ts
                break
        day = close_ts // 86400
        n_used = sum(1 for h in (history or []) if h.get("counts") and h["close_ts"] // 86400 == day and h["close_ts"] < close_ts)
        used = p.max_trades_per_day > 0 and n_used >= p.max_trades_per_day
        sig.update(state="CONFLICT" if conflict else "CONFIRMED", side=side.value, confidence=sc,
                   conf_label=conf_label(sc), tf=trig_tf.value, ts=c.ts, close_ts=close_ts,
                   o=c.o, h=c.h, l=c.l, c=c.c, kind=d[1], strength=TF_STRENGTH[trig_tf],
                   entry=plan.entry, sl=plan.sl, tp1=plan.tp1, tp2=plan.tp2, rr1=plan.rr_tp1, rr2=plan.rr_tp2,
                   note=plan.sl_note, tradeable=tradeable, blocked=None if tradeable else why,
                   counts=tradeable and not used and stale is None and not conflict,   # timeframes disagree: never a trade
                   daily_cap=p.max_trades_per_day, trigger_type=trigger_type(d[1], sig["source"]),
                   **risk_meta(plan, side.value))
        if done:
            # v5.25.7 F7 (approved): a confirmed signal that has since touched its SL or TP1 no longer vanishes. It stays on the card for the
            # rest of its 4 h window as a TERMINAL row (state SL_HIT / TP1_HIT, terminal=True, hit_ts / hit_price). Display only: it never
            # counts (counts False, so it can never take the day's slot), is never ingested (live- ids), and carries no pattern / clamp demotion.
            sig.update(state="SL_HIT" if done == "SL" else "TP1_HIT", terminal=True, hit=done, hit_ts=hit_ts,
                       hit_price=plan.sl if done == "SL" else plan.tp1, counts=False, **{"class": "no_trade", "extra": False})
            out.append(sig)
            continue
        if stale:
            sig["gate"] = stale                          # why it never takes the slot (shown on the card, not the cap text)
        if not tradeable and plan.rr_warning is None and not clamp_note:
            sig.update({"class": "no_trade", "extra": False})
        if clamp_note:                                  # display only: live- ids are never ingested into the ledger
            sig.update({"extra": True, "rr_warning": why, "class": "extra"})
        pt_c = pattern_conflict_find(side.value, trig_tf.value, gate_zone.top, gate_zone.bottom, patterns)
        if pt_c:                                        # v5.25.6: not a live BUY/SELL card; the scan row carries the ledger copy
            why_p = pattern_conflict_note(side.value, trig_tf.value, gate_zone.top, gate_zone.bottom, [pt_c])
            sig.update({"tradeable": False, "blocked": why_p, "counts": False, "extra": True, "class": "extra",
                        "pattern_conflict": why_p, "pattern_ref": _pattern_ref(pt_c),
                        "rr_warning": _join_note(sig.get("rr_warning"), why_p)})
        out.append(sig)
    # ONE signal only (user 2026-11-21): the area the market is at / moving at NOW. v5.25.7 (A5-F6, approved): an
    # active CONFIRMED / CONFLICT read always outranks a WAITING area, so a WAITING area at the current price can
    # never hide a still-live confirmation at a just-left zone. Within each group the old order holds: price
    # inside the area wins, then the most recent touch, then the higher confidence. Display order only: what counts
    # as a signal, the COUNTS slot and every risk number are unchanged.
    # v5.25.7 F7: order = active CONFIRMED / CONFLICT, then a TERMINAL SL_HIT / TP1_HIT row (a stopped / TP1 signal still inside its 4 h window), then WAITING.
    out.sort(key=lambda s: (2 if s["state"] == "WAITING" else 1 if s.get("terminal") else 0, not s["at_zone_now"], -s["last_touch_ts"], -s["confidence"]))
    return out[:1]
