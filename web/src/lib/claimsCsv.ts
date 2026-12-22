/* A planet's claims as a spreadsheet, made in the browser from the answer the page already has. */
import type { AttributeGroup } from "../api/types";
import { setAsideReason } from "./claims";
import { kindWord } from "./qualifiers";

const COLUMNS = [
  "attribute",
  "value",
  "err_plus",
  "err_minus",
  "unit",
  "kind",
  "source",
  "citation",
  "link",
  "retrieved",
  "set_aside",
];

const PLAIN_NUMBER = /^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/;

/** One cell. A spreadsheet runs whatever begins with one of these signs as a formula, and the text
    comes from other people's tables; the apostrophe tells it that this is text. */
function cell(text: string): string {
  const safe = /^[=+\-@\t\r]/.test(text) && !PLAIN_NUMBER.test(text) ? `'${text}` : text;
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

/** One line for each claim, in the page's order. The values are the sources' own text, every digit
    of it, and the attributes and units have the API's names for them. */
export function claimsCsv(attributes: AttributeGroup[]): string {
  const rows = attributes.flatMap((g) =>
    g.assertions.map((a) => [
      g.attribute,
      a.value,
      a.err_plus?.toString() ?? "",
      a.err_minus?.toString() ?? "",
      g.unit ?? "",
      g.kind === "disposition" ? "verdict" : kindWord(a.qualifier),
      a.source,
      a.source_ref ?? "",
      a.source_url ?? "",
      a.observed_at?.slice(0, 10) ?? "",
      a.set_aside ? setAsideReason(a.set_aside).words : "",
    ]),
  );
  // the byte order mark tells Excel that this is UTF-8; without it "Gajdoš" comes out garbled
  return `\uFEFF${[COLUMNS, ...rows].map((r) => `${r.map(cell).join(",")}\r\n`).join("")}`;
}

/** "TRAPPIST-1_b_claims.csv": the planet's name, which stays when its number here changes, without
    the characters that a file name cannot hold. */
export function csvName(planet: string): string {
  return `${planet.trim().replace(/[\s\\/:*?"<>|]+/g, "_")}_claims.csv`;
}

export function downloadCsv(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  // not at once: some browsers read the address after this call has returned
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
