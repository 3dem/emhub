// src/components/projects/HostViewFrame.tsx
//
// A view of the project rendered by the host (ProjectService.getHostViews):
// its page in an iframe over the graph area of the project page.  The page
// is of the host's origin and may set the iframe's style itself, e.g. fixed
// over the whole window while it shows a dialog; so the frame is placed
// outside the paint containment of the graph area (a containing block that
// would clip it).  It is unmounted when another view is selected, which
// stops the page (its timers) too.
import type { HostView } from "@/services/ProjectService";
import styles from "./HostViewFrame.module.css";

export function HostViewFrame({ view }: { view: HostView }) {
  return (
    <div className={styles.host}>
      <iframe className={styles.frame} src={view.url} title={view.title || view.label} />
    </div>
  );
}
