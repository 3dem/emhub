# Embedding, data, styles and EMhub integration

## Mount API

Any registered component (`EMFlow.components`: `ProjectPage`, `VolumeViewer`,
`Plot`, `ImageSlider`, `TiltSeriesViewer`, `TableViewerContent`, `TableViewerGrid`, `JobInspector`,
`CreateTomoProjectDialog`, `ShareProjectDialog`) is mounted the same way. `CreateTomoProjectDialog` is mounted by EMhub's tomo
projects page on the first "New project" (`#tp-create-host`, opened again with `update({open: true, ...})`).
`ShareProjectDialog` is mounted by `templates/tomo_share_dialog.html` (included by the tomo project page,
`tomo_session.html`, and the tomo projects list) on the first `shareTomoProject(entry_id, title, project_id)`
(`#tomo-share-host`, then `update({open: true, projectKey: entry_id, ...})`): the header action "Share"
(`icon: "share"`) of the project page and the "Share" item of the cards and rows of the list, both only for
the users who can modify the entry. Transport: `/api/get_entry_sharing` (`load`), `/api/list_share_users`
(`listUsers`) and `/api/set_entry_sharing` (`save`, the whole table; new emails must be active users). With
a bundle without the component it opens the entry form (its Sharing table).
`JobInspector` is the job dialog of the protocol cards (`ClusterJobDialog`), props `{open, protocolId,
onClose, inspect}`: EMhub's Computing Summary page (`computing_summary.html`) mounts it on the first row
click, `inspect` posting to `/api/inspect_cluster_job` with the page's project selector, and opens it
again with `update({open: true, protocolId})`:

```js
const h = EMFlow.mount("VolumeViewer", {
  container: "#viewer",              // element or selector
  props: { source: { path, payload }, tools: { ruler: false } },
  loader: EMFlow.DataLoader.emhub(), // optional: DataLoader or its options
  theme: "auto",                     // "auto" | "light" | "dark" (see Theme below)
  fill: false,                       // true: fill the container height
  service: undefined,                // a ProjectService, for components that need it
  cssHref: undefined,                // optional: emflow adds the <link> once
});
h.update({ info: "..." });           // merge props, re-render
h.instance.setPosition({ x: 10 });   // imperative API (forwardRef components)
h.unmount();                         // also automatic when the container leaves the DOM

EMFlow.mountProjectPage({ container: "#project-page-host", service: svc,
                          projectName: String(project_id),
                          header: window.project_header });  // optional
```

`header` (`ProjectHeaderInfo`) turns on the two-row page header inside the
widget: `{title, path?, back?: {href, label?}, tags?: [{name, color?}],
info?, actions?: [{label, icon?, href?, target?, onClick?, danger?, title?}],
icon?: "project" | "workflow", jobCounts?: "status" |
"total" | "none", toolbar?: {tags?, protocols?, workflows?}}`. EMhub's
`project_widget_bootstrap.html` passes `window.project_header`, defined by
`tomo_session.html` (project page) and the editor of
`processing_tomo_workflows.html` (workflow icon, total jobs, no Tags and no Workflows panel). The
host page should then drop its own title bar and the card frame around the
host element; the root is transparent and the canvas has its own panel.

Each mount creates: the shell `div.emflow-root` inside the container, an
overlay root `div.emflow-root.emflow-overlays` on `<body>`, an emotion cache
(key `emflow`) inside the shell, a React root, and the providers (theme,
overlay, DataLoader, error boundary; ProjectService when `service` is
given). `unmount()` removes all of them, and a MutationObserver does it when
the host replaces the container content (jQuery `.html()`), so templates need
no cleanup. Many mounts per page are fine; only ProjectPage renders
`#emflow-portal-root`, so keep one project page per page and do not use the
Radix dialogs (`components/ui`) in the other components.

The project page fills the container (`fill: true`), so the host must give it
a height (EMhub fits it to the window, see below). The other components take
their content height; VolumeViewer with `height: "fill"` fits the container
height instead of the window.

## DataLoader (`src/data/`)

The way components fetch data from the backend, with the host choosing the
transport:

```js
new EMFlow.DataLoader({ request: (path, payload, { signal }) => promise });  // host transport
new EMFlow.DataLoader({ baseUrl, wrapPayload, unwrapResponse, headers });   // fetch POST JSON
EMFlow.DataLoader.emhub();   // EMhub API: body {attrs: payload}, throws the response `error`;
                             // without options one shared loader (shared cache)
```

`load(path, payload)` caches responses (LRU, `maxEntries` 200) and shares a
request in flight; `image(src)` decodes and caches images (url or base64);
`invalidate(prefix?)`. Components get the mount's loader with
`useDataLoader()` / `useLoad(path, payload, {cache?})`. The cache is keyed by
path + payload only, so a request for a file that can change (e.g. a job run
again) must carry its version: EMhub's `volume_density_source` and
`volume_crop_source` add `version` ('<mtime_ns>-<size>', revalidated on NFS),
and `VolumeViewerDialog` loads its small pane (`/api/get_volume_viewer`) with
`cache: false` so each open gets the current versions. Without `loader` a mount uses a
shared default (fetch, no base url). VolumeViewer and Plot take a
`source: {path, payload}`; VolumeViewer accepts EMhub's
`resolve_table_view_pane` response (`{paneContent}`) directly.

## How EMhub loads it

- `templates/main_javascript.html` adds `emflow.css` and `emflow.js` to every
  page (where the plotly.js CDN script was), with `url_for_static()` (file
  mtime as `?v=`), so a rebuilt bundle is always reloaded. `window.EMFlow`
  and `window.Plotly` are then available to every template.
- `project_widget_shell.html`: the card and `#project-page-host` only.
- `project_widget_bootstrap.html`: mounts the project page with `svc` and
  `project_id` from the svc template (it still loads the bundle itself if
  `window.EMFlow` is missing), and unmounts it when a containing Bootstrap
  modal is hidden. It sets the height of `#project-page-host` to what is left
  of the window below it (minus the card padding and footer), refitted on
  window/content resize, so the EMhub page does not scroll (`85vh` inside a
  modal). It remembers the view of each project in this browser
  (localStorage `emhub:projectView:<project path>`, from `onViewChange`) and
  mounts the page with it (`view`); a `view` argument in the page address
  (the Dashboard button of the Tomography projects page: `otf-dashboard`)
  wins once and is taken out of the address, so a reload shows the view
  selected since. After the mount, `window.showProjectView(view, url?)`
  shows a view from the host code: `handle.update({showView: {view, url?}})`
  (ProjectPage prop, a new object per request; `url` replaces the address of
  that host view, e.g. the Dashboard of another tilt analysis job; told to
  `onViewChange`). It returns false when `EMFlow.capabilities.showView` is
  missing (an older bundle). The shell template removes the `.dashboard-wrapper` min-height
  while the viewer is shown.
- Host views (`getHostViews`): EMhub pages rendered with `/main?embed=1`
  (`main_embed.html`: the content without top bar, sidebar and footer). The
  theme follows the project page through the `storage` event of
  `emflow:theme`. While a Bootstrap modal is open the embed page sets the
  iframe (`window.frameElement`) fixed over the window (z-index 2000) and
  transparent, keeping its content in a box at the iframe's place, so the
  dialog and its backdrop cover the whole window; back in place when the
  last modal is hidden. That box is `position: relative` (moved to the
  iframe's place), never `fixed`: a fixed box is a stacking context and the
  dialogs inside it end under Bootstrap's backdrop. The embed page has the
  color scheme of the iframe element in the dark theme (`color-scheme:
  dark`): with different ones the browser paints the iframe opaque. To load
  fast it skips the libraries marked `{% if not embed %}` in
  `main_javascript.html` and `main_stylesheet.html` (calendar, charts,
  DataTables, ace...): 12 scripts instead of 54, none from other
  servers; a content that needs one of those must load it itself. Its
  console line `[emhub embed] page ready in ... ms, content in ... ms` tells
  where the load time went.
- Volume viewers: `tomo_otf_view.html` (`otfOrthoViewer`, the pane from
  `resolve_table_view_pane` as `data` with its `viewerConfig` spread in the
  props, so the tomogram is the same view as in the project tables: slices
  and 3D planes, no 3D volume tab) and `processing_tomogram_card.html`
  mount `VolumeViewer`.
- Theme of the mounts: `theme: "auto"` (default) is the theme chosen in the
  project page (localStorage `emflow:theme`), else the host page's (`dark`
  class or `data-theme="dark"` on html / body). A host with a theme of its
  own gives it (`"light"` / `"dark"`) and gets it whatever was chosen in the
  project page: the OTF dashboard mounts its two viewers with
  `theme: otfTheme()` (its `otf-dark` class, which emflow does not see) and
  gives their box the background of that emflow theme
  (`.otf-viewer-body > .emflow-root { background: var(--background) }`). The
  dashboard follows EMhub's theme (no button of its own); it is not changed
  while the tilt series window (a modal) is open, so the mounted viewers
  need no update.
- Tilt series viewer: `tomo_otf_view.html` (`otfViewer`, a `tiltSeries`
  pane of the `aligned-slices` action with the stack and the series STAR in
  the row cells; `otfViewStack`) mounts `TiltSeriesViewer` in the tilt
  series window's "Alignment & tomogram" tab with `fit` and `expandable`,
  and the mount option `fill: true` (without it the shell is as high as its
  content, so `fit` has nothing to fill). The stack panel is
  `flex: 1 1 460px`, at most 760px; its body is kept as high as the tomogram
  viewer's by `otfAlignViewers`, else `min(70vh, 720px)`.
- Built files live in EMhub's `emhub/static/libs/js/emflow.js` and
  `emhub/static/libs/css/emflow.css` (committed); `./build_and_copy.sh`
  updates them (`EMHUB_LIBS` to override the target). `./track.sh off`
  marks them `assume-unchanged`, so local builds stay out of commits;
  `./track.sh on` before committing a new bundle.

## Plotly

plotly.js 3 (`plotly.js-dist-min`) is bundled once and used three ways: the
`Plot` component (react-plotly.js), `EMFlow.Plotly`, and `window.Plotly`
(set only if the page has none), which serves EMhub's own charts
(`emhub_charts.js` GridSquareCard and CTF plot, the OTF dashboard and
tilt-series pages: `newPlot`, `react`, `relayout`, `purge`, `Plots.resize`,
events). Those calls render the same as with plotly.js 2.32 (checked with
each of their figures). The one breaking change of 3.x that matters here:
**titles must be objects** (`title: {text: "..."}`); a string `title` (layout
or axis) is ignored. EMhub's figures already use objects, and emflow
normalizes the figures it renders (`normalizeTitles` in `Plot.tsx`).

## Portals and overlays

| Renders outside the viewer box | Goes to |
| --- | --- |
| MUI `Dialog`, `Menu`, `Popover`, `Popper`, `Tooltip`, `Select`, `Autocomplete` | overlay root (MUI theme default `container`) |
| `ProtocolsDrawer` | overlay root (`useOverlayRoot()`) |
| Radix `Dialog`, `DropdownMenu`, `ContextMenu` (`components/ui/*`) | `#emflow-portal-root` (inside ProjectPage) |
| `RemoteFileDialog` | `#emflow-portal-root` (creates it on `<body>` with the root class if missing) |
| `react-hot-toast` | inside the shell (fixed position) |

A new component that portals must use one of these targets. A nested MUI
`ThemeProvider` must get its theme from `useEmflowMuiTheme(options)`.

## CSS isolation (`postcss.config.js`, `vite.config.ts`)

- All selectors are prefixed with `.emflow-root` (`:root`, `html`, `body`
  become the root; `.dark X` becomes `.emflow-root.dark X, .emflow-root .dark X`).
- Tailwind v4 cascade layers are flattened (layered CSS always loses against
  EMhub's unlayered Bootstrap).
- Tailwind utilities whose names are also Bootstrap 4 `!important` utilities
  (spacing `m*-N`/`p*-N`, `border*`, `rounded*`, `shadow*`, `bg-*`, `text-*`,
  `flex-*`, `overflow-*`, `float-*`, `align-*`, `w/h-25..100`,
  `visible`/`invisible`) and all variant utilities (`hover:`, `dark:`, `md:`)
  are emitted with `!important`. Custom CSS (ProjectPage.css, modules) is not.
- `@keyframes` are renamed `emflow-*`; CSS modules are `emflow_<name>_<hash>`.
- MUI inputs keep `box-sizing: content-box` (`.MuiInputBase-input` in
  `ProjectPage.css`): EMhub adds `emflow.css` at the end of `<body>`, after
  the emotion styles of a mount placed earlier in the page, and the global
  `* { box-sizing: border-box }` would collapse the text fields there.
- Responsive layouts follow the widget width, not the window: the widget is
  narrower than the window in EMhub (sidebar, padding). The ProjectPage
  header uses container queries (`.pp-headerContainer`, `@container
  pp-header`: one row from 1400px, two rows below, stacked under 600px);
  prefer `@container` over `@media (max-width)` for widget layouts.
- Tailwind preflight is not included (host base styles apply); Tailwind only
  scans `src/` (`source("../../..")` in ProjectPage.css).
- `dark:` utilities follow the `dark` class (`@custom-variant dark`), never
  the OS preference.
- Dialogs and viewers use the neutral color tokens of `ProjectPage.css`
  (`--emf-white`, `--emf-slate-50..900`, `--emf-gray-50..900` and the accents
  `--emf-teal-*`, `--emf-indigo-*`, `--emf-error-*`, `--emf-pane-bg`...):
  their light values are the Tailwind colors they replaced, reversed in
  `.emflow-root.dark` (with `color-scheme: dark` for scrollbars and native
  inputs). Use them instead of literal light greys, so a component follows
  the widget theme; keep literal colors for surfaces dark in both themes
  (dialog headers) and canvas drawing (CSS variables do not work there).
- Dark mode keeps the meaning of the light colors, so nothing changes role
  between themes: the workflow cards keep their status hues as deep tints
  (`.status-*` in `ProtocolNodeCard.module.css`: finished green, saved /
  new cyan, launched periwinkle, failed red, running amber, scheduled /
  interactive yellow; a collapsed group a stronger green), the minimap uses
  the same tints (`statusColorMapDark` in `ProjectPage.tsx`), the graph
  edges are `--emf-graph-edge` (light slate, muted in dark: behind the
  cards in both), and the MUI palette keeps the light accents in dark
  (`ACCENTS` in `widget/overlay.tsx`: primary #1976d2, success, error), so
  Save / Launch / Close, sliders and checkboxes look the same. The protocol
  form tabs are a raised box over the blue underline in both themes, and
  its groups (Launchers, Queue...) slate tints of the navy form, the header
  one step above the box (no neutral greys in dark). SVG
  icons use `fill="currentColor"` (no hard `color`/`fill` on their paths),
  so they follow the text color.
- MUI text fields: MUI sizes its input as a content box (the height of the
  text + padding), and the reset of the widget (`.emflow-root * { box-sizing:
  border-box }` in `ProjectPage.css`) has the specificity of MUI's own input
  class. In EMhub `emflow.css` is linked in the body, after the styles MUI
  adds to the head, so the reset won there (not in `npm run dev`, where the
  order is the other one: check sizes in `/dev/umd.html`) and a small
  `TextField` was a 23 px box instead of 40 px. The rule next to the reset
  (`.emflow-root .MuiInputBase-input { box-sizing: content-box }`) keeps
  MUI's box for every field: do not remove it, and size a field with the
  padding and font of `"& .MuiInputBase-input"` in `sx` (e.g. `WizardField`
  of `wizards/WizardFields.tsx`; the protocol form rows have their own
  sizes in `ProtocolFormRenderers.tsx`).
- MUI surfaces in dark (dialogs such as the wizards, menus, selects) are the
  widget navy (`DARK_SURFACES` in `widget/overlay.tsx`: paper #111827,
  default #0b1220, no elevation overlay), not MUI's grey. EMhub's
  `style.css` colors every `label` (#71748d) and `h1`-`h6` (#3d405c) for its
  light page; in dark they inherit the text color around them
  (`:where(.emflow-root.dark) label, h1...` in `ProjectPage.css`, with the
  host's specificity so class rules still win). Do not rely on a bare
  `label` or heading taking the theme color without it.
- Selected table rows (TableViewerPane, rows and child rows) use
  `--emf-row-selected` / `-hover` / `-accent` (the left bar): indigo, so they
  stand apart from the teal table headers in both themes.
- EMhub's `static/libs/css/style.css` hid every radio button until 2026-11
  (`.product-colors input[type=checkbox], input[type=radio] { display: none }`,
  the second selector unscoped; now scoped to `.product-colors`). Older EMhub
  installs still have it, so a component with native radios shows them
  itself, e.g. TiltSeriesViewer's `.root input[type="radio"] { display:
  inline-block }`.

Audit after style changes: every rule of `dist/emflow.css` must start with
`.emflow-root` (except `@keyframes` contents, `@font-face`, `@property`), and
there must be no `@layer`. The dev pages load Bootstrap 4 to spot collisions.

## Versioning

`package.json` `version` is the only source; injected at build time and shown
in the Build info dialog (`emflow vX.Y.Z`), the console and `EMFlow.version`.
Bump with `npm version patch --no-git-tag-version` before building a release.
