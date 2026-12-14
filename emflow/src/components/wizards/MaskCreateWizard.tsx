// Parameters of a 3D mask created from a map (server:
// emwrap.base.wizards.MaskCreateWizard, e.g. emw-relion-mask_create): the
// initial threshold, lowpass, extend, soft edge and invert on the left, and
// the map in a VolumeViewer (3D volume first, and Slices) with a tentative
// mask over it on the right. The tentative mask is computed by the server
// (preview, numpy on the map downscaled to about 100 px) when the user
// presses Re-calculate; it is only a guide, the job runs relion_mask_create.
import { useEffect, useMemo, useState } from "react";
import { Box, Slider, Typography } from "@mui/material";
import type { VolumeMask } from "@/components/viewers/VolumeViewer";
import type { WizardComponentProps } from "./WizardDialog";
import { WizardField, WizardFlag, WizardMapLine, WizardStatus, mapDetails } from "./WizardFields";
import { PreviewViewer, RecalculateControls, useWizardPreview } from "./WizardPreview";

type Values = {
  threshold: number | null;
  lowpass: number | null;
  extend: number;
  soft_edge: number;
  invert: boolean;
};

export const num = (text: string): number | null => {
  const v = parseFloat(text);
  return Number.isFinite(v) ? v : null;
};
export const fmt = (v: number | null | undefined, digits = 4) =>
  v == null || !Number.isFinite(v) ? "" : String(Number(v.toPrecision(digits)));

export default function MaskCreateWizard({ inputs, data, onChange, preview }: WizardComponentProps) {
  const [values, setValues] = useState<Values>(() => ({
    threshold: inputs.threshold ?? null,
    lowpass: inputs.lowpass ?? null,
    extend: inputs.extend ?? 0,
    soft_edge: inputs.soft_edge ?? 0,
    invert: Boolean(inputs.invert),
  }));
  // Typed text of the number fields (an unfinished number is kept)
  const [texts, setTexts] = useState(() => ({
    threshold: fmt(values.threshold), lowpass: fmt(values.lowpass),
    extend: String(values.extend), soft_edge: String(values.soft_edge),
  }));
  const { data: shown, outdated, status, recalculate } = useWizardPreview(values, data, preview);
  const mask = shown.mask ?? null;
  const fraction: number | null = shown.mask_fraction ?? null;
  useEffect(() => {
    onChange(values);
    // onChange is a new function on each render of the dialog
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [values]);

  const setText = (name: keyof typeof texts, text: string, value: number | null, integer = false) => {
    setTexts((t) => ({ ...t, [name]: text }));
    if (name === "lowpass") setValues((v) => ({ ...v, lowpass: value && value > 0 ? value : null }));
    else if (value != null) setValues((v) => ({ ...v, [name]: integer ? Math.round(value) : value }));
  };

  const volume = data.volume ?? {};
  const viewerData = useMemo(() => ({
    dimensions: volume.dimensions,
    voxelSize: volume.voxelSize,
    density: volume.density ?? null,
  }), [volume]);
  const viewerMask = useMemo<VolumeMask | null>(
    () => (mask ? { type: "map", density: mask, threshold: 0.5, label: "tentative" } : null), [mask]);
  // The 3D volume starts at the threshold of the mask
  const defaults = useMemo(() => ({ iso: { threshold: inputs.threshold ?? undefined, dust: 100 } }),
    [inputs.threshold]);

  const [lo, hi] = data.value_range ?? [0, 1];
  const binning = data.binning ?? 1;
  const dims = volume.dimensions as number[] | undefined;

  return (
    <Box sx={{ display: "flex", gap: 2.5, alignItems: "flex-start", flexWrap: "wrap" }}>
      <Box sx={{ flex: "0 0 280px", display: "flex", flexDirection: "column", gap: 2 }}>
        <WizardMapLine path={volume.path} details={mapDetails(dims, data.angpix ? fmt(data.angpix, 4) : null)} />

        {/* The threshold and its slider over the values of the map */}
        <Box>
          <WizardField label="Initial threshold" fullWidth value={texts.threshold}
                       onChange={(e) => setText("threshold", e.target.value, num(e.target.value))} />
          <Box sx={{ px: 1, mt: 0.5 }}>
            <Slider size="small" min={lo} max={hi} step={(hi - lo) / 400 || 0.001}
                    value={values.threshold ?? lo} aria-label="Initial threshold" sx={{ display: "block", py: 1 }}
                    onChange={(_e, v) => setText("threshold", fmt(v as number), v as number)} />
          </Box>
          <Box sx={{ display: "flex", justifyContent: "space-between", px: 0.25,
                     fontSize: 11.5, lineHeight: 1.2, color: "text.secondary" }}>
            <span>{fmt(lo)}</span><span>map values</span><span>{fmt(hi)}</span>
          </Box>
        </Box>

        <WizardField label="Lowpass filter (Å)" value={texts.lowpass} placeholder="none"
                     onChange={(e) => setText("lowpass", e.target.value, num(e.target.value))}
                     helperText="Optional, applied before the threshold" />
        <Box sx={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 1.5 }}>
          <WizardField label="Extend (px)" value={texts.extend} type="number"
                       onChange={(e) => setText("extend", e.target.value, num(e.target.value), true)}
                       helperText="Negative: shrink" />
          <WizardField label="Soft edge (px)" value={texts.soft_edge} type="number"
                       inputProps={{ min: 0 }}
                       onChange={(e) => setText("soft_edge", e.target.value, num(e.target.value), true)}
                       helperText="0: binary mask" />
        </Box>
        <WizardFlag label="Invert the mask" checked={values.invert}
                    onChange={(invert) => setValues((v) => ({ ...v, invert }))} />

        <WizardStatus>
          <RecalculateControls outdated={outdated} status={status} recalculate={recalculate}
                               disabled={!preview || values.threshold == null}
                               done={fraction != null ? `Tentative mask: ${(fraction * 100).toFixed(1)}% of the box` : ""} />
          <Typography variant="caption" color="text.secondary">
            A tentative mask, computed on the map downscaled
            {binning > 1 ? ` ${binning}× ` : " "}with approximate edges, to help choose the parameters.
            The job creates the mask with relion_mask_create.
          </Typography>
        </WizardStatus>
      </Box>

      <PreviewViewer computing={status.computing} data={viewerData} defaults={defaults} mask={viewerMask} />
    </Box>
  );
}
