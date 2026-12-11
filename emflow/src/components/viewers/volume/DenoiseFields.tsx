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
  /** Size of a voxel (Å, null: unknown): the sigma is also shown as the
   * resolution kept, about 5.3 sigma (where the filter falls to a half). */
  angpix?: number | null;
  onChange: (patch: Partial<DenoiseOptions>) => void;
};

/** The denoise checkbox and sigma. */
export function DenoiseFields({ on, sigma, angpix, onChange }: Props) {
  const kept = angpix ? ` (to about ${Math.round(5.3 * sigma * angpix)} Å)` : "";
  return (
    <>
      <label className={styles.panelRow}>
        <input type="checkbox" checked={on} onChange={(e) => onChange({ on: e.target.checked })} />
        Denoise (Gaussian low-pass)
      </label>
      <fieldset className={styles.panelGroup} disabled={!on}>
        <div className={styles.panelSub} title="Standard deviation of the Gaussian, in voxels: larger is smoother">
          <span>Sigma: {sigma.toFixed(1)} voxels{kept}</span>
          <input type="range" min={0.5} max={4} step={0.5} value={sigma}
                 onChange={(e) => onChange({ sigma: Number(e.target.value) })} />
        </div>
      </fieldset>
    </>
  );
}
