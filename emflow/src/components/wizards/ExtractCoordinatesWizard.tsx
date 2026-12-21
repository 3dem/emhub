// src/components/wizards/ExtractCoordinatesWizard.tsx
//
// Authors: Daniel Marchan Torres (danielmarchan3@gmail.com)
//
// The cut-off of the coordinates extracted again from the score maps of a
// template matching job (server: emwrap.base.score_wizards
// .ExtractCoordinatesWizard, emw-extract-coordinates; PyTom or pyTME, as the
// input says): how the number of particles changes with it.
// The cut-off is given one way or the other ("Cut-off by"): a number of
// false positives per tomogram (each tomogram then has its own score
// cut-off, from the noise of its score map) or a score (the same in every
// tomogram). The value has a field and a slider, and a line says what it
// is the other way in the selected tomogram; changing the way starts from
// that. The particle diameter (the distance between peaks) can be changed
// too: the tomograms are then counted again for it.
// On the left also the particles the cut-off gives in the tomograms counted
// so far (and about how many in the whole set), the curve of particles
// against the cut-off (a click sets the value) and the tomograms with their
// count (those without a score map in red). On the right the selected
// tomogram with the particles of the cut-off and the first peaks below it.
// The server finds the peaks of a tomogram once from its score map (some
// seconds, then kept in the project): the selected tomogram is counted when
// it is shown and "Count all" goes through the others, one request at a
// time. The counts of another cut-off come from those lists at once.
import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Box, Button, CircularProgress, Slider, ToggleButton, ToggleButtonGroup, Tooltip,
         Typography } from "@mui/material";
import VolumeViewer, { type CoordinateSet } from "@/components/viewers/VolumeViewer";
import Plot from "@/components/viewers/Plot";
import { useLoad } from "@/data/DataLoaderContext";
import { TomogramList, TomogramNav, type TomogramListItem } from "./TomogramList";
import { WizardField } from "./WizardFields";
import type { WizardComponentProps } from "./WizardDialog";

type Tomogram = {
  name: string;
  path: string;
  mask: string | null;
  /** Particles of the input coordinates. */
  picks: number;
  /** It has a score map. */
  scores: boolean;
  analysed: boolean;
  pane: { path: string; payload?: unknown };
};
/** What the cut-off gives for a tomogram (emwrap's tomogram_count). */
type Count = {
  count: number;
  /** The score cut-off of the tomogram... */
  cutoff: number;
  sigmas: number | null;
  /** ... and the number of false positives it accepts there. */
  falsePositives: number | null;
  /** The cut-off is under the lowest score of its peaks: a lower bound. */
  below: boolean;
  candidates: number;
  floor: number;
  maxScore: number | null;
};
type Curve = { falsePositives: number[]; particles: number[]; complete: boolean[] };
type ScoreCurve = { scores: number[]; particles: number[]; complete: boolean[] };
/** The peaks of the tomogram shown, from the highest score. */
type Shown = { name: string; diameter?: number; x: number[]; y: number[]; z: number[]; score: number[];
               count: number };
/** How the cut-off is given. */
type Mode = "fp" | "score";
type Values = { false_positives: number | null; min_score: number | null; max_particles: number | null;
                particle_diameter: number | null };
type Fields = { false_positives: string; min_score: string; max_particles: string };

const ROW_HEIGHT = "calc(100vh - 212px)";
/** Particles, the best peaks that do not pass the cut-off (not picked: what a
 * lower cut-off would add first) and the others (not drawn). */
const SETS: CoordinateSet[] = [
  { id: "particles", label: "Particles", color: "#4cd964" },
  { id: "next", label: "Next peaks", color: "#ffb340" },
  { id: "rest", label: "Other peaks", color: "#8e8e93", hidden: true },
];
/** How many of the peaks under the cut-off are drawn, for these particles. */
const nextCount = (particles: number) => Math.max(100, Math.round(particles / 2));
const DEBOUNCE_MS = 350;
const FP_HELP = "The wrong picks expected by chance in each tomogram: more gives more particles. Each tomogram "
  + "gets its own score cut-off, from the noise of its score map.";
const SCORE_HELP = "The same score cut-off in every tomogram: lower gives more particles.";
const COUNT_ALL_HELP = "Read the score maps of the tomograms not counted yet (some seconds each, only the "
  + "first time), for the exact number of particles of the whole set. Until then the total is an estimate "
  + "from the tomograms counted.";

const text = (v: unknown) => (v == null || v === "" ? "" : String(v));
/** A number of a field, null if empty, NaN if wrong. */
const number = (s: string) => (s.trim() === "" ? null : Number(s));
const round3 = (v: number) => Number(v.toPrecision(3));
const round4 = (v: number) => Number(v.toFixed(4));
const fmt = (n: number) => n.toLocaleString("en-US");

/** The values asked: the cut-off of the mode (the other one is not sent);
 * null if some value is wrong or the cut-off is missing. */
function toValues(mode: Mode, f: Fields, diameter: string): Values | null {
  const fp = number(f.false_positives), score = number(f.min_score), max = number(f.max_particles);
  const d = number(diameter);
  const cut = mode === "fp" ? fp : score;
  if (cut == null || !Number.isFinite(cut) || (mode === "fp" ? cut <= 0 : cut < 0)) return null;
  if (max != null && !(Number.isFinite(max) && max >= 1)) return null;
  if (d != null && !(Number.isFinite(d) && d > 0)) return null;
  return { false_positives: mode === "fp" ? cut : null, min_score: mode === "score" ? cut : null,
           max_particles: max == null ? null : Math.round(max), particle_diameter: d };
}

export default function ExtractCoordinatesWizard({ inputs, data, onChange, preview }: WizardComponentProps) {
  const tomograms: Tomogram[] = data.tomograms ?? [];
  const floorFp: number = data.floorFalsePositives ?? 10000;
  // pyTME takes less than 1 false positive as 1
  const fpMin = data.program === "pytme" ? 1 : 0.01;
  const [mode, setMode] = useState<Mode>(inputs.min_score != null ? "score" : "fp");
  const [fields, setFields] = useState<Fields>({
    false_positives: text(inputs.false_positives),
    min_score: text(inputs.min_score),
    max_particles: text(inputs.max_particles),
  });
  // The particle diameter: typed, and the one in use (Enter or leaving the
  // field), as another diameter has other peaks to find
  const [diameterText, setDiameterText] = useState(text(inputs.particle_diameter));
  const [diameter, setDiameter] = useState(diameterText);
  const values = useMemo(() => toValues(mode, fields, diameter), [mode, fields, diameter]);
  const valuesKey = JSON.stringify(values);
  const [current, setCurrent] = useState(() => Math.max(0, tomograms.findIndex((t) => t.scores)));
  // What the server answered for the current values
  const [counts, setCounts] = useState<Record<string, Count>>(data.counts ?? {});
  const [curve, setCurve] = useState<Curve | null>(data.curve ?? null);
  const [scoreCurve, setScoreCurve] = useState<ScoreCurve | null>(data.scoreCurve ?? null);
  const [countsKey, setCountsKey] = useState(valuesKey);
  const [shown, setShown] = useState<Shown | null>(data.shown ?? null);
  // The tomograms counted (their peaks found) for the diameter in use
  const [analysed, setAnalysed] = useState<Set<string>>(
    () => new Set(tomograms.filter((t) => t.analysed).map((t) => t.name)));
  const [failed, setFailed] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [all, setAll] = useState(false);

  useEffect(() => {
    if (values) onChange(values);
    // onChange is a new function on each render of the dialog
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [valuesKey]);

  // The requests go one at a time (the server reads a score map for each
  // tomogram not counted yet); the answer of older values is not shown, and
  // the one of another diameter is not used at all
  const chain = useRef<Promise<void>>(Promise.resolve());
  const latest = useRef(valuesKey);
  latest.current = valuesKey;
  const latestDiameter = useRef(diameter);
  latestDiameter.current = diameter;
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);
  // The value left when the way of giving the cut-off was changed, and the
  // one it became: going back without changing it gives the value left
  // (e.g. 1 false positive, not the 0.994 of its rounded score)
  const swapped = useRef<{ from: Mode; left: string; became: string } | null>(null);

  const ask = (asked: Values, key: string, tomogram: string | null, analyse: string | null) => {
    if (!preview) return Promise.resolve();
    const peaks = diameter;
    chain.current = chain.current.then(async () => {
      if (!alive.current || peaks !== latestDiameter.current || (key !== latest.current && !analyse)) return;
      if (analyse) setBusy(analyse);
      const res = await preview({ ...asked, tomogram, analyse: analyse ? [analyse] : [] })
        .catch((e) => ({ errors: [String(e?.message ?? e)] }) as any);
      if (!alive.current) return;
      if (analyse) setBusy(null);
      if (peaks !== latestDiameter.current) return;
      if (res?.errors?.length) {
        if (key === latest.current) setErrors(res.errors);
        // Count all stops: the error is not of this tomogram (those are
        // warnings), so the next request would fail as well, without end
        if (analyse) setAll(false);
        return;
      }
      const d = res?.data ?? {};
      const names = Object.keys(d.counts ?? {});
      setAnalysed((s) => (names.every((n) => s.has(n)) ? s : new Set([...s, ...names])));
      if (analyse && !names.includes(analyse)) {
        const why = (res?.warnings ?? []).find((w: string) => w.startsWith(analyse)) ?? "not counted";
        setFailed((f) => ({ ...f, [analyse]: why }));
      }
      if (key !== latest.current) return;
      setErrors([]);
      setCounts(d.counts ?? {});
      setCurve(d.curve ?? null);
      setScoreCurve(d.scoreCurve ?? null);
      setCountsKey(key);
      if (d.shown) setShown((s) => (s && s.name === d.shown.name && s.diameter === d.shown.diameter
        && s.x.length === d.shown.x.length ? { ...s, count: d.shown.count } : d.shown));
    });
    return chain.current;
  };

  /** Another particle diameter: other peaks, so nothing is counted yet. */
  const applyDiameter = () => {
    const next = diameterText.trim();
    const d = number(next);
    if (next === diameter.trim() || (d != null && !(Number.isFinite(d) && d > 0))) return;
    setDiameter(next);
    setAnalysed(new Set());
    setFailed({});
    setCounts({});
    setCurve(null);
    setScoreCurve(null);
    setShown(null);
    setAll(false);
    setErrors([]);
  };

  const t = tomograms[current];
  const tName = t?.name ?? null;
  const tReady = Boolean(t && analysed.has(t.name));
  // The counts of the values (after a pause) and the selected tomogram,
  // counted first if it was not
  useEffect(() => {
    if (!values || !t) return undefined;
    const needs = t.scores && !analysed.has(t.name) && !failed[t.name] ? t.name : null;
    const timer = setTimeout(() => { void ask(values, valuesKey, t.name, needs); }, needs ? 0 : DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // ask only depends on refs and the preview of the open wizard
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [valuesKey, tName, tReady]);

  // Count all: the next tomogram not counted, while it is on
  const pending = tomograms.filter((x) => x.scores && !analysed.has(x.name) && !failed[x.name]);
  const nextName = pending[0]?.name ?? null;
  useEffect(() => {
    if (!all || !values) return;
    if (!nextName) { setAll(false); return; }
    if (busy) return;
    void ask(values, valuesKey, tName, nextName);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all, nextName, busy]);

  const pane = useLoad<any>(t?.pane?.path, t?.pane?.payload);
  const content = pane.status === "ready" ? (pane.data?.paneContent ?? pane.data) : null;
  const peaks = shown && t && shown.name === t.name ? shown : null;
  // The peaks of the tomogram are its particles in the viewer: the same
  // object while they are the same list, so the viewer keeps its state
  const peaksKey = peaks ? `${peaks.name}:${peaks.diameter}:${peaks.x.length}` : "";
  const viewerData = useMemo(
    () => (content ? { ...content, coordinates: peaks ? { x: peaks.x, y: peaks.y, z: peaks.z } : undefined } : null),
    // peaks follows peaksKey
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [content, peaksKey]);
  const upToDate = countsKey === valuesKey;
  const tCount = t ? counts[t.name] : undefined;
  const nShown = peaks ? Math.min(peaks.x.length, tCount?.count ?? peaks.count) : 0;
  const nNext = peaks ? Math.min(peaks.x.length, nShown + nextCount(nShown)) - nShown : 0;
  const coordinateSets = useMemo(() => {
    if (!peaks) return null;
    // The best of the peaks that do not pass the cut-off, to see what a
    // lower one would add
    const next = nShown + nextCount(nShown);
    return { set: peaks.x.map((_v, i) => (i < nShown ? 0 : i < next ? 1 : 2)), sets: SETS };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [peaksKey, nShown]);

  if (!t) return <Alert severity="info">The picking job has no tomograms.</Alert>;

  const names = Object.keys(counts);
  const total = names.reduce((a, n) => a + counts[n].count, 0);
  const lower = names.some((n) => counts[n].below);
  const inputAnalysed = tomograms.filter((x) => counts[x.name]).reduce((a, x) => a + x.picks, 0);
  const inputAll = tomograms.reduce((a, x) => a + x.picks, 0);
  const withMaps = tomograms.filter((x) => x.scores).length;
  // About how many in the whole set, by the particles of the input
  const estimate = names.length < withMaps && inputAnalysed > 0
    ? Math.round(total * inputAll / inputAnalysed) : null;
  const go = (i: number) => setCurrent(Math.max(0, Math.min(tomograms.length - 1, i)));
  const set = (k: keyof Fields) => (e: { target: { value: string } }) =>
    setFields((f) => ({ ...f, [k]: e.target.value }));

  const clampFp = (v: number) => Math.min(floorFp, Math.max(fpMin, v));
  const fieldOf = (m: Mode): keyof Fields => (m === "fp" ? "false_positives" : "min_score");
  /** The other way of giving the cut-off, from what it is now in the
   * selected tomogram. */
  const changeMode = (m: Mode | null) => {
    if (!m || m === mode) return;
    const back = swapped.current;
    if (back && back.from === m && fields[fieldOf(mode)] === back.became) {
      setFields((f) => ({ ...f, [fieldOf(m)]: back.left }));
      swapped.current = { from: mode, left: back.became, became: back.left };
    } else if (upToDate && tCount && !tCount.below && (m === "score" || tCount.falsePositives)) {
      const became = m === "score" ? String(round4(tCount.cutoff))
        : String(round3(clampFp(tCount.falsePositives!)));
      swapped.current = { from: mode, left: fields[fieldOf(mode)], became };
      setFields((f) => ({ ...f, [fieldOf(m)]: became }));
    } else {
      swapped.current = null;
    }
    setMode(m);
  };

  const fp = values?.false_positives ?? null;
  const score = values?.min_score ?? null;
  // The scores of the slider: those of the curve (from the lowest score the
  // peaks are complete down to, to the highest peak)
  const scoreLow = scoreCurve?.scores[0] ?? null;
  const scoreHigh = scoreCurve ? scoreCurve.scores[scoreCurve.scores.length - 1] : null;
  const diameterWrong = (() => { const d = number(diameterText); return d != null && !(Number.isFinite(d) && d > 0); })();
  // The cut-off of the job of the input coordinates: the one of its params
  // or (about) the one its particles show when they do not follow it
  const cutAbout = Boolean(data.jobCutoff?.about);
  const jobCut = (cutAbout ? "about " : "")
    + (data.jobCutoff?.min_score != null ? `score ${data.jobCutoff.min_score}`
      : data.jobCutoff?.false_positives != null ? `${data.jobCutoff.false_positives} false positives` : "no cut-off")
    + (cutAbout ? " (from its particles)" : "");
  const inputJob: string = data.input || data.job;
  const jobTitle = `${inputJob === data.job ? `Score maps of ${data.job}` : `Coordinates of ${inputJob}, score maps of ${data.job}`}`
    + ` (${data.label}). `
    + (cutAbout
      ? `The particles of the job go under the cut-off of its parameters (${data.jobCutoff.params}): it ran with `
        + `another one, e.g. set by the launcher of the program. The cut-off they show: ${jobCut.replace(" (from its particles)", "")}`
      : `Cut-off of the job: ${jobCut}`)
    + `${data.jobDiameter ? `; diameter ${data.jobDiameter} Å` : ""}.`;

  // What the cut-off is the other way, in the selected tomogram
  const sigmas = tCount?.sigmas ? `${tCount.sigmas.toFixed(2)} σ` : "";
  const relation = !tCount || !upToDate ? null : mode === "fp"
    ? <>Selected tomogram: score <b>{tCount.cutoff.toFixed(4)}</b>{sigmas ? ` (${sigmas})` : ""}.</>
    : <>Selected tomogram: {sigmas ? `${sigmas}, ` : ""}
        {tCount.falsePositives != null && tCount.falsePositives < 0.01 ? "under" : "about"} <b>{
        tCount.falsePositives == null ? "?" : tCount.falsePositives >= 0.01 ? round3(tCount.falsePositives) : "0.01"
      }</b> false positives.</>;

  const items = tomograms.map((x): TomogramListItem => {
    const c = counts[x.name];
    return {
      name: x.name,
      status: !x.scores ? "no score map"
        : failed[x.name] ? "could not be counted"
        : busy === x.name ? "reading its score map…"
        : c ? `${fmt(c.count)}${c.below ? "+" : ""} particles (input: ${fmt(x.picks)})`
        : `not counted yet (input: ${fmt(x.picks)})`,
      done: Boolean(c),
      alert: !x.scores || Boolean(failed[x.name]),
    };
  });

  // Particles of the counted tomograms against the cut-off, as it is given
  const xs = mode === "fp" ? curve?.falsePositives : scoreCurve?.scores;
  const ys = mode === "fp" ? curve?.particles : scoreCurve?.particles;
  const complete = (mode === "fp" ? curve?.complete : scoreCurve?.complete) ?? [];
  const mark = mode === "fp" ? fp : score;
  const figure = xs && ys && xs.length && names.length ? {
    data: [
      { type: "scatter", mode: "lines", x: xs, y: ys, line: { width: 2, color: "#2a9d8f" },
        hovertemplate: mode === "fp" ? "%{x} false positives<br>%{y} particles<extra></extra>"
          : "score %{x}<br>%{y} particles<extra></extra>" },
      // Where the cut-off of some tomogram is under its peaks: a lower bound
      { type: "scatter", mode: "markers", hoverinfo: "skip",
        x: xs.filter((_v, i) => !complete[i]), y: ys.filter((_v, i) => !complete[i]),
        marker: { size: 5, color: "#e9c46a" } },
    ],
    layout: {
      margin: { l: 52, r: 10, t: 8, b: 36 }, showlegend: false,
      xaxis: { type: mode === "fp" ? "log" : "linear", tickfont: { size: 10 },
               title: { text: mode === "fp" ? "False positives per tomogram" : "Score cut-off", font: { size: 11 } } },
      yaxis: { title: { text: "Particles", font: { size: 11 } }, tickfont: { size: 10 }, rangemode: "tozero" },
      shapes: mark != null ? [{ type: "line", x0: mark, x1: mark, yref: "paper", y0: 0, y1: 1,
                                line: { width: 1.5, color: "#e76f51", dash: "dash" } }] : [],
    },
    config: { displayModeBar: false },
  } : null;

  return (
    <Box sx={{ display: "flex", gap: 2, alignItems: "stretch", height: ROW_HEIGHT, minHeight: 420 }}>
      <Box sx={{ flex: "0 0 360px", display: "flex", flexDirection: "column", gap: 0.75, minHeight: 0,
                 "& > *": { flexShrink: 0 } }}>
        {/* One line (cut when it does not fit, whole in its tooltip), also
            for the hint of a diameter not applied yet: nothing below moves */}
        {diameterText.trim() !== diameter.trim() && !diameterWrong ? (
          <Typography variant="caption" color="warning.main" noWrap sx={{ lineHeight: 1.35 }}>
            Press Enter to find the peaks of this diameter.
          </Typography>
        ) : (
          <Typography variant="caption" color="text.secondary" noWrap sx={{ lineHeight: 1.35 }}
                      title={jobTitle}>
            <b>{inputJob}</b> · job: {jobCut}{data.jobDiameter ? `, ${data.jobDiameter} Å` : ""}
          </Typography>
        )}

        <Box sx={{ display: "flex", gap: 1, mt: 1 }}>
          <Tooltip describeChild title={data.distanceFixed
            ? "pyTME with a distance between peaks given in the form: the diameter does not change the peaks."
            : "Two particles are not closer than its radius. Another diameter gives other peaks: the "
              + "tomograms are counted again (Enter to apply)."}>
            <span style={{ flex: 1, display: "flex" }}>
              <WizardField label="Particle diameter (Å)" value={diameterText} disabled={Boolean(data.distanceFixed)}
                           onChange={(e) => setDiameterText(e.target.value)} onBlur={applyDiameter}
                           onKeyDown={(e) => { if (e.key === "Enter") applyDiameter(); }}
                           placeholder={data.jobDiameter ? `job's: ${data.jobDiameter}` : "job's"}
                           error={diameterWrong}
                           inputProps={{ "aria-label": "Particle diameter", inputMode: "decimal" }}
                           sx={{ flex: 1 }} />
            </span>
          </Tooltip>
          <WizardField label="Max / tomogram" value={fields.max_particles} onChange={set("max_particles")}
                       placeholder="job's" error={Number.isNaN(number(fields.max_particles))}
                       inputProps={{ "aria-label": "Maximum particles per tomogram", inputMode: "numeric" }}
                       sx={{ flex: 1 }} />
        </Box>

        <Box sx={{ display: "flex", gap: 1, alignItems: "center", mt: 0.5 }}>
          <Typography sx={{ fontSize: 12.5 }}>Cut-off by</Typography>
          <ToggleButtonGroup size="small" exclusive value={mode} onChange={(_e, m) => changeMode(m)}
                             aria-label="Cut-off by"
                             sx={{ "& .MuiToggleButton-root": { py: 0.25, px: 1, fontSize: 12, textTransform: "none" } }}>
            <ToggleButton value="fp" title={FP_HELP}>False positives</ToggleButton>
            <ToggleButton value="score" title={SCORE_HELP}>Score</ToggleButton>
          </ToggleButtonGroup>
          {mode === "fp" ? (
            <WizardField label="Per tomogram" value={fields.false_positives} onChange={set("false_positives")}
                         error={!(Number(fields.false_positives) > 0)}
                         inputProps={{ "aria-label": "False positives", inputMode: "decimal" }} sx={{ flex: 1 }} />
          ) : (
            <WizardField label="Score" value={fields.min_score} onChange={set("min_score")}
                         error={fields.min_score.trim() === "" || !(Number(fields.min_score) >= 0)}
                         inputProps={{ "aria-label": "Score cut-off", inputMode: "decimal" }} sx={{ flex: 1 }} />
          )}
        </Box>
        <Box sx={{ px: 1 }}>
          {mode === "fp" ? (
            <Slider size="small" aria-label="False positives (log scale)"
                    min={Math.log10(fpMin)} max={Math.log10(floorFp)} step={0.05}
                    value={Math.log10(clampFp(fp ?? 1))}
                    onChange={(_e, v) => setFields((f) => ({ ...f, false_positives: String(round3(10 ** (v as number))) }))}
                    valueLabelDisplay="auto" valueLabelFormat={(v) => String(round3(10 ** v))}
                    marks={[-2, -1, 0, 1, 2, 3, 4].filter((m) => m >= Math.log10(fpMin) && m <= Math.log10(floorFp))
                      .map((m) => ({ value: m, label: String(10 ** m) }))}
                    sx={{ py: 1, mb: 1.5, "& .MuiSlider-markLabel": { fontSize: 10, top: 22 } }} />
          ) : (
            <Slider size="small" aria-label="Score cut-off"
                    disabled={scoreLow == null || scoreHigh == null}
                    min={scoreLow ?? 0} max={scoreHigh ?? 1} step={0.001}
                    value={Math.min(scoreHigh ?? 1, Math.max(scoreLow ?? 0, score ?? scoreLow ?? 0))}
                    onChange={(_e, v) => setFields((f) => ({ ...f, min_score: String(round4(v as number)) }))}
                    valueLabelDisplay="auto"
                    marks={scoreLow != null && scoreHigh != null
                      ? [scoreLow, scoreHigh].map((m) => ({ value: m, label: m.toFixed(2) })) : []}
                    sx={{ py: 1, mb: 1.5, "& .MuiSlider-markLabel": { fontSize: 10, top: 22 } }} />
          )}
        </Box>
        {/* Always two lines, in both ways of giving the cut-off and at any
            value: the plot below does not move (the whole explanation is
            the tooltip of each way) */}
        <Typography variant="caption" color="text.secondary"
                    sx={{ mt: -0.5, lineHeight: "16px", height: 32, overflow: "hidden" }}>
          {mode === "fp" ? "Wrong picks expected by chance in each tomogram. "
            : "The same score cut-off in every tomogram. "}
          {relation}
        </Typography>

        <Box aria-live="polite" sx={{ opacity: upToDate ? 1 : 0.5 }}>
          <Typography noWrap sx={{ fontSize: 15, fontWeight: 600, lineHeight: 1.3 }}>
            {fmt(total)}{lower ? "+" : ""} particles
            <Typography component="span" sx={{ fontSize: 12.5, fontWeight: 400 }}>
              {" "}in {names.length} of {withMaps} tomograms (input: {fmt(inputAnalysed)})
            </Typography>
          </Typography>
          {/* Its line is kept while there is no estimate */}
          <Typography variant="caption" color="text.secondary" noWrap sx={{ display: "block", minHeight: 20 }}>
            {estimate != null
              ? `About ${fmt(estimate)} in the ${withMaps} tomograms (input: ${fmt(inputAll)})` : "\u00a0"}
          </Typography>
        </Box>
        {!values && <Alert severity="error" sx={{ py: 0, fontSize: 12 }}>Check the values of the cut-off.</Alert>}
        {errors.map((e, i) => <Alert key={i} severity="error" sx={{ py: 0, fontSize: 12 }}>{e}</Alert>)}

        <Box sx={{ height: 150 }}>
          {figure ? (
            <Plot {...figure} height={150}
                  onClick={(e: any) => {
                    const x = e?.points?.[0]?.x;
                    if (!(x > 0)) return;
                    setFields((f) => (mode === "fp" ? { ...f, false_positives: String(round3(x)) }
                      : { ...f, min_score: String(round4(x)) }));
                  }} />
          ) : (
            <Typography variant="caption" color="text.secondary">
              The particles of the counted tomograms against the cut-off, once a tomogram is counted.
            </Typography>
          )}
        </Box>

        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <Typography variant="subtitle2" sx={{ flex: 1 }}>
            Tomograms ({tomograms.length}): counted ({names.length})
            {withMaps < tomograms.length && (
              <>, <Box component="span" sx={{ color: "error.main" }}>
                no score map ({tomograms.length - withMaps})</Box></>
            )}
          </Typography>
          {(pending.length > 0 || all) && (
            <Tooltip describeChild title={COUNT_ALL_HELP}>
              <Button size="small" variant="outlined" onClick={() => setAll((a) => !a)}
                      startIcon={all ? <CircularProgress size={12} color="inherit" /> : undefined}
                      sx={{ textTransform: "none", py: 0, fontSize: 12 }}>
                {all ? `Stop (${pending.length} left)` : `Count all (${pending.length})`}
              </Button>
            </Tooltip>
          )}
        </Box>
        <TomogramList items={items} current={current} onSelect={go} />
        <TomogramNav name={t.name} title={t.path} current={current} count={tomograms.length} onGo={go} />
        <Typography variant="caption" color={tCount?.below ? "warning.main" : "text.secondary"}
                    sx={{ mt: -0.5, lineHeight: 1.35, minHeight: 32 }}>
          {!t.scores ? "This tomogram has no score map."
            : failed[t.name] ? failed[t.name]
            : !tCount ? (busy === t.name ? "Reading its score map (some seconds, only the first time)…" : "Not counted yet.")
            : tCount.below
              ? `The cut-off (${tCount.cutoff.toFixed(4)}) is below the lowest score read from the map `
                + `(${tCount.floor.toFixed(4)}): at least ${fmt(tCount.count)} particles.`
              : `Green: the ${fmt(tCount.count)} particles this cut-off picks. Orange: the ${fmt(nNext)} best peaks `
                + "it leaves out (not picked), the first that a lower cut-off would add."}
        </Typography>
      </Box>

      <Box sx={{ flex: "1 1 520px", minWidth: 0, position: "relative" }}>
        {pane.status === "error" ? (
          <Alert severity="error">Could not load {t.name}: {pane.error.message}</Alert>
        ) : !viewerData ? (
          <Box sx={{ display: "flex", alignItems: "center", gap: 1, p: 2 }}>
            <CircularProgress size={20} /><Typography variant="body2">Loading {t.name}…</Typography>
          </Box>
        ) : (
          // A new tomogram needs a new viewer, and so do its peaks when they
          // come after it (the viewer shows the particles it starts with);
          // it fills the height of the row
          <VolumeViewer key={`${t.name}:${peaks ? 1 : 0}`} data={viewerData} {...(content.viewerConfig ?? {})}
                        height="fill" initialTab="slices" tools={{ select: false }}
                        coordinateSets={coordinateSets} />
        )}
      </Box>
    </Box>
  );
}
