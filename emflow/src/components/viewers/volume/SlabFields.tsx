// src/components/viewers/volume/SlabFields.tsx
//
// More display options of VolumeViewer's Slices, in its Display (eye)
// panel: the slab (the mean of that many slices around the shown one, read
// by the host: less noise than a single slice) and the contrast and
// brightness of the section images (1: as the host sends them).
import styles from "../VolumeViewer.module.css";

type SlabProps = {
  /** Slices averaged (1: a single slice). */
  slab: number;
  /** Size of a slice along Z (Å, null: unknown). */
  angpix: number | null;
  onChange: (slab: number) => void;
};

/** Most slices of the slab slider. */
export const SLAB_MAX = 30;

/** The slab slider. */
export function SlabFields({ slab, angpix, onChange }: SlabProps) {
  const thick = angpix ? ` (${Math.round(slab * angpix)} Å)` : "";
  return (
    <div className={styles.panelSub}
         title="Slices averaged around the shown one: thicker shows less noise, but mixes what is above and below">
      <span>Slab: {slab <= 1 ? "1 slice" : `${slab} slices${thick}`}</span>
      <input type="range" min={1} max={SLAB_MAX} step={1} value={slab}
             onChange={(e) => onChange(Number(e.target.value))} />
    </div>
  );
}

type ContrastProps = {
  contrast: number;
  brightness: number;
  onChange: (patch: { contrast?: number; brightness?: number }) => void;
};

/** The contrast and brightness sliders, with a reset. */
export function ContrastFields({ contrast, brightness, onChange }: ContrastProps) {
  return (
    <>
      <div className={styles.panelSub} title="Contrast of the section images">
        <span>Contrast: {contrast.toFixed(1)}</span>
        <input type="range" min={0.5} max={3} step={0.1} value={contrast}
               onChange={(e) => onChange({ contrast: Number(e.target.value) })} />
      </div>
      <div className={styles.panelSub} title="Brightness of the section images">
        <span>Brightness: {brightness.toFixed(1)}</span>
        <input type="range" min={0.5} max={2} step={0.1} value={brightness}
               onChange={(e) => onChange({ brightness: Number(e.target.value) })} />
      </div>
      {(contrast !== 1 || brightness !== 1) && (
        <button type="button" className={styles.panelLink} onClick={() => onChange({ contrast: 1, brightness: 1 })}>
          Reset contrast and brightness
        </button>
      )}
    </>
  );
}
