// src/components/viewers/volume/maskDrawing.ts
//
// What the contour and border tools of VolumeSlices draw (e.g. the masks of
// MaskDrawWizard; server: emwrap.base.mask_draw): closed contours on Z
// sections and the lower / upper borders of a lamella as straight lines on
// Y or X sections, with the plane of each border (as the server's
// border_plane) to show it on every section.
//
// Points are in voxels of their section (voxel i spans [i, i + 1)): a Z
// section x, y; a Y section x, z; an X section z, y (volumeMath.HV).
import type { Axis, Vec3 } from "./volumeMath";

/** A closed contour on the Z slice z. */
export type SliceContour = { z: number; points: [number, number][] };

/** A border of the lamella ("low": smaller Z, "high"), a line on the Y or
 * X slice `index`. */
export type SliceBorder = { side: "low" | "high"; axis: "y" | "x"; index: number;
                            points: [[number, number], [number, number]] };

/** What the tools draw: one contour per Z slice at most and the border
 * lines. `fill`: the color of the region of the contours between the
 * borders, drawn translucent over the sections (null: not filled). */
export type SliceDrawing = {
  contours: SliceContour[];
  borders: SliceBorder[];
  fill?: string | null;
};

/** z = a + gx x + gy y (voxels). */
export type Plane = { a: number; gx: number; gy: number };

/** Distance from p to the segment ab, and the parameter t of the nearest point. */
export function segmentDistance(p: [number, number], a: [number, number], b: [number, number]): [number, number] {
  const dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy;
  const t = L2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2)) : 0;
  return [Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy), t];
}

/** Where a closed polygon crosses the line v = c (points h, v; uIndex: the
 * coordinate returned): the u of the crossings. */
export function crossings(points: [number, number][], c: number, uIndex: 0 | 1): number[] {
  const out: number[] = [], vIndex = uIndex === 0 ? 1 : 0;
  for (let i = 0; i < points.length; i++) {
    const a = points[i], b = points[(i + 1) % points.length];
    if ((a[vIndex] > c) !== (b[vIndex] > c)) {
      out.push(a[uIndex] + ((c - a[vIndex]) * (b[uIndex] - a[uIndex])) / (b[vIndex] - a[vIndex]));
    }
  }
  return out;
}

/** The Z of a point of a border line (Y section: its v; X section: its h). */
export const borderZ = (b: Pick<SliceBorder, "axis">, q: [number, number]) => (b.axis === "y" ? q[1] : q[0]);
const meanZ = (b: SliceBorder) => (borderZ(b, b.points[0]) + borderZ(b, b.points[1])) / 2;

/** The ends of a border line as (x, y, z) voxels. */
function borderPoints(b: SliceBorder): Vec3[] {
  const c = b.index + 0.5;
  return b.points.map(([h, v]) => (b.axis === "y" ? { x: h, y: c, z: v } : { x: c, y: v, z: h }));
}

/** The plane through the ends of the lines (least squares, as the server):
 * no tilt along X (Y) when all the ends have the same x (y). */
export function borderPlane(lines: SliceBorder[]): Plane | null {
  const P = lines.flatMap(borderPoints);
  if (!P.length) return null;
  const spread = (k: "x" | "y") => Math.max(...P.map((p) => p[k])) - Math.min(...P.map((p) => p[k])) > 1e-6;
  const used = (["x", "y"] as const).filter(spread);
  // Normal equations of z = a + sum g_k k, centered (well conditioned)
  const mean = (f: (p: Vec3) => number) => P.reduce((s, p) => s + f(p), 0) / P.length;
  const m = { x: mean((p) => p.x), y: mean((p) => p.y), z: mean((p) => p.z) };
  const g: Record<"x" | "y", number> = { x: 0, y: 0 };
  if (used.length === 1) {
    const k = used[0];
    const sxx = P.reduce((s, p) => s + (p[k] - m[k]) ** 2, 0);
    g[k] = P.reduce((s, p) => s + (p[k] - m[k]) * (p.z - m.z), 0) / sxx;
  } else if (used.length === 2) {
    const S = (u: "x" | "y" | "z", w: "x" | "y" | "z") => P.reduce((s, p) => s + (p[u] - m[u]) * (p[w] - m[w]), 0);
    const sxx = S("x", "x"), syy = S("y", "y"), sxy = S("x", "y"), sxz = S("x", "z"), syz = S("y", "z");
    const det = sxx * syy - sxy * sxy;
    if (Math.abs(det) > 1e-9) {
      g.x = (sxz * syy - syz * sxy) / det;
      g.y = (syz * sxx - sxz * sxy) / det;
    }
  }
  return { a: m.z - g.x * m.x - g.y * m.y, gx: g.x, gy: g.y };
}

/** The planes of the lower and upper borders (null: not drawn). */
export function borderPlanes(borders: SliceBorder[]): { low: Plane | null; high: Plane | null } {
  return {
    low: borderPlane(borders.filter((b) => b.side === "low")),
    high: borderPlane(borders.filter((b) => b.side === "high")),
  };
}

export const planeZ = (p: Plane, x: number, y: number) => p.a + p.gx * x + p.gy * y;

/** The borders with a new line on its section: at most two per section,
 * the lower one "low". A third one replaces the line of the section nearest
 * to it; the first one of a section takes the side of the borders already
 * drawn nearest to it (by mean Z), else "low" in the lower half of the box. */
export function addBorder(borders: SliceBorder[], line: Omit<SliceBorder, "side">, depth: number): SliceBorder[] {
  const same = (b: SliceBorder) => b.axis === line.axis && b.index === line.index;
  let here = borders.filter(same);
  const others = borders.filter((b) => !same(b));
  const z = meanZ({ ...line, side: "low" });
  if (here.length >= 2) {
    const far = here.reduce((f, b) => (Math.abs(meanZ(b) - z) > Math.abs(meanZ(f) - z) ? b : f));
    here = [far];
  }
  let side: SliceBorder["side"];
  if (here.length) {
    side = here[0].side === "low" ? "high" : "low";
  } else {
    const near = (s: SliceBorder["side"]) => {
      const zs = others.filter((b) => b.side === s).map(meanZ);
      return zs.length ? Math.min(...zs.map((v) => Math.abs(v - z))) : Infinity;
    };
    const dl = near("low"), dh = near("high");
    side = dl === Infinity && dh === Infinity ? (z < depth / 2 ? "low" : "high") : dl <= dh ? "low" : "high";
  }
  let mine: SliceBorder[] = [...here, { ...line, side }];
  // On a section, the lower line is the lower border
  if (mine.length === 2 && meanZ(mine.find((b) => b.side === "low")!) > meanZ(mine.find((b) => b.side === "high")!)) {
    mine = mine.map((b) => ({ ...b, side: b.side === "low" ? "high" : "low" }));
  }
  return [...others, ...mine];
}

/** The section axes of a border's section. */
export const isBorderAxis = (a: Axis): a is "x" | "y" => a === "x" || a === "y";

/** Signed distance (voxels) of (h, v) to the edges of a closed polygon,
 * negative inside (even-odd rule), as the server's contour_sdf. */
export function polygonSdf(pts: [number, number][], h: number, v: number): number {
  let d2 = Infinity, inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [h0, v0] = pts[j], [h1, v1] = pts[i];
    const dh = h1 - h0, dv = v1 - v0, L2 = dh * dh + dv * dv;
    const t = L2 ? Math.max(0, Math.min(1, ((h - h0) * dh + (v - v0) * dv) / L2)) : 0;
    d2 = Math.min(d2, (h - h0 - t * dh) ** 2 + (v - v0 - t * dv) ** 2);
    if (dv !== 0 && (v0 > v) !== (v1 > v) && h < h0 + ((v - v0) * dh) / dv) inside = !inside;
  }
  const d = Math.sqrt(d2);
  return inside ? -d : d;
}

/** Inside the region of the Z contours at (x, y, z) (as the server: the
 * signed distances interpolated linearly in Z between the two contours
 * around z, the nearest one beyond the first and last); `sorted` by z. */
export function insideContours(sorted: SliceContour[], x: number, y: number, z: number): boolean {
  const n = sorted.length;
  if (!n) return false;
  let j = 0;
  while (j < n && sorted[j].z + 0.5 <= z) j++;
  if (j === 0) return polygonSdf(sorted[0].points, x, y) <= 0;
  if (j === n) return polygonSdf(sorted[n - 1].points, x, y) <= 0;
  const c0 = sorted[j - 1].z + 0.5, c1 = sorted[j].z + 0.5, t = (z - c0) / (c1 - c0);
  return (1 - t) * polygonSdf(sorted[j - 1].points, x, y) + t * polygonSdf(sorted[j].points, x, y) <= 0;
}

/** Between the borders at (x, y, z). */
export function insideBorders(planes: { low: Plane | null; high: Plane | null },
                              x: number, y: number, z: number): boolean {
  let lo = planes.low ? planeZ(planes.low, x, y) : -Infinity;
  let hi = planes.high ? planeZ(planes.high, x, y) : Infinity;
  if (planes.low && planes.high && lo > hi) [lo, hi] = [hi, lo];
  return z >= lo && z <= hi;
}

/** Most cells along a side of a section for the region of a drawing (its
 * fill and the shade outside the borders); one per voxel below. */
const REGION_CELLS = 128;
/** Opacity of the region fill, and of the shade outside the borders. */
const FILL_OPACITY = 0.35;
const SHADE_OPACITY = 0.45;
// The region images of each drawing, by section and slice
const regionCache = new WeakMap<SliceDrawing, Map<string, HTMLCanvasElement | null>>();

/** The region of a drawing on the slice `key` of section a (`size`: the
 * section sizes in voxels), on cells (one canvas pixel each, at most
 * REGION_CELLS per side), to draw stretched over the section: the fill
 * color inside the contours and between the borders, a shade outside the
 * borders; null when there is nothing to show. Cached per
 * drawing (a new drawing object, new images): the Slices tab and the 3D
 * planes share them. */
export function regionImage(d: SliceDrawing, a: Axis, key: number,
                            size: Record<Axis, [number, number]>): HTMLCanvasElement | null {
  let cache = regionCache.get(d);
  if (!cache) regionCache.set(d, cache = new Map());
  const id = `${a}:${key}`;
  if (cache.has(id)) return cache.get(id)!;
  const planes = borderPlanes(d.borders);
  const contours = [...d.contours].sort((x, y) => x.z - y.z);
  const bounded = Boolean(planes.low || planes.high);
  const fill = d.fill && contours.length ? d.fill : null;
  let img: HTMLCanvasElement | null = null;
  if (fill || bounded) {
    const [W, H] = size[a];
    const nw = Math.max(1, Math.min(REGION_CELLS, Math.round(W))), nh = Math.max(1, Math.min(REGION_CELLS, Math.round(H)));
    img = document.createElement("canvas");
    img.width = nw;
    img.height = nh;
    const g = img.getContext("2d")!, c = key + 0.5;
    const px = g.createImageData(nw, nh), out = px.data;
    // The fill color (CSS hex), as RGB bytes
    const hex = (fill ?? "#000000").replace("#", "");
    const rgb = hex.length === 3 ? [...hex].map((ch) => parseInt(ch + ch, 16))
      : [0, 2, 4].map((o) => parseInt(hex.slice(o, o + 2), 16));
    const fillA = Math.round(FILL_OPACITY * 255), shadeA = Math.round(SHADE_OPACITY * 255);
    for (let j = 0; j < nh; j++) {
      const vv = ((j + 0.5) * H) / nh;
      for (let i = 0; i < nw; i++) {
        const h = ((i + 0.5) * W) / nw, o = 4 * (j * nw + i);
        // The voxel (x, y, z) of the cell of this section
        const [x, y, z] = a === "z" ? [h, vv, c] : a === "y" ? [h, c, vv] : [c, vv, h];
        if (!insideBorders(planes, x, y, z)) {
          out[o + 3] = shadeA;
        } else if (fill && insideContours(contours, x, y, z)) {
          out[o] = rgb[0]; out[o + 1] = rgb[1]; out[o + 2] = rgb[2]; out[o + 3] = fillA;
        }
      }
    }
    g.putImageData(px, 0, 0);
  }
  cache.set(id, img);
  return img;
}

/** The drawing moved by delta (voxels): the contours and the border lines
 * (Z by whole slices, as the contours are on slices; the slice of a line
 * on a Y / X section by whole slices too), kept inside the box. */
export function translateDrawing(d: SliceDrawing, delta: Vec3, dim: Vec3): SliceDrawing {
  const dz = Math.round(delta.z);
  const clamp = (v: number, n: number) => Math.max(0, Math.min(n - 1, v));
  const contours = new Map<number, SliceContour>();
  for (const c of d.contours) {
    const z = clamp(c.z + dz, dim.z);
    contours.set(z, { z, points: c.points.map(([x, y]) => [x + delta.x, y + delta.y] as [number, number]) });
  }
  const borders = d.borders.map((b): SliceBorder => (b.axis === "y"
    ? { ...b, index: clamp(Math.round(b.index + delta.y), dim.y),
        points: b.points.map(([x, z]) => [x + delta.x, z + dz]) as SliceBorder["points"] }
    : { ...b, index: clamp(Math.round(b.index + delta.x), dim.x),
        points: b.points.map(([z, y]) => [z + dz, y + delta.y]) as SliceBorder["points"] }));
  return { ...d, contours: [...contours.values()].sort((x, y) => x.z - y.z), borders };
}

/** The Z slices of the contours, sorted. */
export const contourSlices = (d: SliceDrawing | null | undefined): number[] =>
  (d?.contours ?? []).map((c) => c.z).sort((a, b) => a - b);

/** Most grid cells along a side when tracing an interpolated contour, and
 * the most points it keeps. */
const TRACE_CELLS = 192;
const TRACE_MAX_POINTS = 60;

/** The outline of the region of the Z contours on the slice z (a W x H
 * section): a copy of the contour of the slice, or of the nearest one
 * beyond the first and the last; between two contours, the zero line of
 * their interpolated signed distance (as the region: insideContours),
 * traced on a grid (marching squares) and simplified, its largest loop. So
 * "Contour here" starts from what the interpolation already gives. Points
 * in voxels of the Z section; null without contours or region. */
export function interpolatedContour(contours: SliceContour[], z: number, W: number, H: number): [number, number][] | null {
  const sorted = [...contours].sort((a, b) => a.z - b.z), n = sorted.length;
  if (!n) return null;
  const copy = (c: SliceContour) => c.points.map(([x, y]) => [x, y] as [number, number]);
  const c = z + 0.5;
  if (c <= sorted[0].z + 0.5) return copy(sorted[0]);
  if (c >= sorted[n - 1].z + 0.5) return copy(sorted[n - 1]);
  let j = 0;
  while (sorted[j].z + 0.5 <= c) j++;
  const A = sorted[j - 1], B = sorted[j];
  if (A.z === z) return copy(A);
  const t = (c - (A.z + 0.5)) / ((B.z + 0.5) - (A.z + 0.5));
  const f = (x: number, y: number) => (1 - t) * polygonSdf(A.points, x, y) + t * polygonSdf(B.points, x, y);
  // The grid: over both contours (outside of them both distances are > 0)
  const all = [...A.points, ...B.points];
  const s = Math.max(1, Math.max(W, H) / TRACE_CELLS);
  const x0 = Math.max(0, Math.min(...all.map((p) => p[0])) - 2 * s), x1 = Math.min(W, Math.max(...all.map((p) => p[0])) + 2 * s);
  const y0 = Math.max(0, Math.min(...all.map((p) => p[1])) - 2 * s), y1 = Math.min(H, Math.max(...all.map((p) => p[1])) + 2 * s);
  const nx = Math.max(2, Math.ceil((x1 - x0) / s) + 1), ny = Math.max(2, Math.ceil((y1 - y0) / s) + 1);
  const gx = (i: number) => x0 + i * s, gy = (k: number) => y0 + k * s;
  const v = new Float64Array(nx * ny);
  for (let k = 0; k < ny; k++) {
    for (let i = 0; i < nx; i++) {
      // The box edges are outside (closed loops where the region touches them)
      v[k * nx + i] = i === 0 || k === 0 || i === nx - 1 || k === ny - 1 ? 1 : f(gx(i), gy(k));
    }
  }
  const val = (i: number, k: number) => v[k * nx + i];
  // Marching squares: the crossing point of each grid edge ("h" from (i, k)
  // to (i + 1, k), "v" from (i, k) to (i, k + 1)), and the segments
  const point = (e: string): [number, number] => {
    const [kind, si, sk] = e.split(",");
    const i = +si, k = +sk, i2 = kind === "h" ? i + 1 : i, k2 = kind === "h" ? k : k + 1;
    const a = val(i, k), b = val(i2, k2), u = a / (a - b);
    return [gx(i) + u * (gx(i2) - gx(i)), gy(k) + u * (gy(k2) - gy(k))];
  };
  const links = new Map<string, string[]>();
  const link = (p: string, q: string) => {
    (links.get(p) ?? links.set(p, []).get(p)!).push(q);
    (links.get(q) ?? links.set(q, []).get(q)!).push(p);
  };
  for (let k = 0; k < ny - 1; k++) {
    for (let i = 0; i < nx - 1; i++) {
      const a = val(i, k) <= 0, b = val(i + 1, k) <= 0, cc = val(i + 1, k + 1) <= 0, d = val(i, k + 1) <= 0;
      const top = `h,${i},${k}`, right = `v,${i + 1},${k}`, bottom = `h,${i},${k + 1}`, left = `v,${i},${k}`;
      const cut = [a !== b && top, b !== cc && right, d !== cc && bottom, a !== d && left].filter(Boolean) as string[];
      if (cut.length === 2) {
        link(cut[0], cut[1]);
      } else if (cut.length === 4) {
        // Saddle: decided by the center
        const center = (val(i, k) + val(i + 1, k) + val(i + 1, k + 1) + val(i, k + 1)) / 4 <= 0;
        if (a === center) { link(top, right); link(bottom, left); } else { link(top, left); link(right, bottom); }
      }
    }
  }
  // The loops, the largest one
  const seen = new Set<string>();
  let best: [number, number][] | null = null, bestArea = 0;
  for (const start of links.keys()) {
    if (seen.has(start)) continue;
    const loop: string[] = [];
    let prev = "", cur = start;
    while (cur && !seen.has(cur)) {
      seen.add(cur);
      loop.push(cur);
      const next = (links.get(cur) ?? []).find((q) => q !== prev && !seen.has(q)) ?? "";
      prev = cur;
      cur = next;
    }
    if (loop.length < 3) continue;
    const pts = loop.map(point);
    const area = Math.abs(pts.reduce((sum, p, m) => {
      const q = pts[(m + 1) % pts.length];
      return sum + p[0] * q[1] - q[0] * p[1];
    }, 0)) / 2;
    if (area > bestArea) { best = pts; bestArea = area; }
  }
  if (!best) return null;
  // Simplified (closed Douglas-Peucker), at most TRACE_MAX_POINTS points
  let tol = Math.max(0.75, 0.6 * s), out = simplifyClosed(best, tol);
  while (out.length > TRACE_MAX_POINTS) out = simplifyClosed(best, tol *= 1.5);
  return out.length >= 3 ? out : null;
}

/** Douglas-Peucker of a closed polygon: split at the point farthest from
 * the first one, each half simplified. */
function simplifyClosed(pts: [number, number][], tol: number): [number, number][] {
  if (pts.length <= 4) return pts;
  let far = 0, fd = -1;
  for (let i = 1; i < pts.length; i++) {
    const d = Math.hypot(pts[i][0] - pts[0][0], pts[i][1] - pts[0][1]);
    if (d > fd) { fd = d; far = i; }
  }
  const dp = (seq: [number, number][]): [number, number][] => {
    if (seq.length <= 2) return seq;
    let idx = 0, dmax = 0;
    for (let i = 1; i < seq.length - 1; i++) {
      const d = segmentDistance(seq[i], seq[0], seq[seq.length - 1])[0];
      if (d > dmax) { dmax = d; idx = i; }
    }
    if (dmax <= tol) return [seq[0], seq[seq.length - 1]];
    return [...dp(seq.slice(0, idx + 1)).slice(0, -1), ...dp(seq.slice(idx))];
  };
  const first = dp(pts.slice(0, far + 1)), second = dp([...pts.slice(far), pts[0]]);
  return [...first.slice(0, -1), ...second.slice(0, -1)];
}

/** Tests of a point (x, y, z voxels, the voxel i spans [i, i + 1)) against
 * a drawing, as the job draws it: in the region of its Z contours, and
 * between its borders (true without borders). E.g. MaskDrawWizard colors
 * the particles by the mask being drawn. */
export function drawingTester(d: SliceDrawing) {
  const sorted = [...d.contours].sort((a, b) => a.z - b.z);
  const planes = borderPlanes(d.borders);
  return {
    inRegion: (x: number, y: number, z: number) => insideContours(sorted, x, y, z),
    between: (x: number, y: number, z: number) => insideBorders(planes, x, y, z),
  };
}
