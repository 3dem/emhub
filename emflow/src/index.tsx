// src/index.tsx
//
// Library entry. Builds to a UMD bundle (dist/emflow.js) exposing the global
// `EMFlow`, plus a single stylesheet (dist/emflow.css) whose rules are all
// scoped under `.emflow-root` (see postcss.config.js).
//
//   EMFlow.mount(name, {container, props, ...})   any registered component
//   EMFlow.mountProjectPage({container, service, projectName, header?, view?, onViewChange?})
//   EMFlow.components                              names that can be mounted
//   EMFlow.DataLoader                              data access (DataLoader.emhub())
//   EMFlow.Plotly                                  the bundled plotly.js
import "./pages/Dashboard/projects/ProjectPage.css";

import { Toaster } from "react-hot-toast";

import { DragProvider } from "./components/protocol/DragContext";
import ProjectPage, { type ProjectPageProps } from "./pages/Dashboard/projects/ProjectPage";
import VolumeViewer from "./components/viewers/VolumeViewer";
import Plot from "./components/viewers/Plot";
import ImageSlider from "./components/viewers/ImageSlider";
import TableViewerContent from "./components/viewers/TableViewerContent";
import TiltSeriesViewer from "./components/viewers/TiltSeriesViewer";
import TableViewerGrid from "./components/viewers/TableViewerGrid";
import ClusterJobDialog from "./components/protocol/ClusterJobDialog";
import CreateTomoProjectDialog from "./components/projects/CreateTomoProjectDialog";
import ShareProjectDialog from "./components/projects/ShareProjectDialog";
import { mountComponent, type MountableComponent, type MountOptions, type Mounted } from "./widget/mount";
import { ROOT_CLASS } from "./widget/constants";
import { DataLoader } from "./data/DataLoader";
import { Plotly } from "./lib/plot";
import { APP_VERSION, WIDGET_BUILD_TIMESTAMP } from "./buildInfo";
import type { ThemeMode } from "./context/ThemeContext";
import type { ProjectHeaderInfo } from "./components/projects/ProjectHeader";

export type { ProjectService } from "./services/ProjectService";
export type { ThemeMode } from "./context/ThemeContext";
export type { MountOptions, Mounted } from "./widget/mount";
export type { DataLoaderOptions } from "./data/DataLoader";
export type { VolumeViewerProps, VolumeViewerHandle } from "./components/viewers/VolumeViewer";
export type { PlotProps } from "./components/viewers/Plot";
export type { ClusterJobInspection, JobProfileRun } from "./services/ProjectService";
export type { ProjectHeaderInfo, ProjectHeaderAction } from "./components/projects/ProjectHeader";
export type {
  CreateTomoProjectDialogProps,
  TomoProjectValues,
  ShareUser,
  TomoLinkedJobsCheck,
} from "./components/projects/CreateTomoProjectDialog";
export type { ShareProjectDialogProps, ProjectSharing } from "./components/projects/ShareProjectDialog";
export type { ShareRowInfo, TomoShareRow } from "./components/projects/ShareUsersField";

/** Components that hosts can mount by name with `mount()`. */
const COMPONENTS: Record<string, MountableComponent> = {
  ProjectPage: {
    component: ProjectPage,
    fill: true,
    wrap: (children) => (
      <>
        <DragProvider>{children}</DragProvider>
        <Toaster
          position="bottom-left"
          containerStyle={{ zIndex: 999999 }}
          toastOptions={{
            style: { width: "420px", maxWidth: "420px", whiteSpace: "normal", background: "#f5f0ee" },
            duration: 5000,
          }}
        />
      </>
    ),
  },
  VolumeViewer: { component: VolumeViewer },
  Plot: { component: Plot },
  ImageSlider: { component: ImageSlider },
  /** A tilt series pane ({kind: "tiltSeries"}, prop content) with its alignment. */
  TiltSeriesViewer: { component: TiltSeriesViewer },
  /** Any table-viewer pane content ({kind: "imageSlider" | "plotly" | "text" ...}). */
  TableViewerContent: { component: TableViewerContent },
  /** A grid pane ({kind: "grid", layout, cells}), filling the container. */
  TableViewerGrid: { component: TableViewerGrid, fill: true },
  /** The job dialog of the protocol cards (where a job runs, its process or
   *  cluster job, schedule log and resource usage), props {open, protocolId,
   *  onClose, inspect: (protocolId) => Promise<ClusterJobInspection>}; e.g.
   *  the rows of the EMhub Computing Summary page. */
  JobInspector: { component: ClusterJobDialog },
  /** The new tomography project dialog, props {open, onClose, create,
   *  browseRoot, listDir, previewEntry, listUsers, defaults, onCreated} (see CreateTomoProjectDialog);
   *  e.g. the "New project" button of the EMhub tomo projects page. With
   *  props.jobs it is the "New Project from Selection" of the project page. */
  CreateTomoProjectDialog: { component: CreateTomoProjectDialog },
  /** Share an existing project with other users, props {open, onClose, title,
   *  projectKey, load, listUsers, save, onSaved} (see ShareProjectDialog); e.g.
   *  the "Share" action of the EMhub tomo project page and projects list. */
  ShareProjectDialog: { component: ShareProjectDialog },
};

export const components = Object.keys(COMPONENTS);

/** Mount a registered component (see `components`) in a host element. */
export function mount<P extends object = Record<string, unknown>>(
  name: string,
  options: MountOptions<P>,
): Mounted<P> {
  const entry = COMPONENTS[name];
  if (!entry) {
    throw new Error(`emflow: unknown component '${name}' (available: ${components.join(", ")})`);
  }
  return mountComponent<P>(entry, options);
}

export type MountProjectPageOptions = Omit<MountOptions<never>, "props" | "fill"> & {
  /** Host data service (see ProjectService in src/services/ProjectService.ts). */
  service: unknown;
  /** Project identifier passed to service.fetchProject(). */
  projectName?: string | number;
  /** Alias of projectName. */
  projectId?: string | number;
  theme?: ThemeMode;
  /** Project header: a two-row card (title, job counts, path, tags and
   *  actions, then the toolbar) instead of the toolbar alone. */
  header?: ProjectHeaderInfo;
  /** View to start with: "tree", "tree-lr", "grid", "table" or a host view
   *  id (ProjectPageProps.view), e.g. the one the host remembers. */
  view?: string;
  /** Called with the view the user selects, e.g. to remember it. */
  onViewChange?: (view: string) => void;
};

/** The project page (graph, forms, viewers) of one project. */
export function mountProjectPage(options: MountProjectPageOptions) {
  const projectName = String(options.projectName ?? options.projectId ?? "");
  if (!projectName) {
    throw new Error("emflow: missing projectName/projectId");
  }
  const { header, view, onViewChange, ...rest } = options;
  return mount<ProjectPageProps>("ProjectPage", {
    ...rest,
    props: {
      projectName,
      ...(header ? { header } : {}),
      ...(view ? { view } : {}),
      ...(onViewChange ? { onViewChange } : {}),
    },
  });
}

export { DataLoader, Plotly };
export const version = APP_VERSION;
/** What this bundle supports, for a host that may load an older one.
 *  showView: the project page takes update({showView: {view, url?}}). */
export const capabilities = { showView: true };
export const buildTimestamp = WIDGET_BUILD_TIMESTAMP;
export const rootClass = ROOT_CLASS;

if (typeof window !== "undefined") {
  // EMhub's own charts use the global Plotly: the bundled one serves them too
  const w = window as unknown as { Plotly?: unknown };
  if (!w.Plotly) w.Plotly = Plotly;
  // eslint-disable-next-line no-console
  console.log(
    `[emflow] ready under window.EMFlow (v${APP_VERSION ?? "?"}${
      WIDGET_BUILD_TIMESTAMP ? `, built ${WIDGET_BUILD_TIMESTAMP}` : ""
    })`,
  );
}
