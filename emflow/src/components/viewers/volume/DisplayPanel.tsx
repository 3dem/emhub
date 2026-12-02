// src/components/viewers/volume/DisplayPanel.tsx
//
// The display options of VolumeViewer, in a panel opened by the Display (eye)
// button of each tab: inverted contrast, the slice lines (Slices), the outline
// of the box and the background color of the three.js scenes (3D tabs). Only
// the options given (not undefined) are shown; a tab adds its own below them
// (`children`, e.g. the volume and denoise of the 3D planes).
import { useId, type ReactNode } from "react";
import styles from "../VolumeViewer.module.css";

export type SceneBackground = "black" | "white";

/** Clear color of the three.js scenes for each background. */
export const BACKGROUND_COLORS: Record<SceneBackground, number> = {
  black: 0x111418,
  white: 0xffffff,
};

export type DisplayOptions = {
  inverted: boolean;
  /** Draw the slice lines (crosshair) of the Slices. */
  showLines: boolean;
  /** Draw the outline (edges) of the volume box. */
  showBox: boolean;
  background: SceneBackground;
};

type Props = Partial<DisplayOptions> & {
  /** Note under the options (what the inversion does in this tab). */
  note?: string;
  /** More options of the tab, each section below a line. */
  children?: ReactNode;
  onChange: (patch: Partial<DisplayOptions>) => void;
};

export default function DisplayPanel({
  inverted, showLines, showBox, background, note, children, onChange,
}: Props) {
  const name = useId();
  const check = (key: "inverted" | "showLines" | "showBox", value: boolean | undefined, label: string) =>
    value !== undefined && (
      <label className={styles.panelRow}>
        <input type="checkbox" checked={value} onChange={(e) => onChange({ [key]: e.target.checked })} />
        {label}
      </label>
    );
  return (
    <div className={styles.panel} role="dialog" aria-label="Display">
      {check("inverted", inverted, "Invert the contrast")}
      {check("showLines", showLines, "Show the slice lines (crosshair)")}
      {check("showBox", showBox, "Show box outline")}
      {background !== undefined && (
        <div className={styles.panelRow} role="radiogroup" aria-label="Background">
          Background:
          {(["black", "white"] as const).map((b) => (
            <label key={b} className={styles.panelInline}>
              <input type="radio" name={name} checked={background === b}
                     onChange={() => onChange({ background: b })} />
              {b === "black" ? "Black" : "White"}
            </label>
          ))}
        </div>
      )}
      {note && <div className={styles.panelNote}>{note}</div>}
      {children}
    </div>
  );
}
