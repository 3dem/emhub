// Pick particles by hand on tomograms (server:
// emwrap.base.wizards.ManualPickWizard, emw-manual-pick): the tomograms of
// the input set on the left, in its order, with the number of picks of each
// one; below them, the particle diameter (the size of the marker: it can
// be changed to try other sizes, and OK gives it back to the form), what a
// new pick gets (its label, whether it is a confident one) and the picks of
// the selected tomogram, each one with its position, label and confidence:
// click one to go to it (the two lists share the height). On the right, the
// tomogram in a VolumeViewer (its pane, loaded from the host's request)
// with the pick tool: every slice can be reached, the sections show the
// mean of a slab of slices, low-pass filtered, the Y and X sections follow
// the zoom of the Z section, and each pick is the circle where the slice
// cuts a sphere of the particle diameter, in the color of its label. The
// selected pick (clicked on a section or in the list) is enlarged in the
// zoom view of the viewer, where it is centred finely. The toolbar only has
// the tools used here (pick, ruler, display, undo, help): zoom is the wheel.
// With reference coordinates (another set), their particles are shown as
// dots. The wizard only picks: the set is written by the job.
// The picks are also kept in the browser as they change (a draft, by
// `data.draftKey`), and offered back when the wizard opens without them:
// a Cancel or a closed tab does not lose them. The draft lives until OK is
// accepted (the picks are then in the form of the job): it is removed
// there, so it does not come back later, in this job or in another one
// with the same input. That offer is a decision to take first (a warning,
// Restore or Discard): until then nothing can be picked or changed, since
// the first change would replace the draft.
// Esc does not close the wizard (only Cancel and OK do).
import { useEffect, useMemo, useRef, useState } from "react";
import {
  Alert, Box, Button, Checkbox, CircularProgress, FormControlLabel, IconButton, List, ListItemButton,
  MenuItem, TextField, Tooltip, Typography, alpha, type Theme,
} from "@mui/material";
import VolumeViewer, {
  type CoordinateSet, type VolumePick, type VolumeViewerHandle,
} from "@/components/viewers/VolumeViewer";
import { pickVoxel } from "@/components/viewers/volume/picking";
import { useLoad } from "@/data/DataLoaderContext";
import { TrashBinIcon } from "../../icons";
import { TomogramList, TomogramNav, type TomogramListItem } from "./TomogramList";
import type { WizardComponentProps } from "./WizardDialog";

/** A pick, as the server takes it: voxels as the particles of the viewer. */
type Pick = { x: number; y: number; z: number; label: string; confident: boolean };
type Picks = Record<string, Pick[]>;
type Tomogram = {
  name: string;
  path: string;
  dimensions: [number, number, number];
  angpix: number | null;
  pane: { path: string; payload?: unknown };
};

// The dialog body: the window but the dialog margins, title and actions
const ROW_HEIGHT = "calc(100vh - 212px)";
/** Colors of the labels, in their order, and of the picks without one. */
// Light, saturated colors (the viewer draws them over a dark edge), far
// from each other. No green: it is the color of the selected pick
// (PICK_SELECTED_COLOR); no cyan: the slice lines; no yellow: the picks
// without a label
const LABEL_COLORS = ["#ff4fd8", "#3ea6ff", "#ff8a00", "#b98cff", "#ff5a4f"];
// The two lists: in light mode a darker border, a grey background and a
// stronger selected row, so they stand apart as they do in dark mode
const LIST_SX = (theme: Theme) => (theme.palette.mode === "light" ? {
  borderColor: theme.palette.grey[400],
  bgcolor: theme.palette.grey[50],
  "& .MuiListItemButton-root.Mui-selected, & .MuiListItemButton-root.Mui-selected:hover": {
    bgcolor: alpha(theme.palette.primary.main, 0.18),
  },
} : {});
const NO_LABEL_COLOR = "#ffd60a";
// The draft of the picks in localStorage (keys start with "emflow:"); the
// first key used is still read, so its drafts are not lost
const DRAFT_PREFIX = "emflow:manualPick:draft:";
const DRAFT_PREFIX_OLD = "emflow.manualPick.draft:";

const count = (n: number) => `${n} pick${n === 1 ? "" : "s"}`;
const total = (picks: Picks) => Object.values(picks).reduce((n, l) => n + l.length, 0);
/** The picks in one form, to compare them (names sorted, no empty lists). */
const canonical = (picks: Picks) => JSON.stringify(Object.keys(picks).sort()
  .filter((k) => picks[k]?.length)
  .map((k) => [k, picks[k].map((p) => [p.x, p.y, p.z, p.label ?? "", Boolean(p.confident)])]));
const toPick = (p: any, label = "", confident = true): Pick => ({
  x: Number(p.x), y: Number(p.y), z: Number(p.z),
  label: typeof p.label === "string" ? p.label : label,
  confident: typeof p.confident === "boolean" ? p.confident : confident,
});

type Draft = { picks: Picks; time: number };
function readDraft(key: string): Draft | null {
  try {
    const d = JSON.parse(localStorage.getItem(key) ?? "null");
    return d && typeof d === "object" && d.picks ? d : null;
  } catch {
    return null;
  }
}

export default function ManualPickWizard({ inputs, data, onChange, onApplied }: WizardComponentProps) {
  const tomograms: Tomogram[] = data.tomograms ?? [];
  const labels: string[] = useMemo(() => data.labels ?? [], [data.labels]);
  // The particle diameter (Å): of the form at first, changed here to try
  // other sizes of the marker; OK gives it back to the form
  const [diameter, setDiameter] = useState(Number(inputs.diameter ?? data.diameter) || 0);
  const [diameterText, setDiameterText] = useState(() => String(Number(inputs.diameter ?? data.diameter) || ""));
  const draftKey = data.draftKey ? DRAFT_PREFIX + data.draftKey : null;
  const oldDraftKey = data.draftKey ? DRAFT_PREFIX_OLD + data.draftKey : null;

  const [picks, setPicks] = useState<Picks>(() =>
    Object.fromEntries(Object.entries(inputs.picks ?? {}).map(([k, l]: [string, any]) =>
      [k, (l ?? []).map((p: any) => toPick(p))])));
  const [current, setCurrent] = useState(() => {
    // The first one with picks, else the first one
    const i = tomograms.findIndex((t) => inputs.picks?.[t.name]?.length);
    return Math.max(0, i);
  });
  const [selected, setSelected] = useState(-1);
  // What a new pick gets
  const [newLabel, setNewLabel] = useState(labels[0] ?? "");
  const [newConfident, setNewConfident] = useState(true);
  const viewer = useRef<VolumeViewerHandle>(null);
  const rowsRef = useRef<HTMLUListElement>(null);

  // The draft of the browser: offered when it has other picks than the form
  const [draft, setDraft] = useState<Draft | null>(() => {
    if (!draftKey) return null;
    const d = readDraft(draftKey) ?? (oldDraftKey ? readDraft(oldDraftKey) : null);
    if (!d || !total(d.picks)) return null;
    if (canonical(d.picks) === canonical(inputs.picks ?? {})) return null;
    return d;
  });
  const edited = useRef(false);
  useEffect(() => {
    onChange({ picks, diameter });
    if (draftKey && edited.current) {
      try {
        localStorage.setItem(draftKey, JSON.stringify({ picks, time: Date.now() }));
        if (oldDraftKey) localStorage.removeItem(oldDraftKey);
      } catch {
        // No room in the storage: no draft
      }
    }
    // onChange is a new function on each render of the dialog
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [picks, diameter]);
  // With a draft offered the picks can not change: the first change would
  // be saved over it. Restore or Discard first
  const locked = Boolean(draft);
  const change = (f: (all: Picks) => Picks) => {
    if (locked) return;
    edited.current = true;
    setPicks(f);
  };
  const restoreDraft = () => {
    if (!draft) return;
    edited.current = true;
    setPicks(Object.fromEntries(Object.entries(draft.picks).map(([k, l]) => [k, (l ?? []).map((p) => toPick(p))])));
    setSelected(-1);
    setDraft(null);
  };
  const removeDraft = () => {
    if (!draftKey) return;
    try {
      localStorage.removeItem(draftKey);
      if (oldDraftKey) localStorage.removeItem(oldDraftKey);
    } catch { /* nothing to remove */ }
  };
  const discardDraft = () => {
    removeDraft();
    setDraft(null);
  };
  // OK accepted: the picks are in the form, the draft is not needed any
  // more. Not a draft still offered (OK without an answer): it is asked
  // again the next time
  const lockedNow = useRef(locked);
  lockedNow.current = locked;
  useEffect(() => {
    onApplied?.(() => { if (!lockedNow.current) removeDraft(); });
    return () => onApplied?.(null);
    // Once: onApplied is a new function on each render of the dialog, and
    // removeDraft only uses the keys of the wizard
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Esc does not close the wizard (the picks would be lost): it is
  // captured here, also while a tomogram loads. The panels of the viewer
  // still close with it (their own listeners), and an open menu (the label
  // selects) too
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const el = e.target as HTMLElement | null;
      if (el?.closest?.('.MuiPopover-root, .MuiMenu-root, [role="listbox"], [role="menu"]')) return;
      e.stopPropagation();
      e.preventDefault();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, []);

  const t = tomograms[current];
  const mine: Pick[] = useMemo(() => (t ? picks[t.name] ?? [] : []), [picks, t]);
  useEffect(() => {
    rowsRef.current?.querySelector(".Mui-selected")?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  // The sets of the viewer: the labels, then the picks without one
  const sets = useMemo<CoordinateSet[]>(() => [
    ...labels.map((l, i) => ({ id: l, label: l, color: LABEL_COLORS[i % LABEL_COLORS.length] })),
    { id: "", label: "no label", color: NO_LABEL_COLOR },
  ], [labels]);
  const setOf = (label: string) => {
    const i = labels.indexOf(label);
    return i >= 0 ? i : labels.length;
  };
  const viewerPicks = useMemo<VolumePick[]>(
    () => mine.map((p) => ({ ...p, set: setOf(p.label) })),
    // setOf follows the labels
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [mine, labels]);
  const template = useMemo(() => ({ label: newLabel, confident: newConfident }), [newLabel, newConfident]);

  const pane = useLoad<any>(t?.pane?.path, t?.pane?.payload);
  const content = pane.status === "ready" ? (pane.data?.paneContent ?? pane.data) : null;
  // The size of a voxel: of the set, else of the file
  const angpix = t?.angpix || (Array.isArray(content?.voxelSize) ? content.voxelSize[0] : content?.voxelSize) || null;
  // The marker in voxels; the slab (about a third of the particle) and the
  // low-pass (to about a fifth of it: sigma = resolution / 5.3) at first
  const display = useMemo(() => {
    if (!angpix || !diameter) return { diameter: undefined, slab: 1, sigma: 1.5 };
    const half = (v: number) => Math.round(v * 2) / 2;
    return {
      diameter: diameter / angpix,
      slab: Math.max(1, Math.min(15, Math.round(diameter / 3 / angpix))),
      sigma: Math.max(0.5, Math.min(4, half(diameter / 5 / 5.3 / angpix))),
    };
  }, [angpix, diameter]);

  const go = (i: number) => {
    setCurrent(Math.max(0, Math.min(tomograms.length - 1, i)));
    setSelected(-1);
  };
  const update = (list: Pick[]) => {
    if (!t) return;
    change((all) => {
      const next = { ...all };
      if (list.length) next[t.name] = list; else delete next[t.name];
      return next;
    });
  };
  /** A change of the picks in the viewer. */
  const onPicks = (list: VolumePick[], sel: number) => {
    if (locked) return;
    update(list.map((p) => toPick(p, newLabel, newConfident)));
    setSelected(sel);
  };
  const goTo = (i: number) => {
    setSelected(i);
    if (t && mine[i]) {
      const [X, Y, Z] = t.dimensions;
      viewer.current?.setPosition(pickVoxel(mine[i], { x: X, y: Y, z: Z }));
    }
  };
  const edit = (i: number, patch: Partial<Pick>) => update(mine.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  const remove = (i: number) => {
    update(mine.filter((_p, j) => j !== i));
    setSelected(-1);
  };

  if (!t) return <Alert severity="info">The input set has no tomograms.</Alert>;
  const items = tomograms.map((x): TomogramListItem => {
    const n = picks[x.name]?.length ?? 0;
    return { name: x.name, status: n ? count(n) : "no picks", done: n > 0 };
  });
  const picked = tomograms.filter((x) => picks[x.name]?.length).length;
  const small = { "& .MuiSelect-select": { fontSize: 13, py: 0.5 } };
  // The controls of the picks while the draft is not answered
  const lockedSx = locked ? { opacity: 0.4, pointerEvents: "none" } : {};

  return (
    <Box sx={{ display: "flex", gap: 2, alignItems: "stretch", height: ROW_HEIGHT, minHeight: 420 }}>
      <Box sx={{ flex: "0 0 330px", display: "flex", flexDirection: "column", gap: 0.75, minHeight: 0,
                 "& > *": { flexShrink: 0 } }}>
        <Typography variant="subtitle2">
          Tomograms ({tomograms.length}): <Box component="span" sx={{ color: "success.main" }}>
            {count(total(picks))} in {picked}</Box>
        </Typography>
        {draft && (
          // A decision to take before picking: a filled warning, its two
          // answers as buttons below the text
          <Alert severity="warning" variant="filled"
                 sx={{ py: 0.25, fontSize: 13, "& .MuiAlert-message": { width: "100%" } }}>
            <b>Picks not saved in the job:</b> {count(total(draft.picks))},
            of {new Date(draft.time).toLocaleString()}. The job has {count(total(picks))}.
            <br />Restore them or discard them to go on picking.
            <Box sx={{ display: "flex", gap: 1, mt: 0.75 }}>
              <Button size="small" variant="contained" disableElevation onClick={restoreDraft}
                      sx={{ textTransform: "none", bgcolor: "common.white", color: "warning.dark",
                            "&:hover": { bgcolor: "grey.200" } }}>
                Restore
              </Button>
              <Button size="small" variant="outlined" color="inherit" onClick={discardDraft}
                      sx={{ textTransform: "none" }}>
                Discard
              </Button>
            </Box>
          </Alert>
        )}
        {data.startedFrom && (
          <Typography variant="caption" color="text.secondary" noWrap title={data.startedFrom}>
            Starting from the particles of {data.startedFrom}
          </Typography>
        )}
        {/* The tomograms and the picks below share the room left: half each */}
        <TomogramList items={items} current={current} onSelect={go}
                      sx={[{ flex: "1 1 0", minHeight: 100 }, LIST_SX]} />

        <TomogramNav name={t.name} title={t.path} current={current} count={tomograms.length} onGo={go} />
        <Typography variant="caption" color="text.secondary" sx={{ mt: -0.75 }} noWrap>
          {t.dimensions.join(" × ")} px{angpix ? `, ${Number(angpix).toFixed(2)} Å/px` : ""}
        </Typography>

        <Box sx={{ display: "flex", alignItems: "center", gap: 1, ...lockedSx }}>
          <Tooltip title="The size of the circle of each pick and of the Zoom view. Try other values here: OK writes the one set to the form of the job.">
            <Typography variant="caption" color="text.secondary">Particle diameter:</Typography>
          </Tooltip>
          <TextField type="number" size="small" value={diameterText}
                     error={!(parseFloat(diameterText) > 0)}
                     sx={{ width: 96, "& input": { fontSize: 13, py: 0.5 } }}
                     onChange={(e) => {
                       setDiameterText(e.target.value);
                       // An empty or wrong value keeps the last one
                       const v = parseFloat(e.target.value);
                       if (v > 0) setDiameter(v);
                     }}
                     onBlur={() => setDiameterText(String(diameter || ""))}
                     slotProps={{ htmlInput: { min: 1, step: 10, "aria-label": "Particle diameter (Å)" } }} />
          <Typography variant="caption" color="text.secondary" noWrap>
            Å{display.diameter ? ` · ${display.diameter.toFixed(1)} px` : ""}
          </Typography>
        </Box>

        <Box sx={{ display: "flex", alignItems: "center", gap: 1, ...lockedSx }}>
          <Typography variant="caption" color="text.secondary">New picks:</Typography>
          {labels.length > 0 && (
            <TextField select size="small" value={newLabel} sx={{ ...small, minWidth: 110 }}
                       onChange={(e) => setNewLabel(e.target.value)}
                       slotProps={{ htmlInput: { "aria-label": "Label of the new picks" } }}>
              {labels.map((l) => <MenuItem key={l} value={l} sx={{ fontSize: 13 }}>{l}</MenuItem>)}
              <MenuItem value="" sx={{ fontSize: 13 }}><em>no label</em></MenuItem>
            </TextField>
          )}
          <FormControlLabel label="confident" sx={{ m: 0, "& .MuiFormControlLabel-label": { fontSize: 13 } }}
                            control={<Checkbox size="small" checked={newConfident} sx={{ p: 0.25 }}
                                               onChange={(e) => setNewConfident(e.target.checked)} />} />
        </Box>

        <Typography variant="caption" color="text.secondary" sx={lockedSx}>
          Picks of this tomogram ({mine.length}): click one to go to it
        </Typography>
        <List dense disablePadding ref={rowsRef}
              sx={[{ flex: "1 1 0", flexShrink: "1 !important", minHeight: 100, overflow: "auto",
                     border: 1, borderColor: "divider", borderRadius: 1 }, LIST_SX, lockedSx]}>
          {mine.map((p, i) => (
            <ListItemButton key={i} selected={i === selected} onClick={() => goTo(i)}
                            sx={{ py: 0, px: 0.75, gap: 0.5, borderLeft: 3,
                                  borderLeftColor: sets[setOf(p.label)].color }}>
              <Typography sx={{ fontSize: 12, flex: 1 }} noWrap>
                <b>{i + 1}</b> · {Math.round(p.x)}, {Math.round(p.y)}, {Math.round(p.z)}
              </Typography>
              {labels.length > 0 && (
                <TextField select size="small" variant="standard" value={labels.includes(p.label) ? p.label : ""}
                           sx={{ minWidth: 76, "& .MuiSelect-select": { fontSize: 12, py: 0 } }}
                           onClick={(e) => e.stopPropagation()}
                           onChange={(e) => edit(i, { label: e.target.value })}
                           slotProps={{ htmlInput: { "aria-label": `Label of pick ${i + 1}` } }}>
                  {labels.map((l) => <MenuItem key={l} value={l} sx={{ fontSize: 13 }}>{l}</MenuItem>)}
                  <MenuItem value="" sx={{ fontSize: 13 }}><em>no label</em></MenuItem>
                </TextField>
              )}
              <Tooltip title="A confident pick">
                <Checkbox size="small" checked={p.confident} sx={{ p: 0.25 }}
                          slotProps={{ input: { "aria-label": `Pick ${i + 1} is confident` } }}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => edit(i, { confident: e.target.checked })} />
              </Tooltip>
              <IconButton size="small" aria-label={`Remove pick ${i + 1}`} sx={{ p: 0.25 }}
                          onClick={(e) => { e.stopPropagation(); remove(i); }}>
                <TrashBinIcon />
              </IconButton>
            </ListItemButton>
          ))}
        </List>

        <Box sx={{ display: "flex", alignItems: "center", gap: 1, ...lockedSx }}>
          <Tooltip title={mine.length ? "Remove all the picks of this tomogram" : "No picks on this tomogram yet"}>
            <span>
              <IconButton size="small" aria-label="Remove all the picks of this tomogram" disabled={!mine.length}
                          onClick={() => { update([]); setSelected(-1); }}>
                <TrashBinIcon />
              </IconButton>
            </span>
          </Tooltip>
          <Typography variant="body2" color="text.secondary" aria-live="polite" sx={{ flex: 1 }}>
            The set is written when the job runs.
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
                        height="fill" tabs={{ slices: true, view3d: false, volume3d: false }}
                        initialTab="slices" initialTool="pick"
                        // Zoom and view moves are the wheel and the right-drag of the pick tool
                        tools={{ select: false, zoom: false, pan: false }}
                        everySlice linkedZoom
                        defaults={{ ...(content.viewerConfig?.defaults ?? {}), slab: display.slab,
                                    denoise: { on: true, sigma: display.sigma } }}
                        picks={viewerPicks} onPicks={onPicks} pickDiameter={display.diameter}
                        pickSets={sets} selectedPick={selected} onSelectPick={setSelected}
                        pickTemplate={template} />
        )}
        {locked && (
          // Over the viewer: it takes the mouse, nothing is picked (the
          // warning on the left says why)
          <Box aria-hidden onContextMenu={(e) => e.preventDefault()}
               sx={(theme) => ({ position: "absolute", inset: 0, zIndex: 20, borderRadius: 1,
                                 bgcolor: alpha(theme.palette.background.default, 0.65) })} />
        )}
      </Box>
    </Box>
  );
}
