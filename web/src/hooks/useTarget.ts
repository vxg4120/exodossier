import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { getTarget } from "../api/client";
import type { TargetDetail } from "../api/types";
import { planetPath } from "../lib/planetLink";
import { moveServerHead } from "../seo";
import { useApi, type AsyncState } from "./useApi";
import { SAME_PAGE } from "./useRouteScroll";

/** The dossier that an address opens. A planet has many addresses: its row number, a TIC number,
    its star's name, any spelling of its own. Once the planet is known, the address becomes the one
    that will still open it tomorrow, so what a visitor copies or bookmarks lasts. That is the same
    page and not a visit to another: no new history entry, no second request, and the scroll
    position and the focus stay where they are. */
export function useTarget(id: string): AsyncState<TargetDetail> {
  const navigate = useNavigate();
  const { pathname, search, hash, state } = useLocation();
  // what the API was asked for, and what the address calls the same planet since
  const [page, setPage] = useState({ asked: id, now: id });
  if (id !== page.asked && id !== page.now) setPage({ asked: id, now: id });
  const detail = useApi<TargetDetail>(() => getTarget(page.asked), [page.asked]);

  // Only when a dossier arrives: right after a click on a sibling, the old one is still here.
  useEffect(() => {
    const lasting = detail.data?.candidate.preferred_id;
    if (!lasting || lasting === id) return;
    setPage((p) => ({ ...p, now: lasting }));
    const path = planetPath(lasting);
    moveServerHead(pathname, path);
    navigate({ pathname: path, search, hash }, { replace: true, state: { ...state, ...SAME_PAGE } });
  }, [detail.data]); // eslint-disable-line react-hooks/exhaustive-deps

  return detail;
}
