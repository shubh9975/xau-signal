"""v5.25.8 `snapshot.tf_radar`: what is happening on each timeframe M5 .. W1 (never M1). DISPLAY ONLY.

It only reads what the engine already decided (live ladder, level signals, channels, patterns, zones) and says it per timeframe. It never
creates, promotes, demotes or filters a signal, and it adds no detection rule or threshold: "at the line / zone now" is the engine's own
at-zone pad (`zone_touch_pad_atr` x M5 ATR).

  trade : the one live read and why it is or is not a trade
  early : structure moves forming (breakout / pullback / retest / forming pattern). These are NOT trade signals.
  rows  : per timeframe: signal (+ block reason), patterns, channel, broken zone
"""
from __future__ import annotations

from .channels import CHANNEL_TFS
from .entities import TF, Zone, ZoneState
from .level_signals import SCAN_TFS, stale_reason
from .params import DEFAULT_PARAMS, EngineParams
from .pattern_view import PATTERN_TFS

RADAR_TFS: tuple[TF, ...] = CHANNEL_TFS                    # M5 .. W1
NOT_RUN_REASON = "not run: candle signals are read on 5m, 15m, 30m and 1h only"
PREVIOUS_DAY_REASON = "from a previous UTC day — not counted today"
NO_READ_REASON = "no live read: price is not at a zone / marked level, or the last read aged out"
LABEL = {"M5": "5m", "M15": "15m", "M30": "30m", "H1": "1h", "H4": "4h", "D1": "D", "W1": "W"}


def live_verdict(s: dict) -> tuple[str, str, str | None]:
    """(state, reason, detail) of a live read. Same precedence as the live card (frontend levelSignals.liveVerdict / liveHeadline);
    both are pinned by tests/fixtures/live_verdict_cases.json."""
    if s.get("state") == "WAITING" or not s.get("side"):
        return "WAITING", "waiting for a rejection / momentum candle at the area", None
    if s.get("terminal") or s.get("state") in ("SL_HIT", "TP1_HIT"):
        hit = "TP1" if s.get("hit") == "TP1" or s.get("state") == "TP1_HIT" else "SL"
        return "ENDED", f"ended: {hit} hit (not live)", None
    sides = {r["side"] for r in s.get("ladder") or [] if r.get("side")}
    if s.get("state") == "CONFLICT" or s.get("conflict") or len(sides) > 1:
        return "DISAGREE", "NO TRADE · timeframes disagree", None
    if s.get("pattern_conflict"):
        return "NO_TRADE", "NO TRADE · pattern conflict", s["pattern_conflict"]
    if s.get("extra") and s.get("rr_warning"):
        return "EXTRA", "EXTRA · shadow only, not counted", s["rr_warning"]
    if s.get("tradeable") is False or s.get("counts") is False:
        if s.get("gate"):
            return "NO_TRADE", "NO TRADE · stale confirmation", s["gate"]
        if s.get("tradeable") is not False:
            return "NO_TRADE", "NO TRADE · 1 trade/day used", None
        return "NO_TRADE", "NO TRADE · risk rules", s.get("blocked")
    return "ACTIVE", "trade signal active (counts)", None


def _last_signal(level_signals: list[dict], tf: str, now: float) -> dict | None:
    """The newest confirmed candle signal on this timeframe and what the scan did with it."""
    rows = [s for s in level_signals if s.get("tf") == tf]
    if not rows:
        return None
    s = max(rows, key=lambda r: r.get("close_ts", 0))
    if s.get("counts"):
        status, reason = "counted", None
    elif s.get("pattern_conflict"):
        status, reason = "blocked", s["pattern_conflict"]
    elif s.get("extra") and s.get("rr_warning"):
        status, reason = "extra (shadow)", s["rr_warning"]
    elif not s.get("tradeable"):
        status, reason = "blocked", s.get("blocked")
    elif s["close_ts"] // 86400 != int(now) // 86400:      # audit M7: today's cap wording does not belong on an earlier day's row
        status, reason = "not counted", PREVIOUS_DAY_REASON
    else:                                                  # the scan's own two reasons for not offering the slot
        status, reason = "not counted", stale_reason(s, now) or "1 trade per UTC day already used"
    return {"side": s["side"], "close_ts": s["close_ts"], "status": status, "reason": reason}


def _signal(tf: TF, live: dict | None, level_signals: list[dict], now: float) -> dict:
    out = {"run": tf in SCAN_TFS, "state": "NOT_RUN", "side": None, "reason": NOT_RUN_REASON, "detail": None, "next_close": None, "last": None}
    if not out["run"]:
        return out
    out["last"] = _last_signal(level_signals, tf.value, now)
    row = next((r for r in (live or {}).get("ladder") or [] if r["tf"] == tf.value), None)
    if live is None or row is None:
        return {**out, "state": "NO_READ", "reason": NO_READ_REASON}
    if live.get("side") and live.get("tf") == tf.value:    # the timeframe the read comes from
        state, reason, detail = live_verdict(live)
        return {**out, "state": state, "side": live["side"], "reason": reason, "detail": detail}
    if row.get("side"):                                    # another timeframe's candle at the same area
        agrees = row["side"] == live.get("side")
        return {**out, "state": "AGREES" if agrees else "OPPOSES", "side": row["side"],
                "reason": f"{'agrees with' if agrees else 'opposes'} the {LABEL.get(live.get('tf'), live.get('tf'))} {live.get('side')} read"}
    if row.get("status") == "NONE":
        return {**out, "state": "NOT_CONFIRMED", "reason": "candle at the area, but no rejection / momentum confirmation"}
    nxt = (int(now) // tf.seconds + 1) * tf.seconds        # the next close after now (the row's own may be past)
    return {**out, "state": "WAITING", "reason": f"no candle at the area yet: waiting for the {LABEL[tf.value]} close", "next_close": nxt}


def _channel(tf: str, channels: list[dict], channel_signals: list[dict], price: float, pad: float) -> dict:
    ch = next((c for c in channels if c.get("tf") == tf), None)
    out: dict = {"state": "NONE", "direction": None, "line": None, "distance": None, "at_line": False, "upper": None, "lower": None,
                 "bars_since_breakout": None, "expiry_bars_left": None, "signal": None}
    sigs = [s for s in channel_signals if (s.get("channel") or {}).get("tf") == tf]
    if sigs:
        s = max(sigs, key=lambda r: r.get("close_ts", 0))
        out["signal"] = {"side": s["side"], "close_ts": s["close_ts"], "tradeable": bool(s.get("tradeable")), "reason": s.get("blocked"),
                         "backfill": s.get("backfill")}
    if ch is None:
        return out
    out.update(state=ch["status"], upper=ch["upper"]["value_now"], lower=ch["lower"]["value_now"])
    b = ch.get("breakout")
    if b:
        line = ch[b["trendline"]]["value_now"]
        out.update(direction=b["direction"], line=line, distance=round(price - line, 2),
                   at_line=ch["status"] in ("BREAKOUT", "PULLBACK_ENTRY") and abs(price - line) <= pad,
                   bars_since_breakout=ch.get("bars_since_breakout"), expiry_bars_left=ch.get("expiry_bars_left"))
    return out


def _broken_zone(zones: list[Zone], price: float, pad: float) -> dict | None:
    """The nearest zone of this timeframe that was closed through and kept as a flipped level (SBR / RBS)."""
    flipped = [z for z in zones if z.flipped and z.state is not ZoneState.RETIRED and z.touches]
    if not flipped:
        return None
    gap = lambda z: 0.0 if z.bottom <= price <= z.top else min(abs(price - z.top), abs(price - z.bottom))
    z = min(flipped, key=gap)
    was_support = z.touches[0].from_side == "above"        # tested from above = it was support, so the break was downward
    return {"direction": "DOWN" if was_support else "UP", "bottom": round(z.bottom, 3), "top": round(z.top, 3),
            "retested": z.state is ZoneState.RETESTED, "at_now": gap(z) <= pad, "distance": round(gap(z), 2),
            "context_only": z.tf in (TF.M5, TF.M15)}


def _early(row: dict) -> list[dict]:
    """Structure moves forming on this timeframe. Never a trade signal."""
    out: list[dict] = []
    ch, z = row["channel"], row["broken_zone"]

    def add(kind: str, what: str, direction: str | None) -> None:
        out.append({"tf": row["tf"], "kind": kind, "what": what, "direction": direction})

    if ch["state"] in ("BREAKOUT", "PULLBACK_ENTRY"):
        d = "UP" if ch["direction"] == "BULLISH" else "DOWN"
        if ch["state"] == "PULLBACK_ENTRY":
            add("pullback", "channel pullback (shadow only)", d)
        elif ch["at_line"]:
            add("retest", "channel breakout, retesting the line", d)
        else:
            add("breakout", "channel breakout", d)
    if z and z["at_now"]:
        add("retest", "retesting a broken zone", z["direction"])
    for p in row["patterns"]["rows"]:
        d = "DOWN" if p["bias"] == "BEARISH" else "UP"
        if p["status"] == "FORMING":
            add("forming", f"{p['name']} forming", d)
        elif p["at_neckline"]:
            add("retest", f"{p['name']}: back at the neckline", d)
    return out


def build_tf_radar(price: float, now: float, atr_m5: float, live: list[dict], level_signals: list[dict], channels: list[dict],
                   channel_signals: list[dict], patterns_by_tf: dict[str, list[dict]], zones_by_tf: dict[TF, list[Zone]],
                   p: EngineParams = DEFAULT_PARAMS) -> dict:
    pad = p.zone_touch_pad_atr * max(atr_m5, 0.0)
    read = live[0] if live else None
    rows = []
    for tf in RADAR_TFS:
        v = tf.value
        rows.append({
            "tf": v,
            "signal": _signal(tf, read, level_signals, now),
            "patterns": {"run": tf in PATTERN_TFS, "rows": [
                {k: r.get(k) for k in ("name", "bias", "status", "neckline", "at_neckline", "break_ts", "gating_active", "gating_signals", "needs_close")}
                for r in patterns_by_tf.get(v, [])]},
            "channel": _channel(v, channels, channel_signals, price, pad),
            "broken_zone": _broken_zone(zones_by_tf.get(tf, []), price, pad),
        })
    if read is None:
        trade = {"state": "NO_READ", "tf": None, "side": None, "reason": NO_READ_REASON, "detail": None, "waiting_for": None, "waiting_until": None}
    else:
        state, reason, detail = live_verdict(read)
        trade = {"state": state, "tf": read.get("tf"), "side": read.get("side"), "reason": reason, "detail": detail,
                 "waiting_for": read.get("waiting_for"), "waiting_until": read.get("waiting_until")}
    return {"trade": trade, "early": [e for r in rows for e in _early(r)], "rows": rows}
