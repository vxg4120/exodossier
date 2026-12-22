import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from "react";
import { Link, useNavigate } from "react-router-dom";
import type { RomanField } from "../api/types";
import { useWidth } from "../hooks/useWidth";
import { fmtInt } from "../lib/format";

/** The panel never draws wider than this: beyond it the dots only drift apart. */
const MAX_SIZE = 560;
/** How far from a dot the pointer still finds it. */
const REACH_PX = 14;

/** Where a star of the panel lands on a square of `size` pixels: north up, east to the left, as
    the sky is seen. Exported for its unit test. */
export function place(x: number, y: number, half: number, size: number): [number, number] {
  const scale = size / (2 * half);
  return [size / 2 - x * scale, size / 2 - y * scale];
}

/** The star nearest to a point of the panel, or null when none is within reach. Of two equally
    near, the imaged one: it is the one drawn on top. Exported for its unit test. */
export function nearestStar(
  stars: RomanField["stars"],
  half: number,
  size: number,
  px: number,
  py: number,
): number | null {
  let best: number | null = null;
  let bestD = REACH_PX * REACH_PX;
  stars.forEach(([, x, y, n], i) => {
    const [sx, sy] = place(x, y, half, size);
    const d = (sx - px) ** 2 + (sy - py) ** 2;
    if (d < bestD || (d === bestD && best !== null && n > 0 && stars[best][3] === 0)) {
      best = i;
      bestD = d;
    }
  });
  return best;
}

/** What an arrow key means on the map, in arcminutes east and north: east is to the left. */
const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [1, 0],
  ArrowRight: [-1, 0],
  ArrowUp: [0, 1],
  ArrowDown: [0, -1],
};

/** The star an arrow key moves to: the nearest of those that lie more in its direction than to
    either side, the same star when there is none, and the one nearest the middle to begin with.
    Exported for its unit test. */
export function stepStar(
  stars: RomanField["stars"],
  from: number | null,
  key: string,
): number | null {
  const [east, north] = ARROWS[key];
  const [, x0, y0] = from === null ? ["", 0, 0] : stars[from];
  let best = from;
  let bestD = Infinity;
  stars.forEach(([, x, y], i) => {
    const dx = x - x0;
    const dy = y - y0;
    const along = dx * east + dy * north;
    if (from !== null && (along <= 0 || Math.abs(dx * north - dy * east) > along)) return;
    const d = dx * dx + dy * dy;
    if (d < bestD) {
      best = i;
      bestD = d;
    }
  });
  return best;
}

/** A round length for the scale bar: the largest of these that fits a quarter of the panel. */
export function scaleDegrees(half: number): number {
  const quarter = half / 60 / 2;
  return [5, 2, 1, 0.5].find((d) => d <= quarter) ?? 0.5;
}

/** One stretch of sky: every catalogued star in it, bright where a public Roman exposure
    contains it. Drawn on a canvas, because the Kepler field alone holds thousands of stars; the
    table further down the page lists the bright ones for anybody who cannot see the picture. */
export function RomanSky({ field }: { field: RomanField }) {
  const { half, stars, outlines } = field;
  const [ref, width] = useWidth<HTMLDivElement>(480);
  const size = Math.min(width, MAX_SIZE);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const navigate = useNavigate();
  // the star last pointed at, tapped or reached with the arrow keys, ringed and named under the
  // map; `named` while a mouse or the keyboard is on it, which also shows the name beside it
  const [picked, setPicked] = useState<number | null>(null);
  const [named, setNamed] = useState(false);
  // what pressed on the canvas, and on which star: a click says neither in every browser
  const press = useRef<{ mouse: boolean; star: number | null }>({ mouse: false, star: null });
  const radius = stars.length > 2000 ? 1.25 : 2.75;
  const [bar, barPx] = useMemo(() => {
    const deg = scaleDegrees(half);
    return [deg, (deg * 60 * size) / (2 * half)];
  }, [half, size]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(size * dpr);
    canvas.height = Math.round(size * dpr);
    const css = getComputedStyle(canvas);
    const token = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size, size);

    const signal = token("--signal", "#4da6ff");
    if (outlines.length > 0) paintOutlines(ctx, outlines, half, size, dpr, signal);
    // the stars still waiting first, so a waiting one never covers an imaged one
    for (const imaged of [false, true]) {
      ctx.fillStyle = imaged ? signal : token("--ink-ghost", "#5a6472");
      ctx.beginPath();
      for (const [, x, y, n] of stars) {
        if (n > 0 !== imaged) continue;
        const [px, py] = place(x, y, half, size);
        ctx.moveTo(px + radius, py);
        ctx.arc(px, py, radius, 0, 2 * Math.PI);
      }
      ctx.fill();
    }
  }, [stars, outlines, half, size, radius]);

  const find = (e: MouseEvent<HTMLCanvasElement>): number | null => {
    const box = e.currentTarget.getBoundingClientRect();
    return nearestStar(stars, half, size, e.clientX - box.left, e.clientY - box.top);
  };
  const star = picked === null ? null : stars[picked];
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key in ARROWS) {
      e.preventDefault(); // the page would scroll
      setPicked((was) => stepStar(stars, was, e.key));
      setNamed(true);
    } else if (e.key === "Enter" && star) {
      navigate(starHref(star[0]));
    }
  };

  return (
    <figure className="sky">
      <figcaption className="story__subhead">
        {field.title} · {fmtInt(field.imaged)} of {fmtInt(stars.length)} imaged
      </figcaption>
      <div className="sky__wrap" ref={ref}>
        <div
          className="sky__plot"
          style={{ width: size, height: size }}
          role="application"
          aria-label={`${field.title}: arrow keys move from star to star, Enter opens the star's page`}
          tabIndex={0}
          onKeyDown={onKeyDown}
          onBlur={() => setNamed(false)}
        >
          <canvas
            ref={canvasRef}
            role="img"
            aria-label={`Map of the ${field.title.toLowerCase()}: ${fmtInt(field.imaged)} of ${fmtInt(stars.length)} catalogued stars fall inside public Roman exposures`}
            style={{ width: size, height: size, cursor: named ? "pointer" : undefined }}
            onPointerMove={(e) => {
              if (e.pointerType !== "mouse") return;
              const i = find(e);
              setPicked((was) => i ?? was);
              setNamed(i !== null);
            }}
            onPointerLeave={() => setNamed(false)}
            onPointerDown={(e) => {
              press.current = { mouse: e.pointerType === "mouse", star: find(e) };
            }}
            onClick={(e) => {
              // a mouse has read the name already and opens the star it pressed on; a finger has
              // not, so its tap picks the star and the line below offers the page
              const i = find(e);
              if (i === null) return;
              if (!press.current.mouse) setPicked(i);
              else if (i === press.current.star) navigate(starHref(stars[i][0]));
            }}
          />
          {star ? (
            <Marker at={place(star[1], star[2], half, size)} size={size}>
              {named ? (
                <>
                  <div className="hm-tip__v">{star[0]}</div>
                  <div className="hm-tip__k">{starNote(star[3])}</div>
                </>
              ) : null}
            </Marker>
          ) : null}
          <svg className="sky__marks" width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
            <text className="story-axis" x={size / 2} y={14} textAnchor="middle">
              N
            </text>
            <text className="story-axis" x={8} y={size / 2 + 4}>
              E
            </text>
            <line className="sky__bar" x1={10} x2={10 + barPx} y1={size - 12} y2={size - 12} />
            <text className="story-axis" x={10} y={size - 18}>
              {bar}°
            </text>
          </svg>
        </div>
      </div>
      <p className="sky__readout hint" role="status">
        {star ? (
          <>
            <Link to={starHref(star[0])} className="mono-hi">
              {star[0]}
            </Link>{" "}
            {starNote(star[3])}
          </>
        ) : (
          "Point at a star, tap it or use the arrow keys to see its name."
        )}
      </p>
    </figure>
  );
}

function starHref(name: string): string {
  return `/target/${encodeURIComponent(name)}`;
}

function starNote(n: number): string {
  if (n === 0) return "not in a public exposure yet";
  return n === 1 ? "in 1 public exposure" : `in ${fmtInt(n)} public exposures`;
}

/** The ring around the picked star, with its name beside it: on the side of the star that has
    the room, so the name never leaves the map. */
function Marker({
  at: [x, y],
  size,
  children,
}: {
  at: [number, number];
  size: number;
  children: ReactNode;
}) {
  const side = x > size / 2 ? { right: size - x + 12 } : { left: x + 12 };
  const level = y > size / 2 ? { bottom: size - y + 12 } : { top: y + 12 };
  return (
    <>
      <span className="sky__ring" style={{ left: x, top: y }} aria-hidden="true" />
      {children ? (
        <div className="hm-tip sky__tip" style={{ ...side, ...level }}>
          {children}
        </div>
      ) : null}
    </>
  );
}

/** The detectors as one flat wash however many of them overlap: filled solid on a layer of their
    own, then laid down once at a low opacity. */
function paintOutlines(
  ctx: CanvasRenderingContext2D,
  outlines: number[][],
  half: number,
  size: number,
  dpr: number,
  color: string,
) {
  const layer = document.createElement("canvas");
  layer.width = Math.round(size * dpr);
  layer.height = Math.round(size * dpr);
  const wash = layer.getContext("2d");
  if (!wash) return;
  wash.setTransform(dpr, 0, 0, dpr, 0, 0);
  wash.fillStyle = color;
  for (const corners of outlines) {
    wash.beginPath();
    for (let i = 0; i < 8; i += 2) {
      const [px, py] = place(corners[i], corners[i + 1], half, size);
      if (i === 0) wash.moveTo(px, py);
      else wash.lineTo(px, py);
    }
    wash.closePath();
    wash.fill();
  }
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 0.16;
  ctx.drawImage(layer, 0, 0);
  ctx.restore();
}
