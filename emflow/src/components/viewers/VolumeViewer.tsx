// src/components/viewers/VolumeViewer.tsx
//
// Config-driven volume viewer (tomograms, maps) with up to three tabs:
//   - Slices: linked X/Y/Z sections (volume/VolumeSlices.tsx) with select
//     and ruler tools, contrast, crosshair and particles (and, with
//     a host `onDrawing`, the mask drawing tools: contours on Z sections,
//     lamella borders as lines on Y / X sections and moving the whole
//     drawing, e.g. MaskDrawWizard). With every tool the mouse wheel zooms
//     and a drag moves the zoomed view (no tools for them; the ? button of
//     the toolbar says how), the Y and X sections following the zoom of the
//     Z section (`linkedZoom`); zoomed,
//     the host's full-resolution crop of the view (`crop`) is drawn over the
//     slice image, and the select tool shows the position enlarged in the
//     free cell right of the Y section (volume/PickZoom.tsx, at full
//     resolution: only with the crops). With the crops, `everySlice` shows
//     the slice of the position (not the nearest slice image) and a slab the
//     mean of some slices around it (Display panel).
//     With a host `onPicks`, the pick tool adds, moves and removes points
//     (`picks`, e.g. the particles picked by hand in ManualPickWizard), each
//     one drawn as a fine circle of
//     `pickDiameter`; the free cell right of the Y section is then the zoom
//     view of the selected pick (volume/PickZoom.tsx), where it is placed
//     finely. The sections leave the zoom view the room of its smallest size
//     (also while another tool is the active one).
//   - 3D planes: three orthogonal planes in a rotatable scene, at most two
//     shown, the volume around them (its densest voxels, from the `density`
//     grid) and the particles as dots, spheres (oriented by an arrow) or
//     their template (volume/VolumeScene3D.ts).
//   - 3D volume: the density as an iso-surface with its histogram, threshold,
//     opacity and inverted contrast (volume/IsoSurfaceView.tsx); only with a
//     `density`. A Relion map (`iterations`) can be played through the
//     iterations of its job, with their resolution and FSC
//     (volume/IterationsBar.tsx); the Slices of a map have an iteration select.
// Slice images (Slices, 3D planes) can be denoised (volume/DenoiseFields.tsx),
// an option of the Display (eye) panel (volume/DisplayPanel.tsx).
// Each tab fits the room it has (the container, the window below it or the
// whole window when expanded): the rest of the tab is measured.
// An optional `mask` (a sphere or another map) is drawn over the 3D volume
// and the slices, with its options in a panel (volume/MaskPanel.tsx).
// Optional `overlays` (other maps on the same box, e.g. the references of a
// 3D classification over the map of their poses) are drawn as iso-surfaces
// in the 3D volume tab, over each other or tiled (each map in its cell, the
// same view: the Maps button, volume/OverlaysPanel.tsx); the side panel then
// lists the maps, each one shown or hidden with its threshold, color and
// opacity (volume/MapsList.tsx).
// The slices are the host's images (`axes`) or, without them, drawn from the
// density grid, so a small map is sent once for both tabs. The data is given
// inline (`data`) or loaded with the DataLoader (`source`, e.g. EMhub's
// resolve_table_view_pane), and so is the density (loaded when needed).
// Which tabs, tools and defaults are used is set per use (VolumeViewerConfig,
// e.g. a pane's viewerConfig). Mountable from the host:
//   EMFlow.mount("VolumeViewer", {container, props: {data | source, ...config}})
// and its handle (`instance`) has getPosition / setPosition / setTool.
// The expand button lays it over the whole browser window (Esc to go back).
import {
  forwardRef,
  useCallback,
  useContext,
  useEffect,
  useId,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ChartLine,
  CircleHelp,
  Crosshair,
  Eye,
  Layers,
  Maximize,
  Minimize,
  Move,
  MousePointerClick,
  Loader2,
  Rainbow,
  RefreshCw,
  Ruler as RulerIcon,
  Undo2,
} from "lucide-react";
import styles from "./VolumeViewer.module.css";
import { useDataLoader, useLoad } from "@/data/DataLoaderContext";
import { ESCAPE_OWNER_ATTR, ViewerExpandedContext } from "./ViewerExpandedContext";
import VolumeSlices, {
  type HistoryEntry,
  type Mode,
  type SliceColorBy,
  type SliceDrawing,
  type SliceMask,
  type VolumeSlicesHandle,
  type ZoomWindow,
} from "./volume/VolumeSlices";
import { VolumeScene3D, type ParticleDraw, type SceneState } from "./volume/VolumeScene3D";
import ParticlesPanel, { type ParticleOptions } from "./volume/ParticlesPanel";
import CoordinateSetsBar from "./volume/CoordinateSetsBar";
import { TableValuesContext } from "./TableValuesContext";
import { DenoiseFields } from "./volume/DenoiseFields";
import DisplayPanel, { BACKGROUND_COLORS, type SceneBackground } from "./volume/DisplayPanel";
import { DETAILS } from "./volume/DensityPanel";
import IterationsBar from "./volume/IterationsBar";
import MaskPanel, { type MaskOptions } from "./volume/MaskPanel";
import DrawPanel from "./volume/DrawPanel";
import PickZoom from "./volume/PickZoom";
import { ContrastFields, SlabFields, SLAB_MAX } from "./volume/SlabFields";
import { PICK_RADIUS, type VolumePick } from "./volume/picking";
import { contourSlices } from "./volume/maskDrawing";
import OverlaysPanel, { SliceMapPanel, TILE_MAX } from "./volume/OverlaysPanel";
import type { MapItem, OverlayOptions } from "./volume/MapsList";
import type { IsoLayout } from "./volume/IsoSurfaceScene";
import ResolutionPanel, { type ResolutionStats } from "./volume/ResolutionPanel";
import IsoSurfaceView, {
  type DensityDebug,
  type IsoDefaults,
  type ColorByInput,
  ColorKey,
  type IsoMaskInput,
  type IsoOverlayInput,
  type IsoSurfaceHandle,
  maskThreshold,
} from "./volume/IsoSurfaceView";
import { densitySlice, densitySliceKeys, densityValues, prepareDensity } from "./volume/densityGrid";
import {
  AXES,
  clampVox,
  coordinateSets,
  recomputeInputs,
  isDensitySource,
  mapValueRange,
  normVoxel,
  rulerLength,
  scaleText,
  sectionSize,
  imageSize,
  nearest,
  sliceKeys,
  volumeDataFromPane,
  type Axis,
  type BoxMargin,
  BOX_MARGIN_OPACITY,
  type CoordinateSet,
  type DensitySource,
  type Ruler,
  type SliceImage,
  type CropRequest,
  type MapIterations,
  type Vec3,
  type VolumeCrop,
  type VolumeData,
  type VolumeDensity,
} from "./volume/volumeMath";

export type { VolumeData, VolumeDensity } from "./volume/volumeMath";
export type { SliceBorder, SliceContour, SliceDrawing } from "./volume/VolumeSlices";
export type { CoordinateSet } from "./volume/volumeMath";
export type { VolumePick } from "./volume/picking";
export { drawingTester } from "./volume/maskDrawing";

export type VolumeViewerTab = "slices" | "view3d" | "volume3d";

/** Initial state of the options (the user can change them). */
export type VolumeViewerDefaults = {
  particles?: {
    /** Shown (true). */
    show?: boolean;
    /** Only those near the sections in Slices (true) / the planes in 3D planes (false). */
    nearSlices?: boolean;
    near3d?: boolean;
    /** Slab half-thickness of "near", voxels (10). */
    tolerance?: number;
    /** CSS hex (#ffa500). */
    color?: string;
    /** Drawn as the oriented template (false: dots); see drawAs. */
    template?: boolean;
    /** 3D planes: "dots", "sphere" (with an arrow along the orientation when
     * there are angles) or "template" (needs one); by default "template"
     * with `template: true`, else "dots". */
    drawAs?: ParticleDraw;
    /** Sphere radius in voxels (the template's, or 8). */
    sphereRadius?: number;
  };
  /** Shown planes of 3D planes, at most two (["z", "y"]). */
  planes?: Axis[];
  /** Inverted contrast, of every tab (false; iso.below when not given): in
   * 3D volume it encloses the dark density. */
  inverted?: boolean;
  /** Slices: slices averaged around the shown one (1; needs the crops). */
  slab?: number;
  /** Denoise of the slice images: on (false) and its sigma in voxels (1.5). */
  denoise?: { on?: boolean; sigma?: number };
  /** 3D volume: threshold or share of voxels enclosed, dark density, opacity,
   * color and detail of the grid (see IsoDefaults). */
  iso?: IsoDefaults;
};

/** Mask drawn over the 3D volume and the slices, translucent: a sphere or
 * another map. */
export type VolumeMask = (
  | {
      type: "sphere";
      /** Diameter in Å (needs the voxel size), or `diameterPx` in voxels;
       * by default 80% of the smallest side. */
      diameter?: number;
      diameterPx?: number;
      /** Centre in voxels (the centre of the box). */
      center?: Partial<Vec3>;
    }
  | {
      type: "map";
      /** The mask, on the same box as the volume: a density grid or a
       * request loaded with the DataLoader (as the volume's `density`). */
      density: VolumeDensity | DensitySource;
      /** Threshold in map units (0.5 for a 0-1 mask, else the middle of its
       * range). */
      threshold?: number;
    }
) & {
  /** Name shown in the mask panel. */
  label?: string;
  /** Shown at first (true). */
  show?: boolean;
  /** CSS hex (#5fd38d; another one if the volume has that color). */
  color?: string;
  /** 0-1 (0.3, the volume shows through). */
  opacity?: number;
};

/** Another map on the same box, drawn as an iso-surface in the 3D volume
 * tab (e.g. a reference of a 3D classification over the map of its poses). */
export type VolumeOverlay = {
  /** A density grid or a request loaded with the DataLoader (as the
   * volume's `density`), when the 3D volume tab is first opened. */
  density: VolumeDensity | DensitySource;
  /** Short name in the maps panel ("Class 2"). */
  label?: string;
  /** Full name, in its tooltip (e.g. the file). */
  description?: string;
  /** CSS hex (the categorical palette in order, OVERLAY_COLORS). */
  color?: string;
  /** Shown at first (true). */
  show?: boolean;
  /** 0-1 (1). */
  opacity?: number;
  /** Threshold in map units; by default the one estimated from its
   * histogram. */
  threshold?: number;
};

/** A map on the same box that colors the 3D volume surface (e.g. a local
 * resolution map), with a toolbar button to turn it on and off. */
export type VolumeResolutionMap = {
  /** A density grid or a request loaded with the DataLoader (as the
   * volume's `density`), when the coloring is first turned on. */
  density: VolumeDensity | DensitySource;
  /** Name in the button tooltip. */
  label?: string;
  /** Title of the color key ("Local resolution (Å)"). */
  title?: string;
  /** Unit of the key labels ("Å"). */
  unit?: string;
  /** Palette ends in map units; by default from the minimum of the map's
   * resolutions (without the values <= 0 nor the fill outside the mask) to
   * the value below its highest 5%. It does not change with the threshold. */
  range?: [number, number] | null;
  /** Colored at first (false). */
  show?: boolean;
};

export type VolumeViewerConfig = {
  /** Shown tabs: all by default; 3D volume only with a density. */
  tabs?: { slices?: boolean; view3d?: boolean; volume3d?: boolean };
  /** Tab shown first (the first shown tab). */
  initialTab?: VolumeViewerTab;
  /** Tools (all on by default; particles "auto": only if there are particles,
   * false: neither drawn nor in the toolbar). ruler exists only in Slices;
   * volume and pan (Move the volume) only in 3D planes. The Slices have no
   * zoom or move tools (the wheel and a drag do it with every tool): `zoom`
   * is kept for older hosts and does nothing. crosshair false: no slice lines at all
   * (and no button to show or hide them, as with lines false). invert, lines,
   * denoise, volume, box and background are options of the Display (eye)
   * panel of each tab: the eye is hidden when a tab has none of them. */
  tools?: {
    /** "always": the select tool is always the active one and has no button
     * (a viewer with no other tool, e.g. one that follows another). */
    select?: boolean | "always";
    ruler?: boolean;
    zoom?: boolean;
    pan?: boolean;
    particles?: boolean | "auto";
    volume?: boolean;
    invert?: boolean;
    lines?: boolean;
    crosshair?: boolean;
    /** Denoise of the slice images (Slices of tomograms, 3D planes). */
    denoise?: boolean;
    /** Slab of the Slices (the mean of some slices; needs the crops): by
     * default only with everySlice. */
    slab?: boolean;
    /** Contrast and brightness of the section images of the Slices. */
    contrast?: boolean;
    /** Show / hide the box outline and the background color (3D tabs). */
    box?: boolean;
    background?: boolean;
    /** The help button of the Slices (true). */
    help?: boolean;
  };
  initialTool?: Mode;
  /** A short note in the toolbar of the Slices, after its buttons: on one
   * line, cut when it does not fit, whole in its tooltip. */
  note?: string;
  /** The section images (grey) in colors: `colors` (#rrggbb) from black to
   * white, e.g. a score map whose slices have one grey scale. With `low`
   * and `high` (the values of black and white) the scale is shown in the
   * toolbar of the Slices, after its buttons, with its `label`. */
  colorScale?: { colors: string[]; low?: number; high?: number; label?: string } | null;
  defaults?: VolumeViewerDefaults;
  /** Slices: show the slice of the position, not the nearest slice image
   * (false; needs the crops: the slices without an image are read by the
   * host, as the zoomed ones). */
  everySlice?: boolean;
  /** Slices: the Y and X sections follow the zoom of the Z section, centred
   * on the position (true). */
  linkedZoom?: boolean;
  /** Slices: the mouse wheel zooms the section under the pointer (true). */
  wheelZoom?: boolean;
  /** Mask over the 3D volume and the slices (with a toolbar button and its
   * options there). */
  mask?: VolumeMask | null;
  /** Other maps on the same box, drawn as iso-surfaces in the 3D volume tab,
   * with a toolbar button (Maps) to show or hide each one and the volume. */
  overlays?: VolumeOverlay[] | null;
  /** Short name of the volume in the maps panel ("Volume"), and its full
   * name (tooltip). */
  overlaysMainLabel?: string;
  overlaysMainDescription?: string;
  /** The maps over each other ("overlay", default) or each one in its cell
   * ("tile"), changed with the Maps button. */
  overlaysLayout?: IsoLayout;
  /** Map that colors the 3D volume surface (local resolution), with a
   * toolbar button to turn it on and off and the color key over the view. */
  resolution?: VolumeResolutionMap | null;
  /** Longest side of the Z section in px (520). */
  viewSize?: number;
  /** Same as defaults.particles.tolerance (kept for older hosts). */
  particleTolerance?: number;
  /** A line under the viewer with how long the volume took on the host,
   * to load and to decode, for debugging (DEBUG_TIMING, off, by default). */
  debug?: boolean;
};

/**
 * The viewer of a map (not a tomogram): its iso-surface first and the
 * slices drawn from the same density; no 3D planes, select, crosshair nor
 * particles. The wizards that show a map use it; EMhub sends the same with
 * the maps of a project (MAP_VIEWER_CONFIG of api_viewers.py), so a map
 * looks the same wherever it is opened.
 */
export const MAP_VIEWER_CONFIG = {
  tabs: { slices: true, view3d: false, volume3d: true },
  initialTab: "volume3d",
  tools: { particles: false, select: false, crosshair: false },
} satisfies VolumeViewerConfig;

export type VolumeViewerProps = VolumeViewerConfig & {
  /** The volume; or `source` to load it. */
  data?: VolumeData | null;
  /** Loaded with the DataLoader; the response may be VolumeData, a table
   * viewer pane or EMhub's {paneContent}. */
  source?: { path: string; payload?: unknown };
  /** Text above the viewer. */
  info?: string;
  /** "fill": fit the height of the container; "window" (default): fit the
   * room left in the window below the viewer. */
  height?: "fill" | "window";
  /** Called when the user changes the position (click, slider, particle). */
  onSelect?: (p: Vec3) => void;
  /** Slices: called with the window of the Z section (voxels) when the user
   * zooms or moves the view (with linkedZoom). */
  onZoomWindow?: (win: ZoomWindow) => void;
  /** Called with the mask options when they change (and once at first). */
  onMaskChange?: (mask: VolumeMaskState) => void;
  /** Contours and lamella borders drawn in the Slices tab (see
   * SliceDrawing). With onDrawing, the contour and border tools are in its
   * toolbar and the new drawing is sent on every change (the host keeps it
   * and gives it back). */
  drawing?: SliceDrawing | null;
  onDrawing?: (d: SliceDrawing) => void;
  /** The sets of the particles from the host, replacing those of the
   * coordinates (same particles, `set` the index in `sets` of each one):
   * e.g. MaskDrawWizard, in / outside of the mask being drawn. */
  coordinateSets?: { set: number[]; sets: CoordinateSet[] } | null;
  /** Points picked in the Slices tab (VolumePick: voxels as the particles),
   * drawn on every section as the circle where the slice cuts a sphere of
   * `pickDiameter` voxels (16), in the color of their set (`pickSets`, by
   * the `set` of each pick). With onPicks, the pick tool is in its toolbar
   * (with its help) and the zoom view of the selected pick in the corner of
   * the sections: it is called with the new picks on every change and the
   * one to select (-1: none); the host keeps them and gives them back.
   * `selectedPick` is the selected one (the host's, with onSelectPick; the
   * zoom view follows it). `pickTemplate`: the fields of a new pick (e.g.
   * its set). */
  picks?: VolumePick[] | null;
  onPicks?: (picks: VolumePick[], selected: number) => void;
  pickDiameter?: number;
  pickSets?: CoordinateSet[] | null;
  selectedPick?: number;
  onSelectPick?: (index: number) => void;
  pickTemplate?: Record<string, unknown> | null;
};

/** The mask options chosen by the user. */
export type VolumeMaskState = MaskOptions & {
  type: "sphere" | "map";
  /** Sphere diameter in Å (null if the voxel size is unknown). */
  diameter: number | null;
};

export type VolumeViewerHandle = {
  getPosition: () => Vec3;
  setPosition: (p: Partial<Vec3>) => void;
  setTool: (tool: Mode) => void;
  /** Slices: show this window of the Z section (voxels), e.g. the one of
   * another viewer of the same grid (see onZoomWindow). */
  setZoomWindow: (win: ZoomWindow) => void;
};

const MODES: Exclude<Mode, null>[] = ["select", "ruler", "pan", "contour", "border", "move", "pick"];
/** Screen px per voxel of the zoom view of the select tool (and at least
 * twice those of the sections, when they are that large). */
const ZOOM_VIEW_PX = 2;
/** The zoom view of the select tool follows the position this long (ms)
 * after it stops moving: dragging a slider does not ask for every slice. */
const ZOOM_SETTLE_MS = 150;
/** The mark of the position in the zoom view of the select tool: the color
 * of the slice lines (white is lost on a tomogram). */
const POSITION_COLOR = "#00e5ff";
/** The zoom view (of the select tool, or of the picks), in the corner of
 * the Slices: its smallest and largest side, and the height of its head
 * (px). It is as wide as the X section when that is no smaller. */
const ZOOM_MIN = 120;
const ZOOM_MAX = 380;
const ZOOM_HEAD = 24;
/** Gaps between the rows and between the columns of the sections (px). */
const GRID_GAP = [6, 14];
// Volume of the 3D planes: opacity and share of the voxels start in the
// middle of their sliders (5-100%, 1-40%)
const VOL_OPACITY = 0.52;
/** Share of the voxels drawn as the volume in the 3D planes. */
const VOL_SHARE = 0.2;
/** Distance (voxels) of the volume drawn near the planes. */
const VOL_TOLERANCE = 20;
/** The tables of an SVG feComponentTransfer that turns a grey image into
 * these colors (#rrggbb, from black to white, at even steps; the values
 * between them are interpolated). null with fewer than 2 valid colors. */
function colorTables(colors: string[] | undefined): { r: string; g: string; b: string } | null {
  const rgb = (colors ?? []).map((c) => /^#([0-9a-f]{6})$/i.exec(c.trim())?.[1]);
  if (rgb.length < 2 || rgb.some((c) => !c)) return null;
  const channel = (i: number) =>
    rgb.map((c) => (parseInt(c!.slice(2 * i, 2 * i + 2), 16) / 255).toFixed(4)).join(" ");
  return { r: channel(0), g: channel(1), b: channel(2) };
}

/** A value of a color scale: as short as it reads (0.22, 12, 1.5e-4). */
function scaleValue(v: number): string {
  const a = Math.abs(v);
  return a !== 0 && (a < 0.01 || a >= 10000) ? v.toExponential(1) : String(Number(v.toFixed(2)));
}

/** Default sigma (voxels) of the low-pass filter of the sections. */
const FILTER_SIGMA = 1.5;
const MASK_COLOR = "#5fd38d";
const MASK_COLOR_ALT = "#ffd166";
const MASK_OPACITY = 0.3;
/** Opacity of the local resolution colors over the slices (the density
 * shows through). */
const RESOLUTION_SLICE_OPACITY = 0.55;
/** Share of the highest (worst) resolutions left out of the color range. */
const RESOLUTION_HIGH_TAIL = 0.05;
/** Smallest longest side of the Z section, px, when the room is too short. */
const MIN_SECTION = 60;
/** Vertical padding of the expanded viewer (`.full`, 12px top and bottom). */
const FULL_PADDING = 24;
/** Default of the `debug` line (timing of the volume); true to show it
 * everywhere while debugging. */
export const DEBUG_TIMING = false;

/** A measured height (px) to size the view from, and its last applied
 * values (with their times): true when it is not to be applied, as the
 * last one, or as a flip between two values (something that wraps at one
 * size and not at the other would size the view forever): after A, B, A
 * within a second, B again. Other changes, also a slower return, are
 * applied (and kept in seen). */
function skipFlip(seen: { e: number; t: number }[], e: number): boolean {
  const n = seen.length, now = performance.now();
  if (n && Math.abs(seen[n - 1].e - e) <= 1) return true;
  if (n >= 3 && now - seen[n - 3].t < 1000 && Math.abs(seen[n - 1].e - seen[n - 3].e) <= 1
      && Math.abs(seen[n - 2].e - e) <= 1) return true;
  seen.push({ e, t: now });
  if (seen.length > 4) seen.shift();
  return false;
}

/** The debug line: host steps, request, size, decoding and filters. */
function debugText(info: DensityDebug): string {
  const d = info.density;
  const parts: string[] = [];
  const s = (sec: unknown) => `${Number(sec).toFixed(2)} s`;
  if (d?.timing) {
    const { total, cached, ...steps } = d.timing;
    const detail = Object.entries(steps).map(([k, v]) => `${k} ${s(v)}`).join(", ");
    parts.push(`server ${s(total)}${detail ? ` (${detail})` : ""}${cached ? " (in the server cache)" : ""}`);
  }
  if (info.from === "request" && info.requestMs !== undefined) {
    parts.push(`request ${(info.requestMs / 1000).toFixed(2)} s${info.requestMs < 5 ? " (cached)" : ""}`);
  } else if (info.from === "inline") {
    parts.push("sent with the pane");
  }
  if (d?.bytes) parts.push(`${(d.bytes.sent / 1e6).toFixed(1)} MB${d.encoding ? ` ${d.encoding}` : ""}`);
  if (info.decodeMs !== undefined) parts.push(`decode ${Math.round(info.decodeMs)} ms`);
  if (d) parts.push(`grid ${[...d.shape].reverse().join("×")}${d.method ? ` (${d.method})` : ""}`);
  if (info.filterMs !== undefined) parts.push(`dust ${Math.round(info.filterMs)} ms (${info.hidden ?? 0} blobs)`);
  return parts.join(" · ");
}

const svg = (children: ReactNode) => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5"
       strokeLinecap="round" strokeLinejoin="round">
    {children}
  </svg>
);
const ICON_PARTICLES = svg(<><circle cx="5" cy="5" r="2.5" /><circle cx="11" cy="6" r="2.5" /><circle cx="7" cy="11.5" r="2.5" /></>);
// A box with the region outside the mask shaded
const ICON_MASK = svg(<>
  <path d="M2 2h12v12H2zM8 3.5a4.5 4.5 0 1 0 0 9a4.5 4.5 0 1 0 0-9z" fill="currentColor" fillOpacity={0.35}
        fillRule="evenodd" stroke="none" />
  <rect x="2" y="2" width="12" height="12" rx="1" />
  <circle cx="8" cy="8" r="4.5" />
</>);

/** A toolbar button (`styles.toolbar`); also used by TiltSeriesViewer. */
export function ToolButton({ title, active, onClick, children, hidden }: {
  title: string;
  active?: boolean;
  onClick: () => void;
  children: ReactNode;
  hidden?: boolean;
}) {
  if (hidden) return null;
  return (
    <button type="button" title={title} className={active ? styles.active : undefined} onClick={onClick}>
      {children}
    </button>
  );
}

/** The response of a density request: VolumeDensity or {density}. */
const unwrapDensity = (r: any): VolumeDensity | null => (r && r.density ? r.density : r?.data ? r : null);

/** Colors of the overlays, in order (the validated categorical palette, dark
 * steps for the dark scene; blue last, it is close to the volume's #b2b2ff). */
export const OVERLAY_COLORS = ["#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9", "#e66767", "#3987e5"];

/** The overlays decoded (prepareDensity), each one with its status: loaded
 * with the DataLoader when `active` (the 3D volume tab is built). */
function useDensityGrids(given: (VolumeDensity | DensitySource)[], active: boolean):
    { density: VolumeDensity | null; status: string | null }[] {
  const loader = useDataLoader();
  const [state, setState] = useState<{ density: VolumeDensity | null; status: string | null }[]>([]);
  useEffect(() => {
    if (!active || !given.length) {
      setState([]);
      return undefined;
    }
    let live = true;
    setState(given.map(() => ({ density: null, status: "Loading the map…" })));
    const set = (i: number, v: { density: VolumeDensity | null; status: string | null }) =>
      live && setState((cur) => cur.map((c, j) => (j === i ? v : c)));
    given.forEach((g, i) => {
      const p = isDensitySource(g) ? loader.load<unknown>(g.path, g.payload).then(unwrapDensity) : Promise.resolve(g);
      p.then((d) => {
        if (!d?.data) return set(i, { density: null, status: "The map has no density." });
        return prepareDensity(d).then(() => set(i, { density: d, status: null }));
      }).catch((e) => set(i, { density: null, status: `Could not load the map: ${String(e?.message ?? e)}` }));
    });
    return () => { live = false; };
  }, [given, active, loader]);
  return state;
}

/** A density grid, inline or loaded, decoded; or why it is not (`what`:
 * "the mask", "the volume"). */
function useDensityGrid(given: VolumeDensity | DensitySource | null, what: string): { density: VolumeDensity | null; status: string | null } {
  const source = given && isDensitySource(given) ? given : null;
  const loaded = useLoad<unknown>(source?.path, source?.payload);
  const d = !given ? null : !source ? given as VolumeDensity : loaded.status === "ready" ? unwrapDensity(loaded.data) : null;
  const [ready, setReady] = useState<{ d: VolumeDensity } | { error: string } | null>(null);
  useEffect(() => {
    if (!d) return undefined;
    let live = true;
    prepareDensity(d).then(() => live && setReady({ d }), (e) => live && setReady({ error: String(e?.message ?? e) }));
    return () => { live = false; };
  }, [d]);
  if (!given) return { density: null, status: null };
  if (ready && "d" in ready && ready.d === d) return { density: d, status: null };
  if (ready && "error" in ready) return { density: null, status: `Could not read ${what}: ${ready.error}` };
  if (source && loaded.status === "error") return { density: null, status: `Could not load ${what}: ${loaded.error.message}` };
  if (source && loaded.status === "ready" && !d) return { density: null, status: `${what[0].toUpperCase()}${what.slice(1)} has no density.` };
  return { density: null, status: `Loading ${what}…` };
}

const VolumeViewer = forwardRef<VolumeViewerHandle, VolumeViewerProps>(function VolumeViewer(props, ref) {
  const { data, source } = props;
  const loaded = useLoad<unknown>(data ? null : source?.path, source?.payload);
  const parsed = useMemo(
    () => (data ? volumeDataFromPane(data) : loaded.status === "ready" ? volumeDataFromPane(loaded.data) : null),
    [data, loaded],
  );
  // Without slice images the Slices tab draws them from the density: it is
  // loaded once here and the 3D volume tab uses the same grid
  const shared = parsed && !parsed.axes && isDensitySource(parsed.density) ? parsed.density : null;
  const maxVoxels = props.defaults?.iso?.maxVoxels;
  const sharedLoad = useLoad<unknown>(
    shared?.path, shared ? { ...shared.payload, ...(maxVoxels ? { maxVoxels } : {}) } : undefined);
  const loadedVolume = useMemo(() => {
    if (!parsed || !shared) return parsed;
    const d = sharedLoad.status === "ready" ? unwrapDensity(sharedLoad.data) : null;
    return d ? { ...parsed, density: d } : null;
  }, [parsed, shared, sharedLoad]);
  // A density that draws the slices is decoded before the viewer shows
  const gridDensity = loadedVolume && !loadedVolume.axes && !isDensitySource(loadedVolume.density)
    ? loadedVolume.density ?? null : null;
  const [decoded, setDecoded] = useState<{ d: VolumeDensity; debug: DensityDebug } | { error: string } | null>(null);
  useEffect(() => {
    if (!gridDensity) return undefined;
    let live = true;
    const requestMs = shared && sharedLoad.status === "ready" ? sharedLoad.ms : undefined;
    prepareDensity(gridDensity).then(
      (decodeMs) => live && setDecoded({
        d: gridDensity,
        debug: { from: shared ? "request" : "inline", requestMs, decodeMs, density: gridDensity },
      }),
      (e) => live && setDecoded({ error: String(e?.message ?? e) }),
    );
    return () => { live = false; };
    // sharedLoad only matters with gridDensity
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gridDensity]);
  const ready = decoded && "d" in decoded && decoded.d === gridDensity ? decoded : null;
  const volume = gridDensity && !ready ? null : loadedVolume;

  if (!volume) {
    let msg = "No volume to show.";
    if (decoded && "error" in decoded) {
      msg = `Could not read the volume: ${decoded.error}`;
    } else if (gridDensity) {
      msg = "Reading the volume…";
    } else if (shared) {
      msg = sharedLoad.status === "error" ? sharedLoad.error.message : "Loading the volume…";
    } else if (!data && source) {
      if (loaded.status === "error") msg = loaded.error.message;
      else if (loaded.status !== "ready") msg = "Loading…";
      else msg = "The response has no X, Y and Z slices nor a density of a volume.";
    } else if (data) {
      msg = "The volume needs dimensions and slices along X, Y and Z (or a density).";
    }
    return <div className={styles.msg}>{msg}</div>;
  }
  return <VolumeViewerCore {...props} ref={ref} volume={volume} densityDebug={ready?.debug} />;
});

export default VolumeViewer;

const VolumeViewerCore = forwardRef<VolumeViewerHandle, VolumeViewerProps & {
  volume: VolumeData;
  /** Timing of a density loaded and decoded before the viewer showed. */
  densityDebug?: DensityDebug;
}>(
  function VolumeViewerCore(props, ref) {
    const { volume, info, onSelect } = props;
    const [X, Y, Z] = volume.dimensions;
    const dim = useMemo<Vec3>(() => ({ x: X, y: Y, z: Z }), [X, Y, Z]);
    const size = useMemo(() => sectionSize(dim), [dim]);
    // The density grid draws the slices when the host sends no images
    const gridSlices = !volume.axes && volume.density && !isDensitySource(volume.density) ? volume.density : null;
    const keys = useMemo(
      () => (volume.axes ? sliceKeys(volume.axes) : densitySliceKeys(gridSlices!, volume.dimensions)),
      [volume.axes, gridSlices, volume.dimensions],
    );
    const vs = useMemo(() => normVoxel(volume.voxelSize), [volume.voxelSize]);
    const tabsCfg = {
      slices: true, view3d: true, ...props.tabs,
      volume3d: Boolean(volume.density) && props.tabs?.volume3d !== false,
    };
    const toolsCfg = {
      select: true as boolean | "always", ruler: true, pan: true, particles: "auto" as boolean | "auto",
      volume: true, invert: true, lines: true, crosshair: true, denoise: true, box: true, background: true,
      help: true,
      slab: Boolean(props.everySlice), contrast: true,
      ...props.tools,
      // Only for a host that keeps the drawing
      contour: Boolean(props.onDrawing),
      border: Boolean(props.onDrawing),
      move: Boolean(props.onDrawing),
      // ... or the picks
      pick: Boolean(props.onPicks),
    };
    if (!toolsCfg.crosshair) toolsCfg.lines = false;
    const defaults = props.defaults ?? {};
    const dParts = defaults.particles ?? {};
    const viewSize = props.viewSize ?? 520;
    const fillHeight = props.height === "fill";

    const P0 = volume.coordinates ?? null;
    const hostSets = props.coordinateSets;
    const P = useMemo(() => (P0 && hostSets && hostSets.set.length === P0.x.length
      ? { ...P0, set: hostSets.set, sets: hostSets.sets, recompute: undefined } : P0), [P0, hostSets]);
    const nPart = P ? Math.min(P.x.length, P.y.length, P.z.length) : 0;
    const hasParticles = nPart > 0 && toolsCfg.particles !== false;
    const particles = hasParticles ? P : null;
    const hasTemplate = Boolean(hasParticles && P?.template?.faces?.length && vs?.x);
    const allowed = MODES.filter((t) => toolsCfg[t]);
    // Select is the tool, with no button to leave it
    const selectAlways = toolsCfg.select === "always";

    /* ---------- state ---------- */
    const [pos, setPosState] = useState<Vec3>(() => ({
      x: keys.x[Math.floor(keys.x.length / 2)] ?? 0,
      y: keys.y[Math.floor(keys.y.length / 2)] ?? 0,
      z: keys.z[Math.floor(keys.z.length / 2)] ?? 0,
    }));
    const [mode, setMode] = useState<Mode>(() => {
      const t = props.initialTool === undefined ? "select" : props.initialTool;
      return t && allowed.includes(t) ? t : null;
    });
    const [sel, setSel] = useState(-1);
    const [partsOn, setPartsOn] = useState(hasParticles && dParts.show !== false);
    const [hideLines, setHideLines] = useState(false);
    // One contrast for all the tabs (3D volume: the dark density)
    const [inverted, setInverted] = useState(Boolean(defaults.inverted ?? defaults.iso?.below));
    const [volOn, setVolOn] = useState(false);
    // Dots, spheres or the template (only with one)
    const [drawAs, setDrawAs] = useState<ParticleDraw>(() => {
      const d = dParts.drawAs ?? (dParts.template ? "template" : "dots");
      return d === "template" && !hasTemplate ? "dots" : d;
    });
    // The template's radius (its farthest vertex) in voxels, else 8
    const [sphereRadius, setSphereRadius] = useState(() => {
      if (dParts.sphereRadius && dParts.sphereRadius > 0) return dParts.sphereRadius;
      const v = hasTemplate ? P!.template!.vertices : [];
      let r2 = 0;
      for (let i = 0; i + 2 < v.length; i += 3) r2 = Math.max(r2, v[i] ** 2 + v[i + 1] ** 2 + v[i + 2] ** 2);
      return r2 && vs?.x ? Math.max(1, Math.round(Math.sqrt(r2) / vs.x)) : 8;
    });
    // Particles: only those near the sections/planes (± tolerance) or all, per
    // tab: near the sections in Slices, all in 3D planes by default
    const [nearSlices, setNearSlices] = useState(dParts.nearSlices ?? true);
    const [near3d, setNear3d] = useState(dParts.near3d ?? false);
    const [tolerance, setTolerance] = useState(dParts.tolerance ?? props.particleTolerance ?? 10);
    const [templateLevel, setTemplateLevel] = useState<number | null>(
      () => volume.coordinates?.template?.density?.level ?? null);
    // One color for the dots and the template, in both tabs
    const [particleColor, setParticleColor] = useState(dParts.color ?? "#ffa500");
    const [panelOpen, setPanelOpen] = useState(false);
    const panelRef = useRef<HTMLDivElement>(null);
    const [active, setActive] = useState<Axis[]>(() => {
      const p = (defaults.planes ?? []).filter((a) => AXES.includes(a)).slice(0, 2);
      return p.length ? p : ["z", "y"];
    });
    const [volOpacity, setVolOpacity] = useState(VOL_OPACITY);
    // 3D planes volume: the darkest (or brightest) share of the voxels
    const [volShare, setVolShare] = useState(VOL_SHARE);
    const [volDark, setVolDark] = useState(defaults.iso?.below ?? false);
    // ... only near the shown planes (± voxels), as the particles
    const [volNear, setVolNear] = useState(true);
    const [volTolerance, setVolTolerance] = useState(VOL_TOLERANCE);
    // Its density grid (when the host sends one), loaded once it is shown
    const [volWanted, setVolWanted] = useState(false);
    useEffect(() => { if (volOn) setVolWanted(true); }, [volOn]);
    const hasVolDensity = Boolean(volume.density);
    const volGrid = useDensityGrid(volWanted && volume.density ? volume.density : null, "the volume");
    const [rulers, setRulers] = useState<Record<Axis, Ruler | null>>({ x: null, y: null, z: null });
    const shownTabs = (["slices", "view3d", "volume3d"] as VolumeViewerTab[]).filter((t) => tabsCfg[t]);
    const [tab, setTab] = useState<VolumeViewerTab>(() =>
      props.initialTab && tabsCfg[props.initialTab] ? props.initialTab : shownTabs[0] ?? "slices");
    // The section images in colors (colorScale): an SVG filter of this viewer
    const colorScale = props.colorScale ?? null;
    const colorTable = useMemo(() => colorTables(colorScale?.colors), [colorScale?.colors]);
    const colorFilterId = `vv-colors-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
    // Expanded over the whole browser window (not the Fullscreen API)
    const [full, setFull] = useState(false);
    // Its container is (e.g. the pane of a table in full screen): the
    // viewer takes all the room it is given there, with no size cap
    const roomy = useContext(ViewerExpandedContext);
    const [built3d, setBuilt3d] = useState(tab === "view3d");
    const [builtIso, setBuiltIso] = useState(tab === "volume3d");
    // Timing of the density (debug line)
    const showDebug = props.debug ?? DEBUG_TIMING;
    const [debug, setDebug] = useState<DensityDebug | null>(props.densityDebug ?? null);
    const onDebug = useCallback((info: DensityDebug) => setDebug((cur) => ({ ...cur, ...info })), []);
    const [isoPan, setIsoPan] = useState(false);
    // Mask over the 3D volume and the slices, and its panel
    const maskCfg = tabsCfg.volume3d || tabsCfg.slices ? props.mask ?? null : null;
    const angpix = vs?.x ?? null;
    const [maskOpts, setMaskOpts] = useState<MaskOptions>(() => {
      const isoColor = (defaults.iso?.color ?? "#b2b2ff").toLowerCase();
      let diameterPx = Math.min(X, Y, Z) * 0.8;
      if (maskCfg?.type === "sphere") {
        if (maskCfg.diameterPx && maskCfg.diameterPx > 0) diameterPx = maskCfg.diameterPx;
        else if (maskCfg.diameter && maskCfg.diameter > 0 && angpix) diameterPx = maskCfg.diameter / angpix;
      }
      return {
        show: maskCfg?.show !== false,
        color: maskCfg?.color ?? (isoColor === MASK_COLOR ? MASK_COLOR_ALT : MASK_COLOR),
        opacity: maskCfg?.opacity ?? MASK_OPACITY,
        diameterPx,
      };
    });
    // A map mask is loaded once, for both tabs
    const maskMap = useDensityGrid(maskCfg?.type === "map" ? maskCfg.density : null, "the mask");
    const [maskOpen, setMaskOpen] = useState(false);
    const maskPanelRef = useRef<HTMLDivElement>(null);
    const isoMask = useMemo<IsoMaskInput | null>(() => {
      if (!maskCfg) return null;
      if (maskCfg.type === "map") {
        return maskMap.density ? { type: "map", density: maskMap.density, threshold: maskCfg.threshold } : null;
      }
      const c = maskCfg.center ?? {};
      return {
        type: "sphere",
        center: { x: c.x ?? X / 2, y: c.y ?? Y / 2, z: c.z ?? Z / 2 },
        diameter: maskOpts.diameterPx,
      };
      // the config is compared by its fields
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [maskCfg?.type, maskMap.density, maskCfg?.type === "map" ? maskCfg.threshold : null,
        maskCfg?.type === "sphere" ? maskCfg.center?.x : null, maskCfg?.type === "sphere" ? maskCfg.center?.y : null,
        maskCfg?.type === "sphere" ? maskCfg.center?.z : null, maskOpts.diameterPx, X, Y, Z]);
    const maskStyle = useMemo(
      () => ({ show: maskOpts.show, color: maskOpts.color, opacity: maskOpts.opacity }),
      [maskOpts.show, maskOpts.color, maskOpts.opacity],
    );
    // The same mask over the slices; a map's threshold is in its grid units
    const sliceMask = useMemo<SliceMask | null>(() => {
      if (!isoMask || !maskOpts.show) return null;
      const style = { color: maskOpts.color, opacity: maskOpts.opacity };
      if (isoMask.type === "sphere") return { ...isoMask, ...style };
      const d = isoMask.density as VolumeDensity;
      const [v0, v1] = d.valueRange;
      const level = ((maskThreshold(d, isoMask.threshold) - v0) / (v1 - v0 || 1)) * 255;
      return { type: "map", density: d, level, ...style };
    }, [isoMask, maskOpts.show, maskOpts.color, maskOpts.opacity]);
    // The options for the host (e.g. a wizard that sets the diameter)
    const onMaskChangeRef = useRef(props.onMaskChange);
    onMaskChangeRef.current = props.onMaskChange;
    useEffect(() => {
      if (!maskCfg) return;
      onMaskChangeRef.current?.({
        ...maskOpts,
        type: maskCfg.type,
        diameter: angpix ? maskOpts.diameterPx * angpix : null,
      });
    }, [maskOpts, maskCfg?.type, angpix]); // eslint-disable-line react-hooks/exhaustive-deps
    // Overlays of the 3D volume and the maps panel
    const overlaysCfg = tabsCfg.volume3d ? props.overlays ?? null : null;
    const overlayGiven = useMemo(() => (overlaysCfg ?? []).map((o) => o.density), [overlaysCfg]);
    // The map of the Slices (0: the volume, k: overlay k - 1); the overlays
    // are loaded for it too once another one is chosen
    const [sliceMap, setSliceMap] = useState(0);
    const [sliceMapsWanted, setSliceMapsWanted] = useState(false);
    useEffect(() => setSliceMap(0), [overlaysCfg]);
    const overlayMaps = useDensityGrids(overlayGiven, builtIso || sliceMapsWanted);
    const [overlayOpts, setOverlayOpts] = useState<OverlayOptions[]>([]);
    useEffect(() => {
      // Tiled at first (overlaysLayout): the first TILE_MAX maps are shown
      let room = props.overlaysLayout === "tile" ? TILE_MAX - 1 : Infinity;
      setOverlayOpts((overlaysCfg ?? []).map((o, i) => ({
        show: o.show !== false && room-- > 0,
        color: o.color ?? OVERLAY_COLORS[i % OVERLAY_COLORS.length],
        opacity: o.opacity ?? 1,
        threshold: o.threshold ?? null,
      })));
      // (the first layout is only read with the config)
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [overlaysCfg]);
    const [showMain, setShowMain] = useState(true);
    // The color of the volume's surface (its swatch in the Slices maps panel)
    const [mainColor, setMainColor] = useState<string | null>(null);
    const [mapsLayout, setMapsLayout] = useState<IsoLayout>(props.overlaysLayout ?? "overlay");
    const [overlaysOpen, setOverlaysOpen] = useState(false);
    const overlaysPanelRef = useRef<HTMLDivElement>(null);
    // The overlays drawn (the loaded ones) and the index of each in the config
    const { isoOverlays, isoOverlayIndex } = useMemo(() => {
      const list: IsoOverlayInput[] = [], index: number[] = [];
      overlayMaps.forEach((m, i) => {
        const o = overlayOpts[i];
        if (!m.density || !o) return;
        list.push({ density: m.density, show: o.show, color: o.color, opacity: o.opacity,
                    threshold: o.threshold,
                    label: overlaysCfg?.[i]?.label ?? `Map ${i + 1}` });
        index.push(i);
      });
      return { isoOverlays: list, isoOverlayIndex: index };
    }, [overlayMaps, overlayOpts, overlaysCfg]);
    // The thresholds they take (estimated or their own), by config index
    const [overlayThr, setOverlayThr] = useState<{ t: Record<number, number>; below: boolean }>({ t: {}, below: false });
    const onOverlayThresholds = useCallback((thresholds: number[], below: boolean) => {
      const t: Record<number, number> = {};
      thresholds.forEach((v, k) => { t[isoOverlayIndex[k]] = v; });
      setOverlayThr({ t, below });
    }, [isoOverlayIndex]);
    // Tiled: at most TILE_MAX maps shown (the volume counts)
    const tiled = mapsLayout === "tile";
    const shownMaps = (showMain ? 1 : 0) + overlayOpts.filter((o) => o.show).length;
    const setOverlay = (i: number, patch: Partial<OverlayOptions>) => {
      if (patch.show && tiled && !overlayOpts[i]?.show && shownMaps >= TILE_MAX) return;
      setOverlayOpts((cur) => cur.map((o, j) => (j === i ? { ...o, ...patch } : o)));
    };
    const onShowMain = (show: boolean) => {
      if (show && tiled && !showMain && shownMaps >= TILE_MAX) return;
      setShowMain(show);
    };
    // Tiling: the first TILE_MAX shown maps stay, the others are hidden
    const onMapsLayout = (layout: IsoLayout) => {
      setMapsLayout(layout);
      if (layout !== "tile") return;
      setOverlayOpts((cur) => {
        let n = showMain ? 1 : 0;
        return cur.map((o) => {
          if (!o.show) return o;
          n += 1;
          return n <= TILE_MAX ? o : { ...o, show: false };
        });
      });
    };
    // A map without its own threshold yet takes the one it got (estimated
    // from its histogram, see autoThreshold), then keeps it
    useEffect(() => {
      // (not those of the other tail, while the contrast is being inverted)
      if (overlayThr.below !== inverted) return;
      setOverlayOpts((cur) => {
        let changed = false;
        const next = cur.map((o, i) => {
          const t = overlayThr.t[i];
          if (o.threshold !== null || t === undefined) return o;
          changed = true;
          return { ...o, threshold: t };
        });
        return changed ? next : cur;
      });
    }, [overlayThr, inverted]);
    // Inverting the contrast moves the thresholds to the other tail: they
    // are estimated again there (then each map keeps its own)
    const invertedRef = useRef(inverted);
    useEffect(() => {
      if (invertedRef.current === inverted) return;
      invertedRef.current = inverted;
      setOverlayOpts((cur) => cur.map((o) => ({ ...o, threshold: null })));
    }, [inverted]);

    // Coloring of the 3D volume by a resolution map: loaded when first on
    const resCfg = tabsCfg.volume3d || tabsCfg.slices ? props.resolution ?? null : null;
    const [resOn, setResOn] = useState(Boolean(resCfg?.show));
    const [resWanted, setResWanted] = useState(Boolean(resCfg?.show));
    const resMap = useDensityGrid(resCfg && resWanted ? resCfg.density : null, "the resolution map");
    // The values of the map (its resolutions: without the values <= 0 nor
    // the fill outside the mask, see resolutionValidLevels)
    const resStats = useMemo<ResolutionStats | null>(() => {
      if (!resMap.density) return null;
      const v = densityValues(resMap.density);
      const full = mapValueRange(resMap.density, v, 0, 0);
      const high = mapValueRange(resMap.density, v, 0, RESOLUTION_HIGH_TAIL);
      return full && high ? { min: full[0], max: full[1], p95: high[1] } : null;
    }, [resMap.density]);
    // Max of the color scale, chosen in the panel; by default the value
    // below the highest RESOLUTION_HIGH_TAIL (the worst values, at the mask
    // edge, would squash the colors of the others). Above it: gray
    const [resMax, setResMax] = useState<number | null>(null);
    // One range for the 3D volume and the slices, that never changes with
    // the threshold: the given one, else the map's minimum to the max
    const resRange: [number, number] | null = resCfg?.range
      ?? (resStats ? [resStats.min, resMax ?? resStats.p95] : null);
    const isoColorBy = useMemo<ColorByInput | null>(
      () => (resCfg && resOn && resMap.density && resRange
        ? { density: resMap.density, range: resRange, title: resCfg.title, unit: resCfg.unit }
        : null),
      // the config and range are compared by their values
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [resOn, resMap.density, resRange?.[0], resRange?.[1], resCfg?.title, resCfg?.unit]);
    const sliceColorBy = useMemo<SliceColorBy | null>(
      () => (resOn && resMap.density && resRange
        ? { density: resMap.density, range: resRange, opacity: RESOLUTION_SLICE_OPACITY }
        : null),
      // the range is compared by value
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [resOn, resMap.density, resRange?.[0], resRange?.[1]]);
    const sliceKey = resCfg && sliceColorBy && (
      <ColorKey inline range={sliceColorBy.range}
                title={resCfg.title ?? "Local resolution (Å)"} unit={resCfg.unit ?? "Å"} />
    );
    // While the resolution map loads (or if it failed): in the output bar
    const resStatus = resCfg && resWanted ? resMap.status : null;
    const resLoading = Boolean(resStatus && !resStatus.startsWith("Could not") && !resStatus.startsWith("The "));
    // The resolution button opens its panel (the first time it also turns
    // the coloring on, so one click shows it); its checkbox turns it on/off
    const [resOpen, setResOpen] = useState(false);
    const resPanelRef = useRef<HTMLDivElement>(null);
    const resolutionButton = (forTab: VolumeViewerTab) => resCfg && (
      <span className={styles.panelAnchor} data-res-button>
        <ToolButton
          title={`Local resolution: show, max of the color scale${resCfg.label ? ` (${resCfg.label})` : ""}`}
          active={resOpen || resOn}
          onClick={() => {
            if (!resWanted) {
              setResWanted(true);
              setResOn(true);
            }
            setResOpen((v) => !v);
          }}>
          <Rainbow size={16} />
        </ToolButton>
        {resOpen && tab === forTab && (
          <div ref={resPanelRef}>
            <ResolutionPanel
              show={resOn}
              onShow={(v) => { setResWanted(true); setResOn(v); }}
              label={resCfg.label}
              unit={resCfg.unit ?? "Å"}
              stats={resCfg.range ? null : resStats}
              status={resStatus}
              maxValue={resRange?.[1] ?? null}
              onMaxValue={setResMax}
            />
          </div>
        )}
      </span>
    );
    const isoRef = useRef<IsoSurfaceHandle>(null);
    const history = useRef<HistoryEntry[]>([]);
    const slicesRef = useRef<VolumeSlicesHandle>(null);
    const rootRef = useRef<HTMLDivElement>(null);
    const posRef = useRef(pos);
    posRef.current = pos;
    const onSelectRef = useRef(onSelect);
    onSelectRef.current = onSelect;

    const setPos = useCallback((p: Partial<Vec3>, fromUser: boolean) => {
      const next = { ...posRef.current, ...p };
      posRef.current = next;
      setPosState(next);
      if (fromUser) onSelectRef.current?.({ ...next });
    }, []);
    // The position holds exact voxels; sections show the nearest slice
    const selectParticle = useCallback((i: number) => {
      if (!P) return;
      setSel(i);
      setPos({ x: clampVox(dim, "x", P.x[i]), y: clampVox(dim, "y", P.y[i]), z: clampVox(dim, "z", P.z[i]) }, true);
    }, [P, dim, setPos]);
    const setTool = useCallback((t: Mode) => {
      setMode((m) => (t && allowed.includes(t) && t !== m ? t : selectAlways ? "select" : null));
      // allowed only changes with the config
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [allowed.join(), selectAlways]);

    // A position from outside (the host, another viewer of a linked grid,
    // the one this viewer had with another volume) is kept in the volume
    const inVolume = useCallback((p: Partial<Vec3>): Partial<Vec3> => {
      const q: Partial<Vec3> = {};
      for (const a of AXES) {
        const v = p[a];
        if (typeof v === "number" && Number.isFinite(v)) q[a] = Math.max(0, Math.min(dim[a] - 1, v));
      }
      return q;
    }, [dim]);
    // Another volume in the same viewer (e.g. the next row of a table):
    // the position stays, inside the new one
    useEffect(() => {
      const q = inVolume(posRef.current);
      if (AXES.some((a) => q[a] !== posRef.current[a])) setPos(q, false);
    }, [inVolume, setPos]);

    useImperativeHandle(ref, () => ({
      getPosition: () => ({ ...posRef.current }),
      setPosition: (p) => setPos(inVolume(p), false),
      setTool,
      setZoomWindow: (win) => slicesRef.current?.setZoomWindow(win),
    }), [setPos, setTool, inVolume]);

    // Iterations of the map (a Relion class at every iteration of its job):
    // played in the 3D volume (the other maps are loaded in the background,
    // IsoSurfaceView preload); chosen in the Slices (sliceIter, below)
    const iterSrc = volume.iterations ?? null;
    const iterLoad = useLoad<any>(iterSrc ? iterSrc.path : null, iterSrc?.payload);
    const iters: MapIterations | null = useMemo(() => {
      const r = iterLoad.status === "ready" ? iterLoad.data : null;
      const it = r && "iterations" in r ? r.iterations : r;
      return it && Array.isArray(it.items) && it.items.length > 1 ? it : null;
    }, [iterLoad]);
    const [iterIdx, setIterIdx] = useState<number | null>(null);
    const [iterLoaded, setIterLoaded] = useState<boolean[]>([]);
    // Maps that could not be loaded (the playback does not wait for them)
    const [iterFailed, setIterFailed] = useState<boolean[]>([]);
    const [playing, setPlaying] = useState(false);
    const [iterFps, setIterFps] = useState(2);
    // The play bar and charts of the iterations (3D volume): the toolbar's
    // charts button, off at first
    const [iterCharts, setIterCharts] = useState(false);
    useEffect(() => {
      setIterIdx(iters ? iters.current : null);
      setIterLoaded(iters ? iters.items.map((_, i) => i === iters.current) : []);
      setIterFailed(iters ? iters.items.map(() => false) : []);
      setPlaying(false);
    }, [iters]);
    const isoDensity: VolumeDensity | DensitySource | null = iters && iterIdx !== null && iterIdx !== iters.current
      ? iters.items[iterIdx].density : volume.density ?? null;
    const iterPreload = useMemo(
      () => (iters ? iters.items.map((it, i) => (i === iters.current ? null : it.density)) : undefined), [iters]);
    const onIterPreloaded = useCallback((i: number, ok: boolean) => {
      const set = ok ? setIterLoaded : setIterFailed;
      set((cur) => (cur[i] ? cur : cur.map((v, j) => v || j === i)));
    }, []);
    // Every map is loaded and decoded (or failed): the playback only starts
    // then, so no iteration waits for its request and the speed is even
    const iterReady = iterLoaded.length > 0 && iterLoaded.every((v, i) => v || iterFailed[i]);
    // Playback: the next iteration once the shown one is drawn, 1/fps after
    // the last change (the time to draw it is part of the period)
    const [isoShown, setIsoShown] = useState<VolumeDensity | DensitySource | null>(null);
    const iterStepAt = useRef(0);
    useEffect(() => {
      if (!playing || !iterReady || !iters || iterIdx === null || isoShown !== isoDensity) return undefined;
      const wait = Math.max(0, iterStepAt.current + 1000 / iterFps - performance.now());
      const timer = window.setTimeout(() => {
        iterStepAt.current = performance.now();
        setIterIdx((i) => ((i ?? 0) + 1) % iters.items.length);
      }, wait);
      return () => window.clearTimeout(timer);
    }, [playing, iterReady, iters, iterIdx, isoShown, isoDensity, iterFps]);
    // The first step a whole period after Play (or after the maps come)
    useEffect(() => {
      if (playing && iterReady) iterStepAt.current = performance.now();
    }, [playing, iterReady]);

    // The Slices of a map have their own iteration (a select, no playback:
    // the 3D volume playing does not change them), drawn from its grid once
    // it is loaded (with the detail the 3D volume asks first, so the request
    // is shared); the pane's map until then
    const [sliceIter, setSliceIter] = useState<number | null>(null);
    useEffect(() => setSliceIter(iters ? iters.current : null), [iters]);
    const iterGridSrc = useMemo<DensitySource | null>(() => {
      const d = gridSlices && iters && sliceIter !== null && sliceIter !== iters.current
        ? iters.items[sliceIter].density : null;
      return d ? { path: d.path, payload: { ...d.payload, maxVoxels: defaults.iso?.maxVoxels ?? DETAILS[1][0] } } : null;
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [gridSlices, iters, sliceIter]);
    const iterGrid = useDensityGrid(iterGridSrc, "the iteration");
    // Another map of the All row (an overlay on the same grid), else the
    // iteration chosen, else the pane's map
    const sliceOverlay = sliceMap > 0 ? overlayMaps[sliceMap - 1] ?? null : null;
    const overlayGrid = sliceOverlay?.density && gridSlices
      && sliceOverlay.density.shape.join() === gridSlices.shape.join() ? sliceOverlay.density : null;
    const sliceMapStatus = sliceMap === 0 ? null
      : overlayGrid ? null
      : sliceOverlay?.density ? "This map is on another grid: its slices can not be shown."
      : sliceOverlay?.status ?? "Loading the map…";
    const sliceGrid = overlayGrid || (iterGridSrc && iterGrid.density) || gridSlices;

    /* ---------- images (decoded once, shared by both tabs) ---------- */
    const loader = useDataLoader();

    /* ---------- particle sets ---------- */
    // Several sets in the coordinates (e.g. kept / duplicates): the set of
    // each particle, its colors and which are shown. The host can recompute
    // the sets at another value (distance): the particles stay the same.
    const [sets, setSets] = useState(() => coordinateSets(P));
    const [setShown, setSetShown] = useState<boolean[]>(() => (P?.sets ?? []).map((s) => !s.hidden));
    const [setColors, setSetColors] = useState<string[]>(() => (P?.sets ?? []).map((s) => s.color));
    const recompute = sets ? P?.recompute ?? null : null;
    const recomputeIn = useMemo(() => recomputeInputs(recompute), [recompute]);
    // The values of the current sets, by input id
    const [setsValues, setSetsValues] = useState<Record<string, number>>(
      () => Object.fromEntries(recomputeIn.map((i) => [i.id, i.value])));
    const [setsStatus, setSetsStatus] = useState<{ text: string; loading: boolean } | null>(null);
    const setsRequest = useRef(0);
    // Other coordinates (e.g. another tomogram of the table, in the same
    // viewer): their sets and values, during this render, so the previous
    // ones are never drawn over them; the user's colors and shown flags are
    // kept for the same sets, and a recompute still running is dropped
    const [setsOf, setSetsOf] = useState(P);
    if (setsOf !== P) {
      setSetsOf(P);
      const next = coordinateSets(P);
      setSets(next);
      const same = (cur: unknown[]) => next != null && cur.length === next.sets.length;
      setSetShown((cur) => (same(cur) ? cur : (P?.sets ?? []).map((s) => !s.hidden)));
      setSetColors((cur) => (same(cur) ? cur : (P?.sets ?? []).map((s) => s.color)));
      setSetsValues(Object.fromEntries(recomputeInputs(next ? P?.recompute : null).map((i) => [i.id, i.value])));
      setSetsStatus(null);
      setsRequest.current += 1;
    }
    const setTableValues = useContext(TableValuesContext);
    const recomputeSets = useCallback((values: Record<string, number>) => {
      if (!recompute) return;
      const id = ++setsRequest.current;
      setSetsStatus({ text: "Recomputing…", loading: true });
      loader.load<any>(recompute.source.path, { ...recompute.source.payload, ...values })
        .then((r) => {
          if (id !== setsRequest.current) return;
          const c = r && typeof r === "object" && "coordinates" in r ? r.coordinates : r;
          const next = c && Array.isArray(c.set) && Array.isArray(c.sets) && c.set.length === nPart
            ? { set: c.set as number[], sets: c.sets as CoordinateSet[] } : null;
          if (!next) throw new Error("the sets do not match the particles");
          setSets(next);
          setSetsValues(values);
          // The table of the pane (if any) follows the values
          void setTableValues?.(values);
          // Keep the user's colors and visibility of the sets that remain
          setSetShown((cur) => next.sets.map((s, i) => !s.hidden && (cur[i] ?? true)));
          setSetColors((cur) => next.sets.map((s, i) => cur[i] ?? s.color));
          setSetsStatus(null);
        })
        .catch((e) => {
          if (id === setsRequest.current) setSetsStatus({ text: `Could not recompute the sets: ${e?.message ?? e}`, loading: false });
        });
    }, [loader, recompute, nPart, setTableValues]);
    const setCounts = useMemo(() => {
      if (!sets) return [];
      const n = sets.sets.map(() => 0);
      for (const k of sets.set) if (k >= 0 && k < n.length) n[k] += 1;
      return n;
    }, [sets]);
    // What VolumeSlices and the 3D scene draw: null for a single set
    const particleSet = sets ? sets.set : null;
    const shownSets = sets ? sets.sets.map((s, i) => !s.hidden && (setShown[i] ?? true)) : null;
    const colorSets = sets ? sets.sets.map((s, i) => setColors[i] ?? s.color) : null;
    // The margin of the box of an input (e.g. the distance to the edges), in
    // the color of its set, while the set is shown
    const marginIn = recomputeIn.find((i) => i.margin);
    const marginSet = marginIn?.set && sets ? sets.sets.findIndex((s) => s.id === marginIn.set) : -1;
    const marginA = marginIn ? setsValues[marginIn.id] ?? 0 : 0;
    const marginColor = marginSet >= 0 ? colorSets?.[marginSet] ?? null : "#ff3b30";
    const marginOn = marginA > 0 && (marginSet < 0 || Boolean(shownSets?.[marginSet]));
    const boxMargin = useMemo<BoxMargin | null>(() => {
      // In voxels: none without a voxel size
      const size = vs?.x ?? vs?.y ?? vs?.z;
      if (!marginOn || !marginColor || !size) return null;
      const v = (a: Axis) => marginA / (vs?.[a] ?? size);
      return { vox: { x: v("x"), y: v("y"), z: v("z") }, color: marginColor, opacity: BOX_MARGIN_OPACITY };
    }, [marginOn, marginA, marginColor, vs]);
    // A new cache with new slices (another iteration), not cleared after
    // the render: the sections redraw (an effect of VolumeSlices) before
    const images = useMemo(() => ({ current: new Map<string, SliceImage>() }), [volume.axes, sliceGrid]);
    const getImage = useCallback((a: Axis, key: number) => images.current.get(`${a}:${key}`) ?? null, [images]);
    const loadImage = useCallback((a: Axis, key: number): Promise<SliceImage> => {
      if (sliceGrid) {
        const img = densitySlice(sliceGrid, a, key);
        images.current.set(`${a}:${key}`, img);
        return Promise.resolve(img);
      }
      const src = volume.axes?.[a][String(key)];
      if (!src) return Promise.reject(new Error(`No ${a} slice ${key}`));
      return loader.image(src).then((img) => {
        images.current.set(`${a}:${key}`, img);
        return img;
      });
    }, [loader, volume.axes, sliceGrid, images]);

    // Full-resolution crops of the sections (when the host sends their
    // request), with the contrast of their slice image
    const cropSrc = volume.crop ?? null;
    const loadCrop = useMemo(() => {
      if (!cropSrc) return null;
      // The contrast of a slice without an image: between those of the
      // two with one around it, so it does not jump along the slices
      const levels = (r: CropRequest) => {
        const k = keys[r.axis], lv = volume.levels?.[r.axis];
        if (!lv) return null;
        if (!k.length) return lv[String(r.index)] ?? null;
        const i = nearest(k, r.index), j = k[i] === r.index ? i : k[i] < r.index ? i + 1 : i - 1;
        const a = lv[String(k[i])] ?? null, b = j >= 0 && j < k.length ? lv[String(k[j])] ?? null : null;
        if (!a || !b || j === i) return a;
        const t = (r.index - k[i]) / (k[j] - k[i]);
        return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
      };
      return (r: CropRequest): Promise<VolumeCrop> => loader.load<any>(cropSrc.path, {
        ...cropSrc.payload, ...r, levels: levels(r),
      }).then((res) => {
        const c = res?.crop ?? res;
        // No image: the host skipped it (e.g. too slow to read), the slice
        // image stays
        if (!c?.image) throw new Error(c?.skipped || "The crop has no image");
        return loader.image(c.image).then((image) => ({ image, x0: c.x0, y0: c.y0, w: c.w, h: c.h, binning: c.binning || 1 }));
      });
    }, [cropSrc, loader, volume.levels, keys]);
    // The value of the voxel under the cross (when the host sends its
    // request: e.g. the score, in a score map), once the position settles
    const valueSrc = volume.value ?? null;
    const [voxel, setVoxel] = useState<{ key: string; value: number | null } | null>(null);
    const voxelKey = `${pos.x},${pos.y},${pos.z}`;
    useEffect(() => {
      if (!valueSrc) return undefined;
      let alive = true;
      const [x, y, z] = voxelKey.split(",").map(Number);
      const t = window.setTimeout(() => {
        loader.load<any>(valueSrc.path, { ...valueSrc.payload, x, y, z })
          .then((res) => (res?.voxel ?? res)?.value)
          .catch(() => null)
          .then((v) => { if (alive) setVoxel({ key: voxelKey, value: typeof v === "number" ? v : null }); });
      }, ZOOM_SETTLE_MS);
      return () => { alive = false; window.clearTimeout(t); };
    }, [valueSrc, loader, voxelKey]);
    // Denoise: Gaussian low-pass of the sections (Slices and 3D planes)
    const [filterOn, setFilterOn] = useState(Boolean(defaults.denoise?.on));
    const [filterSigma, setFilterSigma] = useState(defaults.denoise?.sigma || FILTER_SIGMA);
    const shownSigma = filterOn ? filterSigma : 0;
    // Slices: the slab (the host's crops), and the contrast of the images
    const hasSlab = Boolean(toolsCfg.slab && cropSrc);
    const [slab, setSlab] = useState(() => Math.max(1, Math.min(SLAB_MAX, Math.round(defaults.slab ?? 1))));
    const [contrast, setContrast] = useState(1);
    const [brightness, setBrightness] = useState(1);
    // Display panel (eye button): box outline and background of the 3D tabs
    const [background, setBackground] = useState<SceneBackground>("black");
    const [showBox, setShowBox] = useState(true);
    const [displayOpen, setDisplayOpen] = useState(false);
    const displayRef = useRef<HTMLDivElement>(null);

    /* ---------- undo, invert, lines ---------- */
    const pushHistory = useCallback((e: HistoryEntry) => history.current.push(e), []);
    const toggleInvert = (isUndo: boolean) => {
      if (!isUndo) history.current.push({ type: "invert" });
      setInverted((v) => !v);
    };
    const toggleLines = () => {
      history.current.push({ type: "lines" });
      setHideLines((v) => !v);
    };
    /* Every ruler, contrast and drawing change is one step; each click goes back
       one step. With nothing left to undo it only deactivates the tool. */
    const clean = () => {
      const h = history.current.pop();
      if (!h) {
        setMode(null);
        slicesRef.current?.clearPending();
      } else if (h.type === "ruler") {
        setRulers((r) => ({ ...r, [h.a]: h.prev }));
        slicesRef.current?.clearPending();
      } else if (h.type === "invert") {
        toggleInvert(true);
      } else if (h.type === "lines") {
        setHideLines((v) => !v);
      } else if (h.type === "drawing") {
        slicesRef.current?.clearPending();
        props.onDrawing?.(h.prev ?? { contours: [], borders: [] });
      } else if (h.type === "picks") {
        slicesRef.current?.clearPending();
        ownPicks.current = true;
        props.onPicks?.(h.prev, -1);
      }
    };
    /* ---------- picks ---------- */
    const picks = props.picks ?? null;
    const pickRadius = props.pickDiameter && props.pickDiameter > 0 ? props.pickDiameter / 2 : PICK_RADIUS;
    const pickColors = useMemo(() => props.pickSets?.map((c) => c.color) ?? null, [props.pickSets]);
    // Each change of the picks is an undo step. Picks changed by the host
    // (e.g. one removed in its list) are not: the steps before them would
    // bring back picks that are no longer the host's, so they are dropped
    const ownPicks = useRef(false);
    const onPicks = props.onPicks ? (next: VolumePick[], selected: number) => {
      history.current.push({ type: "picks", prev: picks ?? [] });
      ownPicks.current = true;
      props.onPicks!(next, selected);
    } : undefined;
    useEffect(() => {
      if (ownPicks.current) ownPicks.current = false;
      else history.current = history.current.filter((h) => h.type !== "picks");
    }, [picks]);
    // With the pick tool (not while typing in a field): Delete (or
    // Backspace) removes the selected pick, the up and down arrows go one Z
    // slice up or down (ten with shift)
    const picksRef = useRef({ picks, selected: props.selectedPick ?? -1, onPicks });
    picksRef.current = { picks, selected: props.selectedPick ?? -1, onPicks };
    const pickKeys = mode === "pick" && Boolean(props.onPicks) && tab === "slices";
    useEffect(() => {
      if (!pickKeys) return undefined;
      const onKey = (e: KeyboardEvent) => {
        const step = e.key === "ArrowUp" ? 1 : e.key === "ArrowDown" ? -1 : 0;
        if (!step && e.key !== "Delete" && e.key !== "Backspace") return;
        if (e.ctrlKey || e.metaKey || e.altKey) return;
        const t = e.target as HTMLElement | null;
        if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)
                  || t.closest?.('[role="combobox"], [role="listbox"], [role="textbox"], [role="menu"]'))) return;
        if (step) {
          e.preventDefault();
          const z = clampVox(dim, "z", posRef.current.z + step * (e.shiftKey ? 10 : 1));
          if (z !== posRef.current.z) setPos({ z }, true);
          return;
        }
        const { picks: all, selected, onPicks: emit } = picksRef.current;
        if (!all || !emit || selected < 0 || selected >= all.length) return;
        e.preventDefault();
        emit(all.filter((_p, i) => i !== selected), -1);
      };
      document.addEventListener("keydown", onKey);
      return () => document.removeEventListener("keydown", onKey);
    }, [pickKeys, dim, setPos]);
    // The help of the Slices (the mouse)
    const [helpOpen, setHelpOpen] = useState(false);
    const helpRef = useRef<HTMLDivElement>(null);
    useEffect(() => {
      if (!helpOpen) return undefined;
      const onDown = (e: MouseEvent) => {
        const t = e.target as Node;
        if (helpRef.current?.contains(t)) return;
        if ((t as Element).closest?.("[data-help-button]")) return;
        setHelpOpen(false);
      };
      const onKey = (e: KeyboardEvent) => {
        if (e.key !== "Escape") return;
        e.stopPropagation();
        e.preventDefault();
        setHelpOpen(false);
      };
      document.addEventListener("mousedown", onDown);
      document.addEventListener("keydown", onKey, true);
      return () => {
        document.removeEventListener("mousedown", onDown);
        document.removeEventListener("keydown", onKey, true);
      };
    }, [helpOpen]);
    // Voxels per pixel of the slice images of an axis (the contrast of
    // the crops follows them)
    const thumbBinning = useCallback((a: Axis) => {
      const k = keys[a], img = k.length ? getImage(a, k[nearest(k, posRef.current[a])]) : null;
      return img ? Math.round((size[a][0] / imageSize(img)[0]) * 100) / 100 : 1;
    }, [keys, getImage, size]);
    // Each change of the drawing is an undo step
    // The slice of the contour edited last (where the Contours tool goes
    // back), and the section slice of the border line edited last
    const lastContourZ = useRef<number | null>(null);
    const lastBorder = useRef<{ axis: "x" | "y"; index: number } | null>(null);
    const onDrawing = props.onDrawing ? (d: SliceDrawing) => {
      history.current.push({ type: "drawing", prev: props.drawing ?? null });
      const before = new Map((props.drawing?.contours ?? []).map((c) => [c.z, c.points]));
      const edited = d.contours.find((c) => before.get(c.z) !== c.points);
      if (edited) lastContourZ.current = edited.z;
      const lines = new Set((props.drawing?.borders ?? []).map((b) => b.points));
      const line = d.borders.find((b) => !lines.has(b.points));
      if (line) lastBorder.current = { axis: line.axis, index: line.index };
      props.onDrawing!(d);
    } : undefined;
    // The contours are edited on their own Z slices: the tools go there
    const contourZs = useMemo(() => contourSlices(props.drawing), [props.drawing]);
    const zKey = keys.z.length ? keys.z[nearest(keys.z, pos.z)] : Math.round(pos.z);
    const goToZ = useCallback((z: number) => setPos({ z }, true), [setPos]);
    const yKey = keys.y.length ? keys.y[nearest(keys.y, pos.y)] : Math.round(pos.y);
    const xKey = keys.x.length ? keys.x[nearest(keys.x, pos.x)] : Math.round(pos.x);
    const borders = props.drawing?.borders;
    /** A tool of the drawing box. What is drawn is edited on its own slice,
     * where its points are: the Contours tool, on a Z slice without a
     * contour, goes to the one edited last (else the nearest); the Lamella
     * borders tool, when neither the Y nor the X slice has a border line,
     * goes to the slice of the line edited last (else the nearest). Also
     * when clicked again while it is the tool; on such a slice, clicking it
     * again leaves the tool. */
    const drawTool = useCallback((t: Mode) => {
      if (t === "contour" && contourZs.length && !contourZs.includes(zKey)) {
        const last = lastContourZ.current;
        goToZ(last != null && contourZs.includes(last) ? last
          : contourZs.reduce((b, z) => (Math.abs(z - zKey) < Math.abs(b - zKey) ? z : b)));
        if (mode !== "contour") setTool(t);
        return;
      }
      const here = (b: { axis: "x" | "y"; index: number }) => b.index === (b.axis === "y" ? yKey : xKey);
      if (t === "border" && borders?.length && !borders.some(here)) {
        const last = lastBorder.current;
        const away = (b: { axis: "x" | "y"; index: number }) => Math.abs(b.index - (b.axis === "y" ? yKey : xKey));
        const to = last && borders.some((b) => b.axis === last.axis && b.index === last.index) ? last
          : borders.reduce((n, b) => (away(b) < away(n) ? b : n));
        setPos({ [to.axis]: to.index }, true);
        if (mode !== "border") setTool(t);
        return;
      }
      setTool(t);
    }, [mode, contourZs, zKey, yKey, xKey, borders, goToZ, setPos, setTool]);

    /* ---------- size ---------- */
    // room: the height the viewer may take (its content box): the container
    // without its padding ("fill"), the window below the viewer, or the
    // whole window when expanded
    const [box, setBox] = useState({ width: 800, room: 700 });
    const measure = useCallback(() => {
      const el = rootRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const parent = el.parentElement;
      let room: number;
      if (full) room = window.innerHeight - FULL_PADDING;
      else if (fillHeight && parent?.clientHeight) {
        const cs = getComputedStyle(parent);
        room = parent.clientHeight - (parseFloat(cs.paddingTop) || 0) - (parseFloat(cs.paddingBottom) || 0);
      } else if (fillHeight) room = rect.height;
      else room = window.innerHeight - Math.min(Math.max(rect.top, 0), window.innerHeight / 2);
      const width = full ? window.innerWidth - 32 : el.clientWidth || window.innerWidth;
      setBox((b) => (b.width === width && b.room === room ? b : { width, room }));
    }, [full, fillHeight]);
    useLayoutEffect(() => {
      measure();
      const el = rootRef.current;
      const ro = new ResizeObserver(() => measure());
      if (el) ro.observe(el);
      if (fillHeight && el?.parentElement) ro.observe(el.parentElement);
      window.addEventListener("resize", measure);
      return () => {
        ro.disconnect();
        window.removeEventListener("resize", measure);
      };
    }, [measure, fillHeight]);

    // The height of everything shown in a tab but its sections or scene
    // (info, tabs, toolbar, sliders, output bar...), measured below, so they
    // take the rest of the room and nothing scrolls. Expanded, there is no
    // zoom cap: they take all the window
    const [extra, setExtra] = useState<Record<VolumeViewerTab, number>>({ slices: 240, view3d: 220, volume3d: 220 });
    // The last measured values of extra, per tab (see the measure below)
    const extraSeen = useRef<Record<VolumeViewerTab, { e: number; t: number }[]>>({ slices: [], view3d: [], volume3d: [] });
    const avail = (t: VolumeViewerTab) => Math.max(40, box.room - extra[t] - 4);
    // The corner of the Slices (right of the Y slider and the Y section)
    // holds the zoom view, of the picks or of the select tool (only with
    // the host's crops): its room is kept also while another tool is the
    // active one, so the sections do not change size with the tool
    const zoomCorner = !props.onDrawing && (Boolean(props.onPicks) || (Boolean(loadCrop) && Boolean(toolsCfg.select)));
    // The height of the row of the Y slider (measured, see below)
    const [sliderRow, setSliderRow] = useState(32);
    // What the smallest zoom view needs of the row of the Y section
    const zoomNeed = zoomCorner ? Math.max(0, ZOOM_MIN + ZOOM_HEAD - sliderRow - GRID_GAP[0]) : 0;
    // Screen px per voxel of the sections
    const scale = useMemo(() => {
      const availW = Math.max(60, box.width - 40);
      const cap = full || roomy ? Infinity : viewSize / Math.max(X, Y);
      // The Y and Z sections, or the Z section under the smallest zoom view
      // when the Y section (as high as the volume is thick) is lower than it.
      // In a very short container the sections keep a usable size (the
      // viewer scrolls there; expand it for more)
      const room = avail("slices");
      const byHeight = Math.max(Math.min(room / (Y + Z), (room - zoomNeed) / Y), MIN_SECTION / Math.max(X, Y));
      // The Z and X sections side by side, or the Z section and the zoom view
      const byWidth = Math.min((availW - GRID_GAP[1]) / (X + Z),
                               zoomCorner ? (availW - GRID_GAP[1] - ZOOM_MIN) / X : Infinity);
      return Math.max(0.05, Math.min(cap, byHeight, byWidth));
      // avail reads box and extra
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [box, full, roomy, viewSize, X, Y, Z, extra.slices, zoomNeed, zoomCorner]);
    // 3D planes: the scene and its controls beside it. As expanded, the
    // scene takes all the room (no height cap, up to 1.4 times as wide as
    // high), as the Slices do
    const size3d = useMemo(() => {
      const h = Math.max(120, avail("view3d"));
      const w = Math.min(h * 1.4, Math.max(240, box.width - 200));
      return [Math.round(w), Math.round(h)] as [number, number];
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [box, extra.view3d]);
    // 3D volume: a wider panel beside the scene, as high as it (it scrolls
    // when longer); with no room for it there, the panel goes below, as wide
    // as the scene and in two columns, and the scene takes the height the
    // panel does not need (isoPanelNeed, measured by the panel), so nothing
    // scrolls. As expanded, the scene takes all the room (no height cap, up
    // to 1.4 times as wide as high), as the Slices do.
    // [width, height, panel max height, panel width (below only)]
    const [isoPanelNeed, setIsoPanelNeed] = useState(260);
    // The iterations bar under the scene (in its column): the scene is that
    // much lower, the panel beside it keeps the whole height
    const [iterBarH, setIterBarH] = useState(0);
    const iterBarObs = useRef<ResizeObserver | null>(null);
    const iterBarRef = useCallback((el: HTMLDivElement | null) => {
      iterBarObs.current?.disconnect();
      iterBarObs.current = null;
      if (!el) {
        setIterBarH(0);
        return;
      }
      const fit = () => setIterBarH((cur) => (Math.abs(cur - el.offsetHeight) > 1 ? el.offsetHeight : cur));
      fit();
      iterBarObs.current = new ResizeObserver(fit);
      iterBarObs.current.observe(el);
    }, []);
    const sizeIso = useMemo<[number, number, number, number | undefined]>(() => {
      const room = avail("volume3d");
      const h = Math.max(120, room - iterBarH);
      // Beside: the scene takes the width the panel (250 + padding and
      // scrollbar gutter, the gap: 290) leaves
      const sideW = Math.min(h * 1.4, box.width - 290);
      // Below: as wide as it can, the panel under it in two columns.
      const w = Math.round(Math.max(200, Math.min(box.width - 24, h * 1.2)));
      // 14: the gap of .wrap3d between the scene and the panel. Rounded
      // down, so the panel gets at least the height it needs: a pixel less
      // and it would scroll
      const sh = Math.floor(Math.max(120, Math.min(w, room - iterBarH - isoPanelNeed - 14)));
      // The panel goes below only when the scene is larger so (its shorter
      // side, the map fits it): a short and narrow cell (e.g. the 2 x 2 grid
      // of the classes of an iteration) keeps it beside, scrolling inside
      if (box.width - 290 >= 320 || (box.width - 290 >= 160 && Math.min(sideW, h) >= Math.min(w, sh))) {
        return [Math.round(sideW), Math.round(h), Math.round(Math.max(h, room)), undefined];
      }
      // .isoCols is a border box: the panel is as wide as the scene
      return [w, sh, Math.max(120, Math.floor(room - sh - iterBarH - 14)), w];
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [box, extra.volume3d, isoPanelNeed, iterBarH]);
    // The last heights the panel needed (it reports it after each render)
    const isoPanelSeen = useRef<{ e: number; t: number }[]>([]);
    const onIsoPanelHeight = useCallback((ph: number) => {
      if (!skipFlip(isoPanelSeen.current, ph)) setIsoPanelNeed(ph);
    }, []);

    // Measured after each render of the shown tab: from the top of the first
    // element to the bottom of the output bar, but the sections (the Z
    // section and the row of the Y section, which is as high as it or as
    // the corner needs) or the 3D box; it does not change with their size
    useLayoutEffect(() => {
      const el = rootRef.current;
      if (!el?.firstElementChild || !el.lastElementChild) return;
      const content = el.lastElementChild.getBoundingClientRect().bottom
        - el.firstElementChild.getBoundingClientRect().top;
      const rows = tab === "slices" ? slicesRef.current?.rows() ?? null : null;
      if (rows && Math.abs(rows.slider - sliderRow) > 1) setSliderRow(rows.slider);
      const main = tab === "slices" ? Y * scale + Math.max(Z * scale, rows?.y ?? 0)
        : (tab === "view3d" ? view3dBox : isoBox).current?.offsetHeight ?? 0;
      if (!content || !main) return;
      const e = Math.ceil(content - main);
      if (Math.abs(extra[tab] - e) <= 1 || skipFlip(extraSeen.current[tab], e)) return;
      setExtra((cur) => ({ ...cur, [tab]: e }));
    });

    /* ---------- expand to the browser window ---------- */
    useEffect(() => {
      if (!full && !panelOpen && !maskOpen && !resOpen && !overlaysOpen && !displayOpen) return undefined;
      // Captured: Esc closes the particles, mask, display or resolution panel, then collapses the
      // viewer, and does not reach a dialog around it
      const onKey = (e: KeyboardEvent) => {
        if (e.key !== "Escape") return;
        e.stopPropagation();
        e.preventDefault();
        if (panelOpen) setPanelOpen(false);
        else if (maskOpen) setMaskOpen(false);
        else if (overlaysOpen) setOverlaysOpen(false);
        else if (displayOpen) setDisplayOpen(false);
        else if (resOpen) setResOpen(false);
        else setFull(false);
      };
      document.addEventListener("keydown", onKey, true);
      return () => document.removeEventListener("keydown", onKey, true);
    }, [full, panelOpen, maskOpen, resOpen, overlaysOpen, displayOpen]);

    /* ---------- particles panel ---------- */
    // A click outside the panel (and its button) closes it
    useEffect(() => {
      if (!panelOpen) return undefined;
      const onDown = (e: MouseEvent) => {
        const t = e.target as Node;
        if (panelRef.current?.contains(t)) return;
        if ((t as Element).closest?.("[data-particles-button]")) return;
        setPanelOpen(false);
      };
      document.addEventListener("mousedown", onDown);
      return () => document.removeEventListener("mousedown", onDown);
    }, [panelOpen]);
    // The same for the mask panel
    useEffect(() => {
      if (!maskOpen) return undefined;
      const onDown = (e: MouseEvent) => {
        const t = e.target as Node;
        if (maskPanelRef.current?.contains(t)) return;
        if ((t as Element).closest?.("[data-mask-button]")) return;
        setMaskOpen(false);
      };
      document.addEventListener("mousedown", onDown);
      return () => document.removeEventListener("mousedown", onDown);
    }, [maskOpen]);
    // ... and for the maps panel
    useEffect(() => {
      if (!overlaysOpen) return undefined;
      const onDown = (e: MouseEvent) => {
        const t = e.target as Node;
        if (overlaysPanelRef.current?.contains(t)) return;
        if ((t as Element).closest?.("[data-overlays-button]")) return;
        setOverlaysOpen(false);
      };
      document.addEventListener("mousedown", onDown);
      return () => document.removeEventListener("mousedown", onDown);
    }, [overlaysOpen]);
    // ... and for the display panel
    useEffect(() => {
      if (!displayOpen) return undefined;
      const onDown = (e: MouseEvent) => {
        const t = e.target as Node;
        if (displayRef.current?.contains(t)) return;
        if ((t as Element).closest?.("[data-display-button]")) return;
        setDisplayOpen(false);
      };
      document.addEventListener("mousedown", onDown);
      return () => document.removeEventListener("mousedown", onDown);
    }, [displayOpen]);
    // The same for the resolution panel
    useEffect(() => {
      if (!resOpen) return undefined;
      const onDown = (e: MouseEvent) => {
        const t = e.target as Node;
        if (resPanelRef.current?.contains(t)) return;
        if ((t as Element).closest?.("[data-res-button]")) return;
        setResOpen(false);
      };
      document.addEventListener("mousedown", onDown);
      return () => document.removeEventListener("mousedown", onDown);
    }, [resOpen]);
    const setParticleOptions = (o: Partial<ParticleOptions>) => {
      if (o.partsOn !== undefined) setPartsOn(o.partsOn);
      if (o.nearOnly !== undefined) (tab === "view3d" ? setNear3d : setNearSlices)(o.nearOnly);
      if (o.tolerance !== undefined) setTolerance(o.tolerance);
      if (o.drawAs !== undefined) setDrawAs(o.drawAs);
      if (o.sphereRadius !== undefined) setSphereRadius(o.sphereRadius);
      if (o.templateLevel !== undefined) setTemplateLevel(o.templateLevel);
      if (o.color !== undefined) setParticleColor(o.color);
    };
    const toggleFull = () => setFull((v) => !v);

    /* ---------- readout ---------- */
    // One thing at a time, depending on the active tool
    let readout: ReactNode;
    // The shown mask's name (e.g. the mask file), after the position
    const maskNote = maskCfg?.label && maskOpts.show
      ? <> &nbsp;·&nbsp; <b>Mask</b> {maskCfg.label}</> : null;
    // The value under the cross (e.g. the score of a score map), after the position
    const valueNote = valueSrc && voxel && voxel.key === voxelKey && voxel.value != null
      ? <> &nbsp;·&nbsp; <b>{valueSrc.label || "Value"}</b> {Number(voxel.value.toPrecision(4))}</> : null;
    // The mask drawing tools: what is drawn, and the hints (smaller, on one line)
    const hint = (text: string) => <span className={styles.outHint}>{text}</span>;
    if (mode === "contour" && props.onDrawing) {
      readout = <><b>Contours</b> {props.drawing?.contours.length ?? 0} · {hint(
        "Z: click points, click the first to close · drag a point · right-click removes it")}</>;
    } else if (mode === "border" && props.onDrawing) {
      const n = (side: string) => props.drawing?.borders.filter((b) => b.side === side).length ?? 0;
      readout = <><b>Borders</b> lower {n("low")}, upper {n("high")} · {hint(
        "Y / X: click the start and the end · drag an end · right-click removes a line")}</>;
    } else if (mode === "move" && props.onDrawing) {
      readout = <><b>Move</b> · {hint("drag on any slice to move all the contours and borders")}</>;
    } else if (mode === "pick" && props.onPicks) {
      const s = props.selectedPick ?? -1, pk = s >= 0 ? picks?.[s] : null;
      readout = <><b>Picks</b> {picks?.length ?? 0}{pk ? <> · <b>{s + 1}</b> ({pk.x}, {pk.y}, {pk.z})</> : null} · {hint(
        "click: pick · drag a pick: move it · right-click or Delete: remove · wheel: zoom · drag off the picks: move the view · ? for more")}</>;
    } else if (mode === "ruler") {
      const meas = AXES.filter((a) => rulers[a]).map((a) => rulerLength(vs, a, rulers[a]!));
      readout = meas.length ? <><b>Length</b> {meas[meas.length - 1]}</> : "Ruler: click two points to measure";
    } else if (sel >= 0 && P) {
      const setLabel = sets ? sets.sets[sets.set[sel]]?.label : null;
      readout = <><b>Particle {sel + 1}/{nPart}</b> ({P.x[sel]}, {P.y[sel]}, {P.z[sel]}){setLabel ? <> · {setLabel}</> : null}{valueNote}</>;
    } else if (mode === "select") {
      readout = <><b>X</b> {pos.x} <b>Y</b> {pos.y} <b>Z</b> {pos.z} &nbsp;·&nbsp; {scaleText(vs)}{valueNote}{maskNote}</>;
    } else {
      readout = <>{scaleText(vs)}{maskNote}</>;
    }

    /* ---------- toolbars ---------- */
    // All the particle options are in one panel, opened from the toolbar
    const particlesButton = (is3d: boolean) => hasParticles && (
      <span className={styles.panelAnchor} data-particles-button>
        <ToolButton title="Particles: show, filter, select, draw as dots or template"
                    active={panelOpen || partsOn} onClick={() => setPanelOpen((v) => !v)}>
          {ICON_PARTICLES}
        </ToolButton>
        {/* One panel, in the toolbar of the visible tab */}
        {panelOpen && is3d === (tab === "view3d") && (
          <div ref={panelRef}>
            <ParticlesPanel
              count={nPart}
              partsOn={partsOn}
              nearOnly={is3d ? near3d : nearSlices}
              tolerance={tolerance}
              drawAs={drawAs}
              sphereRadius={sphereRadius}
              maxRadius={Math.max(20, Math.round(Math.min(X, Y, Z) / 4), sphereRadius)}
              hasAngles={Boolean(P?.angles?.length)}
              angpix={vs?.x ?? null}
              templateLevel={templateLevel}
              color={particleColor}
              hasSets={Boolean(sets)}
              hasTemplate={hasTemplate}
              hasDensity={Boolean(P?.template?.density)}
              is3d={is3d}
              onChange={setParticleOptions}
            />
          </div>
        )}
      </span>
    );
    // The denoise options (Slices of tomograms, 3D planes), in the Display panel
    const denoiseFields = toolsCfg.denoise && (
      <DenoiseFields on={filterOn} sigma={filterSigma} angpix={vs?.x ?? null}
                     onChange={(o) => {
                       if (o.on !== undefined) setFilterOn(o.on);
                       if (o.sigma !== undefined) setFilterSigma(o.sigma);
                     }} />
    );
    // The slab and the contrast of the Slices, in its Display panel
    const slabFields = hasSlab && (
      <SlabFields slab={slab} angpix={vs?.z ?? vs?.x ?? null} onChange={setSlab} />
    );
    const contrastFields = toolsCfg.contrast && (
      <ContrastFields contrast={contrast} brightness={brightness}
                      onChange={(o) => {
                        if (o.contrast !== undefined) setContrast(o.contrast);
                        if (o.brightness !== undefined) setBrightness(o.brightness);
                      }} />
    );
    // The display options of a tab (eye button): contrast, the slice lines
    // (lines) or the box outline and background (scene: the three.js tabs),
    // then the tab's own sections; no button when the config leaves none
    const displayButton = (forTab: VolumeViewerTab, opts: {
      title: string; note?: string; lines?: boolean; scene?: boolean; sections?: ReactNode[];
    }) => {
      const showInvert = Boolean(toolsCfg.invert);
      const showLinesOpt = Boolean(opts.lines && toolsCfg.lines);
      const showBoxOpt = Boolean(opts.scene && toolsCfg.box);
      const showBgOpt = Boolean(opts.scene && toolsCfg.background);
      const sections = (opts.sections ?? []).filter(Boolean);
      if (!showInvert && !showLinesOpt && !showBoxOpt && !showBgOpt && !sections.length) return null;
      return (
        <span className={styles.panelAnchor} data-display-button>
          <ToolButton title={opts.title} active={displayOpen}
                      onClick={() => setDisplayOpen((v) => !v)}>
            <Eye size={16} />
          </ToolButton>
          {displayOpen && tab === forTab && (
            <div ref={displayRef}>
              <DisplayPanel inverted={showInvert ? inverted : undefined}
                            showLines={showLinesOpt ? !hideLines : undefined}
                            showBox={showBoxOpt ? showBox : undefined}
                            background={showBgOpt ? background : undefined}
                            note={showInvert ? opts.note : undefined}
                            onChange={(o) => {
                              if (o.inverted !== undefined && o.inverted !== inverted) toggleInvert(false);
                              if (o.showLines !== undefined && o.showLines === hideLines) toggleLines();
                              if (o.showBox !== undefined) setShowBox(o.showBox);
                              if (o.background !== undefined) setBackground(o.background);
                            }}>
                {sections.map((sec, i) => <div key={i} className={styles.panelSection}>{sec}</div>)}
              </DisplayPanel>
            </div>
          )}
        </span>
      );
    };
    // The mask options, in the toolbar of the visible tab
    const maskButton = (forTab: VolumeViewerTab) => maskCfg && (
      <span className={styles.panelAnchor} data-mask-button>
        <ToolButton title="Mask: show, color, opacity" active={maskOpen || maskOpts.show}
                    onClick={() => setMaskOpen((v) => !v)}>
          {ICON_MASK}
        </ToolButton>
        {maskOpen && tab === forTab && (
          <div ref={maskPanelRef}>
            <MaskPanel
              {...maskOpts}
              kind={maskCfg.type}
              label={maskCfg.label}
              angpix={angpix}
              maxPx={Math.max(X, Y, Z) * 1.5}
              status={maskCfg.type === "map" ? maskMap.status : null}
              onChange={(patch) => setMaskOpts((o) => ({ ...o, ...patch }))}
            />
          </div>
        )}
      </span>
    );
    // The display of the maps (volume and overlays) of the 3D volume, in its
    // toolbar: over each other or tiled
    const overlaysButton = overlaysCfg && overlaysCfg.length > 0 && (
      <span className={styles.panelAnchor} data-overlays-button>
        <ToolButton title="Maps: display them over each other or side by side (tile)" active={overlaysOpen}
                    onClick={() => setOverlaysOpen((v) => !v)}>
          <Layers size={16} />
        </ToolButton>
        {overlaysOpen && tab === "volume3d" && (
          <div ref={overlaysPanelRef}>
            <OverlaysPanel layout={mapsLayout} onLayout={onMapsLayout} />
          </div>
        )}
      </span>
    );
    // The maps in the side panel of the 3D volume, each one with its threshold
    const isoMaps = overlaysCfg && overlaysCfg.length > 0 ? {
      mainLabel: props.overlaysMainLabel ?? "Volume",
      mainDescription: props.overlaysMainDescription,
      items: overlaysCfg.map((o, i): MapItem => {
        const opts = overlayOpts[i] ?? { show: true, color: OVERLAY_COLORS[0], opacity: 1, threshold: null };
        return {
          label: o.label ?? `Map ${i + 1}`,
          description: o.description,
          show: opts.show,
          color: opts.color,
          opacity: opts.opacity,
          density: overlayMaps[i]?.density ?? null,
          status: overlayMaps[i]?.status ?? null,
          current: overlayThr.t[i] ?? null,
        };
      }),
      onShowMain,
      onChange: setOverlay,
      maxShown: tiled ? TILE_MAX : undefined,
    } : null;
    // The map of the Slices, one at a time (the same button in its toolbar)
    const sliceMapItems = overlaysCfg && overlaysCfg.length > 0 && gridSlices ? [
      { label: props.overlaysMainLabel ?? "Volume", description: props.overlaysMainDescription,
        color: mainColor ?? defaults.iso?.color ?? "#b2b2ff" },
      ...overlaysCfg.map((o, i) => ({
        label: o.label ?? `Map ${i + 1}`, description: o.description,
        color: overlayOpts[i]?.color ?? OVERLAY_COLORS[i % OVERLAY_COLORS.length],
      })),
    ] : null;
    const sliceMapButton = sliceMapItems && (
      <span className={styles.panelAnchor} data-overlays-button>
        <ToolButton title={`Maps: the one shown in the slices (${sliceMapItems[sliceMap]?.label})`}
                    active={overlaysOpen} onClick={() => setOverlaysOpen((v) => !v)}>
          <Layers size={16} />
        </ToolButton>
        {overlaysOpen && tab === "slices" && (
          <div ref={overlaysPanelRef}>
            <SliceMapPanel items={sliceMapItems} index={sliceMap} status={sliceMapStatus}
                           onIndex={(i) => { if (i > 0) setSliceMapsWanted(true); setSliceMap(i); }} />
          </div>
        )}
      </span>
    );
    const modeButton = (t: Exclude<Mode, null>, title: string, icon: ReactNode) =>
      toolsCfg[t] && !(t === "select" && selectAlways) && <ToolButton title={title} active={mode === t} onClick={() => setTool(t)}>{icon}</ToolButton>;

    // The Move tool of the 3D planes is no tool on the sections
    const sliceMode: Mode = mode === "pan" ? null : mode;
    // The zoom view of the select tool: the position at full resolution
    // (the host's crops), where the drawing box and the picks are not
    const pointZoom = sliceMode === "select" && Boolean(loadCrop) && !props.onDrawing && !props.onPicks;
    // The slices of the zoom view: those of the position itself, also when
    // the sections show the nearest slice with an image (no everySlice). That
    // one can be far from the point clicked (half the gap between two slice
    // images: e.g. beside a gold bead, in its dark halo, and not through
    // it). It is one crop per position, once the position settles
    const [zoomPos, setZoomPos] = useState<Vec3>(pos);
    useEffect(() => {
      const t = window.setTimeout(() => setZoomPos(pos), ZOOM_SETTLE_MS);
      return () => window.clearTimeout(t);
    }, [pos]);
    // How the mouse is used on the sections, with what the host turned on
    const drags = toolsCfg.pick ? "off the picks " : props.onDrawing ? "off the points " : "";
    const sliceHelp = (
      <span className={styles.panelAnchor} data-help-button>
        <ToolButton title={`Help: how to ${toolsCfg.pick ? "pick, " : ""}zoom and move the view`}
                    active={helpOpen} onClick={() => setHelpOpen((v) => !v)}>
          <CircleHelp size={16} />
        </ToolButton>
        {helpOpen && tab === "slices" && (
          <div ref={helpRef} className={`${styles.panel} ${styles.helpPanel}`} role="dialog" aria-label="Help">
            <dl>
              {toolsCfg.pick ? (
                <>
                  <dt>Pick</dt>
                  <dd>Click a particle, on any section.</dd>
                  <dt>Move</dt>
                  <dd>Click a pick to select it, drag it (on Y or X: along Z).</dd>
                  <dt>Remove</dt>
                  <dd>Right-click a pick, or Delete the selected one.</dd>
                  <dt>Zoom view</dt>
                  <dd>Drag a pick, or click where its centre is. Drag elsewhere to move its view.</dd>
                </>
              ) : toolsCfg.select && (
                <>
                  <dt>Select a point</dt>
                  <dd>Click, on any section.</dd>
                  {Boolean(loadCrop) && !props.onDrawing && (
                    <>
                      <dt>Zoom view</dt>
                      <dd>The selected point enlarged. Click to go to a point, drag to move its view.</dd>
                    </>
                  )}
                </>
              )}
              <dt>Zoom</dt>
              <dd>Mouse wheel. Drag {drags}(left or right button) to move the view.</dd>
              <dt>Slices</dt>
              <dd>{toolsCfg.pick ? "Sliders, or ↑ / ↓ along Z (Shift: ten)." : "Sliders."}</dd>
            </dl>
          </div>
        )}
      </span>
    );
    const slicesToolbar = (
      <div className={styles.toolbar}>
        {modeButton("pick", "Pick particles: click to pick, drag to move, right-click to remove (see the help)",
          <MousePointerClick size={16} />)}
        {modeButton("select", loadCrop && !props.onDrawing
          ? "Select a point: moves the sliders there and shows it in the zoom view"
          : "Select a point: moves the sliders there", <Crosshair size={16} />)}
        {modeButton("ruler", "Ruler: click two points to measure", <RulerIcon size={16} />)}
        {displayButton("slices", {
          title: "Display: contrast, slice lines, denoise, slab",
          lines: true,
          // Denoise: only for slice images (tomograms), not for maps
          sections: [contrastFields, volume.axes && denoiseFields, slabFields],
        })}
        {gridSlices && iters && sliceIter !== null && (
          <label className={styles.iterSelect} title="Iteration of the map shown in the Slices">
            <select value={sliceIter} onChange={(e) => setSliceIter(Number(e.target.value))}>
              {iters.items.map((it, i) => <option key={it.file} value={i}>{it.label}</option>)}
            </select>
            {iterGridSrc && !iterGrid.density && <span className={styles.iterLoaded}>{iterGrid.status ?? "Loading…"}</span>}
          </label>
        )}
        {sliceMapButton}
        {particlesButton(false)}
        {maskButton("slices")}
        {resolutionButton("slices")}
        {(toolsCfg.ruler || toolsCfg.invert || toolsCfg.pick || toolsCfg.contour) && (
          <ToolButton title="Clean: undo the last measurement, contrast change, drawing or pick, or deactivate the tool"
                      onClick={clean}>
            <Undo2 size={16} />
          </ToolButton>
        )}
        {toolsCfg.help && sliceHelp}
        {colorTable && colorScale ? (
          <span className={styles.colorScale}
                title={`${colorScale.label ?? "Values"}: the colors of the slices`
                  + (colorScale.low !== undefined && colorScale.high !== undefined
                    ? `, from ${scaleValue(colorScale.low)} (and under) to ${scaleValue(colorScale.high)} (and over)`
                    : "")}>
            {colorScale.label ? <span>{colorScale.label}</span> : null}
            {colorScale.low !== undefined ? <span>{scaleValue(colorScale.low)}</span> : null}
            <span className={styles.colorBar}
                  style={{ backgroundImage: `linear-gradient(to right, ${colorScale.colors.join(", ")})` }} />
            {colorScale.high !== undefined ? <span>{scaleValue(colorScale.high)}</span> : null}
          </span>
        ) : null}
        {props.note ? <span className={styles.toolbarNote} title={props.note}>{props.note}</span> : null}
      </div>
    );
    const view3dToolbar = (
      <div className={styles.toolbar}>
        {modeButton("select", "Select a point: moves the sliders there", <Crosshair size={16} />)}
        <span className={styles.sep} />
        {displayButton("view3d", {
          title: "Display: contrast, box outline, background, volume, denoise",
          scene: true,
          sections: [
            toolsCfg.volume && (
              <label className={styles.panelRow} title="Show the volume around the planes (its densest voxels)">
                <input type="checkbox" checked={volOn} onChange={(e) => setVolOn(e.target.checked)} />
                Show the volume (densest voxels)
              </label>
            ),
            denoiseFields,
          ],
        })}
        {modeButton("pan", "Move the volume: drag it in any direction (or right-drag / shift+drag)", <Move size={16} />)}
        {particlesButton(true)}
        {maskButton("view3d")}
        <ToolButton title="Reset the 3D view" onClick={() => sceneRef.current?.reset()}>
          <RefreshCw size={16} />
        </ToolButton>
      </div>
    );

    /* ---------- 3D ---------- */
    const sceneRef = useRef<VolumeScene3D | null>(null);
    const size3dRef = useRef(size3d);
    size3dRef.current = size3d;
    const sceneHost = useRef<HTMLDivElement>(null);
    const [sceneError, setSceneError] = useState<string | null>(null);
    const sceneState: SceneState = {
      pos, partsOn, drawAs, sphereRadius, volOn, inverted, active, volOpacity, volShare, volDark, volNear, volTolerance,
      filterSigma: shownSigma, mode, nearOnly: near3d, tolerance, templateLevel, particleColor,
      particleSet, setColors: colorSets, setShown: shownSets, margin: boxMargin,
      // The same mask (and Mask button options) as over the Slices
      mask: sliceMask,
      // and the region of the mask drawing tools
      drawing: props.drawing ?? null,
    };
    const sceneStateRef = useRef(sceneState);
    sceneStateRef.current = sceneState;
    const pickRef = useRef({ selectParticle, setPos, setSel });
    pickRef.current = { selectParticle, setPos, setSel };

    useEffect(() => {
      if (tab === "view3d") setBuilt3d(true);
      if (tab === "volume3d") setBuiltIso(true);
    }, [tab]);
    useEffect(() => {
      if (!built3d || !sceneHost.current) return undefined;
      let scene: VolumeScene3D;
      try {
        scene = new VolumeScene3D({
          dim,
          keys,
          particles,
          voxelSize: vs,
          getImage,
          loadImage,
          density: hasVolDensity,
          onPickParticle: (i) => pickRef.current.selectParticle(i),
          onPickPoint: (p) => {
            pickRef.current.setSel(-1);
            pickRef.current.setPos(p, true);
          },
        }, sceneStateRef.current, size3dRef.current[0], size3dRef.current[1]);
      } catch (e) {
        setSceneError("WebGL is not available in this browser.");
        return undefined;
      }
      sceneHost.current.appendChild(scene.canvas);
      sceneRef.current = scene;
      return () => {
        scene.dispose();
        scene.canvas.remove();
        sceneRef.current = null;
      };
    }, [built3d, dim, keys, particles, vs, getImage, loadImage, hasVolDensity]);
    useEffect(() => {
      sceneRef.current?.setState(sceneState);
      // the fields are the dependencies
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [pos, partsOn, drawAs, sphereRadius, volOn, inverted, active, volOpacity, volShare, volDark, volNear, volTolerance, shownSigma,
        mode, near3d, tolerance, templateLevel, particleColor, particleSet, colorSets?.join(), shownSets?.join(),
        boxMargin, sliceMask]);
    useEffect(() => {
      sceneRef.current?.setDensity(volGrid.density);
    }, [volGrid.density, built3d, sceneError]);
    useEffect(() => {
      sceneRef.current?.setBackground(BACKGROUND_COLORS[background]);
      sceneRef.current?.setShowBox(showBox);
    }, [background, showBox, built3d, sceneError, dim, keys, particles, vs, getImage, loadImage, hasVolDensity]);
    useEffect(() => {
      sceneRef.current?.resize(size3d[0], size3d[1]);
    }, [size3d]);

    const togglePlane = (a: Axis) => {
      setActive((cur) => {
        let next = cur.includes(a) ? cur.filter((x) => x !== a) : [...cur, a];
        if (next.length > 2) next = next.slice(next.length - 2);
        return next.length ? next : [a];
      });
    };

    /* The output bar spans exactly the width of the visible pane content */
    const slicesBox = useRef<HTMLDivElement>(null);
    const view3dBox = useRef<HTMLDivElement>(null);
    const isoBox = useRef<HTMLDivElement>(null);
    const [outWidth, setOutWidth] = useState<number | undefined>(undefined);
    useLayoutEffect(() => {
      const el = { slices: slicesBox, view3d: view3dBox, volume3d: isoBox }[tab].current;
      if (!el) return undefined;
      const fit = () => setOutWidth(el.offsetWidth || undefined);
      fit();
      const ro = new ResizeObserver(fit);
      ro.observe(el);
      return () => ro.disconnect();
    }, [tab, sceneError]);

    /* ---------- layout ---------- */
    // The zoom view (of the picks, or of the select tool): as wide as the X
    // section, over it (it fits beside the Y slider and the Y section),
    // within its limits; and the CSS filter of the section images
    const zoomSide = Math.round(Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, Math.floor(Z * scale))));
    const imageFilter = [
      toolsCfg.contrast && contrast !== 1 ? `contrast(${contrast})` : "",
      toolsCfg.contrast && brightness !== 1 ? `brightness(${brightness})` : "",
      inverted ? "invert(1)" : "",
      // The colors last: of the grey values as they are shown
      colorTable ? `url(#${colorFilterId})` : "",
    ].filter(Boolean).join(" ");
    const rootClass = full ? `${styles.root} ${styles.full}` : styles.root;
    const TAB_LABELS: Record<VolumeViewerTab, string> = { slices: "Slices", view3d: "3D planes", volume3d: "3D volume" };
    const tabs = shownTabs.map((t) => [t, TAB_LABELS[t]] as const);

    return (
      <div ref={rootRef} className={rootClass} style={fillHeight && !full ? { height: "100%" } : undefined}
           // Esc is for this viewer first (see the effect above): a container in full screen waits
           {...(full || panelOpen || maskOpen || resOpen || overlaysOpen || displayOpen || helpOpen
             ? { [ESCAPE_OWNER_ATTR]: "" } : {})}>
        {colorTable && (
          // The colors of the section images (the last step of their CSS filter)
          <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden>
            <filter id={colorFilterId} colorInterpolationFilters="sRGB">
              <feComponentTransfer>
                <feFuncR type="table" tableValues={colorTable.r} />
                <feFuncG type="table" tableValues={colorTable.g} />
                <feFuncB type="table" tableValues={colorTable.b} />
              </feComponentTransfer>
            </filter>
          </svg>
        )}
        {info && <p className={styles.info}>{info}</p>}
        <div className={styles.head}>
          {tabs.length > 1 ? (
            <div className={styles.tabs}>
              {tabs.map(([id, label]) => (
                <button key={id} type="button" className={tab === id ? styles.active : undefined}
                        onClick={() => setTab(id)}>
                  {label}
                </button>
              ))}
            </div>
          ) : (
            // One tab: no tabs, in the room they take (viewers side by side
            // are as high with them as without)
            <div className={styles.tabs} style={{ visibility: "hidden" }} aria-hidden>
              <button type="button" tabIndex={-1} disabled>&nbsp;</button>
            </div>
          )}
          <button type="button" className={styles.fullBtn}
                  title={full ? "Back to the page (Esc)" : "Expand to the browser window"}
                  onClick={toggleFull}>
            {full ? <Minimize size={16} /> : <Maximize size={16} />}
          </button>
        </div>
        {sets && hasParticles && (
          <CoordinateSetsBar
            sets={sets.sets}
            counts={setCounts}
            shown={shownSets!}
            colors={colorSets!}
            inputs={recomputeIn}
            values={setsValues}
            status={setsStatus?.text}
            loading={setsStatus?.loading}
            onShown={(i, v) => setSetShown((cur) => { const n = [...cur]; n[i] = v; return n; })}
            onColor={(i, c) => setSetColors((cur) => { const n = [...cur]; n[i] = c; return n; })}
            onValues={recomputeSets}
          />
        )}

        {tabsCfg.slices && (
          <div style={{ display: tab === "slices" ? undefined : "none" }}>
            {slicesToolbar}
            <div ref={slicesBox} className={styles.content}>
            <VolumeSlices
              ref={slicesRef}
              dim={dim}
              keys={keys}
              size={size}
              scale={scale}
              pos={pos}
              sel={sel}
              mode={sliceMode}
              partsOn={partsOn}
              particles={particles}
              tolerance={nearSlices ? tolerance : Infinity}
              hideLines={hideLines || !toolsCfg.crosshair}
              particleColor={particleColor}
              particleSet={particleSet}
              setColors={colorSets}
              setShown={shownSets}
              inverted={inverted}
              colorFilter={colorTable ? `url(#${colorFilterId})` : undefined}
              rulers={rulers}
              mask={sliceMask}
              margin={boxMargin}
              colorBy={sliceColorBy}
              drawing={props.drawing ?? null}
              onDrawing={onDrawing}
              picks={picks}
              onPicks={onPicks}
              pickRadius={pickRadius}
              pickColors={pickColors}
              pickSel={props.selectedPick ?? -1}
              onPickSelect={props.onSelectPick}
              pickTemplate={props.pickTemplate}
              everySlice={Boolean(props.everySlice)}
              slab={hasSlab ? slab : 1}
              linkedZoom={props.linkedZoom ?? true}
              onZoomWindow={props.onZoomWindow}
              wheelZoom={props.wheelZoom ?? true}
              contrast={toolsCfg.contrast ? contrast : 1}
              brightness={toolsCfg.contrast ? brightness : 1}
              corner={props.onDrawing
                ? <><DrawPanel mode={mode} drawing={props.drawing ?? null} onTool={drawTool} />{sliceKey}</>
                : props.onPicks
                  ? <><PickZoom dim={dim} side={zoomSide}
                                pos={pos} picks={picks} selected={props.selectedPick ?? -1}
                                onPicks={mode === "pick" ? onPicks : undefined}
                                onSelect={props.onSelectPick}
                                onPosition={(p) => setPos(p, true)}
                                pickRadius={pickRadius} pickColors={pickColors} pickTemplate={props.pickTemplate}
                                loadCrop={loadCrop} sigma={shownSigma} slab={hasSlab ? slab : 1}
                                thumbBinning={thumbBinning}
                                filter={imageFilter}
                                angpix={vs?.x ?? null} />{sliceKey}</>
                  : pointZoom
                    ? <><PickZoom dim={dim} side={zoomSide} half={zoomSide / (2 * Math.max(ZOOM_VIEW_PX, 2 * scale))}
                                  pos={pos} shown={zoomPos} picks={null} selected={-1}
                                  onPoint={(p) => { setSel(-1); setPos(p, true); }}
                                  particles={partsOn && particles ? {
                                    coords: particles, tolerance: nearSlices ? tolerance : Infinity,
                                    color: particleColor, set: particleSet, setColors: colorSets,
                                    setShown: shownSets, selected: sel, onSelect: selectParticle,
                                  } : null}
                                  pickRadius={pickRadius} pickColors={null}
                                  positionColor={POSITION_COLOR}
                                  loadCrop={loadCrop} sigma={shownSigma} slab={hasSlab ? slab : 1}
                                  thumbBinning={thumbBinning} filter={imageFilter}
                                  angpix={vs?.x ?? null} />{sliceKey}</>
                    : sliceKey}
              voxelSize={vs}
              getImage={getImage}
              loadImage={loadImage}
              loadCrop={loadCrop}
              filterSigma={shownSigma}
              onPosition={(p) => { setSel(-1); setPos(p, true); }}
              onParticle={selectParticle}
              onRuler={(a, r) => setRulers((cur) => ({ ...cur, [a]: r }))}
              pushHistory={pushHistory}
            />
            </div>
          </div>
        )}

        {tabsCfg.view3d && (
          <div style={{ display: tab === "view3d" ? undefined : "none" }}>
            {view3dToolbar}
            {sceneError ? <div className={styles.msg}>{sceneError}</div> : (
              <div ref={view3dBox} className={styles.wrap3d}>
                <div ref={sceneHost} className={styles.canvas3d}>
                  {/* Over the scene while the volume loads (or why it does not show) */}
                  {volOn && volGrid.status && (
                    <div className={styles.volNotice} role="status"
                         data-error={volGrid.status.startsWith("Could") || volGrid.status.includes("no density") || undefined}>
                      {!volGrid.status.startsWith("Could") && <span className={styles.spinner} aria-hidden />}
                      {volGrid.status}
                    </div>
                  )}
                </div>
                <div className={styles.ctrl3d}>
                  <div className={styles.row}
                       title="Drag to rotate in any direction, right-drag or shift+drag to move, wheel to zoom">
                    Up to two planes at a time
                  </div>
                  {AXES.map((a) => (
                    <div key={a} className={styles.row}>
                      <label>
                        <input type="checkbox" checked={active.includes(a)} onChange={() => togglePlane(a)} />{" "}
                        {a.toUpperCase()} plane
                      </label>
                      <input type="range" min={0} max={dim[a] - 1} step={1} value={pos[a]}
                             disabled={!active.includes(a)}
                             onChange={(e) => { setSel(-1); setPos({ [a]: Number(e.target.value) }, true); }} />
                      <div className={styles.lbl} style={{ textAlign: "right" }}>
                        {a.toUpperCase()}: {pos[a]}
                      </div>
                    </div>
                  ))}
                  {volOn && (
                    <>
                      {volGrid.status && <div className={styles.volStatus}>{volGrid.status}</div>}
                      <label className={styles.row}>
                        <span>
                          <input type="checkbox" checked={volDark} onChange={(e) => setVolDark(e.target.checked)} />
                          {" "}Dark density
                        </span>
                      </label>
                      <div className={styles.row}
                           title="Share of the voxels drawn: the darkest (dark density) or the brightest">
                        Volume density: {Math.round(volShare * 100)}%
                        <input type="range" min={1} max={40} value={Math.round(volShare * 100)}
                               onChange={(e) => setVolShare(Number(e.target.value) / 100)} />
                      </div>
                      <div className={styles.row}>
                        Volume opacity
                        <input type="range" min={5} max={100} value={Math.round(volOpacity * 100)}
                               onChange={(e) => setVolOpacity(Number(e.target.value) / 100)} />
                      </div>
                      <div className={styles.row} title="Draw the volume only this close to the shown planes, or all of it">
                        <select value={volNear ? "near" : "all"} onChange={(e) => setVolNear(e.target.value === "near")}>
                          <option value="near">Near the shown planes</option>
                          <option value="all">All the volume</option>
                        </select>
                      </div>
                      {volNear && (
                        <div className={styles.row} style={{ marginTop: 8 }}>
                          Distance: ± {volTolerance} voxels
                          <input type="range" min={1} max={Math.max(50, Math.round(Math.max(dim.x, dim.y, dim.z) / 2))}
                                 step={1} value={volTolerance}
                                 onChange={(e) => setVolTolerance(Number(e.target.value))} />
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            )}
          </div>
        )}

        {tabsCfg.volume3d && (
          <div style={{ display: tab === "volume3d" ? undefined : "none" }}>
            <div className={styles.toolbar}>
              {toolsCfg.pan && (
                <ToolButton title="Move the volume: drag it in any direction (or right-drag / shift+drag)"
                            active={isoPan} onClick={() => setIsoPan((v) => !v)}>
                  <Move size={16} />
                </ToolButton>
              )}
              {displayButton("volume3d", {
                title: "Display: contrast, box outline, background",
                scene: true,
                note: "Inverted: the dark density is enclosed (the threshold moves to the other tail).",
              })}
              {maskButton("volume3d")}
              {overlaysButton}
              {iters && iterIdx !== null && (
                <label className={styles.iterSelect} title="Iteration of the map shown in the 3D volume">
                  <select value={iterIdx} onChange={(e) => { setPlaying(false); setIterIdx(Number(e.target.value)); }}>
                    {iters.items.map((it, i) => <option key={it.file} value={i}>{it.label}</option>)}
                  </select>
                </label>
              )}
              {iters && (
                <ToolButton title={iterCharts ? "Hide the iterations"
                                     : "Iterations: play the map through them, with the resolution (and FSC) charts"}
                            active={iterCharts}
                            onClick={() => { if (iterCharts) setPlaying(false); setIterCharts((v) => !v); }}>
                  <ChartLine size={16} />
                </ToolButton>
              )}
              {resolutionButton("volume3d")}
              <ToolButton title="Reset the 3D view" onClick={() => isoRef.current?.reset()}>
                <RefreshCw size={16} />
              </ToolButton>
            </div>
            <div ref={isoBox} className={styles.content}>
              {builtIso && isoDensity && (
                <IsoSurfaceView ref={isoRef} density={isoDensity} dim={dim} onDebug={onDebug}
                                preload={iterPreload} onPreloaded={onIterPreloaded} onShown={setIsoShown}
                                debug={showDebug}
                                below={iters && iterIdx !== null && iterCharts ? (
                                  <div ref={iterBarRef}>
                                    <IterationsBar items={iters.items} index={iterIdx} playing={playing} fps={iterFps}
                                                   loaded={iterLoaded} ready={iterReady} width={sizeIso[0]}
                                                   onIndex={setIterIdx} onPlaying={setPlaying} onFps={setIterFps} />
                                  </div>
                                ) : null}
                                width={sizeIso[0]} height={sizeIso[1]} pan={isoPan} defaults={defaults.iso}
                                panelHeight={sizeIso[2]} panelWidth={sizeIso[3]}
                                onPanelHeight={onIsoPanelHeight}
                                background={BACKGROUND_COLORS[background]} showBox={showBox}
                                inverted={inverted} onInvert={(v) => { if (v !== inverted) toggleInvert(false); }}
                                mask={isoMask} maskStyle={maskStyle} colorBy={isoColorBy}
                                overlays={isoOverlays} showDensity={showMain}
                                onOverlayThresholds={onOverlayThresholds}
                                onColor={overlaysCfg?.length ? setMainColor : undefined}
                                maps={isoMaps} layout={mapsLayout} />
              )}
            </div>
          </div>
        )}

        {showDebug && debug && (
          <div className={styles.debug} style={{ width: outWidth }} title="Timing of the volume (debug)">
            {debugText(debug)}
          </div>
        )}
        <div className={styles.out} style={{ width: outWidth }}>
          {resStatus && (tab === "volume3d" || tab === "slices") ? (
            // The resolution map loading (or its error), then the usual text
            <span className={resLoading ? styles.outStatus : `${styles.outStatus} ${styles.outStatusError}`}
                  role="status" aria-live="polite">
              {resLoading && <Loader2 size={14} className={styles.spin} aria-hidden="true" />}
              {resStatus}
            </span>
          ) : tab === "volume3d"
            ? <>Drag to rotate, right-drag or shift+drag to move, wheel to zoom &nbsp;·&nbsp; {scaleText(vs)}{maskNote}</>
            : readout}
        </div>
      </div>
    );
  },
);
