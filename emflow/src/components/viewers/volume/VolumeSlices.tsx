// src/components/viewers/volume/VolumeSlices.tsx
//
// Slices tab of VolumeViewer, as the XYZ window of IMOD (3dmod): the Z section
// in the centre, the Y section above it and the X section on its right (same
// scale), a slider for each axis, crosshair lines, particles and rulers. The
// sections are drawn as 3dmod draws them, with the origin at the lower left:
// in the Z section x goes right and y up (the first row of the file is the
// lowest one), in the Y section x goes right and z up, in the X section z
// goes right and y up. Only the drawing is turned (toVox / toPx / paint):
// windows, crops, picks and drawings are in voxels. With every tool the
// mouse wheel zooms the section under the pointer (wheelZoom) and a drag
// moves the zoomed view: with the right button, the middle one or shift, and
// with the left one when it starts off what the tool drags (a pick, a point
// of a contour, an end of a border line); a drag never clicks. Each section
// image is stretched over its whole section, so the mapping from screen to
// voxels stays exact even with downsampled images. Canvases are drawn
// imperatively; a section is only redrawn when its slice or zoom changed and
// keeps its picture until the next image has loaded (no blank frames).
// A mask (a sphere or a map) is drawn over the sections, translucent, and a
// map that colors them (local resolution: colorBy), with the palette and range
// of the 3D volume.
// The images are thumbnails: when a view shows them coarser than the screen
// (zoomed, or a large view) and than the voxels, the host's full-resolution
// crop of the view (loadCrop) is drawn over it, binned only to the screen
// pixels and smoothly interpolated past the voxels (no detail made up). The
// low-pass filter (filterSigma) is applied by the host to the crops and here
// to the slice images (same Gaussian and contrast), so a view that needs no
// crop (e.g. a whole X section, strided in the file) reads nothing more.
// With a `drawing` (e.g. the masks of MaskDrawWizard, see maskDrawing.ts),
// the contour tool (mode "contour") draws closed contours on the Z sections
// and the border tool (mode "border") the lower and upper borders of the
// lamella as straight lines on the Y and X sections; the other sections keep
// the select behaviour (a click moves the position there).
// With `everySlice` (and the host's crops) a section shows the slice of the
// position, not the nearest slice image: the slice image is only what is
// drawn until the crop of the real slice comes. `slab` shows the mean of
// that many slices around it (less noise; the host's crops). With
// `linkedZoom` the Y and X sections follow the window of the Z section along
// the axis they share and are centred on the position along the other one:
// three views of the same place at the same zoom.
// With `picks` (e.g. the particles of ManualPickWizard, see picking.ts) each
// one is drawn on every section as the circle where the slice cuts the
// sphere of its size, and the pick tool (mode "pick", with onPicks) adds,
// moves and removes them on the three sections.
import { forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, type ReactNode } from "react";
import styles from "../VolumeViewer.module.css";
import { gaussianImage, maskSlice, resolutionSlice } from "./densityGrid";
import {
  addBorder, borderPlanes, crossings, isBorderAxis, planeZ, regionImage, segmentDistance, translateDrawing,
  type SliceBorder, type SliceContour, type SliceDrawing,
} from "./maskDrawing";
import {
  PICK_COLOR, PICK_RADIUS, PICK_SELECTED_COLOR, hitPick, inVolume, movePick, newPick, pickSection, pickVoxel,
  strokePick, type VolumePick,
} from "./picking";
import {
  HV,
  nearest,
  clampVox,
  rulerLength,
  imageSize,
  type Axis,
  type BoxMargin,
  type Ruler,
  type SliceImage,
  type Vec3,
  type CropRequest,
  type VolumeCoordinates,
  type VolumeCrop,
  type VolumeDensity,
  type VoxelSize,
} from "./volumeMath";

export type ZoomWindow = { x0: number; y0: number; w: number; h: number };
// "pan" is the Move tool of the 3D planes (no tool on the sections)
export type Mode = "select" | "ruler" | "pan" | "contour" | "border" | "move" | "pick" | null;

/** Undo steps of the Slices tab (the viewer adds "invert" and "lines"). */
export type HistoryEntry =
  | { type: "ruler"; a: Axis; prev: Ruler | null }
  | { type: "invert" }
  | { type: "lines" }
  // A change of the drawing of the mask tools (the one before it)
  | { type: "drawing"; prev: SliceDrawing | null }
  // A change of the picks (those before it)
  | { type: "picks"; prev: VolumePick[] };

/** Mask drawn over the sections: a sphere (voxels) or a map, whose voxels
 * above `level` (0-255 of its grid) are inside. */
export type SliceMask = (
  | { type: "sphere"; center: Vec3; diameter: number }
  | { type: "map"; density: VolumeDensity; level: number }
) & { color: string; opacity: number };

// Contour tool, on a Z section: click to add points, click the first one
// (or double-click) to close the contour (it replaces the one of that
// slice), drag a point to move it, click on an edge to add a point there,
// right-click a point to remove it (right-click while drawing: the last
// point). Border tool, on a Y or X section: click the start and the end of
// a line (two per section at most: the lower one is the lower border, a
// third one replaces the nearest), drag an end to move it, right-click a
// line to remove it (while drawing: cancel). Move tool, on any section:
// drag to move the whole drawing (contours and borders). The planes of the borders are
// shown dashed on every Y and X section, and shade the Z sections outside.
export type { SliceBorder, SliceContour, SliceDrawing } from "./maskDrawing";

// Pick tool, on the three sections: click to add a pick there (on the shown
// slice), click a pick to select it (the position moves to it), drag it to
// move it in the plane of the section (on the Y or X section: along Z),
// right-click to remove it.
export type { VolumePick } from "./picking";

/** A map (local resolution) drawn over the sections in RESOLUTION_PALETTE
 * over `range` (map units), translucent; no value (<= 0) is transparent. */
export type SliceColorBy = { density: VolumeDensity; range: [number, number]; opacity: number };

export type VolumeSlicesHandle = {
  clearPending: () => void;
  /** The heights (px) of the row of the Y slider and of the row of the Y
   * section (higher than it when the corner needs more), null: not known. */
  rows: () => { slider: number; y: number } | null;
  /** With the linked zoom: show this window of the Z section (voxels; the Y
   * and X sections follow it), e.g. the one of another viewer of the same
   * grid. It is not sent to onZoomWindow. */
  setZoomWindow: (win: ZoomWindow) => void;
};

type Props = {
  dim: Vec3;
  keys: Record<Axis, number[]>;
  size: Record<Axis, [number, number]>;
  /** Screen px per voxel. */
  scale: number;
  pos: Vec3;
  sel: number;
  mode: Mode;
  partsOn: boolean;
  particles: VolumeCoordinates | null;
  tolerance: number;
  hideLines: boolean;
  /** Color of the particle dots (the selected one is red). */
  particleColor: string;
  /** Particles in sets: the set of each one, the color of each set and
   * whether it is shown (null: one set, particleColor). */
  particleSet?: number[] | null;
  setColors?: string[] | null;
  setShown?: boolean[] | null;
  inverted: boolean;
  /** A CSS filter applied after those (e.g. the `url(#id)` of an SVG filter
   * that colors the grey images). */
  colorFilter?: string;
  rulers: Record<Axis, Ruler | null>;
  /** Shown mask (null: none or hidden). */
  mask?: SliceMask | null;
  /** Margin of the box (e.g. near the edges), translucent (null: none). */
  margin?: BoxMargin | null;
  /** Map that colors the sections (null: none or off). */
  colorBy?: SliceColorBy | null;
  /** Contours and borders of the drawing tools (null: none); with onDrawing,
   * called with the new drawing when the user changes it. */
  drawing?: SliceDrawing | null;
  onDrawing?: (d: SliceDrawing) => void;
  /** The picked points (null: none), drawn as the section of the sphere of
   * `pickRadius` (voxels) in the color of their set (`pickColors`), the
   * selected one (`pickSel`) thicker. With onPicks, the pick tool edits
   * them: it is called with the new picks and the one to select (-1: none);
   * onPickSelect, when one is selected. `pickTemplate`: the fields of a new
   * pick (e.g. its set). */
  picks?: VolumePick[] | null;
  onPicks?: (picks: VolumePick[], selected: number) => void;
  pickRadius?: number;
  pickColors?: string[] | null;
  pickSel?: number;
  onPickSelect?: (index: number) => void;
  pickTemplate?: Record<string, unknown> | null;
  /** Show the slice of the position, not the nearest slice image (needs
   * loadCrop: the slices without an image are the host's crops). */
  everySlice?: boolean;
  /** Slices averaged around the shown one (1: none; needs loadCrop). */
  slab?: number;
  /** The Y and X sections follow the zoom of the Z section. */
  linkedZoom?: boolean;
  /** With the linked zoom: the window of the Z section after the user
   * zooms or moves the view (for a host that shows it in another viewer). */
  onZoomWindow?: (win: ZoomWindow) => void;
  /** The mouse wheel zooms the section under the pointer. */
  wheelZoom?: boolean;
  /** CSS contrast and brightness of the section images (1: as they are). */
  contrast?: number;
  brightness?: number;
  /** In the free cell right of the Y section (e.g. the color key). */
  corner?: ReactNode;
  voxelSize: VoxelSize | null;
  getImage: (a: Axis, key: number) => SliceImage | null;
  loadImage: (a: Axis, key: number) => Promise<SliceImage>;
  /** Full-resolution crop of a window (none: only the slice images). */
  loadCrop?: ((r: CropRequest) => Promise<VolumeCrop>) | null;
  /** Gaussian low-pass of the sections (voxels, 0: none). */
  filterSigma: number;
  onPosition: (p: Partial<Vec3>) => void;
  onParticle: (index: number) => void;
  onRuler: (a: Axis, ruler: Ruler | null) => void;
  pushHistory: (entry: HistoryEntry) => void;
};

type View = {
  img: CanvasRenderingContext2D;
  ov: CanvasRenderingContext2D;
  canvas: HTMLCanvasElement;
  cw: number;
  ch: number;
  win: ZoomWindow;
  hover: [number, number] | null;
  drawn: string | null;
  /** The window of the picture on the canvas (null: none). */
  painted: string | null;
  /** The slice of the picture when it is not the one of the position (its
   * crop could not be read), else null. */
  other: number | null;
  /** The seconds the last picture of averaged slices took when it was slow
   * (a large volume), else null: the section says so. */
  slow?: number | null;
};

/** Seconds from which a picture of averaged slices is slow. */
const SLOW_CROP = 1.5;

// A drag that moves the view. hold: it starts once the pointer has moved
// (a left press off what the tool drags: a click until then)
type Drag = { a: Axis; x0: number; y0: number; x: number; y: number; hold?: boolean };

// Contour and border tools: the contour point or border end being dragged,
// and whether it moved (then the click that ends it does nothing)
type DrawDrag = { a: Axis; type: "point"; index: number; moved: boolean }
  | { a: Axis; type: "end"; border: number; end: 0 | 1; moved: boolean }
  // The move tool: the drawing and the voxel where the drag started
  | { a: Axis; type: "move"; base: SliceDrawing; start: [number, number]; moved: boolean };

/** Distance (px) of a pointer to a point, line or edge to pick it. */
const PICK_PX = 7;
/** Crops kept (the last ones of each slice shown: going back to a slice
 * needs no request). */
const CROPS_KEPT = 40;
const CONTOUR_COLOR = "#ff9f1c";
const BORDER_COLORS = { low: "#4dabf7", high: "#f783ac" };

// IMOD-like order of the grid cells
const VIEW_ORDER: Axis[] = ["y", "z", "x"];

const VolumeSlices = forwardRef<VolumeSlicesHandle, Props>(function VolumeSlices(props, ref) {
  const { size, scale, dim, keys } = props;
  const dpr = window.devicePixelRatio || 1;
  // Latest props for the event handlers and the image callbacks
  const p = useRef(props);
  p.current = props;
  const gridRef = useRef<HTMLDivElement>(null);
  const views = useRef<Partial<Record<Axis, View>>>({});
  const imgCanvas = useRef<Partial<Record<Axis, HTMLCanvasElement | null>>>({});
  const ovCanvas = useRef<Partial<Record<Axis, HTMLCanvasElement | null>>>({});
  const pend = useRef<Record<Axis, [number, number] | null>>({ x: null, y: null, z: null });
  const drag = useRef<Drag | null>(null);
  const wins = useRef<Partial<Record<Axis, ZoomWindow>>>({});
  // Contour and border tools: the contour being drawn (on the Z slice `z`),
  // the start of the border line being drawn, the dragged point or end, and
  // the drawing while dragging (sent on release)
  const pendContour = useRef<{ z: number; points: [number, number][] } | null>(null);
  const pendBorder = useRef<{ a: "x" | "y"; index: number; start: [number, number] } | null>(null);
  const drawDrag = useRef<DrawDrag | null>(null);
  const draft = useRef<SliceDrawing | null>(null);
  // Pick tool: the dragged pick (its centre minus the pointer, in voxels of
  // the section, and where the drag started, px) and the picks while
  // dragging (sent on release)
  const pickDrag = useRef<{ a: Axis; index: number; dh: number; dv: number; x0: number; y0: number;
                            moved: boolean } | null>(null);
  const draftPicks = useRef<VolumePick[] | null>(null);
  // Colored sections of a map mask, by axis, slice, color and level
  const maskImages = useRef<{ density: VolumeDensity | null; images: Map<string, HTMLCanvasElement> }>(
    { density: null, images: new Map() });
  // Colored sections of the colorBy map, by axis, slice and range
  const colorImages = useRef<{ density: VolumeDensity | null; images: Map<string, HTMLCanvasElement> }>(
    { density: null, images: new Map() });

  const sv = (v: View) => v.cw / v.win.w;
  // The vertical axis of a section goes up the screen (as in 3dmod): the
  // window starts (x0, y0) at the lower left corner of the canvas
  const toVox = (v: View, cx: number, cy: number): [number, number] => {
    const k = sv(v);
    return [v.win.x0 + cx / k, v.win.y0 + (v.ch - cy) / k];
  };
  const toPx = (v: View, h: number, vv: number): [number, number] => {
    const k = sv(v);
    return [(h - v.win.x0) * k, v.ch - (vv - v.win.y0) * k];
  };
  /** Draws an image of a section, whose rows go up it (the first row holds
   * the lowest voxels, as the slice images, the crops and the masks do), over
   * the voxels (h0, v0, hw, vh) of the view; `src`: only that part of the
   * image (sx, sy, sw, sh). */
  const paint = (ctx: CanvasRenderingContext2D, v: View, image: CanvasImageSource,
                 h0: number, v0: number, hw: number, vh: number, src?: [number, number, number, number]) => {
    const [px, py] = toPx(v, h0, v0), k = sv(v);
    ctx.save();
    ctx.translate(px, py);
    ctx.scale(1, -1);
    if (src) ctx.drawImage(image, src[0], src[1], src[2], src[3], 0, 0, hw * k, vh * k);
    else ctx.drawImage(image, 0, 0, hw * k, vh * k);
    ctx.restore();
  };
  /** The slice with an image nearest to the position. */
  const thumbKey = (a: Axis) => p.current.keys[a][nearest(p.current.keys[a], p.current.pos[a])];
  /** Every slice is shown (those without an image: the host's crops). */
  const allSlices = () => Boolean(p.current.everySlice && p.current.loadCrop);
  /** The slice shown: that of the position, or the nearest with an image. */
  const currentKey = (a: Axis) => (allSlices() ? clampVox(p.current.dim, a, p.current.pos[a]) : thumbKey(a));
  /** Slices averaged around the shown one. */
  const slabOf = () => (p.current.loadCrop ? Math.max(1, Math.round(p.current.slab ?? 1)) : 1);

  // Full-resolution crops: the last one of each slice shown (drawn over the
  // slice image while it covers the view), the least recently used dropped,
  // and the pending request of each axis
  const crops = useRef(new Map<string, VolumeCrop>());
  const cropTimers = useRef<Partial<Record<Axis, number>>>({});
  // Every slice: one request of each axis at a time (the next one, of the
  // slice shown by then, when it comes back: the slices follow the slider
  // as fast as the host answers), and the last slice shown of each axis
  // (the slices after it, in the direction it moves, are asked ahead)
  const cropBusy = useRef<Partial<Record<Axis, boolean>>>({});
  const cropAgain = useRef<Partial<Record<Axis, boolean>>>({});
  const lastIndex = useRef<Partial<Record<Axis, number>>>({});
  const cropId = (a: Axis, index: number) => `${a}:${index}:${p.current.filterSigma}:${slabOf()}`;
  /** The window of a view in whole voxels of its section. */
  const viewBox = (a: Axis, v: View) => {
    const w = v.win, sz = p.current.size[a];
    return { x0: Math.max(0, Math.floor(w.x0)), y0: Math.max(0, Math.floor(w.y0)),
             x1: Math.min(sz[0], Math.ceil(w.x0 + w.w)), y1: Math.min(sz[1], Math.ceil(w.y0 + w.h)) };
  };
  /** The kept crop of the slice that covers the view as finely as the
   * screen (or the voxels), or null. */
  const coveringCrop = (a: Axis, v: View, index: number): VolumeCrop | null => {
    const c = crops.current.get(cropId(a, index));
    if (!c) return null;
    const b = viewBox(a, v), screenPx = (v.cw * dpr) / v.win.w;
    return c.x0 <= b.x0 && c.y0 <= b.y0 && c.x0 + c.w >= b.x1 - c.binning && c.y0 + c.h >= b.y1 - c.binning
      && 1 / c.binning >= 0.98 * Math.min(1, screenPx) ? c : null;
  };

  // Filtered slice images, by axis, slice and sigma
  const filteredImages = useRef(new Map<string, SliceImage>());
  /** The slice image low-pass filtered as the crops (sigma voxels, in its
   * pixels: sigma * px per voxel), or itself without filter. */
  const filtered = (a: Axis, key: number, img: SliceImage, pxPerVoxel: number): SliceImage => {
    const sigma = p.current.filterSigma;
    if (!sigma) return img;
    const id = `${a}:${key}:${sigma}`;
    let out = filteredImages.current.get(id);
    if (!out) {
      out = gaussianImage(img, sigma * pxPerVoxel);
      if (filteredImages.current.size > 64) filteredImages.current.clear();
      filteredImages.current.set(id, out);
    }
    return out;
  };

  /** The kept crop of the slice over the view, where it covers it. */
  const paintCrop = (a: Axis, v: View, index: number) => {
    const id = cropId(a, index), c = crops.current.get(id);
    if (!c) return;
    // The most recently used last
    crops.current.delete(id);
    crops.current.set(id, c);
    v.img.imageSmoothingEnabled = true;
    v.img.imageSmoothingQuality = "high";
    paint(v.img, v, c.image, c.x0, c.y0, c.w, c.h);
  };

  /** The slice image `key` of a over the view (low-pass filtered). */
  const paintThumb = (a: Axis, v: View, key: number, img: SliceImage) => {
    const sz = p.current.size[a], w = v.win;
    const [iw, ih] = imageSize(img);
    const rx = iw / sz[0], ry = ih / sz[1];
    v.img.clearRect(0, 0, v.cw, v.ch);
    paint(v.img, v, filtered(a, key, img, Math.min(rx, ry)), w.x0, w.y0, w.w, w.h,
          [w.x0 * rx, w.y0 * ry, w.w * rx, w.h * ry]);
    v.painted = [w.x0, w.y0, w.w, w.h].join(",");
  };

  const keepCrop = (id: string, crop: VolumeCrop) => {
    crops.current.delete(id);
    crops.current.set(id, crop);
    for (const k of crops.current.keys()) {
      if (crops.current.size <= CROPS_KEPT) break;
      crops.current.delete(k);
    }
  };

  /** Asks for the crop of the view (with the filter and the slab): once the
   * view has settled, when the slice image is coarser than the screen and
   * the voxels; at once, one request at a time, when the slice image is not
   * the picture of the slice shown (`needed`: another slice, or a slab). */
  const requestCrop = (a: Axis, v: View, index: number, stamp: string, thumbPx: number, needed: boolean) => {
    window.clearTimeout(cropTimers.current[a]);
    const { loadCrop, filterSigma } = p.current;
    if (!loadCrop) return;
    const w = v.win, screenPx = (v.cw * dpr) / w.w;
    // Only when the view needs more detail than the slice image has (the
    // filter of a view that does not is applied to the slice image)
    if (!needed && thumbPx >= 0.98 * Math.min(1, screenPx)) return;
    // The kept crop already covers the view at least as finely
    if (coveringCrop(a, v, index)) return;
    const { x0, y0, x1, y1 } = viewBox(a, v);
    const id = cropId(a, index), key = thumbKey(a), win = [w.x0, w.y0, w.w, w.h].join(",");
    const req: CropRequest = {
      axis: a, index, x0, y0, w: x1 - x0, h: y1 - y0,
      maxW: Math.ceil(((x1 - x0) / w.w) * v.cw * dpr), maxH: Math.ceil(((y1 - y0) / w.h) * v.ch * dpr),
      sigma: filterSigma,
      slab: slabOf(),
      thumbBinning: Math.round((1 / thumbPx) * 100) / 100,
    };
    const same = () => views.current[a] === v && v.drawn === stamp;
    // The same view, but the slice shown moved on
    const sameWindow = () => views.current[a] === v && [v.win.x0, v.win.y0, v.win.w, v.win.h].join(",") === win;
    const show = (crop: VolumeCrop) => {
      v.img.imageSmoothingEnabled = true;
      v.img.imageSmoothingQuality = "high";
      paint(v.img, v, crop.image, crop.x0, crop.y0, crop.w, crop.h);
      v.painted = win;
    };
    const send = () => {
      if (needed) {
        // One at a time: the slice shown when this one comes back is next
        if (cropBusy.current[a]) {
          cropAgain.current[a] = true;
          return;
        }
        cropBusy.current[a] = true;
      }
      const asked = performance.now();
      loadCrop(req).then((crop) => {
        keepCrop(id, crop);
        // Averaged Z slices of a large volume take a while (each slice of
        // the slab is read over the window): said on the section
        if (needed && a === "z" && (req.slab ?? 1) > 1) {
          const took = (performance.now() - asked) / 1000, was = v.slow ?? null;
          v.slow = took >= SLOW_CROP ? took : null;
          // The note comes or goes
          if ((was === null) !== (v.slow === null)) drawOverlay(a);
        }
        if (same()) {
          // Still the same view: draw it now
          show(crop);
          if (v.other !== null) {
            v.other = null;
            drawOverlay(a);
          }
          if (needed) aheadCrops(a, req);
        } else if (needed && sameWindow()) {
          // The slices are being moved through: a slice on the way, until
          // that of the position comes
          show(crop);
        }
      }, () => {
        // The slice could not be read (e.g. too large a volume): the
        // nearest slice image stays, and the section says which one it is
        if (!needed || !same()) return;
        const img = p.current.getImage(a, key);
        if (img) paintThumb(a, v, key, img);
        v.other = key === index ? null : key;
        drawOverlay(a);
      }).finally(() => {
        if (!needed) return;
        cropBusy.current[a] = false;
        if (cropAgain.current[a]) {
          cropAgain.current[a] = false;
          const cur = views.current[a];
          if (cur) {
            cur.drawn = null;
            drawImage(a);
          }
        }
      });
    };
    if (needed) send();
    else cropTimers.current[a] = window.setTimeout(send, 250);
  };

  /** Every slice: asks ahead for the next slices of a view (the same
   * window) in the direction the slices move (both without one), so a step
   * to them is drawn at once. Not while a slice is waited for. */
  const aheadCrops = (a: Axis, req: CropRequest) => {
    const { loadCrop, dim: d } = p.current;
    if (!loadCrop || !allSlices()) return;
    const last = lastIndex.current[a];
    lastIndex.current[a] = req.index;
    const dir = last === undefined || last === req.index ? 0 : Math.sign(req.index - last);
    for (const i of dir ? [req.index + dir, req.index + 2 * dir] : [req.index + 1, req.index - 1]) {
      const id = cropId(a, i);
      if (i < 0 || i >= d[a] || crops.current.has(id) || cropAgain.current[a]) continue;
      loadCrop({ ...req, index: i }).then((crop) => {
        // Not over a newer crop of that slice (e.g. of another window)
        if (!crops.current.has(id)) keepCrop(id, crop);
      }, () => undefined);
    }
  };

  const drawImage = useCallback((a: Axis) => {
    const v = views.current[a];
    if (!v) return;
    // The slice shown and the nearest one with an image
    const index = currentKey(a), key = thumbKey(a), slab = slabOf();
    const w = v.win, stamp = [index, slab, w.x0, w.y0, w.w, w.h, v.cw, v.ch, p.current.filterSigma].join(",");
    if (v.drawn === stamp) return;
    const img = p.current.getImage(a, key);
    if (!img) {
      p.current.loadImage(a, key).then(() => {
        if (views.current[a] === v && thumbKey(a) === key) drawImage(a);
      }, () => undefined);
      return;
    }
    const [iw, ih] = imageSize(img);
    const thumbPx = Math.min(iw / p.current.size[a][0], ih / p.current.size[a][1]);
    // The slice image is the picture of the slice shown; else it is the
    // crop, and until it comes the picture of this view stays (no jump to
    // another slice and back), or the nearest slice image in a new view
    const exact = index === key && slab <= 1;
    const crop = coveringCrop(a, v, index);
    if (exact || crop || v.painted !== [w.x0, w.y0, w.w, w.h].join(",")) {
      paintThumb(a, v, key, img);
      paintCrop(a, v, index);
    }
    if (exact || crop) v.other = null;
    v.drawn = stamp;
    requestCrop(a, v, index, stamp, thumbPx, !exact);
    // the helpers only read refs
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const drawOverlay = useCallback((a: Axis) => {
    const v = views.current[a];
    if (!v) return;
    const { pos, sel, mode, partsOn, particles: P, tolerance, hideLines, rulers, voxelSize, particleColor } = p.current;
    const { particleSet: S, setColors, setShown } = p.current;
    const ctx = v.ov, [ha, va] = HV[a];
    ctx.clearRect(0, 0, v.cw, v.ch);
    drawColorBy(a, v);
    drawMask(a, v);
    drawMargin(a, v);
    drawContours(a, v);
    // Crosshair lines of the other two sections
    if (!hideLines) {
      const c = toPx(v, pos[ha] + 0.5, pos[va] + 0.5);
      // With the pick tool: not over the particle at the position
      const gap = mode === "pick" && p.current.onPicks ? pickR() * sv(v) + 6 : 0;
      ctx.strokeStyle = "rgba(0,229,255,.9)";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      if (c[0] >= 0 && c[0] <= v.cw) {
        ctx.moveTo(c[0], 0); ctx.lineTo(c[0], gap ? c[1] - gap : v.ch);
        if (gap) { ctx.moveTo(c[0], c[1] + gap); ctx.lineTo(c[0], v.ch); }
      }
      if (c[1] >= 0 && c[1] <= v.ch) {
        ctx.moveTo(0, c[1]); ctx.lineTo(gap ? c[0] - gap : v.cw, c[1]);
        if (gap) { ctx.moveTo(c[0] + gap, c[1]); ctx.lineTo(v.cw, c[1]); }
      }
      ctx.stroke();
    }
    if (partsOn && P) {
      for (let i = 0; i < P.x.length; i++) {
        if (Math.abs(P[a][i] - pos[a]) > tolerance) continue;
        if (S && setShown && !setShown[S[i]]) continue;
        const q = toPx(v, P[ha][i] + 0.5, P[va][i] + 0.5);
        if (q[0] < -8 || q[1] < -8 || q[0] > v.cw + 8 || q[1] > v.ch + 8) continue;
        ctx.beginPath();
        ctx.arc(q[0], q[1], i === sel ? 4 : 2.5, 0, 2 * Math.PI);
        ctx.fillStyle = i === sel ? "#ff3b30" : (S && setColors ? setColors[S[i]] ?? particleColor : particleColor);
        ctx.fill();
        ctx.lineWidth = 1;
        ctx.strokeStyle = "rgba(0,0,0,.6)";
        ctx.stroke();
      }
    }
    // A note on the section, in as many lines as its width needs
    const label = (text: string, x: number, y: number) => {
      ctx.font = "12px sans-serif";
      const room = Math.max(24, v.cw - 12), lines: string[] = [];
      let line = "";
      for (const word of text.split(" ")) {
        const next = line ? `${line} ${word}` : word;
        if (line && ctx.measureText(next).width > room) {
          lines.push(line);
          line = word;
        } else line = next;
      }
      if (line) lines.push(line);
      const w = Math.min(room, Math.max(...lines.map((l) => ctx.measureText(l).width))) + 8;
      const lx = Math.max(2, Math.min(x, v.cw - w - 2));
      const ly = Math.max(16, Math.min(y, v.ch - 16 * lines.length + 12));
      ctx.fillStyle = "rgba(0,0,0,.75)";
      ctx.fillRect(lx, ly - 14, w, 16 * lines.length + 2);
      ctx.fillStyle = "#ffd43b";
      // A word wider than the section is squeezed into it
      lines.forEach((l, i) => ctx.fillText(l, lx + 4, ly - 1 + 16 * i, w - 8));
    };
    const seg = (s: [number, number], e: [number, number], text: string) => {
      const A = toPx(v, s[0], s[1]), B = toPx(v, e[0], e[1]);
      ctx.strokeStyle = "#ffd43b";
      ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(A[0], A[1]); ctx.lineTo(B[0], B[1]); ctx.stroke();
      for (const q of [A, B]) {
        ctx.beginPath(); ctx.arc(q[0], q[1], 3, 0, 2 * Math.PI);
        ctx.fillStyle = "#ffd43b"; ctx.fill();
      }
      label(text, (A[0] + B[0]) / 2 + 6, (A[1] + B[1]) / 2 - 6);
    };
    drawPicks(a, v);
    // The picture is of another slice (the crop of this one was not read)
    if (v.other !== null) label(`Slice ${v.other} shown (zoom in for slice ${currentKey(a)})`, 4, 18);
    else if (v.slow && slabOf() > 1) {
      label(`Large volume: ${slabOf()} averaged slices take ${v.slow.toFixed(1)} s. Zoom in or lower the Slab.`, 4, 18);
    }
    const r = rulers[a];
    if (mode === "ruler" && r && r.key === currentKey(a)) seg(r.a, r.b, rulerLength(voxelSize, a, r));
    const pa = pend.current[a];
    if (mode === "ruler" && pa && v.hover) {
      const q = toVox(v, v.hover[0], v.hover[1]);
      seg(pa, q, rulerLength(voxelSize, a, { a: pa, b: q }));
    }
  }, []);

  // The colorBy map at the shown slice of axis a
  const drawColorBy = (a: Axis, v: View) => {
    const c = p.current.colorBy;
    if (!c) return;
    const key = currentKey(a);
    const cache = colorImages.current;
    if (cache.density !== c.density) cache.images = new Map();
    cache.density = c.density;
    const id = `${a}:${key}:${c.range[0]}:${c.range[1]}`;
    let img = cache.images.get(id);
    if (!img) {
      img = resolutionSlice(c.density, a, key, c.range);
      cache.images.set(id, img);
    }
    const ctx = v.ov, sz = p.current.size[a], w = v.win;
    const rx = img.width / sz[0], ry = img.height / sz[1];
    ctx.save();
    ctx.globalAlpha = c.opacity;
    paint(ctx, v, img, w.x0, w.y0, w.w, w.h, [w.x0 * rx, w.y0 * ry, w.w * rx, w.h * ry]);
    ctx.restore();
  };

  // The mask at the shown slice of axis a
  const drawMask = (a: Axis, v: View) => {
    const m = p.current.mask;
    if (!m) return;
    const ctx = v.ov, [ha, va] = HV[a];
    const key = currentKey(a);
    ctx.save();
    ctx.globalAlpha = m.opacity;
    if (m.type === "sphere") {
      // The circle where the plane through the middle of the slice cuts it
      const R = m.diameter / 2, d = key + 0.5 - m.center[a];
      if (Math.abs(d) < R) {
        const c = toPx(v, m.center[ha], m.center[va]);
        ctx.beginPath();
        ctx.arc(c[0], c[1], Math.sqrt(R * R - d * d) * sv(v), 0, 2 * Math.PI);
        ctx.fillStyle = m.color;
        ctx.fill();
      }
    } else {
      const cache = maskImages.current;
      if (cache.density !== m.density) cache.images = new Map();
      cache.density = m.density;
      const id = `${a}:${key}:${m.color}:${m.level}`;
      let img = cache.images.get(id);
      if (!img) {
        img = maskSlice(m.density, a, key, m.level, m.color);
        cache.images.set(id, img);
      }
      const sz = p.current.size[a], w = v.win;
      const rx = img.width / sz[0], ry = img.height / sz[1];
      paint(ctx, v, img, w.x0, w.y0, w.w, w.h, [w.x0 * rx, w.y0 * ry, w.w * rx, w.h * ry]);
    }
    ctx.restore();
  };

  // The margin of the box in the section of axis a: the whole section when
  // its slice is in the margin, else the bands along its four sides
  const drawMargin = (a: Axis, v: View) => {
    const m = p.current.margin;
    if (!m) return;
    const { dim } = p.current, [ha, va] = HV[a];
    const ctx = v.ov, c = currentKey(a) + 0.5;
    const inside = c >= m.vox[a] && c <= dim[a] - m.vox[a];
    const A = toPx(v, 0, 0), B = toPx(v, dim[ha], dim[va]);
    ctx.save();
    ctx.globalAlpha = m.opacity;
    ctx.fillStyle = m.color;
    ctx.beginPath();
    ctx.rect(A[0], A[1], B[0] - A[0], B[1] - A[1]);
    if (inside) {
      const iA = toPx(v, Math.min(m.vox[ha], dim[ha] / 2), Math.min(m.vox[va], dim[va] / 2));
      const iB = toPx(v, Math.max(dim[ha] - m.vox[ha], dim[ha] / 2), Math.max(dim[va] - m.vox[va], dim[va] / 2));
      // The inner rectangle: a hole (even-odd rule)
      ctx.rect(iA[0], iA[1], iB[0] - iA[0], iB[1] - iA[1]);
    }
    ctx.fill("evenodd");
    ctx.restore();
  };

  /* ---------- picks ---------- */
  const shownPicks = (): VolumePick[] => draftPicks.current ?? p.current.picks ?? [];
  const pickR = () => (p.current.pickRadius && p.current.pickRadius > 0 ? p.current.pickRadius : PICK_RADIUS);

  // Each pick: the circle where the shown slice cuts its sphere, a fine
  // line with nothing inside (the particle shows through), in the color of
  // its set over a dark edge (strokePick: it shows on the light and on the
  // dark grains): solid on the slice of its centre (where it is largest),
  // dashed on the others. The selected one is thicker and in the color of the
  // selection (green, whatever its set: it stands out among the others),
  // with four ticks (a reticle), over the others
  const drawPicks = (a: Axis, v: View) => {
    const picks = shownPicks();
    if (!picks.length) return;
    const ctx = v.ov, key = currentKey(a), R = pickR(), k = sv(v);
    const { pickColors, pickSel } = p.current;
    const one = (pk: VolumePick, selected: boolean) => {
      const s = pickSection(pk, a, key, R);
      if (!s) return;
      const [cx, cy] = toPx(v, s.h, s.v), r = s.r * k;
      if (cx < -r || cy < -r || cx > v.cw + r || cy > v.ch + r) return;
      const color = selected ? PICK_SELECTED_COLOR : pickColors?.[pk.set ?? 0] ?? PICK_COLOR;
      const width = selected ? 2.5 : 1.5;
      ctx.setLineDash(Math.abs(s.off) <= 0.5 ? [] : [4, 3]);
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, 2 * Math.PI);
      strokePick(ctx, color, width);
      if (selected) {
        const t = Math.min(5, r / 3);
        ctx.setLineDash([]);
        ctx.beginPath();
        for (const [ux, uy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          ctx.moveTo(cx + ux * (r - t), cy + uy * (r - t));
          ctx.lineTo(cx + ux * (r + t), cy + uy * (r + t));
        }
        strokePick(ctx, color, width);
      }
    };
    ctx.save();
    picks.forEach((pk, i) => { if (i !== pickSel) one(pk, false); });
    if (pickSel !== undefined && pickSel >= 0 && picks[pickSel]) one(picks[pickSel], true);
    ctx.restore();
  };

  /* ---------- contour and border tools: drawing ---------- */
  const shownDrawing = (): SliceDrawing | null => draft.current ?? p.current.drawing ?? null;

  // The contours (the one of the shown Z slice with its points, the others
  // faint; dots where they cross the Y and X sections), the border lines of
  // the shown Y / X slice, the planes of the borders (dashed on the Y and X
  // sections, shading the sections outside them)
  const drawContours = (a: Axis, v: View) => {
    const d = shownDrawing(), pc = pendContour.current, pb = pendBorder.current;
    if (!d && !pc && !pb) return;
    const { pos, dim, mode, onDrawing } = p.current;
    const contourTool = mode === "contour" && Boolean(onDrawing);
    const borderTool = mode === "border" && Boolean(onDrawing);
    const contours = d?.contours ?? [], borders = d?.borders ?? [];
    const planes = borderPlanes(borders);
    const ctx = v.ov, key = currentKey(a);
    const path = (pts: [number, number][], close: boolean) => {
      ctx.beginPath();
      pts.forEach((q, i) => {
        const [x, y] = toPx(v, q[0], q[1]);
        if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      });
      if (close) ctx.closePath();
    };
    const handles = (pts: [number, number][], color: string, first = false) => pts.forEach((q, i) => {
      const [x, y] = toPx(v, q[0], q[1]);
      ctx.beginPath();
      ctx.arc(x, y, first && i === 0 ? 5 : 3, 0, 2 * Math.PI);
      ctx.fillStyle = first && i === 0 ? "#fff" : color;
      ctx.fill();
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(0,0,0,.7)";
      ctx.stroke();
    });
    const pending = (start: [number, number], color: string) => {
      if (!v.hover) return;
      path([start, toVox(v, v.hover[0], v.hover[1])], false);
      ctx.lineWidth = 2;
      ctx.strokeStyle = color;
      ctx.stroke();
    };
    ctx.save();
    // The region: the fill of the contours, the shade outside the borders
    const region = d ? regionImage(d, a, key, p.current.size) : null;
    if (region) {
      const [W, H] = p.current.size[a];
      ctx.imageSmoothingEnabled = false;
      paint(ctx, v, region, 0, 0, W, H);
    }
    if (a === "z") {
      ctx.setLineDash([4, 3]);
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(255,159,28,.5)";
      for (const c of contours) {
        if (c.z === key) continue;
        path(c.points, true);
        ctx.stroke();
      }
      ctx.setLineDash([]);
      const cur = contours.find((c) => c.z === key);
      if (cur) {
        path(cur.points, true);
        ctx.lineWidth = 2;
        ctx.strokeStyle = CONTOUR_COLOR;
        ctx.stroke();
        if (contourTool) handles(cur.points, CONTOUR_COLOR);
      }
      if (pc && pc.z === key) {
        path(pc.points, false);
        ctx.lineWidth = 2;
        ctx.strokeStyle = "#fff";
        ctx.stroke();
        pending(pc.points[pc.points.length - 1], "#fff");
        handles(pc.points, CONTOUR_COLOR, true);
      }
    } else {
      // Y section: x across, z up; X section: z across, y up
      const across = a === "y" ? pos.y + 0.5 : pos.x + 0.5;
      ctx.fillStyle = CONTOUR_COLOR;
      for (const c of contours) {
        for (const u of crossings(c.points, across, a === "y" ? 0 : 1)) {
          const [x, y] = a === "y" ? toPx(v, u, c.z + 0.5) : toPx(v, c.z + 0.5, u);
          ctx.beginPath();
          ctx.arc(x, y, 3, 0, 2 * Math.PI);
          ctx.fill();
        }
      }
      ctx.setLineDash([6, 4]);
      ctx.lineWidth = 1.5;
      for (const side of ["low", "high"] as const) {
        const pl = planes[side];
        if (!pl) continue;
        const ends: [number, number][] = a === "y"
          ? [[0, planeZ(pl, 0, across)], [dim.x, planeZ(pl, dim.x, across)]]
          : [[planeZ(pl, across, 0), 0], [planeZ(pl, across, dim.y), dim.y]];
        path(ends, false);
        ctx.strokeStyle = BORDER_COLORS[side];
        ctx.stroke();
      }
      ctx.setLineDash([]);
      for (const b of borders) {
        if (b.axis !== a || b.index !== key) continue;
        path(b.points, false);
        ctx.lineWidth = 2.5;
        ctx.strokeStyle = BORDER_COLORS[b.side];
        ctx.stroke();
        if (borderTool) handles(b.points, BORDER_COLORS[b.side]);
      }
      if (pb && pb.a === a && pb.index === key) {
        pending(pb.start, "#fff");
        handles([pb.start], "#fff");
      }
    }
    ctx.restore();
  };

  /** Linked zoom: the windows of the Y and X sections from that of the Z
   * section (the axis they share) and the position (centred on it along Z,
   * at the same scale). `follow`: the Z window moves to the position when
   * it is outside of it (e.g. the host went to a point). */
  const relink = (follow = false) => {
    const z = views.current.z;
    if (!p.current.linkedZoom || !z) return;
    const { pos, dim: d } = p.current;
    const clamp = (c: number, n: number) => Math.max(0, Math.min(n, c));
    const set = (a: Axis, win: ZoomWindow) => {
      wins.current[a] = win;
      if (views.current[a]) views.current[a]!.win = win;
    };
    let zw = z.win;
    if (follow && (pos.x + 0.5 < zw.x0 || pos.x + 0.5 > zw.x0 + zw.w || pos.y + 0.5 < zw.y0 || pos.y + 0.5 > zw.y0 + zw.h)) {
      zw = { ...zw, x0: clamp(pos.x + 0.5 - zw.w / 2, d.x - zw.w), y0: clamp(pos.y + 0.5 - zw.h / 2, d.y - zw.h) };
      set("z", zw);
    }
    // Y section: x across (as Z), z up; X section: z across, y up (as Z)
    const hy = (zw.w * d.z) / d.x, wx = (zw.h * d.z) / d.y;
    // Along Z a window stays where it is while the position is in its
    // middle (the slices can be moved through without the Y and X sections
    // moving, nor new pictures of them), else it is centred on it
    const along = (start: number | undefined, size: number, prev: number | undefined) => {
      const c = pos.z + 0.5;
      if (start !== undefined && prev !== undefined && Math.abs(prev - size) < 1e-6
          && c >= start + 0.15 * size && c <= start + 0.85 * size) return clamp(start, d.z - size);
      return clamp(c - size / 2, d.z - size);
    };
    const wy = wins.current.y, wxx = wins.current.x;
    set("y", { x0: zw.x0, w: zw.w, h: hy, y0: along(wy?.y0, hy, wy?.h) });
    set("x", { y0: zw.y0, h: zw.h, w: wx, x0: along(wxx?.x0, wx, wxx?.w) });
  };

  const drawAll = useCallback(() => {
    relink();
    for (const a of VIEW_ORDER) {
      drawImage(a);
      drawOverlay(a);
    }
    // relink only reads refs
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawImage, drawOverlay]);

  // Canvas sizes follow the scale; the zoom windows are kept
  useLayoutEffect(() => {
    for (const a of VIEW_ORDER) {
      const ic = imgCanvas.current[a], oc = ovCanvas.current[a];
      if (!ic || !oc) continue;
      const cw = size[a][0] * scale, ch = size[a][1] * scale;
      for (const c of [ic, oc]) {
        c.width = Math.round(cw * dpr);
        c.height = Math.round(ch * dpr);
        c.style.width = `${cw}px`;
        c.style.height = `${ch}px`;
      }
      const img = ic.getContext("2d")!, ov = oc.getContext("2d")!;
      img.setTransform(dpr, 0, 0, dpr, 0, 0);
      ov.setTransform(dpr, 0, 0, dpr, 0, 0);
      const win = wins.current[a] ?? { x0: 0, y0: 0, w: size[a][0], h: size[a][1] };
      wins.current[a] = win;
      views.current[a] = { img, ov, canvas: oc, cw, ch, win, hover: views.current[a]?.hover ?? null, drawn: null,
                           painted: null, other: null };
    }
    drawAll();
  }, [size, scale, dpr, drawAll]);

  // Everything else that is drawn
  useEffect(() => {
    drawAll();
  }, [props.sel, props.mode, props.partsOn, props.hideLines, props.rulers, props.tolerance,
      props.particleColor, props.particleSet, props.setColors?.join(), props.setShown?.join(),
      props.mask, props.margin, props.filterSigma, props.colorBy, props.drawing,
      props.picks, props.pickRadius, props.pickColors?.join(), props.pickSel,
      props.everySlice, props.slab, props.linkedZoom, drawAll]);
  // A new position: with the linked zoom, the Z window follows its x, y
  // (not a move along Z: the window stays where it was moved to)
  const lastXY = useRef<[number, number] | null>(null);
  useEffect(() => {
    const { x, y } = props.pos, last = lastXY.current;
    lastXY.current = [x, y];
    relink(Boolean(last && (last[0] !== x || last[1] !== y)));
    drawAll();
    // relink only reads refs
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.pos, drawAll]);
  // New slice images (e.g. another iteration of a map) or crop source:
  // forget the crops and filtered images and draw again
  useEffect(() => {
    crops.current.clear();
    filteredImages.current.clear();
    for (const a of VIEW_ORDER) if (views.current[a]) views.current[a]!.drawn = null;
    drawAll();
  }, [props.loadCrop, props.loadImage, drawAll]);
  useEffect(() => () => {
    for (const a of VIEW_ORDER) window.clearTimeout(cropTimers.current[a]);
  }, []);

  useImperativeHandle(ref, () => ({
    clearPending() {
      pend.current = { x: null, y: null, z: null };
      drag.current = null;
      pendContour.current = null;
      pendBorder.current = null;
      drawDrag.current = null;
      draft.current = null;
      pickDrag.current = null;
      draftPicks.current = null;
      VIEW_ORDER.forEach(drawOverlay);
    },
    rows() {
      const el = gridRef.current;
      if (!el) return null;
      const r = getComputedStyle(el).gridTemplateRows.split(" ").map(parseFloat);
      return r.length >= 2 && r.every(Number.isFinite) ? { slider: r[0], y: r[1] } : null;
    },
    setZoomWindow(win) {
      if (!p.current.linkedZoom) return;
      const { dim: D } = p.current;
      // The window keeps the shape of the section, inside the volume
      const w = Math.max(1, Math.min(D.x, win.w)), h = (w * D.y) / D.x;
      const next = {
        w, h,
        x0: Math.max(0, Math.min(D.x - w, win.x0)),
        y0: Math.max(0, Math.min(D.y - h, win.y0)),
      };
      wins.current.z = next;
      if (views.current.z) views.current.z.win = next;
      drawAll();
    },
  }), [drawOverlay, drawAll]);

  /* ---------- contour and border tools: editing ---------- */
  // The click that ends a drag (of the view, a pick, a point or an end)
  // does nothing
  const skipClick = useRef(false);
  // The right button pressed off what the tool removes moves the view (see
  // onMouseDown); its context menu event, at the press or at the release
  // (it depends on the system), then removes nothing and shows no menu
  const rightPan = useRef(false);
  const rightPanOff = useRef<ReturnType<typeof setTimeout> | null>(null);
  const redrawAll = () => VIEW_ORDER.forEach(drawOverlay);
  const emitDrawing = (d: SliceDrawing) => {
    draft.current = null;
    p.current.onDrawing?.(d);
    redrawAll();
  };
  const current = (): SliceDrawing => shownDrawing() ?? { contours: [], borders: [] };
  /** The drawing with the contour of slice z replaced (null: removed). */
  const withContour = (d: SliceDrawing, z: number, c: SliceContour | null): SliceDrawing => ({
    ...d,
    contours: [...d.contours.filter((k) => k.z !== z), ...(c ? [c] : [])].sort((x, y) => x.z - y.z),
  });
  /** The contour of the shown Z slice and its point under (cx, cy), or -1. */
  const pickPoint = (v: View, cx: number, cy: number) => {
    const c = current().contours.find((k) => k.z === currentKey("z")) ?? null;
    let index = -1, best = PICK_PX;
    c?.points.forEach((q, i) => {
      const [x, y] = toPx(v, q[0], q[1]);
      const dd = Math.hypot(x - cx, y - cy);
      if (dd < best) { best = dd; index = i; }
    });
    return { c, index };
  };
  /** The border lines of the shown slice of a (indices in the borders). */
  const sliceBorders = (a: Axis) => current().borders
    .map((b, i) => [b, i] as [SliceBorder, number])
    .filter(([b]) => b.axis === a && b.index === currentKey(a));
  /** The border end under (cx, cy) of section a, or null. */
  const pickEnd = (a: Axis, v: View, cx: number, cy: number) => {
    let best = PICK_PX, hit: { border: number; end: 0 | 1 } | null = null;
    for (const [b, i] of sliceBorders(a)) {
      b.points.forEach((q, e) => {
        const [x, y] = toPx(v, q[0], q[1]);
        const dd = Math.hypot(x - cx, y - cy);
        if (dd < best) { best = dd; hit = { border: i, end: e as 0 | 1 }; }
      });
    }
    return hit as { border: number; end: 0 | 1 } | null;
  };
  /** The border line under (cx, cy) of section a (its index), or -1. */
  const pickLine = (a: Axis, v: View, cx: number, cy: number) => {
    let best = PICK_PX, hit = -1;
    for (const [b, i] of sliceBorders(a)) {
      const [dd] = segmentDistance([cx, cy], toPx(v, b.points[0][0], b.points[0][1]),
                                   toPx(v, b.points[1][0], b.points[1][1]));
      if (dd < best) { best = dd; hit = i; }
    }
    return hit;
  };
  const closePending = () => {
    const pc = pendContour.current;
    pendContour.current = null;
    if (pc && pc.points.length >= 3) emitDrawing(withContour(current(), pc.z, { z: pc.z, points: pc.points }));
    else redrawAll();
  };
  /** Whether the tool draws on section a: contours on Z, borders on Y and X,
   * move on all; the other sections keep the select behaviour. */
  const toolOn = (a: Axis) => Boolean(p.current.onDrawing)
    && ((p.current.mode === "contour" && a === "z") || (p.current.mode === "border" && a !== "z")
        || p.current.mode === "move");

  const drawDown = (a: Axis, e: React.MouseEvent) => {
    const v = views.current[a]!, [cx, cy] = local(a, e);
    skipClick.current = false;
    if (p.current.mode === "move") {
      drawDrag.current = { a, type: "move", base: current(), start: toVox(v, cx, cy), moved: false };
    } else if (a === "z") {
      if (pendContour.current) return;
      const { index } = pickPoint(v, cx, cy);
      if (index >= 0) drawDrag.current = { a, type: "point", index, moved: false };
    } else {
      if (pendBorder.current) return;
      const hit = pickEnd(a, v, cx, cy);
      if (hit) drawDrag.current = { a, type: "end", ...hit, moved: false };
    }
    if (drawDrag.current) e.preventDefault();
  };
  const drawMove = (a: Axis, v: View) => {
    const dd = drawDrag.current;
    if (!dd || dd.a !== a || !v.hover) return false;
    const [h, vv] = toVox(v, v.hover[0], v.hover[1]);
    const [W, H] = p.current.size[a];
    const q: [number, number] = [Math.max(0, Math.min(W, h)), Math.max(0, Math.min(H, vv))];
    dd.moved = true;
    const d = current();
    if (dd.type === "move") {
      // The drag in voxels of the section, along its two axes
      const [ha, va] = HV[a], delta: Vec3 = { x: 0, y: 0, z: 0 };
      delta[ha] = h - dd.start[0];
      delta[va] = vv - dd.start[1];
      draft.current = translateDrawing(dd.base, delta, p.current.dim);
    } else if (dd.type === "point") {
      const key = currentKey("z");
      const c = d.contours.find((k) => k.z === key);
      if (!c) return true;
      draft.current = withContour(d, key, { z: key, points: c.points.map((o, i) => (i === dd.index ? q : o)) });
    } else {
      draft.current = { ...d, borders: d.borders.map((b, i) => (i !== dd.border ? b : {
        ...b, points: (dd.end === 0 ? [q, b.points[1]] : [b.points[0], q]) as SliceBorder["points"] })) };
    }
    redrawAll();
    return true;
  };
  const drawClick = (a: Axis, v: View, cx: number, cy: number) => {
    if (p.current.mode === "move") return;
    const [h, vv] = toVox(v, cx, cy);
    const key = currentKey(a);
    if (isBorderAxis(a)) {
      let pb = pendBorder.current;
      if (pb && (pb.a !== a || pb.index !== key)) pb = pendBorder.current = null;
      if (pb) {
        pendBorder.current = null;
        const A = toPx(v, pb.start[0], pb.start[1]);
        // A click on the start again: no line
        if (Math.hypot(A[0] - cx, A[1] - cy) <= PICK_PX) redrawAll();
        else emitDrawing({ ...current(), borders: addBorder(current().borders,
          { axis: a, index: key, points: [pb.start, [h, vv]] }, p.current.dim.z) });
        return;
      }
      if (pickEnd(a, v, cx, cy)) return;
      pendBorder.current = { a, index: key, start: [h, vv] };
      redrawAll();
      return;
    }
    let pc = pendContour.current;
    if (pc && pc.z !== key) pc = pendContour.current = null;
    if (pc) {
      const f = toPx(v, pc.points[0][0], pc.points[0][1]);
      if (pc.points.length >= 3 && Math.hypot(f[0] - cx, f[1] - cy) <= PICK_PX) closePending();
      else {
        pc.points.push([h, vv]);
        redrawAll();
      }
      return;
    }
    const { c, index } = pickPoint(v, cx, cy);
    if (index >= 0) return;
    if (c) {
      // On an edge of the contour: a new point there
      let edge = -1, best = PICK_PX;
      c.points.forEach((q, i) => {
        const r = c.points[(i + 1) % c.points.length];
        const [dd] = segmentDistance([cx, cy], toPx(v, q[0], q[1]), toPx(v, r[0], r[1]));
        if (dd < best) { best = dd; edge = i; }
      });
      if (edge >= 0) {
        const points = [...c.points];
        points.splice(edge + 1, 0, [h, vv]);
        emitDrawing(withContour(current(), key, { z: key, points }));
        return;
      }
    }
    pendContour.current = { z: key, points: [[h, vv]] };
    redrawAll();
  };
  const drawDoubleClick = (a: Axis) => {
    const pc = pendContour.current;
    if (a !== "z" || !pc) return;
    // The clicks of the double-click added the same point twice
    const v = views.current.z!, px = (q: [number, number]) => toPx(v, q[0], q[1]);
    while (pc.points.length > 1) {
      const n = pc.points.length, A = px(pc.points[n - 1]), B = px(pc.points[n - 2]);
      if (Math.hypot(A[0] - B[0], A[1] - B[1]) > PICK_PX) break;
      pc.points.pop();
    }
    closePending();
  };
  const drawContextMenu = (a: Axis, e: React.MouseEvent) => {
    if (p.current.mode === "move") return;
    e.preventDefault();
    // Not the click of a ctrl + click (the right-click of a Mac)
    skipClick.current = true;
    const v = views.current[a]!, [cx, cy] = local(a, e);
    if (a !== "z") {
      if (pendBorder.current) {
        pendBorder.current = null;
        redrawAll();
        return;
      }
      const i = pickLine(a, v, cx, cy);
      if (i >= 0) emitDrawing({ ...current(), borders: current().borders.filter((_b, j) => j !== i) });
      return;
    }
    const pc = pendContour.current;
    if (pc) {
      pc.points.pop();
      if (!pc.points.length) pendContour.current = null;
      redrawAll();
      return;
    }
    const { c, index } = pickPoint(v, cx, cy);
    if (!c || index < 0) return;
    const points = c.points.filter((_q, i) => i !== index);
    emitDrawing(withContour(current(), c.z, points.length >= 3 ? { z: c.z, points } : null));
  };

  /* ---------- pick tool ---------- */
  const pickTool = () => p.current.mode === "pick" && Boolean(p.current.onPicks);
  const emitPicks = (picks: VolumePick[], selected: number) => {
    draftPicks.current = null;
    p.current.onPicks?.(picks, selected);
    redrawAll();
  };
  /** The pick under (cx, cy) of section a, or -1. */
  const pickAt = (a: Axis, v: View, cx: number, cy: number) => {
    const [h, vv] = toVox(v, cx, cy);
    return hitPick(shownPicks(), a, currentKey(a), pickR(), h, vv, PICK_PX / sv(v));
  };
  const pickDown = (a: Axis, e: React.MouseEvent) => {
    const v = views.current[a]!, [cx, cy] = local(a, e);
    skipClick.current = false;
    const index = pickAt(a, v, cx, cy);
    if (index < 0) return;
    const s = pickSection(shownPicks()[index], a, currentKey(a), pickR())!;
    const [h, vv] = toVox(v, cx, cy);
    pickDrag.current = { a, index, dh: s.h - h, dv: s.v - vv, x0: cx, y0: cy, moved: false };
    p.current.onPickSelect?.(index);
    e.preventDefault();
  };
  const pickMove = (a: Axis, v: View) => {
    const d = pickDrag.current;
    if (!d || d.a !== a || !v.hover) return;
    // Not the small move of a click
    if (!d.moved && Math.hypot(v.hover[0] - d.x0, v.hover[1] - d.y0) < 3) return;
    d.moved = true;
    const [h, vv] = toVox(v, v.hover[0], v.hover[1]);
    draftPicks.current = (p.current.picks ?? []).map((pk, i) => (
      i === d.index ? movePick(pk, a, h + d.dh, vv + d.dv, p.current.dim) : pk));
    redrawAll();
  };
  const pickClick = (a: Axis, v: View, cx: number, cy: number) => {
    const picks = shownPicks(), index = pickAt(a, v, cx, cy);
    if (index >= 0) {
      // Selected on mouse down: the other sections go to it
      p.current.onPosition(pickVoxel(picks[index], p.current.dim));
      return;
    }
    const [h, vv] = toVox(v, cx, cy);
    // Only in the volume
    if (!inVolume(a, h, vv, p.current.dim)) return;
    const created = newPick(a, currentKey(a), h, vv, p.current.dim, p.current.pickTemplate);
    emitPicks([...picks, created], picks.length);
    p.current.onPosition(pickVoxel(created, p.current.dim));
  };
  const pickContextMenu = (a: Axis, e: React.MouseEvent) => {
    e.preventDefault();
    const [cx, cy] = local(a, e);
    const picks = shownPicks(), index = pickAt(a, views.current[a]!, cx, cy);
    // Not a drag, nor the click of a ctrl + click (the right-click of a Mac)
    pickDrag.current = null;
    skipClick.current = true;
    if (index >= 0) emitPicks(picks.filter((_pk, i) => i !== index), -1);
  };

  /* ---------- zoom and moving the view ---------- */
  /** The new window of section a. With the linked zoom it is the Z window
   * that makes the others: a window of the Y (X) section gives its x (y)
   * range, the other range keeps its centre. */
  const applyWindow = (a: Axis, win: ZoomWindow) => {
    const zv = views.current.z, v = views.current[a]!;
    if (p.current.linkedZoom && zv) {
      const { dim: D } = p.current, zw = zv.win;
      const mid = (c: number, n: number) => Math.max(0, Math.min(n, c));
      let next = win;
      if (a === "y") {
        const hh = (win.w * D.y) / D.x;
        next = { x0: win.x0, w: win.w, h: hh, y0: mid(zw.y0 + zw.h / 2 - hh / 2, D.y - hh) };
      } else if (a === "x") {
        const ww = (win.h * D.x) / D.y;
        next = { y0: win.y0, h: win.h, w: ww, x0: mid(zw.x0 + zw.w / 2 - ww / 2, D.x - ww) };
      }
      zv.win = wins.current.z = next;
      drawAll();
      p.current.onZoomWindow?.({ ...next });
      return;
    }
    v.win = wins.current[a] = win;
    drawImage(a);
    drawOverlay(a);
  };
  /** Wheel zoom of section a by `factor` (< 1: in), the voxel under the
   * pointer (cx, cy) kept there; not below a few voxels across. */
  const zoomAt = (a: Axis, cx: number, cy: number, factor: number) => {
    const v = views.current[a];
    if (!v) return;
    const [W, H] = p.current.size[a];
    const w = Math.max(Math.min(W, 16), Math.min(W, v.win.w * factor)), h = (w * H) / W;
    if (Math.abs(w - v.win.w) < 1e-6) return;
    const [hx, hy] = toVox(v, cx, cy);
    applyWindow(a, {
      x0: Math.max(0, Math.min(W - w, hx - (cx / v.cw) * w)),
      y0: Math.max(0, Math.min(H - h, hy - ((v.ch - cy) / v.ch) * h)),
      w,
      h,
    });
  };
  // dx, dy in section voxels: the image follows the pointer
  const movePan = (a: Axis, dx: number, dy: number) => {
    const zv = views.current.z;
    if (p.current.linkedZoom && zv) {
      // The Z window moves along the axis shared with the dragged section
      // (the others are centred on the position along Z)
      const { dim: D } = p.current, zw = zv.win;
      if (a !== "x") zw.x0 = Math.max(0, Math.min(D.x - zw.w, zw.x0 + dx));
      if (a !== "y") zw.y0 = Math.max(0, Math.min(D.y - zw.h, zw.y0 + dy));
      drawAll();
      p.current.onZoomWindow?.({ ...zw });
      return;
    }
    const v = views.current[a]!, w = v.win, sz = p.current.size[a];
    w.x0 = Math.max(0, Math.min(sz[0] - w.w, w.x0 + dx));
    w.y0 = Math.max(0, Math.min(sz[1] - w.h, w.y0 + dy));
    drawImage(a);
    drawOverlay(a);
  };

  useEffect(() => {
    const endDrag = () => {
      const dd = drawDrag.current;
      if (dd) {
        drawDrag.current = null;
        skipClick.current = dd.moved;
        if (dd.moved && draft.current) emitDrawing(draft.current);
      }
      const pd = pickDrag.current;
      if (pd) {
        pickDrag.current = null;
        skipClick.current = pd.moved;
        const moved = draftPicks.current;
        if (pd.moved && moved) {
          emitPicks(moved, pd.index);
          p.current.onPosition(pickVoxel(moved[pd.index], p.current.dim));
        }
      }
      // The context menu event of a right-drag can come after the release
      if (rightPan.current) {
        if (rightPanOff.current) clearTimeout(rightPanOff.current);
        rightPanOff.current = setTimeout(() => { rightPan.current = false; }, 150);
      }
      drag.current = null;
    };
    // No browser menu where a right-drag ends, also out of the sections
    const noMenu = (e: MouseEvent) => { if (rightPan.current) e.preventDefault(); };
    document.addEventListener("mouseup", endDrag);
    document.addEventListener("contextmenu", noMenu, true);
    return () => {
      document.removeEventListener("mouseup", endDrag);
      document.removeEventListener("contextmenu", noMenu, true);
      if (rightPanOff.current) clearTimeout(rightPanOff.current);
    };
    // emitDrawing and emitPicks only read refs
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Wheel zoom (wheelZoom): native listeners, not passive, so the page
  // does not scroll under the pointer
  useEffect(() => {
    if (!props.wheelZoom) return undefined;
    const off: (() => void)[] = [];
    for (const a of VIEW_ORDER) {
      const el = ovCanvas.current[a];
      if (!el) continue;
      const onWheel = (e: WheelEvent) => {
        e.preventDefault();
        const r = el.getBoundingClientRect();
        zoomAt(a, e.clientX - r.left, e.clientY - r.top, e.deltaY > 0 ? 1.25 : 0.8);
      };
      el.addEventListener("wheel", onWheel, { passive: false });
      off.push(() => el.removeEventListener("wheel", onWheel));
    }
    return () => off.forEach((f) => f());
    // zoomAt only reads refs
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.wheelZoom]);

  const local = (a: Axis, e: React.MouseEvent) => {
    const r = views.current[a]!.canvas.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top] as [number, number];
  };

  const onMouseMove = (a: Axis, e: React.MouseEvent) => {
    const v = views.current[a];
    if (!v) return;
    v.hover = local(a, e);
    const d = drag.current;
    if (d && d.a === a) {
      d.x = v.hover[0];
      d.y = v.hover[1];
      if (d.hold) {
        // Not the small move of a click; once it is a drag, its release
        // does not click
        if (Math.hypot(d.x - d.x0, d.y - d.y0) < 3) return;
        d.hold = false;
        skipClick.current = true;
      }
      movePan(a, -(d.x - d.x0) / sv(v), (d.y - d.y0) / sv(v));
      d.x0 = d.x;
      d.y0 = d.y;
    } else if (pickTool()) {
      pickMove(a, v);
    } else if (toolOn(a)) {
      if (!drawMove(a, v) && (pendContour.current || pendBorder.current)) drawOverlay(a);
    } else if (pend.current[a]) drawOverlay(a);
  };

  /** Whether the press of `button` at (cx, cy) of section a is the tool's:
   * on what its left button drags (a pick, a point of the contour, an end
   * of a border line; the whole drawing with the move tool) or its right
   * button removes (a pick, a point, a line; the last point or the line
   * being drawn). Else the drag moves the view. */
  const onTarget = (a: Axis, v: View, cx: number, cy: number, button: number) => {
    if (pickTool()) return pickAt(a, v, cx, cy) >= 0;
    if (!toolOn(a)) return false;
    if (p.current.mode === "move") return button === 0;
    if (a === "z") return pendContour.current ? button === 2 : pickPoint(v, cx, cy).index >= 0;
    if (pendBorder.current) return button === 2;
    return button === 2 ? pickLine(a, v, cx, cy) >= 0 : pickEnd(a, v, cx, cy) !== null;
  };

  const onMouseDown = (a: Axis, e: React.MouseEvent) => {
    const v = views.current[a];
    if (!v) return;
    // The zoomed section is moved without a tool of its own, by a drag that
    // starts off what the tool drags or removes: with the right button (as
    // the volumes are moved in 3D), the middle one or shift + drag, and
    // with the left one (a drag never clicks: only a click does)
    const [x, y] = local(a, e);
    if (rightPanOff.current) clearTimeout(rightPanOff.current);
    skipClick.current = false;
    const free = !onTarget(a, v, x, y, e.button);
    rightPan.current = e.button === 2 && free;
    if (rightPan.current || e.button === 1 || (e.button === 0 && e.shiftKey)) {
      drag.current = { a, x0: x, y0: y, x, y };
      e.preventDefault();
      return;
    }
    if (e.button !== 0) return;
    if (free) drag.current = { a, x0: x, y0: y, x, y, hold: true };
    else if (pickTool()) pickDown(a, e);
    else drawDown(a, e);
  };

  const onClick = (a: Axis, e: React.MouseEvent) => {
    const v = views.current[a];
    if (!v) return;
    const { mode, partsOn, particles: P, pos, tolerance, dim: d, rulers, particleSet: S, setShown } = p.current;
    const [cx, cy] = local(a, e);
    // Not the click that ends a drag, nor a shift + drag
    if (skipClick.current || e.shiftKey) {
      skipClick.current = false;
      return;
    }
    if (pickTool()) {
      pickClick(a, v, cx, cy);
      return;
    }
    if (toolOn(a)) {
      drawClick(a, v, cx, cy);
      return;
    }
    const [h, vv] = toVox(v, cx, cy);
    const [ha, va] = HV[a];
    // The drawing tools select on the sections they do not draw on
    const selecting = mode === "select" || ((mode === "contour" || mode === "border") && Boolean(p.current.onDrawing));
    if (P && partsOn && (selecting || mode === null)) {
      let best = -1, bd = 10;
      for (let i = 0; i < P.x.length; i++) {
        if (Math.abs(P[a][i] - pos[a]) > tolerance) continue;
        if (S && setShown && !setShown[S[i]]) continue;
        const q = toPx(v, P[ha][i] + 0.5, P[va][i] + 0.5);
        const dd = Math.hypot(q[0] - cx, q[1] - cy);
        if (dd < bd) { bd = dd; best = i; }
      }
      if (best >= 0) {
        p.current.onParticle(best);
        return;
      }
    }
    if (selecting) {
      p.current.onPosition({ [ha]: clampVox(d, ha, h), [va]: clampVox(d, va, vv) });
    } else if (mode === "ruler") {
      const pa = pend.current[a];
      if (!pa) {
        pend.current[a] = [h, vv];
        p.current.onRuler(a, null);
      } else {
        p.current.pushHistory({ type: "ruler", a, prev: rulers[a] });
        pend.current[a] = null;
        p.current.onRuler(a, { key: currentKey(a), a: pa, b: [h, vv] });
      }
      drawOverlay(a);
    }
  };

  const cursor = props.mode === "move" && props.onDrawing ? "grab" : props.mode ? "crosshair" : "default";

  // Contrast and brightness of the section images (CSS, as the inversion)
  const imageFilter = [
    props.contrast !== undefined && props.contrast !== 1 ? `contrast(${props.contrast})` : "",
    props.brightness !== undefined && props.brightness !== 1 ? `brightness(${props.brightness})` : "",
    props.inverted ? "invert(1)" : "",
    props.colorFilter ?? "",
  ].filter(Boolean).join(" ");

  const figure = (a: Axis) => (
    // The Y section stays on the Z section when the corner makes its row higher
    <figure className={styles.fig}
            style={{ width: size[a][0] * scale, height: size[a][1] * scale, alignSelf: a === "y" ? "end" : undefined }}>
      <canvas
        ref={(el) => { imgCanvas.current[a] = el; }}
        className={styles.img}
        style={{ filter: imageFilter || undefined }}
      />
      <canvas
        ref={(el) => { ovCanvas.current[a] = el; }}
        className={styles.ov}
        style={{ cursor }}
        onMouseMove={(e) => onMouseMove(a, e)}
        onMouseLeave={() => {
          const v = views.current[a];
          if (v) v.hover = null;
          drawOverlay(a);
        }}
        onMouseDown={(e) => onMouseDown(a, e)}
        onClick={(e) => onClick(a, e)}
        onDoubleClick={() => { if (toolOn(a)) drawDoubleClick(a); }}
        onContextMenu={(e) => {
          // The right button that moved the view: it was not pressed on what
          // the tool removes (one may be under the pointer by now)
          if (rightPan.current) e.preventDefault();
          else if (pickTool()) pickContextMenu(a, e);
          else if (toolOn(a)) drawContextMenu(a, e);
        }}
      />
    </figure>
  );

  /* Each slider is as wide as the section it sits next to (but never too
     short to use), with its slice number below it. */
  const slider = (a: Axis) => (
    <div className={styles.slider}>
      <input
        type="range"
        min={0}
        max={dim[a] - 1}
        step={1}
        value={props.pos[a]}
        style={{ width: Math.max(size[a === "x" ? "x" : "z"][0] * scale, 110) }}
        onChange={(e) => props.onPosition({ [a]: Number(e.target.value) })}
      />
      <div className={styles.lbl}>
        {a.toUpperCase()} slice: {props.pos[a]}
      </div>
    </div>
  );

  return (
    <div ref={gridRef} className={styles.grid}>
      {slider("y")}
      {/* The free cells right of the Y slider and of the Y section, as one */}
      <div className={styles.gridCorner}>{props.corner}</div>
      {figure("y")}
      {figure("z")}
      {figure("x")}
      {slider("z")}
      {slider("x")}
    </div>
  );
});

export default VolumeSlices;
