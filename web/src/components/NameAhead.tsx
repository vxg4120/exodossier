import { useLocation } from "react-router-dom";

declare global {
  // eslint-disable-next-line no-var
  var firstName: string | undefined;
}

/** What the page that was opened is about, where the server has said so (api/first_paint.py). */
const opened = typeof window === "undefined" ? undefined : window.location.pathname;

/** The head of a planet's card with nothing but its name, before the card is there. The server knows
    the name for the page that is opened first, and sends it along. Else there is a gap in its place
    for as long as the card is on its way. */
export function NameAhead({ loading }: { loading: boolean }) {
  const { pathname } = useLocation();
  // the build draws the page for any name (firstPaint.tsx), and has no window
  const known = opened === undefined || opened === pathname ? globalThis.firstName : undefined;
  if (!known && !loading) return null;
  return (
    <div className="idhead">
      <div>
        {known ? (
          <h1 className="idhead__name">{known}</h1>
        ) : (
          <h1 className="idhead__name" data-arriving>
            <span className="skeleton__row skeleton__row--name" aria-hidden="true" />
          </h1>
        )}
      </div>
    </div>
  );
}
