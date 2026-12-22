import { fmtSigma, SURE } from "../lib/margins";

/** How far apart two numbers are by their margins, in the colour of a disagreement from where the
    margins do not explain it. */
export function Sigma({ sigma, title }: { sigma: number; title?: string }) {
  return (
    <span className="num" style={sigma >= SURE ? { color: "var(--conflict)" } : undefined} title={title}>
      {fmtSigma(sigma)}
    </span>
  );
}
