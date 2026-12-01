// Draw or correct one mask per tomogram with contours (server:
// emwrap.base.wizards.MaskDrawWizard, emw-mask-draw): the tomograms of the
// input set on the left, in its order, with their status (input mask, drawn,
// none: drawn ones with a green bar and chip, those without a mask in red)
// and the flag of the prediction (emw-maskseg); the drawing of the selected one
// below them (mode, contours, borders). On the right, the
// tomogram in a VolumeViewer (its pane, loaded from the host's request) with
// its input mask and the mask drawing tools (their own box in the Slices
// tab): contours on Z sections, the lower and upper borders of the lamella
// as lines on Y / X sections; the region of the contours is filled (orange:
// added, red: subtracted) and the sections are shaded outside the borders.
// The wizard only draws: the masks are computed by the job, in parallel.
// With coordinates as the input (their tomograms), the particles of the
// tomogram are shown over it, in / outside of the mask being drawn (as the
// job will draw it, with the input mask of the pane's sets), with counts.
// For a training (`data.training`, emw-maskseg): only the tomograms with a
// drawn or an accepted mask are used, so the wizard says it, counts them and
// has the mode "Accept" (the input mask as it is).
import { useEffect, useMemo, useRef, useState } from "react";
import {
  Alert, Box, Button, Chip, CircularProgress, IconButton, List, ListItemButton, ListItemText, MenuItem,
  TextField, Tooltip, Typography,
} from "@mui/material";
import VolumeViewer, {
  drawingTester, type CoordinateSet, type SliceBorder, type SliceDrawing, type VolumeViewerHandle,
} from "@/components/viewers/VolumeViewer";
import { useLoad } from "@/data/DataLoaderContext";
import { TrashBinIcon } from "../../icons";
import type { WizardComponentProps } from "./WizardDialog";

type Mode = "draw" | "add" | "subtract" | "keep" | "accept" | "none";
/** A contour as the server takes it (the tools draw on Z; those on other
 * axes, typed in the table, are kept). */
type Contour = { axis: "x" | "y" | "z"; index: number; points: [number, number][] };
/** The drawing of a tomogram, as the server takes it. */
type Drawing = {
  mode: Mode;
  contours: Contour[];
  borders: SliceBorder[];
};
type Tomogram = {
  name: string;
  path: string;
  mask: string | null;
  dimensions: [number, number, number];
  angpix: number | null;
  flag: boolean | null;
  confidence: Record<string, any> | null;
  pane: { path: string; payload?: unknown };
};

/** `training`: only offered when the masks are for a training. */
const MODES: { id: Mode; label: string; help: string; base?: boolean; training?: boolean }[] = [
  { id: "draw", label: "Draw", help: "The region of the contours (the input mask is replaced)" },
  { id: "add", label: "Add", help: "The input mask plus the region of the contours", base: true },
  { id: "subtract", label: "Subtract", help: "The input mask without the region of the contours", base: true },
  { id: "keep", label: "Keep", help: "The input mask, only cut to the borders", base: true },
  { id: "accept", label: "Accept", help: "The input mask as it is, used for the training", base: true, training: true },
  { id: "none", label: "No mask", help: "No mask for this tomogram" },
];
const CONTOUR_MODES: Mode[] = ["draw", "add", "subtract"];
// The dialog body: the window but the dialog margins, title and actions
const ROW_HEIGHT = "calc(100vh - 212px)";
const SIDE_LABEL = { low: "Lower", high: "Upper" };

// The fill of the region of the contours in the viewer: what they add to the
// mask (draw, add) or remove from it (subtract)
const FILLS: Partial<Record<Mode, string>> = { draw: "#ff9f1c", add: "#ff9f1c", subtract: "#ff3b30" };

const toSlice = (d: Drawing | undefined): SliceDrawing => ({
  contours: (d?.contours ?? []).filter((c) => c.axis === "z").map((c) => ({ z: c.index, points: c.points })),
  borders: d?.borders ?? [],
  fill: d ? FILLS[d.mode] ?? null : FILLS.draw,
});
const isEmpty = (d: Drawing | undefined) =>
  !d || (d.mode === "keep" && !d.borders.length);
const emptyDrawing = (t: Tomogram): Drawing =>
  ({ mode: t.mask ? "keep" : "draw", contours: [], borders: [] });

/** The sets of the particles, in / outside of the mask being drawn (as the
 * emw-apply-mask sets, MASK_SETS of EMhub). */
const MASK_SETS: CoordinateSet[] = [
  { id: "inside", label: "In mask", color: "#4cd964" },
  { id: "outside", label: "Outside mask", color: "#ff3b30" },
];
type Coordinates = { x: number[]; y: number[]; z: number[]; set?: number[]; sets?: CoordinateSet[] };

/** The set of each particle (0: in the mask the job will draw, 1: outside),
 * from the drawing (its Z contours and borders) and the input mask (the
 * pane's sets: "inside" of the input mask; without them, all of them when
 * the tomogram has one). Particles are in voxels (centers at i + 0.5). */
function particleSets(c: Coordinates, t: Tomogram, d: Drawing | undefined): number[] {
  const n = Math.min(c.x.length, c.y.length, c.z.length);
  const inside = c.sets?.findIndex((s) => s.id === "inside") ?? -1;
  const inMask = (i: number) => (c.set && inside >= 0 ? c.set[i] === inside : Boolean(t.mask));
  const mode = isEmpty(d) ? "keep" : d!.mode;
  const test = drawingTester(toSlice(d));
  const out: number[] = new Array(n);
  for (let i = 0; i < n; i++) {
    const x = c.x[i] + 0.5, y = c.y[i] + 0.5, z = c.z[i] + 0.5;
    let m: boolean;
    if (mode === "none") m = false;
    else if (mode === "keep" || mode === "accept") m = inMask(i);
    else {
      const r = test.inRegion(x, y, z);
      m = mode === "draw" ? r : mode === "add" ? inMask(i) || r : inMask(i) && !r;
    }
    out[i] = m && test.between(x, y, z) ? 0 : 1;
  }
  return out;
}

/** Without a mask in the output: none drawn on a tomogram without an input
 * mask, or the mode "No mask". */
const hasNoMask = (t: Tomogram, d: Drawing | undefined) =>
  isEmpty(d) ? !t.mask : d!.mode === "none";

function status(t: Tomogram, d: Drawing | undefined, training: boolean): string {
  if (isEmpty(d)) {
    if (training) return t.mask ? "input mask, not accepted" : "not drawn";
    return t.mask ? "input mask" : "no mask";
  }
  if (d!.mode === "none") return training ? "no mask, not used" : "no mask (drawn)";
  if (d!.mode === "accept" && !d!.borders.length) return "input mask, accepted";
  const n = d!.contours.length, b = d!.borders.length;
  return [MODES.find((m) => m.id === d!.mode)?.label.toLowerCase(),
          n ? `${n} contour${n > 1 ? "s" : ""}` : "", b ? `${b} border line${b > 1 ? "s" : ""}` : ""]
    .filter(Boolean).join(", ");
}

function flagText(c: Record<string, any> | null): string {
  if (!c) return "";
  const parts = [`mask ${(Number(c.fraction ?? 0) * 100).toFixed(1)}% of the tomogram`];
  if (c.uncertain_ratio != null) parts.push(`uncertain ratio ${Number(c.uncertain_ratio).toFixed(2)}`);
  if (c.disagreement != null) parts.push(`folds disagreement ${Number(c.disagreement).toFixed(2)}`);
  return `Flagged by the prediction (emw-maskseg): ${parts.join(", ")}`;
}

export default function MaskDrawWizard({ inputs, data, onChange }: WizardComponentProps) {
  const tomograms: Tomogram[] = data.tomograms ?? [];
  // The masks are for a training: only the drawn and accepted ones are used
  const training = Boolean(data.training);
  const modes = MODES.filter((m) => training || !m.training);
  const [drawings, setDrawings] = useState<Record<string, Drawing>>(() =>
    Object.fromEntries(Object.entries(inputs.drawings ?? {}).map(([k, d]: [string, any]) =>
      [k, { borders: [], contours: [], ...d }])));
  const [current, setCurrent] = useState(() => {
    // The first drawn one, else the first one
    const i = tomograms.findIndex((t) => inputs.drawings?.[t.name]);
    return Math.max(0, i);
  });
  const viewer = useRef<VolumeViewerHandle>(null);
  const listRef = useRef<HTMLUListElement>(null);
  useEffect(() => {
    listRef.current?.querySelector(".Mui-selected")?.scrollIntoView({ block: "nearest" });
  }, [current]);
  useEffect(() => {
    onChange({ drawings });
    // onChange is a new function on each render of the dialog
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawings]);

  const t = tomograms[current];
  const drawing = t ? drawings[t.name] : undefined;

  const update = (name: string, d: Drawing | null) =>
    setDrawings((all) => {
      const next = { ...all };
      if (d) next[name] = d; else delete next[name];
      return next;
    });
  /** A change of the contours or borders in the viewer. */
  const onDrawing = (s: SliceDrawing) => {
    if (!t) return;
    const d = drawing ?? emptyDrawing(t);
    const contours: Contour[] = [...d.contours.filter((c) => c.axis !== "z"),
      ...s.contours.map((c) => ({ axis: "z" as const, index: c.z, points: c.points }))];
    let mode = d.mode;
    // Contours make a mask; without them, the input mask (cut to the borders)
    if (contours.length && (mode === "keep" || mode === "accept")) mode = "draw";
    if (!contours.length && t.mask && CONTOUR_MODES.includes(mode)) mode = "keep";
    update(t.name, { ...d, mode, contours, borders: s.borders });
  };

  const pane = useLoad<any>(t?.pane?.path, t?.pane?.payload);
  const content = pane.status === "ready" ? (pane.data?.paneContent ?? pane.data) : null;
  const sliceDrawing = useMemo(() => toSlice(drawing), [drawing]);
  // The particles of the tomogram (coordinates input), by the mask drawn
  const coords: Coordinates | null = content?.coordinates?.x?.length ? content.coordinates : null;
  const coordinateSets = useMemo(
    () => (coords && t ? { set: particleSets(coords, t, drawing), sets: MASK_SETS } : null),
    // t follows the content (a new pane per tomogram)
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [coords, drawing]);
  const inCount = coordinateSets ? coordinateSets.set.filter((k) => k === 0).length : 0;
  const drawnCount = tomograms.filter((x) => !isEmpty(drawings[x.name])).length;
  const noMaskCount = tomograms.filter((x) => hasNoMask(x, drawings[x.name])).length;
  const trainingCount = tomograms.filter((x) => !isEmpty(drawings[x.name]) && drawings[x.name].mode !== "none").length;
  const go = (i: number) => setCurrent(Math.max(0, Math.min(tomograms.length - 1, i)));

  if (!t) return <Alert severity="info">The input set has no tomograms.</Alert>;
  const mode = drawing?.mode ?? emptyDrawing(t).mode;
  const hint = isEmpty(drawing)
    ? (training
      ? (t.mask ? "Not used for the training: accept its input mask (Mode), or draw to change it."
        : "Not used for the training: draw contours on Z sections to use it.")
      : (t.mask ? "The input mask: draw to change it." : "No mask: draw contours on Z sections (contour tool)."))
    : drawing!.mode === "none" ? (training ? "No mask: not used for the training, nor predicted."
      : "This tomogram will have no mask.")
      : drawing!.mode === "accept" && !drawing!.borders.length ? "Its input mask is used for the training, as it is."
      : CONTOUR_MODES.includes(drawing!.mode) && !drawing!.contours.length
        ? "Draw at least one contour on a Z section."
        : "The mask is computed when the job runs.";

  return (
    <Box sx={{ display: "flex", gap: 2, alignItems: "stretch", height: ROW_HEIGHT, minHeight: 420 }}>
      <Box sx={{ flex: "0 0 320px", display: "flex", flexDirection: "column", gap: 0.75, minHeight: 0,
                 "& > *": { flexShrink: 0 } }}>
        <Typography variant="subtitle2">
          {training ? (
            <>Tomograms ({tomograms.length}): <Box component="span" sx={{ color: "success.main" }}>
              for training ({trainingCount})</Box></>
          ) : (
            <>
              Tomograms ({tomograms.length}): drawn ({drawnCount})
              {noMaskCount > 0 && (
                <>, <Box component="span" sx={{ color: "error.main" }}>without a mask ({noMaskCount})</Box></>
              )}
            </>
          )}
        </Typography>
        {training && (
          <Alert severity="info" sx={{ py: 0, fontSize: 12, "& .MuiAlert-icon": { py: 0.5 } }}>
            Only the tomograms with a <b>drawn</b> or an <b>accepted</b> mask are used for the training.
          </Alert>
        )}
        {/* The list takes the room left; the drawing of the selected one stays below */}
        <List dense disablePadding ref={listRef}
              sx={{ flex: "1 1 auto", flexShrink: "1 !important", minHeight: 80, overflow: "auto",
                    border: 1, borderColor: "divider", borderRadius: 1 }}>
          {tomograms.map((x, i) => {
            const d = drawings[x.name];
            // For a training: the green bar and chip are of the tomograms used
            // (drawn or accepted), and the others are not in red
            const drawn = !isEmpty(d) && !(training && d!.mode === "none");
            const none = !training && hasNoMask(x, d);
            const accepted = drawn && d!.mode === "accept" && !d!.borders.length;
            return (
            // Drawn: a green bar on the left; without a mask: the status in red
            <ListItemButton key={x.name} selected={i === current} onClick={() => go(i)}
                            sx={{ py: 0, pr: 0.5, borderLeft: 3,
                                  borderLeftColor: drawn ? "success.main" : "transparent" }}>
              <ListItemText primary={x.name} secondary={status(x, d, training)} sx={{ my: 0.25 }}
                            primaryTypographyProps={{ fontSize: 13, noWrap: true }}
                            secondaryTypographyProps={{ fontSize: 11,
                              ...(none ? { color: "error.main", fontWeight: 600 } : {}) }} />
              {drawn && (
                <Chip label={accepted ? "accepted" : "drawn"} size="small" color="success"
                      sx={{ height: 18, fontSize: 10, mr: 0.5 }} />
              )}
              {x.flag && (
                <Tooltip title={flagText(x.confidence)}>
                  <Chip label="flagged" size="small" color="warning" variant="outlined"
                        sx={{ height: 18, fontSize: 10 }} />
                </Tooltip>
              )}
            </ListItemButton>
            );
          })}
        </List>

        <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}>
          <Button size="small" onClick={() => go(current - 1)} disabled={current === 0}
                  sx={{ textTransform: "none" }}>Previous</Button>
          <Typography variant="body2" sx={{ flex: 1, textAlign: "center" }} noWrap title={t.path}>
            <b>{t.name}</b>
          </Typography>
          <Button size="small" onClick={() => go(current + 1)} disabled={current === tomograms.length - 1}
                  sx={{ textTransform: "none" }}>Next</Button>
        </Box>
        <Typography variant="caption" color="text.secondary" sx={{ mt: -0.75 }} noWrap
                    title={t.mask ?? undefined}>
          {t.dimensions.join(" × ")} px{t.angpix ? `, ${t.angpix.toFixed(2)} Å/px` : ""}
          {" · "}{t.mask ? `input mask: ${t.mask.split("/").pop()}`
            : <Box component="span" sx={training ? {} : { color: "error.main", fontWeight: 600 }}>no input mask</Box>}
        </Typography>
        {coordinateSets && (
          // The particles of the tomogram, by the mask the job will draw
          <Typography variant="caption" sx={{ mt: -0.75 }}>
            Particles: <Box component="span" sx={{ color: "success.main", fontWeight: 600 }}>{inCount} in the mask</Box>
            {", "}
            <Box component="span" sx={{ color: "error.main", fontWeight: 600 }}>
              {coordinateSets.set.length - inCount} outside
            </Box>
          </Typography>
        )}

        <TextField select size="small" label="Mode" value={mode}
                   helperText={modes.find((m) => m.id === mode)?.help}
                   // A smaller font than the default fields (as the list)
                   sx={{ "& .MuiSelect-select": { fontSize: 13, py: 0.75 },
                         "& .MuiFormHelperText-root": { fontSize: 11, mx: 0.5 } }}
                   onChange={(e) => update(t.name, { ...(drawing ?? emptyDrawing(t)), mode: e.target.value as Mode })}>
          {modes.map((m) => (
            <MenuItem key={m.id} value={m.id} disabled={m.base && !t.mask} sx={{ fontSize: 13 }}>{m.label}</MenuItem>
          ))}
        </TextField>

        <Typography variant="caption" color="text.secondary">
          Contours ({drawing?.contours.length ?? 0}) and borders ({drawing?.borders.length ?? 0}): click one to go to its slice
        </Typography>
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5, maxHeight: 72, overflow: "auto" }}>
          {(drawing?.contours ?? []).map((c) => (
            <Chip key={`${c.axis}${c.index}`} size="small" label={`${c.axis.toUpperCase()} ${c.index} · ${c.points.length} pts`}
                  onClick={() => viewer.current?.setPosition({ [c.axis]: c.index })}
                  onDelete={() => update(t.name, { ...drawing!, contours: drawing!.contours.filter((k) => k !== c) })} />
          ))}
          {(drawing?.borders ?? []).map((b, i) => (
            <Chip key={`b${i}`} size="small" variant="outlined"
                  label={`${SIDE_LABEL[b.side]} · ${b.axis.toUpperCase()} ${b.index}`}
                  onClick={() => viewer.current?.setPosition({ [b.axis]: b.index })}
                  onDelete={() => onDrawing({ ...sliceDrawing, borders: sliceDrawing.borders.filter((_k, j) => j !== i) })} />
          ))}
        </Box>

        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          {/* What deleting the drawing leaves: the input mask, or no mask */}
          <Tooltip title={isEmpty(drawing) ? "Nothing drawn on this tomogram yet"
            : t.mask ? "Delete what you drew on this tomogram. It keeps its input mask, unchanged."
              : "Delete what you drew on this tomogram. It will have no mask."}>
            <span>
              <IconButton size="small" aria-label="Delete the drawing of this tomogram" disabled={isEmpty(drawing)}
                          onClick={() => update(t.name, null)}>
                <TrashBinIcon />
              </IconButton>
            </span>
          </Tooltip>
          <Typography variant="body2" color="text.secondary" aria-live="polite" sx={{ flex: 1 }}>
            {hint}
          </Typography>
        </Box>
      </Box>

      <Box sx={{ flex: "1 1 520px", minWidth: 0, position: "relative" }}>
        {pane.status === "error" ? (
          <Alert severity="error">Could not load {t.name}: {pane.error.message}</Alert>
        ) : !content ? (
          <Box sx={{ display: "flex", alignItems: "center", gap: 1, p: 2 }}>
            <CircularProgress size={20} /><Typography variant="body2">Loading {t.name}…</Typography>
          </Box>
        ) : (
          // A new tomogram needs a new viewer; it fills the height of the row
          <VolumeViewer key={t.name} ref={viewer} data={content} {...(content.viewerConfig ?? {})}
                        height="fill" initialTab="slices" initialTool="contour"
                        drawing={sliceDrawing} onDrawing={onDrawing}
                        coordinateSets={coordinateSets} />
        )}
      </Box>
    </Box>
  );
}
