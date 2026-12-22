import { useEffect, useRef, useState } from "react";

const PAUSE_MS = 250;

/**
 * A search input over a query that lives in the address (useListParams: `list.q`, `list.search`).
 * What is typed is a draft. It is committed after a short pause, so nobody has to know to press
 * Enter.
 *
 *     const [draft, setDraft] = useSearchBox(list.q, list.search);
 *     <input value={draft} onChange={(e) => setDraft(e.target.value)} />
 *
 * When the address changes from outside (Back, the Search link in the rail) the box follows it, and
 * a commit that was still waiting is dropped.
 */
export function useSearchBox(q: string, search: (q: string) => void) {
  const [draft, setDraft] = useState(q);
  // what the address holds as far as the box knows, so its own commit coming back is not taken for
  // a change from outside: letters typed in the meantime would be lost
  const committed = useRef(q);
  // the timer outlives the render it was set in, and must call that moment's search
  const latest = useRef(search);
  latest.current = search;

  useEffect(() => {
    if (draft === committed.current) return;
    const timer = setTimeout(() => {
      committed.current = draft;
      latest.current(draft);
    }, PAUSE_MS);
    return () => clearTimeout(timer);
  }, [draft]);

  useEffect(() => {
    if (q === committed.current) return;
    committed.current = q;
    setDraft(q);
  }, [q]);

  return [draft, setDraft] as const;
}
