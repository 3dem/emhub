// src/components/viewers/volume/trackball.ts
//
// Camera control shared by the 3D tabs of VolumeViewer: drag to rotate freely
// (trackball, no limits), right-drag / shift+drag (or `isPan`) to move, wheel
// to zoom. The camera orbits `target` at distance `radius`.
import * as THREE from "three";

export type TrackballOptions = {
  /** Called after every change of the view (the owner renders). */
  onChange: () => void;
  /** A click: pointer up with almost no motion (left button). */
  onClick?: (e: PointerEvent) => void;
  /** Drags move the view instead of rotating it (e.g. the pan tool). */
  isPan?: () => boolean;
  /** Farthest zoom out. */
  maxRadius: number;
};

/** Angle of the first view of the planes over the Z plane (40 degrees). */
const PLANES_ELEVATION = (40 * Math.PI) / 180;

export class Trackball {
  quat = new THREE.Quaternion();
  readonly target = new THREE.Vector3();
  radius = 1;
  /** True while a drag is in progress. */
  dragging = false;

  constructor(private readonly el: HTMLElement, private readonly o: TrackballOptions) {
    this.attach();
  }

  /**
   * The first view of `target` from distance `radius`, with x to the
   * right. The world is the voxel space, which is right handed.
   * - `front`: down the Z axis (from the last Z slices) with y up, as
   *   ChimeraX opens a map and as the Z section is drawn: the same picture
   *   as there.
   * - Else the view of the planes of a tomogram: from the front (the first
   *   Y) and above (the last Z slices), `PLANES_ELEVATION` over the Z
   *   plane, with z up. The Z plane lies as a floor seen from above, with
   *   x to the right and y away as in its section, and the Y plane stands
   *   behind it as its section is drawn (x right, z up).
   */
  reset(target: THREE.Vector3, radius: number, front = false) {
    this.target.copy(target);
    this.radius = radius;
    const c = new THREE.PerspectiveCamera();
    if (front) {
      c.up.set(0, 1, 0);
      c.position.set(0, 0, 1);
    } else {
      c.up.set(0, 0, 1);
      c.position.set(0, -Math.cos(PLANES_ELEVATION), Math.sin(PLANES_ELEVATION));
    }
    c.lookAt(0, 0, 0);
    this.quat = c.quaternion.clone();
  }

  /** Places the camera. */
  apply(camera: THREE.Camera) {
    camera.quaternion.copy(this.quat);
    camera.position.copy(this.target).add(new THREE.Vector3(0, 0, this.radius).applyQuaternion(this.quat));
  }

  private attach() {
    const el = this.el;
    el.style.cursor = "grab";
    let drag: { x: number; y: number; sx: number; sy: number; moved: number } | null = null;
    el.addEventListener("contextmenu", (e) => e.preventDefault());
    el.addEventListener("pointerdown", (e) => {
      el.setPointerCapture(e.pointerId);
      drag = { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, moved: 0 };
      this.dragging = true;
      el.style.cursor = "grabbing";
    });
    el.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.x = e.clientX;
      drag.y = e.clientY;
      drag.moved = Math.max(drag.moved, Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy));
      const right = new THREE.Vector3(1, 0, 0).applyQuaternion(this.quat);
      const up = new THREE.Vector3(0, 1, 0).applyQuaternion(this.quat);
      if (e.buttons & 2 || e.shiftKey || this.o.isPan?.()) {
        // Pan along the camera plane
        const k = this.radius * 0.0015;
        this.target.addScaledVector(right, -dx * k).addScaledVector(up, dy * k);
      } else {
        // Free trackball rotation around the camera axes, with no limits
        const q = new THREE.Quaternion()
          .setFromAxisAngle(up, -dx * 0.008)
          .multiply(new THREE.Quaternion().setFromAxisAngle(right, -dy * 0.008));
        this.quat.premultiply(q).normalize();
      }
      this.o.onChange();
    });
    el.addEventListener("pointerup", (e) => {
      el.style.cursor = "grab";
      const was = drag;
      drag = null;
      this.dragging = false;
      if (was && was.moved < 4 && e.button === 0) this.o.onClick?.(e);
      else this.o.onChange();
    });
    el.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        this.radius = Math.max(10, Math.min(this.o.maxRadius, this.radius * Math.exp(e.deltaY * 0.001)));
        this.o.onChange();
      },
      { passive: false },
    );
  }
}
