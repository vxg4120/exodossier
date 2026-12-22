import type { Qualifier } from "../api/types";
import { fmtQualified, qualifierTag, qualifierTitle } from "../lib/qualifiers";

/** A number with what kind of number it is: a limit carries its sign, an estimate or a minimum a
    word beside it, and the tooltip says why (lib/qualifiers.ts). A plain value prints bare. */
export function Qualified({
  attribute,
  value,
  qualifier,
}: {
  attribute: string;
  value: number | null | undefined;
  qualifier?: Qualifier | null;
}) {
  const tag = value == null ? null : qualifierTag(qualifier);
  return (
    <span title={value == null ? undefined : qualifierTitle(attribute, qualifier)}>
      {fmtQualified(value, qualifier)}
      {tag ? <span className="qual"> {tag}</span> : null}
    </span>
  );
}
