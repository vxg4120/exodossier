import { useLayoutEffect, useRef, type ReactNode } from "react";
import { fmtInt } from "../lib/format";
import { underTopBar } from "../lib/topBar";

export interface Column<Row> {
  key: string;
  header: ReactNode;
  num?: boolean;
  /** What the column is called beside its cells when the rows stand as blocks (phoneBlocks). */
  label?: string;
  render: (row: Row) => ReactNode;
}

interface DataTableProps<Row> {
  columns: Column<Row>[];
  rows: Row[];
  rowKey: (row: Row) => string | number;
  onRowClick?: (row: Row) => void;
  /** With onRowClick, which rows actually link; the others render as plain rows (no link
      styling, not focusable, no handler). Every row links when omitted. */
  isLinkable?: (row: Row) => boolean;
  /** Pin the first column while the rest scrolls sideways (theme.css). */
  stickyFirst?: boolean;
  /** On a phone each row stands as a block instead, two cells side by side, each with the `label`
      of its column (theme.css, `.dtable--blocks`). */
  phoneBlocks?: boolean;
}

/** Dense hairline table. Numeric columns are right-aligned tabular. When onRowClick is set the
    whole row is a keyboard-reachable deep link. */
export function DataTable<Row>({
  columns,
  rows,
  rowKey,
  onRowClick,
  isLinkable,
  stickyFirst,
  phoneBlocks,
}: DataTableProps<Row>) {
  // laid out as a grid, a table is none to a screen reader any more unless it says so
  const role = (name: string) => (phoneBlocks ? name : undefined);
  return (
    <div className={`table-wrap${stickyFirst ? " table-wrap--sticky-first" : ""}`}>
      <table className={`dtable${phoneBlocks ? " dtable--blocks" : ""}`} role={role("table")}>
        <thead role={role("rowgroup")}>
          <tr role={role("row")}>
            {columns.map((c) => (
              <th key={c.key} className={c.num ? "is-num" : undefined} role={role("columnheader")}>
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody role={role("rowgroup")}>
          {rows.map((row) => {
            const onClick = onRowClick && (isLinkable?.(row) ?? true) ? onRowClick : undefined;
            const clickable = Boolean(onClick);
            return (
              <tr
                key={rowKey(row)}
                role={role("row")}
                className={clickable ? "is-link" : undefined}
                onClick={onClick ? () => onClick(row) : undefined}
                tabIndex={clickable ? 0 : undefined}
                onKeyDown={
                  onClick
                    ? (e) => {
                        // a key on a link or control inside the row is that control's own
                        if (e.target !== e.currentTarget) return;
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          onClick(row);
                        }
                      }
                    : undefined
                }
              >
                {columns.map((c) => (
                  <td
                    key={c.key}
                    className={c.num ? "is-num" : undefined}
                    role={role("cell")}
                    data-col={phoneBlocks ? c.key : undefined}
                    data-label={phoneBlocks ? c.label : undefined}
                  >
                    {c.render(row)}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** A page past the end: the list shrank since it was counted, so there is no range to print
    and nothing further to page to. Shared by the pager and the views' empty-page branch. */
export function pastTheEnd(shown: number, total: number): boolean {
  return shown === 0 && total > 0;
}

/** A right-aligned pager for limit/offset endpoints. At either end the button goes inert with
    aria-disabled, not `disabled`: Chromium blurs a control the moment it is disabled, so the
    Prev just pressed to reach page one (or the Next that lands on the last page) would drop the
    keyboard focus to the body as the page arrives.

    A page that is turned to begins at its first row, when that is above the screen. The window
    stayed where it was, under the last row, and on a phone what had been read was replaced by the
    end of another list, or by the footer. Back returns to where the reader was
    (useRouteScroll). */
export function Pager({
  offset,
  limit,
  total,
  shown,
  onOffset,
}: {
  offset: number;
  limit: number;
  total: number;
  /** Rows on this page, when known: the range then ends where the page really ends. */
  shown?: number;
  onOffset: (next: number) => void;
}) {
  // as far as is known: an address can name a page past the end, and it says so while it loads too
  const rows = offset >= total ? 0 : (shown ?? limit);
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + rows, total);
  const empty = pastTheEnd(rows, total);
  const canPrev = offset > 0;
  // nothing lies past a page that is already past the end
  const canNext = offset + limit < total && rows !== 0;

  const bar = useRef<HTMLDivElement>(null);
  const turned = useRef(false);
  const turnTo = (next: number) => {
    turned.current = true;
    onOffset(next);
  };
  useLayoutEffect(() => {
    if (!turned.current) return;
    turned.current = false;
    const list = bar.current!.closest(".panel")?.querySelector(".table-wrap");
    if (list && list.getBoundingClientRect().top < underTopBar()) list.scrollIntoView();
  }, [offset]);

  return (
    <div className="pager" ref={bar}>
      {/* a status region: a screen reader hears the new range when a page lands (the dimmed
          reload itself is silent) */}
      <span className="num" role="status">
        {empty
          ? `nothing on this page · ${fmtInt(total)} total`
          : `${fmtInt(from)}–${fmtInt(to)} of ${fmtInt(total)}`}
      </span>
      <span className="pager__spacer" />
      <button
        className="btn"
        aria-disabled={!canPrev || undefined}
        onClick={() => {
          // a page number out of an old link can lie far past the end: back is then the last page
          // that has rows, not another empty one
          const last = Math.floor((total - 1) / limit) * limit;
          if (canPrev) turnTo(Math.max(0, Math.min(offset - limit, last)));
        }}
      >
        ‹ Prev
      </button>
      <button
        className="btn"
        aria-disabled={!canNext || undefined}
        onClick={() => {
          if (canNext) turnTo(offset + limit);
        }}
      >
        Next ›
      </button>
    </div>
  );
}

/** Renders a nullable numeric/text cell as em-dash when absent. */
export function Cell({ children }: { children: ReactNode }) {
  if (children === null || children === undefined || children === "") {
    return <span className="dash">—</span>;
  }
  return <>{children}</>;
}
