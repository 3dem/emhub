// src/components/viewers/volume/DenoiseFields.tsx
//
// The denoise options of VolumeViewer, in the Display (eye) panel of the
// Slices (tomograms) and 3D planes: on/off and the sigma of the
// Gaussian low-pass (voxels). Zoomed sections are filtered by the host on
// their full-resolution voxels, the rest (slice images, 3D planes) here.
import styles from "../VolumeViewer.module.css";

export type DenoiseOptions = {
  on: boolean;
  /** Gaussian sigma, voxels. */
  sigma: number;
};

type Props = DenoiseOptions & {
  onChange: (patch: Partial<DenoiseOptions>) => void;
};

/** The denoise checkbox and sigma. */
export function DenoiseFields({ on, sigma, onChange }: Props) {
  return (
    <>
      <label className={styles.panelRow}>
        <input type="checkbox" checked={on} onChange={(e) => onChange({ on: e.target.checked })} />
        Denoise (Gaussian low-pass)
      </label>
      <fieldset className={styles.panelGroup} disabled={!on}>
        <div className={styles.panelSub} title="Standard deviation of the Gaussian, in voxels: larger is smoother">
          <span>Sigma: {sigma.toFixed(1)} voxels</span>
          <input type="range" min={0.5} max={4} step={0.5} value={sigma}
                 onChange={(e) => onChange({ sigma: Number(e.target.value) })} />
        </div>
      </fieldset>
    </>
  );
}
