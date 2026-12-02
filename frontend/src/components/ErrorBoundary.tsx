import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  name: string;
  children: ReactNode;
  className?: string;
}
interface State {
  error: Error | null;
}

/** One failing widget must never blank the terminal: each card gets its own boundary. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`[${this.props.name}]`, error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className={`rounded-lg border border-bear/40 bg-bear/5 p-4 text-sm ${this.props.className ?? ""}`} role="alert">
        <div className="font-medium text-bear">{this.props.name} failed to render</div>
        <div className="mt-1 text-sub">The rest of the terminal is unaffected.</div>
        <button
          type="button"
          onClick={() => this.setState({ error: null })}
          className="mt-3 rounded border border-line-strong px-3 py-1 text-xs text-txt hover:bg-ink-800"
        >
          Retry
        </button>
      </div>
    );
  }
}
