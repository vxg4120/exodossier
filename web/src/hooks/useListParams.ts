import { useRef } from "react";
import { useLocation, useSearchParams } from "react-router-dom";

/** What a list lets its reader change. Declare it once, outside the component. */
export interface ListSpec {
  /** rows on a page */
  limit: number;
  /** Named filters (the tabs of a list): the values each one takes, the default first. */
  filters?: Readonly<Record<string, readonly string[]>>;
}

type Filters<S extends ListSpec> = {
  [K in keyof S["filters"]]: S["filters"][K] extends readonly (infer V)[] ? V : string;
};

export interface ListState<S extends ListSpec> {
  /** counted from 1, as in the address */
  page: number;
  /** the search text */
  q: string;
  filters: Filters<S>;
}

/** The API turns a larger offset down, so a page number out of a mangled link stops short of it. */
const MAX_OFFSET = 1_000_000;

/** The list as the address describes it. Whatever the address leaves out or gets wrong (?page=0,
    ?tab=nonsense) is the default. */
export function readList<const S extends ListSpec>(params: URLSearchParams, spec: S): ListState<S> {
  const page = Number(params.get("page"));
  const lastPage = Math.floor(MAX_OFFSET / spec.limit) + 1;
  const filters: Record<string, string> = {};
  for (const [name, values] of Object.entries(spec.filters ?? {})) {
    const raw = params.get(name);
    filters[name] = raw !== null && values.includes(raw) ? raw : values[0];
  }
  return {
    page: Number.isInteger(page) && page >= 1 ? Math.min(page, lastPage) : 1,
    q: params.get("q") ?? "",
    filters: filters as Filters<S>,
  };
}

/** The address of a list. The defaults are left out, so the first page of the plain list has the
    plain address. The rest of `base` stays as it is. */
export function writeList<const S extends ListSpec>(
  list: ListState<S>,
  spec: S,
  base: URLSearchParams = new URLSearchParams(),
): URLSearchParams {
  const next = new URLSearchParams(base);
  // taken out and written at the end, so one list has one address, whatever was changed first
  const put = (name: string, value: string, plain: string) => {
    next.delete(name);
    if (value !== plain) next.append(name, value);
  };
  for (const [name, values] of Object.entries(spec.filters ?? {})) {
    put(name, (list.filters as Record<string, string>)[name], values[0]);
  }
  put("q", list.q, "");
  put("page", String(list.page), "1");
  return next;
}

type Change<S extends ListSpec> = Partial<Omit<ListState<S>, "filters">> & {
  filters?: Partial<Filters<S>>;
};

/**
 * A list whose page, tab and search live in the query string, so Back, a reload and a shared link
 * all show the same rows. Every value it returns is a known one, and the defaults stay out of the
 * address.
 *
 *     const LIST = { limit: 40, filters: { tab: ["disposition", "radius"] } } as const;
 *
 *     const list = useListParams(LIST);
 *     useApi(() => getConflicts(list.filters.tab, LIST.limit, list.offset), [...]);
 *
 *     onClick={() => list.openTab({ tab: "radius" })}             a tab
 *     onOffset={list.setOffset}                                   the Pager
 *
 * Each change is a history entry, so Back undoes it. Only `search` replaces the entry it is in,
 * because it is typed; bind the input to it with useSearchBox, which waits for a pause in the
 * typing. A new search starts on page one in the same step, so the new list is never asked for the
 * old page.
 */
export function useListParams<const S extends ListSpec>(spec: S) {
  const [params, setParams] = useSearchParams();
  const { state } = useLocation();
  const list = readList(params, spec);

  // What the address holds now. A change can come late (a debounced search) or right behind
  // another one, before a render, and must build on the address of that moment and not on the one
  // its closure saw.
  const live = useRef({ seen: params, now: params });
  if (live.current.seen !== params) live.current = { seen: params, now: params };

  const set = (change: Change<S>, opts?: { replace?: boolean; state?: unknown }) => {
    const base = live.current.now;
    const now = readList(base, spec);
    const next = writeList(
      { page: change.page ?? 1, q: change.q ?? now.q, filters: { ...now.filters, ...change.filters } },
      spec,
      base,
    );
    // choosing what is chosen already is not a step for Back to undo
    if (next.toString() === writeList(now, spec, base).toString()) return;
    live.current.now = next;
    // the pages of the other tabs (openTab) go along
    setParams(next, { replace: opts?.replace, state: opts?.state ?? state });
  };

  return {
    ...list,
    offset: (list.page - 1) * spec.limit,
    setOffset: (offset: number) => set({ page: Math.floor(offset / spec.limit) + 1 }),
    /** Open another tab, on the page it was left on. The address has room for the open tab's page
        alone; the others are kept in the history entry, which Back and a reload bring back with
        the address. */
    openTab: (tab: Partial<Filters<S>>) => {
      const named = (l: ListState<S>) => writeList({ ...l, page: 1 }, spec).toString();
      const pages = { ...state?.pages, [named(list)]: list.page };
      const page = pages[named({ ...list, filters: { ...list.filters, ...tab } })];
      set({ filters: tab, page }, { state: { pages } });
    },
    search: (q: string) => set({ q }, { replace: true }),
  };
}
