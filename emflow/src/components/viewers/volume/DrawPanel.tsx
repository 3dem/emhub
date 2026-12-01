// src/components/viewers/volume/DrawPanel.tsx
//
// The mask drawing tools of VolumeViewer's Slices tab (with a host
// `onDrawing`, e.g. MaskDrawWizard), in their own box in the free cell
// right of the Y section: the contour tool (Z sections), the border tool
// (lamella borders, Y / X sections) and the move tool (the whole drawing,
// any section): one line each (what it is for and on which sections), its
// instructions in a tooltip (the help icon, also the button's title) to
// keep the box small; and what is drawn. The contours are edited on their
// own Z slices: under the Contours line, the previous / next contour slice
// and, on a slice without one, "Contour here" (the interpolated outline as
// an editable contour).
import { ChevronLeft, ChevronRight, CircleHelp, Move, PenTool, Plus, SeparatorHorizontal } from "lucide-react";
import { useState, type ReactNode } from "react";
import styles from "../VolumeViewer.module.css";
import type { Mode } from "./VolumeSlices";
import { contourSlices, type SliceDrawing } from "./maskDrawing";

type Tool = "contour" | "border" | "move";

type Props = {
  mode: Mode;
  drawing: SliceDrawing | null;
  /** Choose a tool (the active one again: none). */
  onTool: (t: Tool) => void;
  /** The current Z slice. */
  z: number;
  /** Go to a Z slice (a contour's). */
  onGoToZ: (z: number) => void;
  /** A contour on the current slice from the interpolated region; false if
   * there is no region there. */
  onContourHere: () => boolean;
};

export default function DrawPanel({ mode, drawing, onTool, z, onGoToZ, onContourHere }: Props) {
  // The slice where "Contour here" found no region
  const [noRegion, setNoRegion] = useState<number | null>(null);
  const borders = drawing?.borders ?? [];
  const count = (side: string) => borders.filter((b) => b.side === side).length;
  const zs = contourSlices(drawing);
  const here = zs.indexOf(z);
  const prev = [...zs].reverse().find((k) => k < z), next = zs.find((k) => k > z);
  const tool = (t: Tool, icon: ReactNode, label: string, where: string, help: string) => (
    <button type="button" className={`${styles.drawTool} ${mode === t ? styles.active : ""}`}
            aria-pressed={mode === t} onClick={() => onTool(t)} title={help}>
      <span className={styles.drawToolHead}>
        {icon}<b>{label}</b><span>{where}</span>
        <CircleHelp size={13} className={styles.drawToolHelp} aria-label={`Help: ${help}`} />
      </span>
    </button>
  );
  return (
    <div className={styles.drawPanel} role="group" aria-label="Mask drawing">
      <div className={styles.drawTitle}>Mask drawing</div>
      {tool("contour", <PenTool size={14} />, "Contours", "Z slices",
            "Click points around the region, click the first one to close. Drag a point to move it, "
            + "right-click to remove it. A contour is edited on its own Z slice: this button goes to the "
            + "last one edited (or the nearest), the arrows below to the previous / next one.")}
      {zs.length > 0 && (
        <div className={styles.drawNav} role="group" aria-label="Contour slices">
          <button type="button" disabled={prev == null} onClick={() => prev != null && onGoToZ(prev)}
                  title={prev != null ? `Previous contour: Z ${prev}` : "No contour below"}
                  aria-label="Previous contour">
            <ChevronLeft size={14} />
          </button>
          <span>{here >= 0 ? `Z ${z} · contour ${here + 1} / ${zs.length}`
            : `${zs.length} contour${zs.length > 1 ? "s" : ""}, none on Z ${z}`}</span>
          <button type="button" disabled={next == null} onClick={() => next != null && onGoToZ(next)}
                  title={next != null ? `Next contour: Z ${next}` : "No contour above"}
                  aria-label="Next contour">
            <ChevronRight size={14} />
          </button>
        </div>
      )}
      {zs.length > 0 && here < 0 && (
        <button type="button" className={styles.drawHere}
                onClick={() => setNoRegion(onContourHere() ? null : z)}
                title="Add a contour on this slice from the interpolated shape (its outline), to correct it here">
          <Plus size={13} /> Contour here (Z {z})
        </button>
      )}
      {noRegion === z && here < 0 && <div className={styles.drawCounts}>No region on this slice.</div>}
      {tool("border", <SeparatorHorizontal size={14} />, "Lamella borders", "Y / X slices",
            "Click the start and the end of the lower and of the upper border. Drag an end, right-click a line to remove it.")}
      {tool("move", <Move size={14} />, "Move mask", "all slices",
            "Drag on any slice to move all the contours and borders together. Undo goes back step by step.")}
      <div className={styles.drawCounts}>
        {drawing?.contours.length ?? 0} contours · borders: lower {count("low")}, upper {count("high")}
      </div>
    </div>
  );
}
