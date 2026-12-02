/** Full-screen stop when the server has no live XAUUSD feed configured. No chart, no zones, no demo data. */
const LINES = ['FEEDS=["twelvedata_bars"]', "TWELVEDATA_API_KEY=<your key>", "TWELVEDATA_PLAN=basic", "ALLOW_MOCK_FALLBACK=false"];

export function ConfigError({ message }: { message: string }) {
  const reason = (message.split(". ")[0] ?? message).replace(/^NOT STARTED: /, "");
  return (
    <div className="flex min-h-dvh items-center justify-center bg-ink-950 p-6 text-txt" role="alert">
      <div className="w-full max-w-xl rounded-xl border border-bear/50 bg-bear/10 p-6">
        <div className="text-xs font-semibold uppercase tracking-wider text-[#ffb4b2]">Not started · no live data</div>
        <h1 className="mt-2 text-lg font-semibold">The terminal is not running: {reason}.</h1>
        <p className="mt-2 text-sm text-sub">
          It never shows demo candles or zones instead of the real market. Put these lines in
          <code className="mx-1 rounded bg-ink-850 px-1">backend/.env</code>, then run
          <code className="mx-1 rounded bg-ink-850 px-1">./start.sh</code> again and reload this page.
        </p>
        <pre className="mt-4 overflow-x-auto rounded-lg border border-line bg-ink-900 p-3 font-mono text-xs leading-6">
          {LINES.join("\n")}
        </pre>
        <p className="mt-3 text-xs text-dim">Use your own Twelve Data key. Never paste it in a chat or share the .env file.</p>
      </div>
    </div>
  );
}
