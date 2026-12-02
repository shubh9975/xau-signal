import { fmtPrice, fmtTime } from "../lib/time";
import { CAP_USED_BANNER, capUsedConfirmed, TF_NAME } from "../lib/levelSignals";
import { TfChip } from "./TfChip";
import { SweepTag } from "./Sweeps";
import { MODE_LABEL, type DataStatus, type LiveSignal, type SetupState, type SignalSnapshot } from "../lib/types";

const STATE_LABEL: Record<SetupState, { text: string; tone: "idle" | "watch" | "live" | "done" | "bad" }> = {
  NO_SETUP: { text: "No setup: waiting for price to reach a zone", tone: "idle" },
  APPROACHING_ZONE: { text: "Approaching a zone", tone: "watch" },
  AT_ZONE_AWAITING_CONFIRMATION: { text: "Near zone / watch: waiting for a rejection candle", tone: "watch" },
  REJECTION_SEEN: { text: "Rejection seen: waiting for a clean close", tone: "watch" },
  ACTIVE: { text: "Confirmed entry signal", tone: "live" },
  TP1_HIT: { text: "TP1 reached", tone: "done" },
  TP2_HIT: { text: "TP2 reached", tone: "done" },
  STOPPED: { text: "Stopped out", tone: "bad" },
  INVALIDATED: { text: "Invalidated: closed back inside the zone", tone: "bad" },
};
const TONE = {
  idle: "border-line-strong text-sub",
  watch: "border-gold/50 text-gold bg-gold/5",
  live: "border-info/60 text-info bg-info/10",
  done: "border-bull/60 text-bull bg-bull/10",
  bad: "border-bear/60 text-bear bg-bear/10",
};
/** Banner text. "Waiting for a rejection candle" is shown only while confirmation has genuinely not happened: once a
 *  confirmed read exists and today's slot is used, the banner says so (and that it is shadow only). */
export function stateBanner(state: SetupState, zoneId: string | null | undefined, live: LiveSignal[] | undefined) {
  const neck = (zoneId ?? "").startsWith("neck-");
  if (!neck && (state === "AT_ZONE_AWAITING_CONFIRMATION" || state === "REJECTION_SEEN" || state === "APPROACHING_ZONE" || state === "NO_SETUP")
    && capUsedConfirmed(live)) return { text: CAP_USED_BANNER, tone: "idle" as const };
  return null;
}

/** Market-bias display: near a coin flip (45-55%) is weak / neutral, never big high-conviction red or green. */
export const WEAK_BIAS = { lo: 45, hi: 55 };
export function biasStyle(dir: string, conf: number) {
  const weak = conf >= WEAK_BIAS.lo && conf <= WEAK_BIAS.hi;
  const tone = weak || dir === "NEUTRAL" ? "text-sub" : dir === "BULLISH" ? "text-bull" : dir === "BEARISH" ? "text-bear" : "text-sub";
  return { weak, tone, size: weak ? "text-[18px] font-semibold" : "text-[28px] font-bold",
    label: weak && dir !== "NEUTRAL" ? `Weak ${dir.toLowerCase()} bias` : dir, gauge: weak || dir === "NEUTRAL" ? "#8b93a7" : dir === "BULLISH" ? "#26a69a" : "#ef5350" };
}

const TREND: Record<string, string> = { UP: "uptrend", DOWN: "downtrend", RANGE: "range" };

function Gauge({ value, colour, calibrated }: { value: number; colour: string; calibrated: boolean }) {
  const r = 34;
  const c = Math.PI * r;
  const v = Math.max(0, Math.min(100, value));
  return (
    <div className="relative h-[52px] w-[92px] shrink-0" title={calibrated ? "Calibrated to backtested hit rate" :
      "Rule-confluence score. Not yet calibrated against a real-data backtest"}>
      <svg viewBox="0 0 80 46" className="h-full w-full" aria-hidden>
        <path d="M6 40 A34 34 0 0 1 74 40" fill="none" stroke="#1e2430" strokeWidth="7" strokeLinecap="round" />
        <path d="M6 40 A34 34 0 0 1 74 40" fill="none" stroke={colour} strokeWidth="7" strokeLinecap="round"
          strokeDasharray={`${(v / 100) * c} ${c}`} style={{ transition: "stroke-dasharray .5s ease" }} />
      </svg>
      <div className="absolute inset-x-0 bottom-0 text-center leading-none">
        <span className="tnum text-xl font-semibold">{v}</span>
        <span className="text-xs text-sub">%</span>
      </div>
    </div>
  );
}

function Level({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: string }) {
  return (
    <div className="rounded-md border border-line bg-ink-950/60 px-3 py-2">
      <div className="text-[10px] font-medium uppercase tracking-wider text-dim">{label}</div>
      <div className={`tnum font-mono text-[15px] font-semibold ${tone ?? "text-txt"}`}>{value}</div>
      {sub && <div className="tnum mt-0.5 text-[11px] text-sub">{sub}</div>}
    </div>
  );
}

export function SignalCard({ snap, status }: { snap: SignalSnapshot | undefined; status: DataStatus | undefined }) {
  if (!snap) {
    return (
      <section className="animate-pulse rounded-xl border border-line bg-ink-900 p-4">
        <div className="h-4 w-32 rounded bg-ink-800" />
        <div className="mt-4 h-10 w-48 rounded bg-ink-800" />
        <div className="mt-4 grid grid-cols-2 gap-2">
          {[0, 1, 2, 3].map((i) => <div key={i} className="h-14 rounded bg-ink-800" />)}
        </div>
      </section>
    );
  }
  const { bias, setup } = snap;
  const dir = bias.direction;
  const bs = biasStyle(dir, bias.confidence);
  const dirTone = bs.tone;
  const gaugeCol = bs.gauge;
  const neck = (setup.zone_id ?? "").startsWith("neck-");
  const st = stateBanner(setup.state, setup.zone_id, snap.live_signals) ?? (!neck ? STATE_LABEL[setup.state]
    : setup.state === "APPROACHING_ZONE" ? { text: "Neckline broken: waiting for the pullback", tone: "watch" as const }
    : setup.state === "AT_ZONE_AWAITING_CONFIRMATION" ? { text: "At neckline: waiting for closed 5m + 15m candles", tone: "watch" as const }
    : setup.state === "ACTIVE" ? { text: "Confirmed entry signal · neckline pullback", tone: "live" as const }
    : STATE_LABEL[setup.state]);
  const live = setup.entry && ["ACTIVE", "TP1_HIT", "TP2_HIT", "STOPPED"].includes(setup.state);
  const risk = setup.entry && setup.sl != null ? Math.abs(setup.entry.price - setup.sl) : null;
  const zone = snap.zones.find((z) => z.id === (setup.zone_id ?? snap.refined_zone_id));
  const paused = status === "STALE";
  const conf = setup.confirmation;
  // a frozen engine presents its last snapshot as live: show the snapshot's age, and flag it STALE when
  // it is older than 120 s (the tick-age pill in the header stays fresh while the engine is stuck).
  const snapAgeS = Math.max(0, Math.round(Date.now() / 1000 - snap.generated_at));
  const snapStale = snapAgeS > 120;

  return (
    <section className="relative overflow-hidden rounded-xl border border-line bg-ink-900" aria-label="Active signal">
      {paused && (
        <div className="absolute inset-0 z-10 grid place-items-center bg-ink-950/80 backdrop-blur-[2px]">
          <div className="max-w-[240px] text-center">
            <div className="text-sm font-semibold text-bear">Signals paused</div>
            <div className="mt-1 text-xs text-sub">No live price right now. Nothing here is current until the feed recovers.</div>
          </div>
        </div>
      )}
      <header className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <div className="text-xs font-medium uppercase tracking-wider text-sub">
          {MODE_LABEL[snap.mode]} <span className="text-dim">· {TF_NAME[bias.structure_tf] ?? bias.structure_tf} {TREND[bias.structure]}</span>
        </div>
        <div className="text-[10px] text-dim">updated {fmtTime(snap.generated_at)} · {snapAgeS}s ago{snapStale && <span className="ml-1 font-semibold text-bear">STALE snapshot</span>}</div>
      </header>

      <div className="flex items-center justify-between gap-3 px-4 pt-3">
        <div>
          <div className="text-[10px] font-medium uppercase tracking-wider text-dim">Market bias</div>
          <div data-bias={bs.weak ? "weak" : "strong"} className={`${bs.size} leading-tight tracking-tight ${dirTone}`}>{bs.label}</div>
          <div className="text-[11px] text-sub">
            Confidence{!bias.calibrated && <span className="text-dim"> · uncalibrated</span>}
          </div>
        </div>
        <Gauge value={bias.confidence} colour={gaugeCol} calibrated={bias.calibrated} />
      </div>

      <div className="px-4 pt-3">
        <div className={`inline-flex items-center gap-2 rounded-full border px-2.5 py-1 text-xs font-medium ${TONE[st.tone]}`}>
          {st.tone === "live" && <span className="pulse-dot h-1.5 w-1.5 rounded-full bg-current" />}
          {setup.side && live && <span className="font-bold">{setup.side}</span>}
          {setup.side && live && setup.trigger_tf && <TfChip tf={setup.trigger_tf} />}
          {st.text}
        </div>
      </div>

      <div className="px-4 pt-2"><SweepTag sweeps={snap.sweeps} live={snap.live_signals} /></div>

      <div className="grid grid-cols-2 gap-2 px-4 pt-3">
        {live && setup.entry ? (
          <>
            <Level label="Entry" value={fmtPrice(setup.entry.price)} sub={`or limit at ${conf?.kind === "ENGULFING" ? "engulfing 50%" : "zone mid"} ${fmtPrice(setup.entry.limit_alt)}`} tone="text-info" />
            <Level label="Stop loss" value={fmtPrice(setup.sl)} sub={risk != null ? `risk $${risk.toFixed(2)}` : undefined} tone="text-bear" />
            <Level label="TP1" value={fmtPrice(setup.tp1)} sub={setup.rr_tp1 != null ? `R:R ${setup.rr_tp1.toFixed(1)}` : undefined} tone="text-bull" />
            <Level label="TP2" value={fmtPrice(setup.tp2)}
              sub={`${setup.rr_tp2 != null ? `R:R ${setup.rr_tp2.toFixed(1)}` : ""}${setup.tp_projected ? " · projected" : ""}`} tone="text-bull" />
          </>
        ) : zone ? (
          <>
            <Level label="Watch zone" value={`${fmtPrice(zone.bottom)}`} sub={`to ${fmtPrice(zone.top)}`} tone="text-gold" />
            <Level label="Zone" value={`${zone.tf} · ${zone.touches} touches`}
              sub={`${zone.role.toLowerCase().replace("_", " ")} · ${zone.state.toLowerCase()}`} />
          </>
        ) : (
          <div className="col-span-2 rounded-md border border-dashed border-line px-3 py-3 text-xs text-sub">
            No entry levels until a zone is confirmed.
          </div>
        )}
      </div>
      {live && setup.sl_note && <p className="px-4 pt-1.5 text-[11px] text-dim">SL: {setup.sl_note}</p>}
      {live && setup.size_oz != null && <p className="px-4 pt-1.5 text-[11px] text-dim">Size: {setup.size_oz} oz at the configured risk %</p>}

      {conf && (
        <div className="mx-4 mt-3 rounded-md border border-line bg-ink-950/60 px-3 py-2 text-[11px]">
          <div className="mb-1 text-[10px] font-medium uppercase tracking-wider text-dim">Candle confirmation</div>
          <ul className="space-y-1 text-sub">
            <li>
              <span className="text-label">●</span>{" "}
              {conf.kind === "ENGULFING" ? "Engulfing candle" : conf.kind === "NECKLINE_RETEST" ? "Neckline pullback candle (5m + 15m)" : conf.kind === "FULL_CANDLE" ? "Full-bodied candle" : "Rejection candle"} · {conf.rejection_wick_pct.toFixed(0)}% wick
              {conf.strong_wick && <span className="ml-1 rounded bg-bull/15 px-1 text-bull">strong</span>}
              {conf.rejection_ts != null && <span className="text-dim"> · {fmtTime(conf.rejection_ts)}</span>}
            </li>
            <li>
              <span className={setup.side === "SELL" ? "text-bear" : "text-bull"}>{setup.side === "SELL" ? "▼" : "▲"}</span>{" "}
              Clean close {setup.side === "SELL" ? "below" : "above"} zone on {TF_NAME[conf.confirm_tf] ?? conf.confirm_tf} at{" "}
              <span className="tnum text-txt">{fmtPrice(conf.confirm_close)}</span>
              <span className="text-dim"> · {fmtTime(conf.confirm_ts)}</span>
            </li>
            {conf.kind === "ENGULFING" && conf.engulf_mid != null && (
              <li>
                <span className="text-gold">◧</span> Engulfing body{" "}
                <span className="tnum text-txt">{fmtPrice(conf.engulf_bottom ?? 0)}–{fmtPrice(conf.engulf_top ?? 0)}</span>
                {" "}· 50% <span className="tnum text-txt">{fmtPrice(conf.engulf_mid)}</span>
                <span className="text-dim"> (limit entry)</span>
              </li>
            )}
            {conf.cross_tf.map((c) => (
              <li key={c.tf}>
                <span className={c.ok ? (c.checked ? "text-bull" : "text-gold") : "text-bear"}>{c.ok ? (c.checked ? "✓" : "…") : "✕"}</span>{" "}
                {c.note}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="px-4 pb-4 pt-3">
        <div className="mb-1 text-[10px] font-medium uppercase tracking-wider text-dim">Why this setup</div>
        <p className="text-[13px] leading-relaxed text-txt/90">{setup.why}</p>
        {setup.reject_reason && !setup.why.includes(setup.reject_reason) && (
          <p className="mt-2 rounded-md border border-gold/30 bg-gold/5 px-2.5 py-1.5 text-xs text-gold">{setup.reject_reason}</p>
        )}
        {setup.rules_fired.length > 0 && (
          <div className="mt-2.5 flex flex-wrap gap-1" title="Rule IDs from the strategy blueprint">
            {setup.rules_fired.map((r) => (
              <span key={r} className="rounded border border-line px-1.5 py-px font-mono text-[10px] text-dim">{r}</span>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
