import { useCallback, useEffect, useRef, useState } from "react";

export interface AsyncState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
  /** The previous data stays through a reload (the `keep` option): Async then keeps the children
      mounted, dimmed, instead of swapping in the loader. */
  keep?: boolean;
}

/**
 * Run an async loader whenever `deps` change, tracking loading/error/data. Stale responses are
 * dropped (cancel flag) so fast successive queries — e.g. typing in search — never render an
 * out-of-order result. `data` is cleared at the start of each run so a dep change never renders the
 * previous identity's result under the new one while the next loads — unless `keep` is set: a paged
 * list keeps its rows (dimmed by Async) while the next page loads, so its pager stays mounted and
 * keeps focus. `keepKey` names the list the rows belong to (the tab, the cohort): they are kept
 * only while it is unchanged, so a tab change shows the loader like any other change of identity
 * instead of the old tab's rows under the new tab's headers. A run that fails drops them too: the
 * retry then starts from the loader like a first fetch.
 */
export function useApi<T>(
  loader: () => Promise<T>,
  deps: unknown[],
  opts?: { keep?: boolean; keepKey?: unknown },
): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const keep = Boolean(opts?.keep);
  const keepKey = opts?.keepKey;
  // the key the rows on screen were fetched under
  const keyRef = useRef(keepKey);

  // The effect is gated on the caller's deps, not on the loader's identity. The loader is
  // wrapped so a new run exists whenever the deps change, even when the caller passes the same
  // function every render (useCallback(loader, deps) would hand that same function back, and
  // the effect would never rerun).
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(() => loader(), deps);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    const same = Object.is(keyRef.current, keepKey);
    keyRef.current = keepKey;
    if (!keep || !same) setData(null);
    run()
      .then((result) => {
        if (!cancelled) {
          setData(result);
          setLoading(false);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          // the rows kept through the run answered the previous request, not this one: a retry
          // shows the loader instead of the previous page, dimmed, under the new range label
          if (keep) setData(null);
          setError(err instanceof Error ? err.message : "Request failed");
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [run, nonce, keep, keepKey]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { data, loading, error, reload, keep };
}
