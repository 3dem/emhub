// src/components/viewers/PositionLink.ts
//
// Authors: Daniel Marchan Torres (danielmarchan3@gmail.com)
//
// The same place in several volume viewers (e.g. the cells of a grid with
// `linked`: a tomogram and the score map of its picking, on the same grid):
// the position the user chooses in one, and the zoom and place of its
// slices, are set in the others. A viewer that joins later (a cell opened
// afterwards) starts at the place of the others.
import { createContext, useCallback, useContext, useEffect, useRef } from "react";
import type { VolumeViewerHandle } from "./VolumeViewer";
import type { ZoomWindow } from "./volume/VolumeSlices";

type Position = { x: number; y: number; z: number };
type Member = { setPosition: (p: Position) => void; setZoomWindow: (w: ZoomWindow) => void };

export type PositionLink = {
  /** The position chosen in the viewer `from`, for the others. */
  publish: (from: object, p: Position) => void;
  /** The window of the Z section of the viewer `from`, for the others. */
  publishZoom: (from: object, w: ZoomWindow) => void;
  /** The last position and window chosen (null: none yet). */
  last: () => { position: Position | null; zoom: ZoomWindow | null };
  /** Returns the function that leaves the link. */
  join: (who: object, member: Member) => () => void;
};

export function createPositionLink(): PositionLink {
  const members = new Map<object, Member>();
  let position: Position | null = null;
  let zoom: ZoomWindow | null = null;
  return {
    publish: (from, p) => {
      position = { ...p };
      members.forEach((m, who) => { if (who !== from) m.setPosition(p); });
    },
    publishZoom: (from, w) => {
      zoom = { ...w };
      members.forEach((m, who) => { if (who !== from) m.setZoomWindow(w); });
    },
    last: () => ({ position, zoom }),
    join: (who, member) => {
      members.set(who, member);
      return () => { members.delete(who); };
    },
  };
}

/** Set by a container whose volume viewers share their position. */
export const PositionLinkContext = createContext<PositionLink | null>(null);

/** For a VolumeViewer inside a link: its `ref`, `onSelect` and
 * `onZoomWindow` (undefined without a link). What another viewer sets is
 * not sent back. */
export function useLinkedPosition(): {
  ref: (handle: VolumeViewerHandle | null) => void;
  onSelect: ((p: Position) => void) | undefined;
  onZoomWindow: ((w: ZoomWindow) => void) | undefined;
} {
  const link = useContext(PositionLinkContext);
  const handle = useRef<VolumeViewerHandle | null>(null);
  const me = useRef({});
  // The viewer shows up (maybe after the others moved): at their place
  const ref = useCallback((h: VolumeViewerHandle | null) => {
    handle.current = h;
    if (!h || !link) return;
    const { position, zoom } = link.last();
    if (position) h.setPosition(position);
    if (zoom) h.setZoomWindow(zoom);
  }, [link]);
  useEffect(() => {
    if (!link) return undefined;
    return link.join(me.current, {
      setPosition: (p) => handle.current?.setPosition(p),
      setZoomWindow: (w) => handle.current?.setZoomWindow(w),
    });
  }, [link]);
  const onSelect = useCallback((p: Position) => link?.publish(me.current, p), [link]);
  const onZoomWindow = useCallback((w: ZoomWindow) => link?.publishZoom(me.current, w), [link]);
  return { ref, onSelect: link ? onSelect : undefined, onZoomWindow: link ? onZoomWindow : undefined };
}
