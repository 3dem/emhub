// src/components/viewers/volume/PickZoom.tsx
//
// The zoom view of the pick tool of VolumeViewer's Slices tab (with a host
// `onPicks`, e.g. ManualPickWizard), in the free cell right of the Y
// section: the selected pick enlarged (a window of 2.5 times the particle,
// at full resolution, with the slab, the low-pass and the contrast of the
// sections), on its Z, Y or X section, to centre it finely: drag it, or
// click where its centre is. Without a selected pick it shows the position
// of the sliders, and a click picks there.
import { useEffect, useRef, useState, type PointerEvent } from "react";
import styles from "../VolumeViewer.module.css";
import { HV, type Axis, type CropRequest, type Vec3, type VolumeCrop } from "./volumeMath";
import {
  PICK_COLOR, PICK_RADIUS, PICK_SELECTED_COLOR, movePick, newPick, pickSection, pickVoxel, strokePick,
  type VolumePick,
} from "./picking";

type Props = {
  dim: Vec3;
  /** Side of the (square) view, CSS px. */
  side: number;
  /** The position of the sliders (voxels): the centre without a selected pick. */
  pos: Vec3;
  picks: VolumePick[] | null;
  /** Index of the selected pick (-1: none). */
  selected: number;
  /** The picks after a change here, and the selected one. */
  onPicks?: (picks: VolumePick[], selected: number) => void;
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
type Drag = { centre: Vec3; index: number; x: number; y: number; orig: VolumePick | null; draft: VolumePick | null };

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
  // position; they stay while the pick is dragged
  const centre: Vec3 = d ? d.centre
    : sel ? { x: sel.x + 0.5, y: sel.y + 0.5, z: sel.z + 0.5 }
      : { x: pos.x + 0.5, y: pos.y + 0.5, z: pos.z + 0.5 };
  const index = d ? d.index : sel ? pickVoxel(sel, dim)[axis] : pos[axis];
  const half = Math.max(10, 2.5 * R);
  const h0 = centre[ha] - half, v0 = centre[va] - half, k = side / (2 * half);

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
      g.drawImage(c.crop.image, (c.crop.x0 - h0) * k, (c.crop.y0 - v0) * k, c.crop.w * k, c.crop.h * k);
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
      const cx = (s.h - h0) * k, cy = (s.v - v0) * k, r = s.r * k;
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
    picks?.forEach((pk, i) => { if (i !== selected) circle(pk, false); });
    const shown = d?.draft ?? sel;
    if (shown) {
      circle(shown, true);
    } else {
      // The position: a fine cross, open at its centre
      const m = side / 2;
      o.strokeStyle = "rgba(255, 255, 255, 0.75)";
      o.lineWidth = 1;
      o.beginPath();
      for (const [ux, uy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        o.moveTo(m + ux * 6, m + uy * 6);
        o.lineTo(m + ux * 16, m + uy * 16);
      }
      o.stroke();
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

  /* ---------- moving the pick ---------- */
  const at = (e: PointerEvent<HTMLCanvasElement>): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };
  const onDown = (e: PointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0 || !props.onPicks) return;
    e.preventDefault();
    const [x, y] = at(e);
    drag.current = { centre, index, x, y, orig: sel, draft: null };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onMove = (e: PointerEvent<HTMLCanvasElement>) => {
    const g = drag.current;
    if (!g || !g.orig) return;
    const [x, y] = at(e);
    if (!g.draft && Math.hypot(x - g.x, y - g.y) < 3) return;
    // The pick moves as much as the pointer (it is not brought under it)
    g.draft = movePick(g.orig, axis, g.orig[ha] + 0.5 + (x - g.x) / k, g.orig[va] + 0.5 + (y - g.y) / k, dim);
    redraw((n) => n + 1);
  };
  const onUp = (e: PointerEvent<HTMLCanvasElement>) => {
    const g = drag.current;
    if (!g) return;
    drag.current = null;
    const all = picks ?? [];
    const [x, y] = at(e);
    let next = g.draft;
    if (!next) {
      // A click: the centre of the selected pick, else a new pick, there
      if (x < 0 || y < 0 || x > side || y > side) {
        redraw((n) => n + 1);
        return;
      }
      const h = h0 + x / k, v = v0 + y / k;
      next = g.orig ? movePick(g.orig, axis, h, v, dim) : newPick(axis, index, h, v, dim, props.pickTemplate);
    }
    const moved = next;
    if (!g.orig) {
      props.onPicks?.([...all, moved], all.length);
    } else if (moved.x !== g.orig.x || moved.y !== g.orig.y || moved.z !== g.orig.z) {
      props.onPicks?.(all.map((pk, i) => (i === selected ? moved : pk)), selected);
    }
    props.onPosition?.(pickVoxel(moved, dim));
    redraw((n) => n + 1);
  };
  const onCancel = () => {
    drag.current = null;
    redraw((n) => n + 1);
  };

  const width = props.angpix ? `${Math.round(2 * half * props.angpix)} Å` : `${Math.round(2 * half)} voxels`;
  const hint = !props.onPicks ? ""
    : sel ? "Drag the pick, or click where its centre is"
      : "Click to pick here";
  return (
    <div className={styles.pickZoom} style={{ width: side }} role="group" aria-label="Zoom view of the pick">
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
        <span className={styles.pickZoomInfo}
              title={`${sel ? `Pick ${selected + 1}` : "The position of the sliders"}, `
                + `${axis.toUpperCase()} slice ${index}, ${width} across`}>
          {sel ? `pick ${selected + 1}` : "position"} · {axis.toUpperCase()} {index} · {width}
        </span>
      </div>
      <figure className={styles.fig} style={{ width: side, height: side }} title={hint}>
        <canvas ref={imgRef} className={styles.img}
                style={{ width: side, height: side, filter: props.filter || undefined }} />
        <canvas ref={ovRef} className={styles.ov}
                style={{ width: side, height: side, cursor: props.onPicks ? (sel ? "move" : "crosshair") : "default",
                         touchAction: "none" }}
                onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onCancel} />
      </figure>
    </div>
  );
}
