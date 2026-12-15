// src/components/viewers/volume/PickZoom.tsx
//
// The zoom view of VolumeViewer's Slices tab, in the free cell right of the
// Y section: a window of the volume enlarged, at full resolution (the host's
// crops, with the slab, the low-pass and the contrast of the sections), on
// its Z, Y or X section, drawn as the sections are: the vertical axis of the
// section goes up the view (py / vAt).
// With the pick tool (a host `onPicks`, e.g. ManualPickWizard) it is the
// selected pick (a window of 2.5 times the particle), to centre it finely:
// drag it, or click where its centre is. Without a selected pick it shows
// the position of the sliders, and a click picks there. A drag that starts
// on a pick moves that pick; one that starts off the picks, with the left
// or the right button, moves the view (it never picks). A right-click on a
// pick removes it, as on the sections.
// With the select tool (`onPoint`, no picks to edit) it is the position of
// the sliders (a window of `half` voxels around it) with the particles of
// the sections: a click goes to that point (or selects the particle there)
// and a drag moves the view.
import { useEffect, useRef, useState, type PointerEvent } from "react";
import styles from "../VolumeViewer.module.css";
import {
  HV, clampVox, type Axis, type CropRequest, type Vec3, type VolumeCoordinates, type VolumeCrop,
} from "./volumeMath";
import {
  PICK_COLOR, PICK_RADIUS, PICK_SELECTED_COLOR, inVolume, movePick, newPick, pickSection, pickVoxel, strokePick,
  type VolumePick,
} from "./picking";

type Props = {
  dim: Vec3;
  /** Side of the (square) view, CSS px. */
  side: number;
  /** The position of the sliders (voxels): the centre without a selected pick. */
  pos: Vec3;
  /** The slices shown without a selected pick (pos by default): the
   * position of the select tool once it settles, so moving a slider does
   * not ask for a crop of every slice. Always slices of the position, not
   * the nearest ones with an image. */
  shown?: Vec3;
  /** Half the width of the view in voxels (2.5 times the pick radius). */
  half?: number;
  /** Without picks to edit: a click goes to that point of the section. */
  onPoint?: (p: Partial<Vec3>) => void;
  /** Color of the mark of the position, drawn over a dark edge (a fine
   * white one without it). */
  positionColor?: string;
  /** The particles of the sections (null: none or hidden), drawn as there:
   * those within `tolerance` slices, in `color` or that of their set, the
   * selected one (`selected`) in red; onSelect: one was clicked. */
  particles?: {
    coords: VolumeCoordinates;
    tolerance: number;
    color: string;
    set?: number[] | null;
    setColors?: string[] | null;
    setShown?: boolean[] | null;
    selected: number;
    onSelect?: (index: number) => void;
  } | null;
  picks: VolumePick[] | null;
  /** Index of the selected pick (-1: none). */
  selected: number;
  /** The picks after a change here, and the selected one. */
  onPicks?: (picks: VolumePick[], selected: number) => void;
  /** Another pick selected here (clicked). */
  onSelect?: (index: number) => void;
  /** The voxel of the pick changed here (the sections go there). */
  onPosition?: (p: Vec3) => void;
  /** Sphere radius of the picks (voxels) and the colors of their sets. */
  pickRadius: number;
  pickColors: string[] | null;
  /** The host's fields of a new pick. */
  pickTemplate?: Record<string, unknown> | null;
  /** The full-resolution crops of the sections (null: none, no picture). */
  loadCrop: ((r: CropRequest) => Promise<VolumeCrop>) | null;
  /** Low-pass (voxels) and slab (slices) of the sections. */
  sigma: number;
  slab: number;
  /** Voxels per pixel of the slice images of an axis (their contrast). */
  thumbBinning: (a: Axis) => number;
  /** CSS filter of the section images (contrast, brightness, inversion). */
  filter: string;
  /** Size of a voxel (Å), null: unknown. */
  angpix: number | null;
};

type Kept = { axis: Axis; index: number; sigma: number; slab: number; crop: VolumeCrop };
// A drag: of the pick `which` (the view stays as it was at the press), or
// of the view (the press was off the picks; a click when it does not move)
type Drag =
  | { type: "pick"; which: number; orig: VolumePick; centre: Vec3; index: number; x: number; y: number;
      draft: VolumePick | null }
  | { type: "view"; button: number; x: number; y: number; lx: number; ly: number; moved: boolean };

const ZOOM_AXES: Axis[] = ["z", "y", "x"];

export default function PickZoom(props: Props) {
  const { dim, side, pos, picks, selected, loadCrop, sigma, slab } = props;
  const [axis, setAxis] = useState<Axis>("z");
  const [, redraw] = useState(0);
  const imgRef = useRef<HTMLCanvasElement>(null);
  const ovRef = useRef<HTMLCanvasElement>(null);
  const kept = useRef<Kept | null>(null);
  const busy = useRef(false);
  const asked = useRef("");
  const drag = useRef<Drag | null>(null);
  // How far the view was moved from its centre (voxels of the section),
  // until the centre is another one (`key`)
  const pan = useRef({ key: "", h: 0, v: 0 });
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  const R = props.pickRadius > 0 ? props.pickRadius : PICK_RADIUS;
  const sel = picks && selected >= 0 ? picks[selected] ?? null : null;
  const d = drag.current;
  const [ha, va] = HV[axis];
  // The centre and the slice of the view: of the selected pick, else the
  // position, moved by the drags of the view until it is another pick or
  // position; they stay while a pick is dragged
  const base: Vec3 = sel ? { x: sel.x + 0.5, y: sel.y + 0.5, z: sel.z + 0.5 }
    : { x: pos.x + 0.5, y: pos.y + 0.5, z: pos.z + 0.5 };
  const baseKey = [axis, selected, base.x, base.y, base.z].join("|");
  if (pan.current.key !== baseKey) pan.current = { key: baseKey, h: 0, v: 0 };
  const centre: Vec3 = d?.type === "pick" ? d.centre
    : { ...base, [ha]: base[ha] + pan.current.h, [va]: base[va] + pan.current.v };
  const index = d?.type === "pick" ? d.index : sel ? pickVoxel(sel, dim)[axis] : (props.shown ?? pos)[axis];
  // The pick drawn as the selected one: the dragged one, else the selected
  const main = d?.type === "pick" ? d.which : sel ? selected : -1;
  const half = Math.max(10, props.half ?? 2.5 * R);
  // Something is done here with the mouse: picks are edited, or points chosen
  const active = Boolean(props.onPicks || props.onPoint);
  /** The particles of the sections near the slice shown, with their place
   * in the view (px). */
  const dots = () => {
    const P = props.particles, out: { i: number; x: number; y: number }[] = [];
    if (!P) return out;
    const C = P.coords;
    for (let i = 0; i < C.x.length; i++) {
      if (Math.abs(C[axis][i] - index) > P.tolerance) continue;
      if (P.set && P.setShown && !P.setShown[P.set[i]]) continue;
      const x = (C[ha][i] + 0.5 - h0) * k, y = py(C[va][i] + 0.5);
      if (x < -8 || y < -8 || x > side + 8 || y > side + 8) continue;
      out.push({ i, x, y });
    }
    return out;
  };
  const h0 = centre[ha] - half, v0 = centre[va] - half, k = side / (2 * half);
  // The vertical axis of the section goes up the view, as on the sections:
  // the px of a voxel v, and the voxel at the px y
  const py = (v: number) => side - (v - v0) * k;
  const vAt = (y: number) => v0 + (side - y) / k;

  const draw = () => {
    const img = imgRef.current, ov = ovRef.current;
    if (!img || !ov) return;
    const dpr = window.devicePixelRatio || 1, px = Math.round(side * dpr);
    for (const c of [img, ov]) {
      if (c.width !== px || c.height !== px) {
        c.width = px;
        c.height = px;
      }
    }
    const g = img.getContext("2d")!, o = ov.getContext("2d")!;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.fillStyle = "#000";
    g.fillRect(0, 0, side, side);
    // The kept picture where it is in the window (that of another slice
    // until the one asked for comes)
    const c = kept.current;
    if (c && c.axis === axis) {
      g.imageSmoothingEnabled = true;
      g.imageSmoothingQuality = "high";
      // The rows of the crop go up the view (its first row: the lowest voxels)
      g.save();
      g.translate((c.crop.x0 - h0) * k, py(c.crop.y0));
      g.scale(1, -1);
      g.drawImage(c.crop.image, 0, 0, c.crop.w * k, c.crop.h * k);
      g.restore();
    }
    o.setTransform(dpr, 0, 0, dpr, 0, 0);
    o.clearRect(0, 0, side, side);
    // The picks as on the sections: a fine circle where the slice cuts the
    // sphere (solid on the slice of the centre, dashed on the others); the
    // selected one thicker, in the color of the selection, with four ticks,
    // the others fainter
    const circle = (pk: VolumePick, main: boolean) => {
      const s = pickSection(pk, axis, index, R);
      if (!s) return;
      const cx = (s.h - h0) * k, cy = py(s.v), r = s.r * k;
      if (cx < -r || cy < -r || cx > side + r || cy > side + r) return;
      o.globalAlpha = main ? 1 : 0.55;
      const color = main ? PICK_SELECTED_COLOR : props.pickColors?.[pk.set ?? 0] ?? PICK_COLOR;
      const width = main ? 2.5 : 1.5;
      o.setLineDash(Math.abs(s.off) <= 0.5 ? [] : [4, 3]);
      o.beginPath();
      o.arc(cx, cy, r, 0, 2 * Math.PI);
      strokePick(o, color, width);
      if (!main) return;
      const t = Math.min(8, r / 4);
      o.setLineDash([]);
      o.beginPath();
      for (const [ux, uy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        o.moveTo(cx + ux * (r - t), cy + uy * (r - t));
        o.lineTo(cx + ux * (r + t), cy + uy * (r + t));
      }
      strokePick(o, color, width);
    };
    o.save();
    // The particles, as on the sections
    const P = props.particles;
    if (P) {
      for (const q of dots()) {
        const on = q.i === P.selected;
        o.beginPath();
        o.arc(q.x, q.y, on ? 4 : 2.5, 0, 2 * Math.PI);
        o.fillStyle = on ? "#ff3b30" : (P.set && P.setColors ? P.setColors[P.set[q.i]] ?? P.color : P.color);
        o.fill();
        o.lineWidth = 1;
        o.strokeStyle = "rgba(0,0,0,.6)";
        o.stroke();
      }
    }
    picks?.forEach((pk, i) => { if (i !== main) circle(pk, false); });
    const shown = d?.type === "pick" ? d.draft ?? d.orig : sel;
    if (shown) {
      circle(shown, true);
    } else {
      // The position (where it is when the view was moved): a fine cross,
      // open at its centre
      const mx = (base[ha] - h0) * k, my = py(base[va]);
      o.beginPath();
      for (const [ux, uy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        o.moveTo(mx + ux * 6, my + uy * 6);
        o.lineTo(mx + ux * 16, my + uy * 16);
      }
      if (props.positionColor) strokePick(o, props.positionColor, 1.6);
      else {
        o.strokeStyle = "rgba(255, 255, 255, 0.75)";
        o.lineWidth = 1;
        o.stroke();
      }
    }
    o.restore();
  };

  /** Asks for the picture of the window (with a margin, so the pick can be
   * moved a little over the same one), one request at a time. */
  const ask = () => {
    if (!loadCrop) return;
    const H = dim[ha], V = dim[va];
    const wx0 = Math.max(0, Math.floor(h0)), wy0 = Math.max(0, Math.floor(v0));
    const wx1 = Math.min(H, Math.ceil(h0 + 2 * half)), wy1 = Math.min(V, Math.ceil(v0 + 2 * half));
    if (wx1 <= wx0 || wy1 <= wy0) return;
    const c = kept.current;
    if (c && c.axis === axis && c.index === index && c.sigma === sigma && c.slab === slab
        && c.crop.x0 <= wx0 && c.crop.y0 <= wy0
        && c.crop.x0 + c.crop.w >= wx1 && c.crop.y0 + c.crop.h >= wy1) return;
    if (busy.current) return;
    const m = Math.ceil(half / 2);
    const x0 = Math.max(0, wx0 - m), y0 = Math.max(0, wy0 - m);
    const x1 = Math.min(H, wx1 + m), y1 = Math.min(V, wy1 + m);
    // Not the same one again (it did not come, or not whole)
    const id = [axis, index, sigma, slab, x0, y0, x1, y1].join(":");
    if (asked.current === id) return;
    asked.current = id;
    busy.current = true;
    const perVoxel = Math.max(1, k * (window.devicePixelRatio || 1));
    loadCrop({
      axis, index, x0, y0, w: x1 - x0, h: y1 - y0,
      maxW: Math.ceil((x1 - x0) * perVoxel), maxH: Math.ceil((y1 - y0) * perVoxel),
      sigma, slab, thumbBinning: props.thumbBinning(axis),
    }).then((crop) => {
      kept.current = { axis, index, sigma, slab, crop };
    }, () => undefined).finally(() => {
      busy.current = false;
      // Drawn, and the window of now asked for when it is another one
      if (alive.current) redraw((n) => n + 1);
    });
  };

  // After every render: all that is drawn comes from the props and the refs
  useEffect(() => {
    draw();
    ask();
  });

  /* ---------- moving a pick or the view ---------- */
  const at = (e: PointerEvent<HTMLCanvasElement>): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };
  /** The pick under (x, y) of the view, or -1: the nearest centre whose
   * circle (on the slice shown) holds the point. */
  const hit = (x: number, y: number) => {
    const h = h0 + x / k, v = vAt(y);
    let best = -1, bd = Infinity;
    picks?.forEach((pk, i) => {
      const s = pickSection(pk, axis, index, R);
      if (!s) return;
      const dist = Math.hypot(s.h - h, s.v - v);
      if (dist <= s.r && dist < bd) { bd = dist; best = i; }
    });
    return best;
  };
  const onDown = (e: PointerEvent<HTMLCanvasElement>) => {
    if ((e.button !== 0 && e.button !== 2) || !active || drag.current) return;
    e.preventDefault();
    const [x, y] = at(e), which = props.onPicks ? hit(x, y) : -1, all = picks ?? [];
    if (e.button === 2 && which >= 0) {
      // Right-click on a pick: removed, as on the sections
      props.onPicks?.(all.filter((_pk, i) => i !== which), -1);
      return;
    }
    drag.current = e.button === 0 && which >= 0
      ? { type: "pick", which, orig: all[which], centre, index, x, y, draft: null }
      : { type: "view", button: e.button, x, y, lx: x, ly: y, moved: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onMove = (e: PointerEvent<HTMLCanvasElement>) => {
    const g = drag.current;
    if (!g) return;
    const [x, y] = at(e);
    if (g.type === "pick") {
      if (!g.draft && Math.hypot(x - g.x, y - g.y) < 3) return;
      // The pick moves as much as the pointer (it is not brought under it)
      g.draft = movePick(g.orig, axis, g.orig[ha] + 0.5 + (x - g.x) / k, g.orig[va] + 0.5 - (y - g.y) / k, dim);
    } else {
      // Not the small move of a click
      if (!g.moved && Math.hypot(x - g.x, y - g.y) < 3) return;
      g.moved = true;
      // The view follows the pointer; its centre stays in the volume
      const inside = (c: number, n: number) => Math.max(0, Math.min(n, c));
      pan.current.h = inside(base[ha] + pan.current.h - (x - g.lx) / k, dim[ha]) - base[ha];
      pan.current.v = inside(base[va] + pan.current.v + (y - g.ly) / k, dim[va]) - base[va];
      g.lx = x;
      g.ly = y;
    }
    redraw((n) => n + 1);
  };
  const onUp = (e: PointerEvent<HTMLCanvasElement>) => {
    const g = drag.current;
    if (!g) return;
    drag.current = null;
    redraw((n) => n + 1);
    const all = picks ?? [];
    const [x, y] = at(e);
    const inView = x >= 0 && y >= 0 && x <= side && y <= side;
    const h = h0 + x / k, v = vAt(y);
    /** The pick i is now `moved` (selected); the sections go to it. */
    const change = (i: number, orig: VolumePick, moved: VolumePick) => {
      if (moved.x !== orig.x || moved.y !== orig.y || moved.z !== orig.z) {
        props.onPicks?.(all.map((pk, j) => (j === i ? moved : pk)), i);
      } else if (i !== selected) props.onSelect?.(i);
      props.onPosition?.(pickVoxel(moved, dim));
    };
    if (g.type === "pick") {
      if (g.draft) change(g.which, g.orig, g.draft);
      // A click on the selected pick: its centre goes there; on another
      // one: it is selected
      else if (g.which === selected && inView) change(g.which, g.orig, movePick(g.orig, axis, h, v, dim));
      else change(g.which, g.orig, g.orig);
      return;
    }
    // The view was moved (it never picks), or a click off the picks: the
    // centre of the selected pick, else a new pick, there (in the volume)
    if (g.moved || g.button !== 0 || !inView || !inVolume(axis, h, v, dim)) return;
    if (!props.onPicks) {
      // No picks to edit: the particle under the click is selected, as on
      // the sections, else the position goes to that point
      let best = -1, bd = 10;
      for (const q of dots()) {
        const dist = Math.hypot(q.x - x, q.y - y);
        if (dist < bd) { bd = dist; best = q.i; }
      }
      if (best >= 0 && props.particles?.onSelect) props.particles.onSelect(best);
      else props.onPoint?.({ [ha]: clampVox(dim, ha, h), [va]: clampVox(dim, va, v) });
      return;
    }
    if (sel) change(selected, sel, movePick(sel, axis, h, v, dim));
    else {
      const created = newPick(axis, index, h, v, dim, props.pickTemplate);
      props.onPicks?.([...all, created], all.length);
      props.onPosition?.(pickVoxel(created, dim));
    }
  };
  const onCancel = () => {
    drag.current = null;
    redraw((n) => n + 1);
  };

  const width = props.angpix ? `${Math.round(2 * half * props.angpix)} Å` : `${Math.round(2 * half)} voxels`;
  const hint = !props.onPicks ? (props.onPoint ? "Click to go to a point; drag to move the view" : "")
    : sel ? "Drag the pick, or click where its centre is; drag off the picks to move the view"
      : "Click to pick here; drag to move the view";
  const what = `${sel ? `Pick ${selected + 1}` : "The position of the sliders"}, `
    + `${axis.toUpperCase()} slice ${index}, ${width} across`;
  return (
    <div className={styles.pickZoom} style={{ width: side }} role="group" aria-label="Zoom view">
      <div className={styles.pickZoomHead}>
        <b>Zoom</b>
        <span className={styles.pickZoomAxes} role="radiogroup" aria-label="Section of the zoom view">
          {ZOOM_AXES.map((a) => (
            <button key={a} type="button" role="radio" aria-checked={a === axis}
                    className={a === axis ? styles.active : ""}
                    title={`Zoom view on the ${a.toUpperCase()} section`
                      + (a === "z" ? "" : " (to centre the pick along Z)")}
                    onClick={() => setAxis(a)}>
              {a.toUpperCase()}
            </button>
          ))}
        </span>
        {/* Only where it fits (the tooltip of the view says it too) */}
        {side >= 200 && (
          <span className={styles.pickZoomInfo} title={what}>
            {sel ? `pick ${selected + 1}` : "position"} · {axis.toUpperCase()} {index} · {width}
          </span>
        )}
      </div>
      <figure className={styles.fig} style={{ width: side, height: side }} title={hint ? `${what}. ${hint}` : what}>
        <canvas ref={imgRef} className={styles.img}
                style={{ width: side, height: side, filter: props.filter || undefined }} />
        <canvas ref={ovRef} className={styles.ov}
                style={{ width: side, height: side, touchAction: "none",
                         cursor: !active ? "default"
                           : d?.type === "view" && d.moved ? "grabbing" : sel && props.onPicks ? "move" : "crosshair" }}
                onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onCancel}
                onContextMenu={(e) => e.preventDefault()} />
      </figure>
    </div>
  );
}
