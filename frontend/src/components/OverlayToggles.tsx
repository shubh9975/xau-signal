/** The chart's overlay switches, side by side in the readout strip above the canvas (never drawn on it). */
export function OverlayToggles({ channels, sweeps, ict = true, unconfirmed = false, onChannels, onSweeps, onIct, onUnconfirmed }: {
  channels: boolean; sweeps: boolean; ict?: boolean; onChannels?: (on: boolean) => void; onSweeps?: (on: boolean) => void; onIct?: (on: boolean) => void;
  unconfirmed?: boolean; onUnconfirmed?: (on: boolean) => void;
}) {
  if (!onChannels && !onSweeps && !onIct) return null;
  const box = (label: string, title: string, on: boolean, set?: (v: boolean) => void, attr?: string) => set && (
    <label className="flex cursor-pointer items-center gap-1 text-[#8b93a7]" title={title} {...{ [attr ?? "data-x"]: "" }}>
      <input type="checkbox" className="h-3 w-3" checked={on} onChange={(e) => set(e.target.checked)} />{label}
    </label>
  );
  return (
    <div className="ml-auto flex shrink-0 items-center gap-3 font-sans" data-overlay-toggles>
      {box("Channels", "Show channel trendlines on the chart", channels, onChannels, "data-toggle-channels")}
      {box("Unconfirmed", "Preview UNCONFIRMED channels (broke before their touches were confirmed) as faint dashed lines; needs Channels on", unconfirmed, onUnconfirmed, "data-toggle-unconfirmed")}
      {box("Sweeps", "Show liquidity sweeps (SWP) and resting liquidity pools (LIQ) on the chart", sweeps, onSweeps, "data-toggle-sweeps")}
      {box("FVG · BOS", "Show Fair Value Gap boxes and BOS / CHoCH structure-break tags on the chart", ict, onIct, "data-toggle-ict")}
    </div>
  );
}
