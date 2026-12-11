// src/components/viewers/volume/picking.ts
//
// What the pick tool of VolumeSlices edits (e.g. the particles picked by
// hand in ManualPickWizard; server: emwrap.base.manual_pick): points in the
// volume, each one drawn on every section as the circle where the slice
// cuts the sphere of the particle size, so it can be centred along the
// three axes.
//
// A pick is in voxels as the particles of the viewer (VolumeCoordinates):
// its centre is at (x + 0.5, y + 0.5, z + 0.5) of the sections (voxel i
// spans [i, i + 1)), so a pick on voxel i is the particle i of a job.
import { HV, type Axis, type Vec3 } from "./volumeMath";

/** A picked point; `set`: its index in the sets of the picks (their color).
 * The other fields are the host's (e.g. a label), kept as they are. */
export type VolumePick = { x: number; y: number; z: number; set?: number } & Record<string, unknown>;

/** Sphere radius (voxels) of the marker when the host gives no size. */
export const PICK_RADIUS = 8;

const round1 = (v: number) => Math.round(v * 10) / 10;

/** Color of the picks without a set color. */
export const PICK_COLOR = "#ffd60a";

/** Stroke the path of a pick marker so it shows on any tomogram: a dark
 * line under the colored one. A tomogram is a grey noise with black and
 * white grains of the size of the line, so a color alone is lost where the
 * grains have its lightness; the dark edge gives the contrast on the light
 * ones and the (light, saturated) color on the dark ones. */
export function strokePick(ctx: CanvasRenderingContext2D, color: string, width: number) {
  ctx.strokeStyle = "rgba(0, 0, 0, 0.7)";
  ctx.lineWidth = width + 2;
  ctx.stroke();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.stroke();
}

/** The color of the selected pick, whatever its set: one color for the
 * selection (a green that shows on the grey of a tomogram, where white is
 * lost), so the sets of a host should not use a green. */
export const PICK_SELECTED_COLOR = "#4cd964";

/** Where the slice `index` of section a cuts the sphere (radius R, voxels)
 * of a pick: its centre in the section (h, v) and the radius of the circle
 * (voxels), null when the slice does not reach it. `off`: the slices from
 * the pick to the slice. */
export function pickSection(p: VolumePick, a: Axis, index: number, R: number):
  { h: number; v: number; r: number; off: number } | null {
  const off = index - p[a];
  if (Math.abs(off) >= R) return null;
  const [ha, va] = HV[a];
  return { h: p[ha] + 0.5, v: p[va] + 0.5, r: Math.sqrt(R * R - off * off), off };
}

/** The pick under (h, v) of the slice `index` of section a, or -1: the
 * nearest centre within half of its circle (at least minVox, the pointer
 * tolerance in voxels), so a click near the edge of a circle still makes a
 * new pick (packed particles). */
export function hitPick(picks: VolumePick[], a: Axis, index: number, R: number,
                        h: number, v: number, minVox: number): number {
  let best = -1, bd = Infinity;
  picks.forEach((p, i) => {
    const s = pickSection(p, a, index, R);
    if (!s) return;
    const d = Math.hypot(s.h - h, s.v - v);
    if (d <= Math.max(minVox, s.r / 2) && d < bd) { bd = d; best = i; }
  });
  return best;
}

/** Whether the point (h, v) of section a is in the volume (not on the
 * margin a view can show around it). */
export function inVolume(a: Axis, h: number, v: number, dim: Vec3): boolean {
  const [ha, va] = HV[a];
  return h >= 0 && v >= 0 && h <= dim[ha] && v <= dim[va];
}

/** A pick with its centre at (h, v) of section a (the slice is kept),
 * inside the volume: its centre is never out of the centres of the first
 * and last voxels (coordinates 0 to n - 1, never -0.5), on the three axes. */
export function movePick(p: VolumePick, a: Axis, h: number, v: number, dim: Vec3): VolumePick {
  const [ha, va] = HV[a];
  const inside = (c: number, n: number) => round1(Math.max(0, Math.min(n - 1, c)));
  // The slice is only brought into the volume (not rounded)
  return { ...p, [ha]: inside(h - 0.5, dim[ha]), [va]: inside(v - 0.5, dim[va]),
           [a]: Math.max(0, Math.min(dim[a] - 1, p[a])) };
}

/** A new pick at (h, v) of the slice `index` of section a, with the host's
 * fields for new picks. */
export function newPick(a: Axis, index: number, h: number, v: number, dim: Vec3,
                        template?: Record<string, unknown> | null): VolumePick {
  return movePick({ ...(template ?? {}), x: 0, y: 0, z: 0, [a]: index }, a, h, v, dim);
}

/** The voxel (the sliders' position) of a pick. */
export function pickVoxel(p: VolumePick, dim: Vec3): Vec3 {
  const vox = (a: Axis) => Math.max(0, Math.min(dim[a] - 1, Math.floor(p[a] + 0.5)));
  return { x: vox("x"), y: vox("y"), z: vox("z") };
}
