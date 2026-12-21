# ProjectService contract (emflow <-> host)

The full TypeScript interface is `src/services/ProjectService.ts`. The host
object goes through `src/widget/normalizeService.ts`, which maps alternative
names and fills defaults, so **only a few methods are strictly required**.
EMhub implements the service in three templates:

| Template | Used by | Notes |
| --- | --- | --- |
| `templates/project_widget_svc.html` | `project_widget.html` (processing projects, tomo sessions) | Real implementation over EMhub's API (`Api.urls.*`) |
| `templates/project_widget_svc_workflow.html` | `project_widget_workflow.html` (workflow template editor) | Edits a workflow JSON in memory; launch is disabled |
| `templates/project_widget_svc_fake.html` | `project_widget_fake.html` (fake project 43) | Static data, for UI testing |

The dev pages use `dev/fakeService.js` (same fake project; open any output
with `?tomoTable` in the url to get a fake Tomograms table viewer with the
Selected column, Create subset and the TS / Tomogram icon column; its tilt-series icon opens a fake `2x2`
grid, with `&gridLayout=<layout>` for the other layouts; `?tomoTable=coords`
gives a TomoCoordinates table whose tomogram icon shows particles on the
slices; `?tomoTable=scores` gives the TomoCoordinates table of a template matching job: the Metadata column as an icon, the score columns, the View column with three icons (tilt series, tomogram, Scores: a fake plot), the tomogram in a `linked` `cols` grid with a fake score map as an `optional` cell ("Open score map": loaded then, at the place of the tomogram; a position or zoom chosen in one is shown in the other; grey ramps shown with a `colorScale`), and Create subset as a menu: "Particles of the selected tomograms" (`requiresChanges`: greyed until a row is unchecked) and "Another score cut-off…" (a `wizard` with `selectionParam: "tomo_names"`: the fake result shows the params it got); `?classesTable` a fake 3D classes table with its iterations in the Iteration select (`loadTableViewerVariant`), a fake `Analyze Results` link in its toolbar (`resolveViewerLink`: the classes of the next iteration), the Selected column, Create subset and the gallery (`table.gallery`); `?compareTable` (`=self` for duplicates) a fake Coordinates Distances job view (Distance select, tomogram panes with particle sets recomputed at another distance by `fakeDataRequest`, the dev page's DataLoader transport); `?outputPrefix` gives the outputs a label prefix, `Out01`... for
all but the first output of each protocol). Actions take 0.7 s there, to show the pane's loading state. Update
it when the contract changes.

## Methods by area

Argument names: `projectId` is the `projectName` passed to `mountProjectPage`
(EMhub's project/entry id), `protocolId` is the node id.

| Area | Method | Default if missing | Called from |
| --- | --- | --- | --- |
| Project | `fetchProject(projectId)` -> `{id, name, path, protocols}` | demo project | ProjectPage (load + auto refresh) |
| | Protocol timing fields (optional): `elapsedTime` (total seconds of all runs), `elapsedSessionId` (changes with each new run, e.g. its start), `elapsedRuns` (`[{launched, queued, start, end, elapsed, status}]`, queued = launched to start and elapsed in seconds, null if unknown), `launched` (pending launch, not started yet) and `queued` (its waiting seconds, only while Launched) | - | ProtocolNodeCard (time row + hover), ProjectPage (local timer) |
| | `clusterJobId` (optional): the id of the last cluster job of a protocol submitted to a queue, any status (EMhub reads the `job.id` written by emwrap, or the cluster job recorded in the last run of info.json; never queries the queueing system), shown in a pill next to the status. `localPid` / `localHost` (optional): process id and host of a protocol run locally (no `clusterJobId`; EMhub reads the `process.id` written by emwrap, pid and host lines, or the job process recorded in the last run), shown in the same pill with a desktop icon instead of the server one. `localScheduled` (optional): the job is scheduled and `localPid`/`localHost` are its schedule watcher (EMhub reads `schedule.id`; a pending icon), not a run. Clicking the pill opens `ClusterJobDialog` (when the host has `inspectClusterJob`). | - | ProtocolNodeCard |
| | `fetchProjectEffectiveSettings(projectId)` | not used | ProjectPage |
| | `getContextMenuVisibilityPolicy(projectId)` -> `NodeMenuVisibility` | `{}` | ProjectPage |
| Protocol | `fetchProtocolDetails(projectId, protocolId)` -> `{info, form, values}` | demo | ProjectPage |
| | `fetchNewProtocolDetails(projectId, protocolClass)` | demo | ProjectPage |
| | `executeProtocol(projectId, protocolId, className, params, mode)` (`launch` / `restart` / `schedule` / `stop`) -> `{status, errors, workflow}` | throws "missing method" | ProtocolForm |
| | `getProtocolWorkflowExecutionPreflight(projectId, protocolId, mode)` (`continue` / `restart`) -> `{protocolId, mode, requiresConfirmation, affectedProtocols, activeProtocolIds}`; asks whether to run only this protocol or its downstream workflow | `requiresConfirmation: false` (falls back to `executeProtocol`) | ProtocolForm |
| | `executeProtocolWorkflow(projectId, protocolId, className, params, mode, scope)` (`single` / `all`), only called after a preflight with `requiresConfirmation` | throws "missing method" | ProtocolForm |
| | `saveProtocol(projectId, protocolId, className, params)` | throws | ProtocolForm |
| | `stopProtocol`, `deleteProtocol(projectId, ids)`, `duplicateProtocol(projectId, items)` -> `{status, errors, workflow, duplicated}`, `renameProtocol(projectId, protocolId, {runName, comment})` | - | ProjectPage |
| | `restartAll`, `continueAll`, `resetFrom` | - | ProjectPage (menu shortcuts) |
| | `inspectClusterJob(projectId, protocolId)` (optional) -> `ClusterJobInspection` `{run_id, status, cluster_job_id, local_pid?, local_host?, mode, format, queue?, command?, data?, text?, note?, profiles?}`. `profiles`: `JobProfileRun[]` of the last profiled runs (any mode): `{run, start, end, interval, gpus, file, samples, summary, series, latest?}`, `series` the ResourceMonitor CSV columns reduced to ~400 points, `latest` the last sample (+ `age` s) while recording. Scheduled jobs: `scheduled: true`, `local_pid`/`local_host` of the schedule watcher, `format: "schedule"`, `data: {process, log}` (`log`: the job.log lines since the job was scheduled). Local jobs (no cluster job): `mode: "live"` with `data.process` (`LocalProcessInfo`, psutil, only if EMhub runs in the job host), otherwise recorded with a `note`. `mode: "live"`: output of the queue `inspect` command of the emwrap config (only launched/running jobs), `format: "json"` (`data`, e.g. `lsf_inspect_job.py --json`: `job`, `request`, `verdict`, `checks`, `hosts`, `reasons`, `notes`, or `{error}`) or `"text"` (`text`). `mode: "recorded"`, `format: "summary"`: `data: {summary, report, process, runs}` from the job files (computing summary row, LSF report of run.out, runs timing). EMhub: `/api/inspect_cluster_job` -> `RelionSessionData.inspect_cluster_job` -> `ProjectManager.inspectJob` (queue inspect), `getClusterJobId`, `getLocalProcess`, `getScheduleProcess`, `readScheduleLog` and `getJobProfiles` (emwrap, from the job files), `ResourceMonitor.snapshot` (emtools, live process). | cluster job id pill not clickable | ProjectPage (ClusterJobDialog) |
| | `setProtocolStatus(projectId, protocolId, status, force?)` (optional) -> `{status, errors, workflow}`. Sets by hand the status of a protocol whose status in the project is wrong; `status`: `"Running"`, `"Succeeded"` (shown as Finished), `"Failed"`, `"Aborted"` or `"Saved"`. It only changes the status, it never stops or launches the job. The host refuses a status that does not agree with the job process (Running with no process alive, any other while it is still running) and must reject with that reason (a thrown error, or `status != 0` with `errors`); the dialog shows it and repeats the call with `force: true` when the user asks for it. EMhub: `/api/set_job_status` `{run_id, status, force}` through `workflowsRequest` (rejects with the server message, no host error dialog), then `updateProtocols` -> `ProjectManager.setJobStatus` (emwrap). | "Set status…" menu items hidden | ProjectPage (SetStatusDialog) |
| Catalog | `loadProtocols(projectId)` (protocol tree for the drawer) | `[]` | ProtocolsDrawer |
| | `fetchWorkflows(category?)` (`builtin` default / `site` / `project`) -> `{workflows: WorkflowDescriptor[], folder}` (`WorkflowsListing`; `folder` = absolute folder of the category, shown in the panel and export dialog headers) or a plain `WorkflowDescriptor[]` (`id` = file name without `.json`, `name`, `description`, `category`, `file`, `protocolsCount`, `parseError`); hosts without categories may ignore it (items without `category` are shown in every category) | `[]` | ProjectPage (workflows panel), WorkflowExportDialog |
| | `loadWorkflow(projectId, {workflowId, category?})` -> `{status, errors, workflow}` | success | workflows panel |
| | `saveWorkflow(projectId, {protocolIds, category: 'site'\|'project', workflowId, name, description, overwrite})` -> `{id, file, category, protocolsCount}`; rejects (Error message shown in the dialog) when it exists without `overwrite` | throws "missing method" | WorkflowExportDialog (protocol Export) |
| | `exportWorkflowProtocols(projectId, {protocolIds})` -> `{sourceProjectId, sourceProjectName, protocolIds, workflow}` (`workflow` is opaque: stored as is in the clipboard and given back to `importWorkflowProtocols`) | throws "missing method" | ProjectPage (Mod+C) |
| | `importWorkflowProtocols(projectId, {workflow, mode: 'append', sourceProjectId, sourceProjectName})` -> `{status, errors, workflow, created: [{sourceId, newId}], clearedInputs: [{sourceId, param, value}]}` | throws "missing method" | ProjectPage (Mod+V, Paste) |
| | `getComputingSummaryUrl(projectId, protocolIds)` -> url of a host page with the computing resources (node, queue, CPUs, GPUs, memory) used by the protocols, opened in a new tab (EMhub: `computing_summary` content) | item hidden | ProtocolNodeCard (Workflow > Computing Summary) |
| | `getHostViews(projectId)` -> `[HostView]` `{id, label, url, title?}`: views of the project the host renders itself, buttons after Tree / Table in the view switch (both headers) shown as an iframe of `url` over the graph area (`HostViewFrame`); asked once per project. `url` must be of the host's origin: the page may fix the iframe over the window while it shows a dialog. EMhub: the **Dashboard** view (`tomo_otf_view` content with `embed=1`, `main_embed.html`) for projects with an `emw-tilt-analyze` job | no host views | ProjectPage |
| | `checkNewProjectFromProtocols(projectId, protocolIds)` -> `{missing, notSucceeded, suggestedPath, sourceTitle?, sourcePath?, sourceDataPath?, acquisition?}` (`NewProjectFromProtocolsCheck`: protocols the selected ones need, also indirectly, not selected; selected ones that did not succeed; default folder; title, folder of the `data` link and acquisition of this project, shown or prefilled in the dialog). Nothing is written (EMhub: `check_export_jobs`) | item hidden (with `createProjectFromProtocols`) | NewProjectFromProtocolsDialog |
| | `createProjectFromProtocols(projectId, {protocolIds, path, title?, description?, acquisition?, shareTable?})` -> `{url?, title?, workflow?}`: a new project at `path` (must not exist) with links to the protocols (same ids, read-only there); they are locked in this project while it uses them. Rejects with the host message (EMhub: `create_project_from_jobs`, a new tomo project entry, `url` = its page) | item hidden | ProtocolNodeCard (Workflow > New Project from Selection) |
| | `getProjectBrowserRoot()` -> `{root, label?}`, `listProjectBrowserDir(relPath)` -> RemoteFileDialog entries (`{name, path, absPath, isDir, size, mime, isProject}`, paths relative to the root) and `previewProjectBrowserEntry(relPath)` -> RemotePreview: RemoteFileDialog of the new project dialog, only inside the root (EMhub: `get_project_browser_root` / `list_project_browser_dir` / `get_project_browser_preview`, root = `projects_root` of EMWRAP_CONFIG if it is an existing folder, else the home folder) | no browse buttons / no preview | NewProjectFromProtocolsDialog |
| | `listShareUsers()` -> `[{id?, name, email, lab?}]`: active users for the Share with box (`ShareUsersField`), searched by name, email or lab, the name of the user's PI (EMhub: `list_share_users`, the logged user left out) | email typed | NewProjectFromProtocolsDialog |
| | `releaseProtocolExport(projectId, exportId)` -> `{status, errors, workflow}`: the protocols of an export (`ProtocolExportInfo.id`) can be changed here again, the other project might stop working (EMhub: `release_export`) | no Release button | ProtocolForm (banner of a locked protocol) |
| | `exportProtocols(projectId, {protocolIds, directoryPath, filename})` (legacy file export, no longer called by emflow) | - | - |
| | `getNextProtocolSuggestions(projectId, protocolId)` | `[]` | ProtocolNodeCard |
| Files | `resolveBrowserPaths(projectId, protocolId)` -> `{rootAbs, startPath, protocolRoot}`; `listRemoteDirectory(projectId, protocolId, path)` -> `[{name, path, isDir, size, mime}]`; `previewRemoteEntry(projectId, protocolId, path)` -> `{kind: text\|table\|image\|none, ...}` | - | RemoteFileDialog, ProtocolForm, ProjectPage |
| Logs | `fetchProtocolLogChannels(projectId, protocolId)` -> `{channels: [{id, label, order}]}`; `fetchProtocolLogsChunk(projectId, protocolId, offsets)` -> `{chunks: [{channel, content, offset, resetOffset?, truncated?}]}` | empty | useProtocolLogs |
| Tags | `listProjectTags`, `createProjectTag`, `updateProjectTag`, `deleteProjectTag`, `listProtocolTagIds`, `setProtocolTagIds` | `[]` / throws for writes | TagManager, ProtocolNodeCard, ProjectPage |
| Wizards | `openWizard(projectId, protocolId, protocolClassName, wizardId, params)` -> `WizardOpenResult` `{errors?} \| {id, label, ui, inputs, data, warnings}`; `applyWizard(..., wizardId, params, outputs)` -> `{errors?} \| {params, warnings}`. `previewWizard(..., wizardId, params, outputs)` -> `WizardPreviewResult` `{errors?} \| {data, warnings}` (optional; data for the values being chosen, e.g. a tentative mask; EMhub `/api/wizard_preview`). `protocolId` is null for a new protocol, `params` the unsaved form values. Optional: without them the wizard buttons are hidden. EMhub: `/api/wizard_open`, `/api/wizard_apply` (`emwrap.base.wizards.Wizards`), errors returned (not shown by the svc). On open, EMhub adds to the `data` items with `kind: "volume"` their `density` request, and to the items of `data` lists with `kind: "tomogram"` (MaskDrawWizard) their `pane` request (`/api/fetch_tomogram_pane` with `{root, path, mask, title, version, maskVersion}` and, when the item has `coordinates` (a coordinates set), `{coordinates, tomoName, coordinatesVersion}`, answering `{paneContent}`: the tomogram pane with its mask, and the tomogram's particles in `coordinates` with the in / outside sets of its mask) | wand hidden | ProtocolForm |
| Outputs | `resolveAnalyzeViewer(ctx)` (see below) | `{handled:false}` | ProtocolNodeCard, ProtocolOutputsPanel |
| | `fetchOutputPreview` | - | ProtocolOutputsPanel |
| Table viewer | `resolveTableViewerAction`, `executeTableViewerEditAction`, `resolveTableViewerChildren`, `loadTableViewerVariant`, `resolveViewerLink` (see below) | empty pane / failure / no children / null | table-viewer-pane |

When adding a method: declare it in `ProjectService.ts`, add a default in
`normalizeService.ts` if it is optional, implement it in EMhub's svc template
(and `dev/fakeService.js`), and add a row here.

## Workflow categories (EMhub)

`fetchWorkflows` / `loadWorkflow` / `saveWorkflow` work on three folders
(`emhub/data/workflow_store.py`, `_workflows_dir` in `blueprints/api/workflows.py`):

| Category | Folder | Writable |
| --- | --- | --- |
| `builtin` | `emwrap/config/workflows` (`ProcessingConfig.get_workflows_dir()`), top-level `.json` only: `config/workflows/internal` (spa-otf, tomo-otf, test workflows) is for the code and tests, never listed or loaded as Built-in (`get_workflow_file(id, internal=False)`) | no |
| `site` | `<EMHUB_INSTANCE>/workflows` | managers only |
| `project` | `<project>/.emhub/workflows` | project editors |

`project_widget_svc.html` calls `/api/list_workflows` (`{category}` + the
project selector), `/api/load_workflow` (`{workflow_id, category}`) and
`/api/save_workflow` (`{run_ids, category, workflow_id, name, description,
overwrite}`; the jobs come from `ProjectManager.exportWorkflow`, written as
`{name, description, jobs}`; an existing file is only replaced with
`overwrite`). `workflowsRequest` throws the server error without the
traceback. A workflow id is a file name without `.json`
(`[A-Za-z0-9][A-Za-z0-9._-]*`, same check in `workflowCategories.ts`). The
template editor and fake-project services only list `builtin` and reject
`saveWorkflow`; `dev/fakeService.js` keeps site/project workflows in memory
(`loadWorkflow` only checks that it exists).

## Copy / paste of protocols (EMhub)

`exportWorkflowProtocols` posts `/api/get_workflow_jobs {run_ids}` (read
only): `ProjectManager.getWorkflowJobs` gives `{jobs: [{jobid, jobtype,
params}], project_path}`, the params as saved at copy time.
`importWorkflowProtocols` posts `/api/load_workflow {workflow}` (needs edit
permission on the target project) with its own request, since
`requestAction` reports server errors as success, and returns `created`
from `id_map` and `clearedInputs` from `cleared_inputs`.
`ProjectManager.loadWorkflow` creates the jobs parents first, remapping the
links between copied jobs. Params referencing a job folder not copied
(`<Type>/jobNNN[/...]`) are kept when `project_path` is the target project
(as Duplicate) and cleared otherwise (`external_inputs='clear'`, see
`emwrap/tests/test_workflow_import.py`). Other paths (`data/...`, gain
references) are copied as they are. The template editor and fake-project
services reject both methods; `dev/fakeService.js` reports new ids without
changing the graph, and `/?project=<name>` opens the fake project as
another project (clears Scipion-like `<id>.<output>` pointers).

## Protocol outputs

Each protocol (in `fetchProject` and in `fetchProtocolDetails` `info`) has
`outputs: [{outputName, pointerClass, info, value, parentId, prefix?}]`.
`info` is the output label (e.g. `Volume (112 x 112 x 112)`). `prefix`,
optional and possibly empty, tells apart outputs of the same kind of a
protocol: if not empty it is shown before the label,
`<prefix> - <info>` (`withOutputPrefix` in `src/utils/output_label.ts`):
in the node card outputs, the Outputs tab (`ProtocolOutputsPanel`), the
output selector and the selected input of a form (`gatherAllOutputs` in
`ProtocolForm`), and the dragged output's `info`. EMhub
(`processing_relion/project.py`, `_output_prefix`) sends `ClassNN` for the
class volumes of Relion 3D classifications (`relion.class3d`,
`relion.class3d.tomo`), e.g. `Class01 - Volume (112 x 112 x 112)`, and `''`
for the other outputs.

## Analyze decision

When the user clicks an output (eye icon on a node, or "Analyze results" in
the Outputs tab), emflow calls `svc.resolveAnalyzeViewer(ctx)`:

```ts
ctx = { projectId, protocolId, protocolLabel, outputName, pointerClass,
        paramClass?, info?, value?,   // from the node card
        outputRaw? }                  // from the Outputs tab
```

Return one of (`AnalyzeViewerResolveDecision`):

- `{handled: false}` -> emflow shows a "There is no viewer for this output"
  toast (the Scipion viewers that used to open here were removed).
- `{handled: true, viewer: "external", url?, target?: "_self"|"_blank"}` (the
  `viewer` field may be omitted) -> navigates / opens the url; without `url`
  emflow does nothing (the host already opened its own viewer). EMhub returns
  no url after opening its own viewer (`visualizeOutput`) and for
  `TiltSeriesAnalysis`, where it shows the Dashboard view of the project
  for that job (`showProjectView`, see embedding.md; with a bundle without
  `capabilities.showView`, the OTF dashboard url in a new tab).
- `{handled: true, viewer: "table", title?, context, table}` -> `TableViewerDialog`.
- `{handled: true, viewer: "volume", title?, pointerClass?, context?, data? | source?: {path, payload}}`
  -> `VolumeViewerDialog`: the VolumeViewer pane content inline or loaded
  with the DataLoader (its `viewerConfig` sets the viewer; its `links` are
  buttons of the title bar, resolved with `context`, see the links below).
- `{handled: true, viewer: "pdf", url, title?, pointerClass?}` ->
  `PdfViewerDialog`: the browser's own PDF viewer in an iframe with
  `src = url` (emflow does not fetch it, the url is from the host), and a
  button to open it in a new tab.

EMhub (`project_widget_svc.html`) returns `viewer: "table"` for
`TiltSeriesMovies`, `TiltSeries`, `TiltSeriesAligned`, `Tomograms`,
`TomoCoordinates`, `TomoParticles`, `Movies`, `Micrographs`,
`MultiClasses2D`, `Classes3D`, `Particles` (table built by the server:
`get_table_view_data`), and for `JobView` outputs: views of a whole job that
EMhub adds as extra ("fake") outputs of finished jobs
(`emhub/data/processing/job_views.py`, `job_view_outputs` called from
`processing_relion/project.py`), with value `<job id>#<view id>`; they are
not files, so their pointerClass matches no input. `CTF Plots`
(`relion.ctffind.tomo`) and `Motion Plots` (`relion.motioncorr.tomo`) are
tables of the metrics of Relion's logfile.pdf (one row per STAR label, with
its statistics); a row (default action `plots`, opened for the first row
with `initialAction`) shows a `cols` grid: the values of all tilt images,
one trace per tilt series, and the histogram (`data/processing/star_columns.py`,
reusable for any STAR columns). New views subclass `JobView`, or
`StarColumnsPlotsView` with only their METRICS, and are registered with
`register_job_view`. `Coordinates Distances` (`emw-coordinates-compare`,
`CoordinatesCompareView`, data from `data/processing/coordinates_compare.py`
reading the job's `distances.npz`) is a row per tomogram with the counts at a
distance and an edge distance (chosen in the tomogram viewer, the table
follows them: `variants.template` `coordinates-compare:{distance}:{edge}` and
`variants.values`; the edge distance is the duplicates one unless given, 0
none; the particles closer than the edge distance to the tomogram box edges
are the Near edge set and column, left out of the others; their distances to
the edges are those stored by the job, `<tomo>.edge1/2`, else computed from
the input sets and their tomogram sizes) (set compared to itself: Coordinates, Duplicates (emwrap's
`coordinates_compare.duplicates`: the highest score kept when the job stored
`<tomo>.score`, else Relion's rule, a later coordinate within the distance),
Kept, and the edit action `remove-duplicates` that the host
(`executeTableViewerEditAction`) sends to `/api/create_remove_duplicates`
`{root, entry_id, job, distance, edge}`, launching an `emw-subset-particles` job in
its 'Remove duplicate / near-edge particles' mode (it computes the distances
again); A vs B
has a checkbox (`edit.checked`, drawn next to the count) in each A - B,
B - A and A & B cell and the edit action `merge-sets`, sent to
`/api/create_merged_set` `{root, entry_id, job, distance, edge, exclude:
[{tomoName, column}]}` (the unchecked cells), launching `emw-merge-sets` with
its `overlap_distance`, `edge_distance`, `exclude_parts` and `common_columns`; A vs B: A, B, A - B, B - A,
A & B) and a `Distance (Å)` variant select (the job's distance and multiples;
a job view value may end with `:<option>`, `loadTableViewerVariant` of a
`JobView` replaces the part after `#`); its tomogram icon (default action
`tomo-view`) shows the tomogram with the particles of A (and B) in sets
(`set`, `sets`) and a `recompute` request with the distance and edge inputs,
each in the group of the set it decides (`recompute.inputs[].set`; the edge
one is a `margin`, drawn over the tomogram; `/api/fetch_coordinates_compare_sets`
`{root, job, tomoName, distance, edge}` answering `{coordinates: {set, sets}}`).
The job registers no output node: this view is its only output. It returns `viewer: "volume"` for `Volume` and `VolumeMask` outputs
(`.mrc`) with `source` = `/api/get_volume_viewer` `{root, path,
pointerClass}` (`build_volume_output_pane_content`, `MAP_VIEWER_CONFIG` as
every map: 3D volume first, Slices without the select tool or crosshair,
densities of at most 256 px; a `VolumeMask` is shown over the map it was created from: the
input volume in the job.star of `emw-relion-mask_create`, or `<name>.mrc`
next to `<name>_mask.mrc` (PyTom); the mask alone if not found or not on the
same box). It returns `viewer: "pdf"` for `PdfFile` outputs (and `File`
outputs ending in `.pdf`, cached before emwrap had the type) with `url` =
`/api/get_pdf_file?root=&path=` (GET, login required, only `.pdf` files
inside the project, checked with `project_file_path`). Other files still
open EMhub's own viewer (`visualizeOutput`).

## Table viewer protocol

```ts
context: TableViewerContext = { projectId, protocolId, outputName, pointerClass?, tableKey?,
                                ...extra }   // extra fields are passed back untouched
table: TableViewerData = {
  title?, columns: [{id, label, align?, width?, sortable?, actions?}],   // action: {id, label, icon?, disabled?}
  rows: [{id, cells: {colId: value}, data?, actions?, defaultAction?,
          cellContexts?: {colId: {edit?: {type: "boolean", field, checked?, selectAll?}, actions?, children?}},
          children?, gallery?, pinned?, color?}],   // gallery: false, no card (only in the table); pinned: first, out of the sort;
                                                   // color: of the row's item, the swatch and bottom strip of its gallery card
  actions?, editActions?: [{id, label, requiresChanges?, title?, options?: [{id, label, title?}],
                            wizard?: {jobType, wizardId, params?, okLabel?}}], page?,
  initialAction?: {rowId, actionId?, columnId?},
  variants?: {label, value, options: [{id, label}]},   // other versions, e.g. iterations
  gallery?: {actionId, title, footer?, default?},       // a card per row (TableViewerGallery)
  colorColumn?,                                         // column showing the swatch of row.color in the table
  links?: [{id, label, title?, icon?, target}] }        // other viewers shown in the place of this one (toolbar buttons)
```

- `editActions`: buttons of the table toolbar; `executeTableViewerEditAction`
  gets `{actionId, edits}`. An action with `options` is one button with a menu
  (chevron): each option runs as its own action id (EMhub: "Apply masks" of a
  TomoCoordinates table whose tomograms have selection masks, options
  `apply-mask` / `apply-mask-invert`, an `emw-subset-particles` job in its
  'Remove by tomogram mask' mode, see `createApplyMask` in
  `project_widget_svc.html`; the table's own actions come before "Create subset").
  An action with a `wizard` first opens that wizard of the form of a new job
  (`openWizard(projectId, null, jobType, wizardId, params)`, its `params` as
  the unsaved values of the form); OK (`applyWizard`) runs the action with
  `params`: the action's ones and, over them, those the wizard returned
  (`{actionId, edits, params}`). With `wizard.selectionParam` and rows
  unchecked in the selection column (the first boolean edit column), that
  param gets the ids of the rows left checked, with spaces between them:
  the wizard is opened (and previewed, applied) with it and the action gets
  it in `params`; nothing is opened with no row checked. An option of a
  menu may have its own `requiresChanges` (greyed in the menu without
  edits), `disabled`, `title` and `wizard`. EMhub: the TomoCoordinates
  table of a template matching job has its own "Create subset"
  (`create-subset-menu`, so the host does not add its button; see
  `picking_scores.py` below) with the options `create-subset` (the host's
  subset of the rows left checked, `requiresChanges`) and
  `extract-coordinates` (wizard `score_cutoff` of `emw-extract-coordinates`,
  `selectionParam: "tomo_names"`), sent to
  `/api/create_extract_coordinates` `{root, entry_id, starPath, params}`
  (`createExtractCoordinates` in `project_widget_svc.html`): it launches the
  job or, with `tomo_names` (some tomograms unchecked), first an
  `emw-subset-particles` job with those tomograms and then the extraction
  with the coordinates of that subset, saved and scheduled to run when the
  subset finishes (`subsetJobId` in the result: the host then clears the
  edits).
- Links between viewers (`links` of a table, `link` of an action:
  `{id, label, icon?, disabled?, link?: target}`, and the `links` of a
  volume pane): the linked table is shown in the place of the current
  viewer. emflow calls `svc.resolveViewerLink(context, target)` -> a `table`
  analyze decision (null: not supported, a toast). From a table
  (`TableViewerPane.openLink`) it replaces the view in the same dialog
  (`TableViewerDialog.showLink`: a new pane; the dialog title is then the
  table's `title`, the chip its `pointerClass`, and the gallery is shown or
  not as the new table's `gallery.default` says). From the volume viewer
  dialog: its pane content may have `links` (`TableViewerLink[]`), buttons
  of its title bar; the decision goes to the host of the dialog
  (`onDecision`; `ProtocolNodeCard` and `ProtocolOutputsPanel`:
  `showLinkedViewer` shows the table dialog in its place), with the
  `context` of the volume decision passed back. `target` is the host's
  (emflow only passes it back). Without `onLink` / `onDecision` the links
  are not shown and an action with a `link` shows its pane as before. Link
  icons (`getTableViewerLinkIcon` in `TableViewerActionIcons.tsx`): `plots`,
  `classes`, `table`, else an external-link icon. The unsaved checkbox
  edits of the table that is left go with the link (`onLink(view, edits)`,
  kept by `TableViewerDialog` as the `initialEdits` of the new pane): the
  new table starts with those of the cells it has too (`carriedEdits`: a
  row with the same id and a boolean edit, not disabled nor `selectAll`,
  in the same column id, whose value differs), so rows unchecked in one
  table stay unchecked in the other and back; the others are dropped.
  EMhub: target = `{pointerClass, path, label?, rowId?}`
  (`resolveViewerLink` in `project_widget_svc.html` loads the table like an
  output, `get_table_view_data`, with `initialAction` at `rowId` when that
  row exists, adapted for its `pointerClass`, e.g. the Selected column and
  Create subset of `Classes3D`). The Analyze Results of the Relion jobs
  (`RelionIterationsView`, `build_iterations_table(job_id=)`) and the
  viewers of their outputs show the same thing from both places:
  - 3D classification and initial model: the `classes` button of an
    iteration (Show column, action `volumes`) links to the Classes3D table
    of that iteration's optimiser STAR; the Classes3D table has the toolbar
    link `Analyze Results` (in every iteration of its select) back to the
    job view, at the row of the same iteration.
  - Refine3D: no button (the user is not given two ways to the same view):
    the map in the results pane of an iteration is built by
    `build_volume_output_pane_content`, as the Volume output of the job
    (same tools, mask and iterations to play).
  - The pane of a Volume output that is a map of a Relion job with Analyze
    Results (Refine3D, initial model, the class volumes of a 3D
    classification) has the link `Analyze Results`
    (`api_viewers.analyze_results_link`, shared with the Classes3D table),
    at the row of the iteration of the map (`relion_iterations.map_optimiser`).
- `selectAll` (boolean edit of an All row, e.g. the first row of the
  Classes3D table in EMhub's Selected column): its checkbox is checked
  when every other row with that edit (not disabled) is, and clicking it
  checks or unchecks them all; it is derived, never a draft edit, and the
  right-click selection commands skip it. EMhub's host sets it from the
  server row's `selectAll` and leaves that row out of the subset items.
- `color` (row): EMhub gives each 3D class and each volume of a list the
  color of its position (`api_viewers.map_color`: the viewer's map color,
  then its `OVERLAY_COLORS`), as `row.color` and in `cells.color` (sent back
  with the row actions). The same colors go to the All pane (`defaults.iso.color` of
  the first map and `overlays[].color`) and to the pane of each map alone
  (`with_map_color` -> `defaults.iso.color`), so a class has one color in its card,
  in the tiled or overlaid view and when opened alone. In the table the
  swatch is before the cell of `table.colorColumn` (`classId`). A color
  changed in the viewer's panel only lasts while that viewer is open: the
  host's colors are used again when it is opened again (by design, so the
  classes always have different, known colors).
- `gallery`: the table can be shown as a gallery (`TableViewerGallery.tsx`,
  a Table / Gallery toggle in the toolbar; `default: true` shows it first).
  Each card resolves `actionId` for its row (`resolveTableViewerAction`
  without a column) and expects a pane content with an inline `density`
  (`VolumeDensity`, a small grid: the card draws its sections). `title` and `footer` are templates: `{cellId}` is replaced
  by the row's cell (empty: "–"). EMhub: the Classes3D table sends
  `{actionId: "gallery", title: "Class {classId}", footer: "{resolution} Å ·
  {particles} particles ({percent}%)"}`; its `gallery` action
  (`build_class3d_gallery_pane_content`) answers `{kind: "imageSlider",
  layout: "volume", title, density}` with `load_volume_preview` of
  `data/volume_density.py` (Fourier scaled to a longest side ≤ 96, uint8,
  no histogram or statistics, zlib; its own memory cache of 256 maps, apart
  from the bigger densities). The Volumes table sends `{title: "Class
  {classId}", footer: "{volume} · {dimensions} px · {pixelSize} Å/px"}`
  (the same builder, `build_class3d_gallery_pane_content`); its All maps row
  has `gallery: false`. A row with `gallery: false` has no card.

- `initialAction`: when the table is shown, its row is selected and its
  action resolved as if clicked (once per table object): `actionId` is
  looked up in the cell context of `columnId`, the column actions, the row's
  `defaultAction` and `actions`; without `actionId` the cell's or row's
  `defaultAction`. Ignored if the row or action does not exist
  (`findInitialAction` in `TableViewerPane.tsx`). The dev page tries it with
  `?tomoTable&initialAction[=<row>:<action>]`.
- Cell/column/row action -> `resolveTableViewerAction(context, {actionId, rowId, columnId, rowData: row.data, cellContext})`
  -> `TableViewerPaneContent` (`empty`, `text`, `html`, `iframe`, `image`,
  `plotly`, `imageSlider`, `tiltSeries`, `grid`). A `tiltSeries` (`TableViewerTiltSeriesContent`:
  `tilts` sorted by tilt angle, each `{image (base64 PNG, unaligned), movieIndex, tiltAngle, xTilt,
  yTilt, zRot, shiftX, shiftY (Å), dose, defocusU, defocusV, ctfMaxResolution, section?}`,
  `imageSize`, `pixelSize` (Å/px of the images sent), `tiltAxisAngle`, `hasAlignment`, `deformation`
  `{type, gridSize, imageSize}` or null, with the per tilt `deformation` coefficients
  (rlnTomoDeformationCoefficients; type and grid from the series' row in the global STAR of the job
  that wrote its STAR, `_series_global_row`; imageSize from a full size tilt image header)) is shown by
  `TiltSeriesViewer`; EMhub builds it with `build_tilt_series_viewer_pane_content`. An `imageSlider` with `layout: "volume"`
  (dimensions and X, Y, Z slices, optional `voxelSize`, `coordinates` with
  `angles` / `template` — `{vertices, faces, density?}`, where `density` is
  `{shape: [z, y, x], data: base64 uint8, voxelSize, level}` from
  `coords3d.py` `_template_density`, ≤ 48³; the template map is the `template` option of the
  job.star of the job of the coordinates or, when it has none (WarpExportParticles, EMwrap merge
  or subset, Class3D...), of the job reached back through its input coordinates / particles /
  optimisation sets (`_find_template_path`, up to 40 jobs) — `density` of the volume for
  the 3D volume tab and `viewerConfig` for the VolumeViewer tabs, tools and
  defaults; `compact: true` for small cells, e.g. the 2 x 2 grid of the most
  populated classes of a Class3D iteration (Analyze Results): no "Volume
  dimensions" line, the host puts the box in the title, and less padding,
  so the viewer takes the cell) is shown by `VolumeViewer`. The X, Y, Z slices may be missing
  when it has a `density` (the slices are drawn from it; every map). The volume
  `density` is inline (`VolumeDensity`: `{shape: [z, y, x], binning, data:
  base64 uint8, valueRange, stats {min, max, mean, std}, histogram {range,
  counts, shown, below, above, shownBelow, shownAbove}}` from EMhub's
  `data/volume_density.py`: block-mean binned grid ≤ maxVoxels, or Fourier
  scaled (emtools `Image._fourier_rescale`) to a longest side ≤ maxSize for
  maps, then `binning` is the real factor and `method` says which; `data` may
  be zlib compressed (`encoding: "zlib"`); `timing` (seconds of each server
  step, `cached`) and `bytes {grid, sent}` for the debug line; histogram of
  every full-resolution voxel and of the binned grid in map units, computed
  from the float values before the uint8 conversion) or a request `{path,
  payload}` (EMhub: `/api/fetch_volume_density` with `{root, path,
  maxVoxels, maxSize}`, answering `{density}`) loaded with the DataLoader when
  needed.
  With slices, each axis may have `levels` (`{slice: [low, high]}`: the
  values its thumbnail shows as black and white, `data/volume_crop.py`
  `slice_levels`) and the pane a `crop` request `{path, payload}` (EMhub:
  `/api/fetch_volume_crop` with `{root, path}`; the viewer adds `axis,
  index, x0, y0, w, h` (section voxels: horizontal, vertical; X sections
  upright, rows Y, columns Z), `maxW, maxH` (pixels), `sigma` (Gaussian
  denoise, voxels), `slab` (slices averaged around `index`, 1: none; an even
  slab has one more slice below, cut at the box), `levels` (interpolated between those of the two slice
  images around `index`: every slice can be asked, not only those with an
  image), `thumbBinning` and, from the payload of the pane's `crop` request,
  `fixedLevels` (a volume with one grey scale for all its slices,
  `value_range`: the crop maps those levels to black and white as they are,
  not scaled by the spread of its values, so a zoomed region looks as the
  slice around it); answers `{crop: {image
  (base64 PNG), x0, y0, w, h (voxels covered), binning (block means to the
  output size), sigma, slab (slices averaged), timing}}` or `{crop: {skipped}}` when the window would
  be too slow to read: an X window needs whole file rows; over 64 MB of them
  the whole volume is read once, in order (a few seconds), so its pages are
  in the file cache of the system, and every section of it is cut from a
  memory map of the file kept open (one volume at a time in each server
  process, at most 4 GB of data, let go after 10 minutes without requests;
  read again before an X window after a minute without use). The server
  keeps no copy of the volume: the file cache is shared by its processes
  and taken back by the system when needed. Only a larger volume is
  skipped).
  A volume whose values are read (e.g. a score map) is sent with one grey
  scale for all its slices (`build_volume_viewer_pane_content(...,
  value_range=[low, high])`: every slice has those `levels`), a `note`
  (a short text about the volume, on one line of the Slices toolbar after
  its buttons, cut when it does not fit and whole in its tooltip, so the
  viewer is as high as one without it beside it) and a `value` request
  `{path, payload, label}` (EMhub: `/api/fetch_volume_value` with `{root,
  path}`; the viewer adds `x, y, z` and shows `<label> <value>` in its
  readout, after the position: the value of the voxel under its cross;
  answers `{voxel: {value}}`, null outside the volume).
  The crop keeps the thumbnail's contrast (its levels, scaled by the ratio
  of the spread of the crop to the window binned as the thumbnail). Z
  sections are kept in server memory (≤ 512 MB) after the first crop; the
  slices of a slab too, unless they are too large to keep the slab there
  (over 256 MB): then only the window of each slice is read from the file.
  A Relion map (Class3D class rows: `build_class3d_volume_pane_content`;
  Volume outputs, e.g. Refine3D `run_class001.mrc`:
  `build_volume_output_pane_content`) gets `iterations` `{path, payload}`
  (EMhub: `/api/fetch_map_iterations` with `{root, path, maxSize?}`,
  answering `{iterations: {classId, current, items: [{iteration (null:
  final), label, file, density (request, as the map's), resolution,
  classDistribution, classResolution, fsc {resolution (1/Å), fsc} | null}]}
  | null}`, from `map_iterations` of `data/processing/relion_iterations.py`:
  the same class (half 1 of Refine3D iterations) at every iteration of the
  job, continued runs after,
  the final map last; stats from each `_model.star`, kept in server memory
  per file; non-finite values are null; Class3D has no FSC).
  EMhub builds these panes with `build_volume_viewer_pane_content(root, rel,
  slices=, density='lazy' | 'inline' | None, max_voxels=, max_size=,
  viewer_config=)` (with slices: `levels` and `crop` too); every map goes
  through `build_map_pane_content(root, rel, title=, viewer_config=,
  max_size=, iterations=)` (no slices, lazy density of at most `MAP_MAX_SIZE`
  256 px, Fourier scaled if longer, `MAPS_MAX_SIZE` 192 for maps shown
  together; `MAP_VIEWER_CONFIG`), so a map looks the same in the 3D classes,
  a list of volumes, a Volume output, Analyze Results, the volume alignment,
  a WarpPopulation and the wizards; tomograms of the
  table viewer (Tomograms, TomoCoordinates, TomoParticles) get slices, a
  lazy density (block means, for the 3D planes volume) and
  `TOMOGRAM_VIEWER_CONFIG` (`tabs {volume3d: false}`). A WarpPopulation output (EMhub `api_viewers_warp.py`,
  data from `data/warp_m.py`) is a table of the 3D volumes of its species
  (sharpened map first; species, volume, box, Å/px, resolution, particles; a
  species without maps still gets a row). Its row panes (`grid`s):
  - volume (default, `span-left`; `cols` without a local resolution): the
    volume (VolumeViewer, density request with maxSize 256) over the left
    column, beside the Plotly FSC curves (`*_fsc.star`, the look of the
    former Highcharts plot: own title, dashed 0.5 / 0.143, reversed
    resolution, legend at the bottom of the figure, under the axis title,
    two entries per row) above the local resolution histogram
    (`*_localres.star`, with its median).
  - refinement (`span-top`): resolution and B-factor per round (a point per
    new species version), the species summary (html) and the rounds (html:
    job, program, options, resolution, B-factor, time, version). Rounds come
    from the chain of emwrap jobs (job.star input population, info.json
    time), or from the species versions Warp keeps when not in emwrap jobs.
  - tilt series (`rows`): score gain vs particles per tilt series (colored by
    time) and a table, lowest gain first, from the refine_*.log of the last
    M refinement (its own logs, or an earlier job's in the chain;
    EstimateWeights logs have no iterations and are skipped).
  A plotly figure with its own `layout.title` keeps it, its margins and font
  in grid cells. Plot titles may be strings or `{text}`.
- `grid` (`table-viewer-grid.tsx`) shows up to 4 panes in a 2 x 2 grid:
  `{kind: "grid", title?, layout, cells: {slot: paneContent}, linked?, optional?}`
  (`linked`: the volume viewers of the cells show the same place, position
  and zoom, for volumes on the same grid, e.g. a tomogram and its score map;
  `optional: {slot: {label, title?, source: {path, payload}}}`: cells shown
  only when the user opens them with the button `label` in the header of
  the first cell, their content loaded then from `source`, which answers a
  pane content or `{paneContent}`; they have a close button, stay open for
  the next rows, and until then the grid has the other cells only, in
  `cols` and `rows`). The layout
  names the slots: `2x2` (topLeft, topRight, bottomLeft, bottomRight),
  `cols` (left, right), `rows` (top, bottom), `span-top` (top over both
  columns, bottomLeft, bottomRight), `span-bottom` (topLeft, topRight,
  bottom), `span-left` (left over both rows, topRight, bottomRight),
  `span-right` (topLeft, bottomLeft, right). Cells take the generic kinds
  (text, html, iframe, image, plotly, imageSlider, tiltSeries; single-axis sliders and the
  tilt series viewer are fitted to the cell) or `empty` with a message (a cell that failed); the
  content title becomes the cell header. Missing slots stay empty.
  Note: only `row.data` is sent back, not `row.cells`.
- Action `icon` names an icon of `components/analyze/table-viewer-action-icons.tsx`
  (`tilt-series`, `tomogram`): drawn as an icon button with the label as
  tooltip (highlighted while its result is shown), and never taken as the
  cell's link (a single text action makes the cell value a link). Unknown
  names show the label. Several icon actions in one column, set per row in
  `cellContexts[colId].actions`, give an icon column whose icons vary by row.
  Text action buttons never break inside a label; a cell with several
  actions wraps them onto more lines (e.g. a column of plot actions).
- Every action id goes to the host (`metadata` is no longer reserved).
- Edit action button -> `executeTableViewerEditAction(context, {actionId, edits: [{rowId, columnId, field, value}], params?})`
  (only the changed cells) -> `{success, message?, clearEdits?, refreshProject?}`;
  the message is shown as a toast. `refreshProject` (e.g. the action launched
  a job) refreshes the project page (`useProjectRefresh`, from
  `context/ProjectRefreshContext.tsx`, calls ProjectPage's refresh ->
  `fetchProject`); EMhub sets it for the subset actions and invalidates its
  project cache, so `fetchProject` gets the workflow with the new job.
- Expanding child rows -> `resolveTableViewerChildren(context, {rowId, childrenId, rowData, cellContext})`.
- `table.variants` (more than one option): a select in the table toolbar
  (`variants.label`, e.g. "Iteration"); choosing one ->
  `loadTableViewerVariant(context, optionId)` -> `{context, table}` (null by
  default: an error toast). `TableViewerDialog` then shows that table with
  that context (the pane is keyed by `variants.value`, so its state, open
  pane and draft edits are reset), so the row actions and edit actions use
  the new version. EMhub: the Classes3D table (`build_classes3d_table`)
  sends the iterations of its Relion job (`_iteration_variants`: every
  `*_optimiser.star` of the folder, "Iteration N", "(continue N)", the
  final `run_optimiser.star` last as "Final"; the value is the file name),
  and `loadTableViewerVariant` loads `loadTableViewData(<folder of
  context.outputPath>/<id>)` and returns the context with that
  `outputPath`. Its columns: Class, Volume, Particles, % Particles,
  Resolution (Å) (`rlnEstimatedResolution` of the iteration's model STAR,
  empty when Relion writes 999).

EMhub's adapter (`adaptTableViewData` in `project_widget_svc.html`):

- copies `row.cells` to `row.data` (sent back to `resolve_table_view_pane`
  as `row.cells`);
- renames the server's `metadata` action to `star-metadata` and maps it back
  (from when emflow reserved `metadata`; no longer needed, but harmless),
  also in the actions of the cells (`cellContexts`);
- for `TiltSeries`, `TiltSeriesAligned`, `Tomograms` and `TomoCoordinates`
  the server sends the columns Tomo name, Metadata, (TomoCoordinates only:
  **Coordinates**, `nCoords`) and **TS / Tomogram** (`tsTomo`); Tomo name
  and Coordinates are `sortable`. `tsTomo`
  has per-row icon actions: `ts-view` (`tilt-series`:
  a `2x2` grid: Slices = the `tiltSeries` pane (TiltSeriesViewer) of the
  stack, else of the tilt images of the series STAR, with the STAR's alignment, | tilt angles (dose vs tilt angle);
  motion | defocus (µm) plots; each cell an `empty` message if it fails) and `tomo-view` (`tomogram`, only rows with a tomogram: X/Y/Z volume
  slices, with the row's particle `coordinates` for TomoCoordinates). The
  plots are in the grid, so these rows have no row actions (spec
  `hide_row_actions` in `api_viewers.py`);
- the TomoCoordinates table of a template matching job (`emw-pytom`,
  `emw-pytme`), of an `emw-extract-coordinates` job or of a subset of them
  (`emw-subset-particles`; `picking_scores.picking_scores_of`, by the jobs
  the coordinates come from, emwrap's `PickingJob.jobChain`) has more
  (`emhub/data/processing/picking_scores.py`, `extend_coordinates_table`;
  these jobs have no Analyze Results view): the columns **Max score**,
  **Median score** and **Min score** of the particles of each tomogram
  after Coordinates; the Metadata column is an icon (`metadata`, a
  per-row action of the cell, whose value is empty: the name of the STAR
  file gives its room to the scores); the icons column is **View**, with a
  third icon `scores-plot` (`scores`) for the tomograms with particles; the
  columns but Tomo name have a width (the table scrolls sideways before
  the name is squeezed out); the title has the number of particles, the
  program and the cut-off. `tomo-view` is a linked `cols` grid with the
  tomogram pane (its mask and particles, as in any coordinates table)
  alone and, as an `optional` cell ("Open score map", when the tomogram
  has one), the score map of the matching (the correlation of the
  template; the `scores.mrc` of PyTom or, for pyTME, an MRC copy of the
  scores of its pickle written the first time under `.emhub/score_maps`,
  the last 4 kept), built only when it is opened: its `source` is
  `picking_scores.score_map_source` (`/api/resolve_table_view_pane` with
  the set and the action `score-map`, which is no action of the table).
  `scores-plot`: the scores of its particles from the highest, with the
  cut-off of the job in that tomogram as a line at its score (the cut-off
  of the job is the one of its params or, when its particles go under it,
  the one they show, emwrap's `score_maps.used_cutoff`: the table title
  and the plot then say "about 10 false positives", and the wizard starts
  there, e.g. a cut-off set by the launcher of the program; a tomogram
  whose particles still go under it shows the score of its lowest one,
  "Cut-off used: about ...") and as many peaks again under the particles
  (not for a subset that left particles of the tomogram out; the peaks are
  found for the plot when they were not yet, and kept; `hovertemplate`s,
  so the hover is not cut). The score map is a plain view beside the
  tomogram: only its Slices, no particles, the select tool always on
  without its button, only the Display button (`viewerConfig.tools`:
  `select: "always"`, `ruler`, `particles`, `invert`, `denoise`, `help`
  false), so its sections are at the same place and size as those of the
  tomogram. It has one scale for all its slices (`value_range`: from the
  median of the map to its highest particle) shown in colors
  (`colorScale`, `SCORE_MAP_COLORS`: dark blue, blue, cyan, yellow, red;
  its legend in the toolbar) and the score under the cross (`value`, label
  `Score`). The score maps, the cut-off and the kept params of a subset or
  of an `emw-extract-coordinates` job are those of the jobs its
  coordinates come from. Create subset there: see `editActions` above;
- for tilt-series / tomogram / TomoCoordinates / TomoParticles tables adds a
  **Selected** boolean column (id `include`, merged into the row's
  `cellContexts`) and a **Create subset** edit action, executed with
  `create_tomo_subset` (rows left checked; an `emw-subset-ts` job, or for
  an `optimisation_set.star` an `emw-subset-particles` job, 'Explicit
  tomogram names list' mode, which writes the tomograms and their particles,
  both registered as outputs); keeps the row ids per output path.
- for `Classes3D` (a Relion `run_itNNN_optimiser.star`; rows from the
  iteration's `_model.star` and particles counted from its `_data.star`) the
  server sends Class (id from the volume filename), **Volume** (column and
  default action `volume`: X/Y/Z slices of the class map, `layout: "volume"`)
  Particles and % Particles (of the total; Class, Particles and % are
  `sortable`); the adapter adds the same **Selected** column and **Create
  subset**, executed with `create_classes_subset` (`createClassesSubset`:
  an `emw-subset-classes` job with the checked class ids, from the
  iteration's `_optimisation_set.star` if there is one, else its
  `_data.star`; the toast adds the number of particles of those classes).

History: before ScipionWeb `d4d9c01` the protocol was `viewer:
"table-viewer-pane"` with `tableViewContext`/`tableViewData`,
`resolveTableViewPane(request)` and `createTableViewSubset(request)`.
