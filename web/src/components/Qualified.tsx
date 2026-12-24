import type { Qualifier } from "../api/types";
import { fmtQualified, qualifierTag, qualifierTitle } from "../lib/qualifiers";

/** A number with what kind of number it is: a limit carries its sign, an estimate or a minimum a
    word beside it, and the tooltip says why (lib/qualifiers.ts). A plain value prints bare. `margin`
    is how far off it can be (lib/margins.ts). */
export function Qualified({
  attribute,
  value,
  qualifier,
  margin,
}: {
  attribute: string;
  value: number | null | undefined;
  qualifier?: Qualifier | null;
  margin?: string | null;
}) {
  const tag = value == null ? null : qualifierTag(qualifier);
  return (
    <span title={value == null ? undefined : qualifierTitle(attribute, qualifier)}>
      {fmtQualified(value, qualifier)}
      {/* where a narrow column breaks it, the sign stays with its number */}
      {margin ? <> <span className="margin">{margin.replace("± ", "±\u00a0")}</span></> : null}
      {tag ? <span className="qual"> {tag}</span> : null}
    </span>
  );
}
