// src/components/viewers/ViewerExpandedContext.ts
//
// Authors: Daniel Marchan Torres (danielmarchan3@gmail.com)
//
// True inside a container shown over the whole browser window (the viewer
// pane of a table in full screen, TableViewerPane): its viewers take all
// the room they are given, with no size cap, as when they are expanded
// themselves.
import { createContext } from "react";

export const ViewerExpandedContext = createContext(false);

/** Marks an element that takes the next Escape key (an expanded viewer, an
 * open panel of it): a container in full screen leaves the key to it. */
export const ESCAPE_OWNER_ATTR = "data-emf-escape";
