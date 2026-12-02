import { TF_NAME } from "../lib/levelSignals";

/** v5.25.8: the origin timeframe of a signal / pattern ("5m" .. "W"). */
export const TfChip = ({ tf }: { tf: string }) => (
  <span data-origin-tf={tf} className="tnum inline-block min-w-7 shrink-0 rounded border border-line bg-ink-800 px-1 text-center text-[10px] font-semibold text-txt">{TF_NAME[tf] ?? tf}</span>
);
