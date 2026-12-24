import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import type { AsyncState } from "../hooks/useApi";
import { underTopBar } from "../lib/topBar";

/** Spinner + label. With `rows`, also a shimmering skeleton of that many lines, so the page holds
    roughly the height of what it is waiting for instead of jumping when the data lands. A label of
    null leaves those lines alone, where another part of the page already says that it is loading.
    A `tall` one stands for the main part of a page, and what follows is left out until that is
    there (theme.css). */
export function Loading({
  label = "Fetching",
  rows,
  tall,
}: {
  label?: string | null;
  rows?: number;
  tall?: boolean;
}) {
  return (
    <div
      className={`state state--loading${tall ? " ahead" : ""}`}
      role={label === null ? undefined : "status"}
      aria-live="polite"
    >
      {label === null ? null : (
        <div className="inline">
          <span className="spinner" aria-hidden="true" />
          <span className="state__title">{label}…</span>
        </div>
      )}
      {rows ? (
        <div className="skeleton" aria-hidden="true">
          {Array.from({ length: rows }, (_, i) => (
            <span className="skeleton__row" key={i} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

const REASON_PHRASES = /^(bad request|unauthorized|forbidden|not found|method not allowed|not acceptable|request timeout|conflict|gone|payload too large|unprocessable (entity|content)|too many requests|internal server error|bad gateway|service unavailable|gateway timeout)$/i;

/** What a visitor reads when a fetch fails. The raw message names API paths and browser
    internals; it stays available in the title for whoever is debugging. */
export function visitorMessage(raw: string): string {
  if (/failed to fetch|networkerror|load failed/i.test(raw)) {
    return "The API did not answer. Check your connection, then retry.";
  }
  if (/^no answer\b.* for \//i.test(raw)) {
    return "The API took too long to answer. Retry in a moment.";
  }
  if (/^not json\b.* for \//i.test(raw) || /unexpected token|json\.parse|not valid json/i.test(raw)) {
    return "The API answered with something that is not data. It may be restarting; retry in a moment.";
  }
  const status = /^(\d{3}) (.*) for \//.exec(raw);
  if (status) {
    const code = Number(status[1]);
    const text = status[2].trim();
    if (code === 404) return "Nothing in the catalog answers to that address.";
    if (code === 429) return "Too many requests at once. Wait a moment, then retry.";
    if (code >= 500) return "The API hit an error on its side. Retry in a moment.";
    // the API's own words when it gave any (a 422 names the bad parameter); the status otherwise
    return text && !REASON_PHRASES.test(text)
      ? `The API turned the request down: ${text}`
      : `The API turned the request down (status ${code}).`;
  }
  return raw;
}

export function ErrorState({
  message,
  onRetry,
  focusRetry,
  main,
}: {
  message: string;
  onRetry?: () => void;
  /** Take the focus if it fell to the body: the error replaced a list whose pager or sort
      button the keyboard was on, so Enter retries instead of starting over from the top. */
  focusRetry?: boolean;
  /** It stands for the main part of a page, whose placeholder was a tall one. */
  main?: boolean;
}) {
  // Who has scrolled in that placeholder would see only what follows it, and no word of this.
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (main && box.current!.getBoundingClientRect().bottom < underTopBar()) window.scrollTo(0, 0);
  }, [main]);
  const shown = visitorMessage(message);
  const retryRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (focusRetry && document.activeElement === document.body) retryRef.current?.focus();
  }, [focusRetry]);
  return (
    <div ref={box} className="state state--error" role="alert">
      <h2 className="state__title">Signal lost</h2>
      <span className="state__msg" title={shown === message ? undefined : message}>
        {shown}
      </span>
      {onRetry ? (
        <button ref={retryRef} className="btn" onClick={onRetry}>
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function EmptyState({ title, message }: { title: ReactNode; message?: ReactNode }) {
  return (
    <div className="state">
      <h2 className="state__title">{title}</h2>
      {message ? <span className="state__msg">{message}</span> : null}
    </div>
  );
}

/** Render children only once data resolves; otherwise the matching state. Every fetch funnels
    through this so loading/error/empty are uniform across the catalog. */
export function Async<T>({
  state,
  loadingLabel,
  loadingRows,
  loadingTall,
  children,
}: {
  state: AsyncState<T>;
  loadingLabel?: string | null;
  /** Skeleton lines to hold the space while loading (see Loading). */
  loadingRows?: number;
  loadingTall?: boolean;
  children: (data: T) => ReactNode;
}) {
  if (state.error)
    return (
      <ErrorState
        message={state.error}
        onRetry={state.reload}
        focusRetry={Boolean(state.keep)}
        main={loadingTall}
      />
    );
  if (state.loading && state.data === null)
    return <Loading label={loadingLabel} rows={loadingRows} tall={loadingTall} />;
  if (state.data === null) return <EmptyState title="No data" />;
  // a list refetching with `keep` (useApi) stays on screen, dimmed, so its controls keep focus.
  // The wrapper is there whether or not it is loading: swapping a fragment for a div would
  // remount the rows and the pager under the very focus this keeps.
  if (state.keep)
    return (
      <div
        className={state.loading ? "reloading" : undefined}
        aria-busy={state.loading || undefined}
        // pointer-events: none (theme.css) stops the mouse while the page loads; this stops the
        // keyboard the same way (Enter and Space arrive as a click), so a second press on Next
        // cannot page past the request in flight. Not `inert`: that would take the focus away
        // from the very button the wrapper exists to keep it on.
        onClickCapture={
          state.loading
            ? (e) => {
                e.preventDefault();
                e.stopPropagation();
              }
            : undefined
        }
      >
        {children(state.data)}
      </div>
    );
  return <>{children(state.data)}</>;
}
