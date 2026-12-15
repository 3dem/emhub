// Create a tomography processing project. One dialog for two cases:
//   - a new project (EMhub tomo list page, EMFlow.mount("CreateTomoProjectDialog")):
//     a new processing folder with a 'data' link to the raw data, or an existing
//     project folder registered as it is;
//   - a new project from some jobs of the current one (node menu "Workflow >
//     New Project from Selection", props.jobs): links to the jobs (same ids,
//     read-only there) and the same 'data' link as the current project.
// The host gives the transport as functions (browseRoot, listDir,
// previewEntry, check, create), as for JobInspector, so the dialog works
// inside ProjectPage (through the ProjectService) and mounted on its own.
// The folders are picked with RemoteFileDialog (the browser of the protocol
// form, with file previews): it is a Radix dialog but creates its own portal
// root when there is no ProjectPage, and this MUI dialog is hidden meanwhile.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  Link,
  MenuItem,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import RemoteFileDialog, { type RemoteEntry, type RemotePreview } from "@/components/files/RemoteFileDialog";
import { FolderOpen as FolderOpenIcon } from "lucide-react";
import LinkIcon from "@mui/icons-material/Link";
import LockOutlinedIcon from "@mui/icons-material/LockOutlined";
import AddIcon from "@mui/icons-material/Add";
import CloseIcon from "@mui/icons-material/Close";

// ----------------------------- Contract ------------------------------------
export type TomoAcquisition = {
  pixel_size?: string;
  voltage?: string;
  spherical_aberration?: string;
  amplitude_contrast?: string;
  total_dose?: string;
};

export type TomoShareRow = { user_email: string; user_perms: "view-only" | "editor" };

export type TomoProjectValues = {
  title: string;
  description: string;
  processingPath: string;
  /** Raw data folder (new projects only, ignored with jobs). */
  dataPath: string;
  acquisition: TomoAcquisition;
  shareTable: TomoShareRow[];
};

/** Check of the selected jobs (jobs mode), with the values of the current
 *  project to start the new one from. */
export type TomoLinkedJobsCheck = {
  missing: string[];
  notSucceeded: string[];
  suggestedPath?: string;
  sourceTitle?: string;
  sourcePath?: string;
  /** Folder of the 'data' link of the current project (the new one gets it). */
  sourceDataPath?: string;
  acquisition?: TomoAcquisition;
};

export type ProjectBrowserRoot = { root: string; label?: string };

export type ShareUser = { id?: string | number; name: string; email: string };

export type CreateTomoProjectResult = { title?: string; url?: string | null };

export type CreateTomoProjectDialogProps = {
  open: boolean;
  onClose: () => void;
  /** Root of the folder browser (projects_root or the home folder); without
   *  it (or listDir) there are no browse buttons. */
  browseRoot?: () => Promise<ProjectBrowserRoot>;
  /** Entries of a folder (path relative to the browser root, "" the root),
   *  as RemoteFileDialog's listRemoteDirectory. */
  listDir?: (path: string) => Promise<RemoteEntry[]>;
  /** Preview of a file (path relative to the browser root), as
   *  RemoteFileDialog's previewRemoteEntry; without it no preview. */
  previewEntry?: (path: string) => Promise<RemotePreview | null>;
  /** Users to share the project with (searched by name or email); without
   *  it the email is typed. */
  listUsers?: () => Promise<ShareUser[]>;
  /** Create the project; protocolIds only in jobs mode. Throws the error. */
  create: (values: TomoProjectValues, protocolIds?: string[]) => Promise<CreateTomoProjectResult>;
  /** Jobs mode: the selected jobs of the current project and their check. */
  jobs?: {
    protocolIds: string[];
    check: (protocolIds: string[]) => Promise<TomoLinkedJobsCheck>;
  };
  /** Initial values (new projects). */
  defaults?: Partial<TomoProjectValues>;
  /** Called after the project was created. */
  onCreated?: (result: CreateTomoProjectResult) => void;
};

// ----------------------------- Helpers -------------------------------------
const errorMessage = (err: unknown) => (err instanceof Error ? err.message : String(err));

const ACQUISITION_FIELDS: Array<{ key: keyof TomoAcquisition; label: string; def?: string }> = [
  { key: "pixel_size", label: "Pixel size (Å)" },
  { key: "voltage", label: "Voltage (kV)", def: "300" },
  { key: "spherical_aberration", label: "Cs (mm)", def: "2.7" },
  { key: "amplitude_contrast", label: "Amp. contrast", def: "0.1" },
  { key: "total_dose", label: "Dose per tilt" },
];

const defaultAcquisition = (): TomoAcquisition =>
  Object.fromEntries(ACQUISITION_FIELDS.map((f) => [f.key, f.def ?? ""])) as TomoAcquisition;

const joinPath = (dir: string, name: string) => `${dir.replace(/\/+$/, "")}/${name}`;
const parentPath = (p: string) => {
  const clean = p.replace(/\/+$/, "");
  const i = clean.lastIndexOf("/");
  return i <= 0 ? "/" : clean.slice(0, i);
};
const insideRoot = (p: string, root: string) => {
  const r = root.replace(/\/+$/, "");
  return p === r || p.startsWith(`${r}/`);
};
const pluralJobs = (n: number) => `${n} job${n === 1 ? "" : "s"}`;

/** A "?" icon showing a help text in a tooltip on hover (or focus/tap). */
function FieldHelp({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Tooltip
      placement="bottom-start"
      enterDelay={100}
      leaveDelay={150}
      enterTouchDelay={0}
      leaveTouchDelay={8000}
      slotProps={{
        tooltip: {
          sx: {
            bgcolor: "background.paper", color: "text.primary", boxShadow: 4,
            border: 1, borderColor: "divider",
            p: 1.5, maxWidth: 380, fontSize: 13, lineHeight: 1.5, fontWeight: 400,
            "& p": { m: 0, mb: 0.75 }, "& ul": { m: 0, pl: 2.5 }, "& code": { fontSize: 12 },
          },
        },
      }}
      title={
        <Box>
          <Typography sx={{ fontWeight: 600, fontSize: 13, mb: 0.5 }}>{title}</Typography>
          {children}
        </Box>
      }
    >
      <IconButton size="small" aria-label={`About ${title}`} sx={{ p: 0.25, ml: 0.5, cursor: "help" }}>
        <HelpOutlineIcon sx={{ fontSize: 16 }} />
      </IconButton>
    </Tooltip>
  );
}

function FieldLabel({ text, help }: { text: string; help?: ReactNode }) {
  return (
    <Box sx={{ display: "flex", alignItems: "center", fontSize: 12, mb: 0.5,
               color: "text.secondary" }}>
      {text}
      {help}
    </Box>
  );
}

// ----------------------------- Folder browser ------------------------------
type BrowseTarget = "processing" | "data";

export default function CreateTomoProjectDialog({
  open,
  onClose,
  browseRoot,
  listDir,
  previewEntry,
  listUsers,
  create,
  jobs,
  defaults,
  onCreated,
}: CreateTomoProjectDialogProps) {
  const jobsMode = !!jobs;
  const canBrowse = !!browseRoot && !!listDir;
  const [ids, setIds] = useState<string[]>(jobs?.protocolIds ?? []);
  const [check, setCheck] = useState<TomoLinkedJobsCheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [values, setValues] = useState<TomoProjectValues>(() => ({
    title: "", description: "", processingPath: "", dataPath: "",
    acquisition: defaultAcquisition(), shareTable: [],
  }));
  const [browse, setBrowse] = useState<BrowseTarget | null>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<CreateTomoProjectResult | null>(null);
  const [shareEmail, setShareEmail] = useState("");
  const [users, setUsers] = useState<ShareUser[] | null>(null);
  const [usersError, setUsersError] = useState("");
  const [sharePerms, setSharePerms] = useState<TomoShareRow["user_perms"]>("view-only");

  const set = useCallback(<K extends keyof TomoProjectValues>(key: K, value: TomoProjectValues[K]) => {
    setValues((v) => ({ ...v, [key]: value }));
  }, []);

  // Reset when opened
  const protocolIdsKey = (jobs?.protocolIds ?? []).join(",");
  useEffect(() => {
    if (!open) return;
    setIds(jobs?.protocolIds ?? []);
    setCheck(null);
    setBrowse(null);
    setError("");
    setResult(null);
    setValues({
      title: defaults?.title ?? "",
      description: defaults?.description ?? "",
      processingPath: defaults?.processingPath ?? "",
      dataPath: defaults?.dataPath ?? "",
      acquisition: { ...defaultAcquisition(), ...(defaults?.acquisition ?? {}) },
      shareTable: defaults?.shareTable ?? [],
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, protocolIdsKey]);

  // Jobs mode: check the selection (again when jobs are added)
  const jobsCheck = jobs?.check;
  useEffect(() => {
    if (!open || !jobsCheck || ids.length === 0) return;
    let cancelled = false;
    setChecking(true);
    setError("");
    jobsCheck(ids)
      .then((c) => {
        if (cancelled) return;
        setCheck(c);
        // The values of the current project, unless already typed
        setValues((v) => ({
          ...v,
          processingPath: v.processingPath || c.suggestedPath || "",
          title: v.title || (c.sourceTitle ? `${c.sourceTitle} (jobs)` : ""),
          acquisition: { ...v.acquisition, ...(c.acquisition ?? {}) },
        }));
      })
      .catch((err) => { if (!cancelled) setError(errorMessage(err)); })
      .finally(() => { if (!cancelled) setChecking(false); });
    return () => { cancelled = true; };
  }, [open, jobsCheck, ids]);

  const missing = check?.missing ?? [];
  const notSucceeded = check?.notSucceeded ?? [];
  const blocked = jobsMode && (!check || checking || missing.length > 0 || notSucceeded.length > 0);
  const canCreate = !creating && !result && !blocked && values.processingPath.trim() !== "";

  const handleCreate = useCallback(async () => {
    setCreating(true);
    setError("");
    try {
      const r = await create(
        { ...values, title: values.title.trim(), processingPath: values.processingPath.trim(),
          dataPath: jobsMode ? "" : values.dataPath.trim() },
        jobsMode ? ids : undefined,
      );
      setResult(r || {});
      onCreated?.(r || {});
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCreating(false);
    }
  }, [create, values, jobsMode, ids, onCreated]);

  // Users to share with, loaded once when the dialog opens
  useEffect(() => {
    if (!open || !listUsers || users) return;
    let alive = true;
    listUsers()
      .then((u) => { if (alive) setUsers(u || []); })
      .catch((err) => { if (alive) setUsersError(errorMessage(err)); });
    return () => { alive = false; };
  }, [open, listUsers, users]);

  const userByEmail = useMemo(
    () => new Map((users ?? []).map((u) => [u.email.toLowerCase(), u])), [users]);
  const shareOptions = useMemo(() => {
    const taken = new Set(values.shareTable.map((r) => r.user_email.toLowerCase()));
    return (users ?? []).filter((u) => !taken.has(u.email.toLowerCase()));
  }, [users, values.shareTable]);
  const userSearch = !!listUsers && !usersError;

  const addShare = (picked?: string) => {
    const email = (picked ?? shareEmail).trim();
    if (!email) return;
    set("shareTable", [...values.shareTable.filter((r) => r.user_email !== email),
                       { user_email: email, user_perms: sharePerms }]);
    setShareEmail("");
  };

  const sourceName = check?.sourceTitle || "this project";
  const dialogTitle = jobsMode ? "New project from selection" : "New tomography project";

  // ------------------------- Folder browser ------------------------------
  // RemoteFileDialog (the browser of the protocol form, with file previews)
  // over the browser root; its paths are relative to the root. This dialog
  // is hidden while it is open (MUI and Radix modals do not nest well).
  const browseRootRef = useRef("");
  const browseValue = browse === "processing" ? values.processingPath.trim()
    : browse === "data" ? values.dataPath.trim() : "";
  const resolveBrowserPaths = useCallback(async () => {
    const r = await browseRoot!();
    const root = r.root.replace(/\/+$/, "") || "/";
    browseRootRef.current = root;
    // Start where the current value is: its parent folder (inside the root)
    const start = browseValue ? parentPath(browseValue) : "";
    const startPath = start && insideRoot(start, root) ? start.slice(root.length).replace(/^\/+/, "") : "";
    return { rootAbs: root, startPath };
  }, [browseRoot, browseValue]);
  const toAbsolute = (p: string) => {
    if (p.startsWith("/")) return p.replace(/\/+$/, "") || "/";
    const root = browseRootRef.current;
    const rel = p.replace(/^\.?\/+/, "").replace(/\/+$/, "");
    return rel && rel !== "." ? joinPath(root, rel) : root;
  };
  const onBrowsePick = (path: string, entry: RemoteEntry, filename?: string) => {
    if (browse === "processing") {
      // save mode: the folder where it goes and the typed name
      set("processingPath", joinPath(toAbsolute(path), (filename || "").trim()));
    } else if (browse === "data") {
      const abs = toAbsolute(path);
      set("dataPath", entry.isDir ? abs : parentPath(abs));
    }
    setBrowse(null);
  };

  // ------------------------- Help texts ----------------------------------
  const processingHelp = (
    <FieldHelp title="Processing folder">
      <p>Absolute path (or starting with <code>~</code>) of the folder where the project files and the jobs
        are stored.{canBrowse ? <> Use the folder icon to open the parent folder and type the new name.</> : null}</p>
      {jobsMode ? (
        <ul>
          <li>It must <b>not exist</b>; its parent folder must exist and you must be able to write there.</li>
          <li>The folder is created with the project files and one <b>link per selected job</b> (same id,
            e.g. <code>{ids[0] || "Import/job001"}</code>) to its folder in {sourceName}. Nothing is copied.</li>
          <li>The linked jobs are read-only in the new project, and locked in {sourceName} while the new
            project uses them (release them from the job form).</li>
        </ul>
      ) : (
        <ul>
          <li><b>New folder</b> (does not exist): it is created, with the project files and a{" "}
            <code>data</code> link to the raw data folder. Its parent folder must exist and you must be
            able to write there.</li>
          <li><b>Existing project</b> (has <code>default_pipeline.star</code>): it is registered as it is,
            nothing is created or changed. Leave the raw data folder empty; the project already has its
            <code> data</code> link.</li>
          <li>Any other existing folder is refused, and so is a folder another EMhub project uses.</li>
        </ul>
      )}
    </FieldHelp>
  );

  const dataHelp = (
    <FieldHelp title="Raw data folder">
      {jobsMode ? (
        <>
          <p>The new project gets the same <code>data</code> link as {sourceName}, so the paths used by the
            linked jobs (<code>data/...</code>) keep working.</p>
          <p>It can't be changed here. Nothing is copied or moved.</p>
        </>
      ) : (
        <>
          <p>Folder with the input data: frames, <code>.mdoc</code> files and gain reference.</p>
          <ul>
            <li>It must <b>exist</b>. It is not changed, copied or moved.</li>
            <li>A link named <code>data</code> to it is created inside the new project folder, so the jobs
              use paths relative to the project (e.g. <code>data/frames/*.eer</code>).</li>
            <li>Required for a new folder; leave it empty when registering an existing project.</li>
          </ul>
        </>
      )}
    </FieldHelp>
  );

  // ------------------------- Render --------------------------------------
  return (
    <>
    <Dialog open={open && !browse} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 1, pr: 1 }}>
        <span style={{ flex: 1 }}>{dialogTitle}</span>
        <IconButton size="small" onClick={onClose} aria-label="Close"><CloseIcon fontSize="small" /></IconButton>
      </DialogTitle>
      <DialogContent dividers>
        {result ? (
          <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}>
            <Alert severity="success">
              Created {result.title ? <b>{result.title}</b> : "the new project"}
              {jobsMode ? ` with ${pluralJobs(ids.length)} linked from ${sourceName}. They are read-only there and
                can't be changed here while it uses them.` : "."}
            </Alert>
            {result.url ? (
              <Link href={result.url} target="_blank" rel="noopener">Open the new project</Link>
            ) : null}
          </Box>
        ) : (
          <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}>
            {jobsMode ? (
              <Alert severity="info" icon={<LinkIcon fontSize="small" />}>
                <b>{pluralJobs(ids.length)}</b> will be linked from <b>{sourceName}</b>, read-only in the new
                project. While it uses them, they can't be changed or deleted here.
                <Box sx={{ fontFamily: "monospace", fontSize: 12, mt: 0.5, wordBreak: "break-word" }}>
                  {ids.join(" · ")}
                </Box>
              </Alert>
            ) : null}
            {checking ? (
              <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                <CircularProgress size={16} />
                <Typography variant="body2">Checking the selected jobs...</Typography>
              </Box>
            ) : null}
            {missing.length > 0 ? (
              <Alert
                severity="warning"
                action={
                  <Button color="inherit" size="small" sx={{ whiteSpace: "nowrap" }}
                          onClick={() => setIds((cur) => Array.from(new Set([...cur, ...missing])))}>
                    Add them
                  </Button>
                }
              >
                They also need: {missing.join(", ")}
              </Alert>
            ) : null}
            {notSucceeded.length > 0 ? (
              <Alert severity="error">Only succeeded jobs can be linked: {notSucceeded.join(", ")}</Alert>
            ) : null}

            <Box sx={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) minmax(0,1fr)", gap: 1.5 }}>
              <TextField size="small" label="Title" value={values.title}
                         onChange={(e) => set("title", e.target.value)}
                         placeholder="Name of the folder if empty" />
              <TextField size="small" label="Description" value={values.description}
                         onChange={(e) => set("description", e.target.value)} />
            </Box>

            <Box>
              <FieldLabel text="Processing folder *" help={processingHelp} />
              <Box sx={{ display: "flex", gap: 1 }}>
                <TextField size="small" fullWidth value={values.processingPath}
                           onChange={(e) => set("processingPath", e.target.value)}
                           placeholder="/path/to/new_project"
                           inputProps={{ style: { fontFamily: "monospace", fontSize: 12 },
                                         "aria-label": "Processing folder" }} />
{canBrowse ? (
                <Tooltip title="Browse folders"><IconButton size="small" aria-label="Browse folders" onClick={() => setBrowse("processing")} sx={{ flexShrink: 0, alignSelf: "center", p: 0.5, width: 32, height: 32, color: "text.secondary" }}><FolderOpenIcon className="ml-0" size={18} /></IconButton></Tooltip>
                ) : null}
              </Box>
            </Box>

            <Box>
              <FieldLabel text={jobsMode ? "Raw data folder" : "Raw data folder *"} help={dataHelp} />
              {jobsMode ? (
                <Typography sx={{ fontFamily: "monospace", fontSize: 12, color: "text.secondary",
                                  display: "flex", alignItems: "center", gap: 0.75, wordBreak: "break-all" }}>
                  <LockOutlinedIcon sx={{ fontSize: 14 }} />
                  data → {check?.sourceDataPath || "(same as the current project)"}
                </Typography>
              ) : (
                <Box sx={{ display: "flex", gap: 1 }}>
                  <TextField size="small" fullWidth value={values.dataPath}
                             onChange={(e) => set("dataPath", e.target.value)}
                             placeholder="Folder with the frames and mdoc files"
                             inputProps={{ style: { fontFamily: "monospace", fontSize: 12 },
                                           "aria-label": "Raw data folder" }} />
{canBrowse ? (
                  <Tooltip title="Browse folders"><IconButton size="small" aria-label="Browse folders" onClick={() => setBrowse("data")} sx={{ flexShrink: 0, alignSelf: "center", p: 0.5, width: 32, height: 32, color: "text.secondary" }}><FolderOpenIcon className="ml-0" size={18} /></IconButton></Tooltip>
                  ) : null}
                </Box>
              )}
            </Box>

            <Box>
              <FieldLabel text={check?.acquisition && Object.keys(check.acquisition).length
                ? `Acquisition (from ${sourceName})` : "Acquisition"} />
              <Box sx={{ display: "grid", gridTemplateColumns: "repeat(5, minmax(0,1fr))", gap: 1 }}>
                {ACQUISITION_FIELDS.map((f) => (
                  <TextField key={f.key} size="small" label={f.label}
                             value={values.acquisition[f.key] ?? ""}
                             onChange={(e) => set("acquisition", { ...values.acquisition, [f.key]: e.target.value })}
                             InputLabelProps={{ shrink: true, sx: { fontSize: 12 } }} />
                ))}
              </Box>
            </Box>

            <Box>
              <FieldLabel text="Share with" />
              <Box sx={{ display: "flex", gap: 1 }}>
                {userSearch ? (
                  <Autocomplete<ShareUser>
                    size="small"
                    fullWidth
                    options={shareOptions}
                    value={null}
                    inputValue={shareEmail}
                    onInputChange={(_e, v, reason) => { if (reason !== "reset") setShareEmail(v); }}
                    onChange={(_e, u) => { if (u) addShare(u.email); }}
                    loading={users === null}
                    getOptionLabel={(u) => (u.name ? `${u.name} <${u.email}>` : u.email)}
                    isOptionEqualToValue={(a, b) => a.email === b.email}
                    filterOptions={(opts, { inputValue }) => {
                      const q = inputValue.trim().toLowerCase();
                      const hits = q
                        ? opts.filter((u) => u.name.toLowerCase().includes(q) || u.email.toLowerCase().includes(q))
                        : opts;
                      return hits.slice(0, 50);
                    }}
                    noOptionsText={shareEmail.trim() ? "No user matches" : "No users"}
                    renderOption={(props, u) => {
                      const { key, ...rest } = props as typeof props & { key: string };
                      return (
                        <li key={key} {...rest}>
                          <Box sx={{ minWidth: 0 }}>
                            <Typography sx={{ fontSize: 13 }} noWrap>{u.name || u.email}</Typography>
                            {u.name ? (
                              <Typography sx={{ fontSize: 11, color: "text.secondary" }} noWrap>{u.email}</Typography>
                            ) : null}
                          </Box>
                        </li>
                      );
                    }}
                    renderInput={(params) => (
                      <TextField {...params} placeholder="Search users by name or email"
                                 inputProps={{ ...params.inputProps, "aria-label": "Search users" }} />
                    )}
                  />
                ) : (
                  <TextField size="small" fullWidth value={shareEmail} placeholder="name@stjude.org"
                             onChange={(e) => setShareEmail(e.target.value)}
                             onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addShare(); } }}
                             inputProps={{ "aria-label": "User email" }} />
                )}
                <TextField select size="small" value={sharePerms} sx={{ width: 130, flexShrink: 0 }}
                           inputProps={{ "aria-label": "Permission" }}
                           onChange={(e) => setSharePerms(e.target.value as TomoShareRow["user_perms"])}>
                  <MenuItem value="view-only">view-only</MenuItem>
                  <MenuItem value="editor">editor</MenuItem>
                </TextField>
                {userSearch ? null : (
                  <IconButton onClick={() => addShare()} aria-label="Add user" disabled={!shareEmail.trim()}>
                    <AddIcon fontSize="small" />
                  </IconButton>
                )}
              </Box>
              {values.shareTable.length > 0 ? (
                <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, mt: 0.75 }}>
                  {values.shareTable.map((r) => (
                    <Box key={r.user_email} sx={{ display: "inline-flex", alignItems: "center", gap: 0.5,
                                                   fontSize: 12, px: 1, py: 0.25, borderRadius: 1,
                                                   bgcolor: "action.hover" }}>
                      <Tooltip title={r.user_email}>
                        <span>{userByEmail.get(r.user_email.toLowerCase())?.name || r.user_email}</span>
                      </Tooltip>
                      {" · "}
                      <Box component="span"
                           role="button"
                           tabIndex={0}
                           title="Click to switch view-only / editor"
                           sx={{ cursor: "pointer", textDecoration: "underline dotted" }}
                           onClick={() => set("shareTable", values.shareTable.map((x) => x.user_email === r.user_email
                             ? { ...x, user_perms: x.user_perms === "editor" ? "view-only" : "editor" } : x))}>
                        {r.user_perms}
                      </Box>
                      <IconButton size="small" sx={{ p: 0.25 }} aria-label={`Remove ${r.user_email}`}
                                  onClick={() => set("shareTable",
                                    values.shareTable.filter((x) => x.user_email !== r.user_email))}>
                        <CloseIcon sx={{ fontSize: 14 }} />
                      </IconButton>
                    </Box>
                  ))}
                </Box>
              ) : null}
            </Box>
          </Box>
        )}
        {error ? <Alert severity="error" sx={{ mt: 2, whiteSpace: "pre-wrap" }}>{error}</Alert> : null}
      </DialogContent>
      {(
        <DialogActions>
          <Button onClick={onClose}>{result ? "Close" : "Cancel"}</Button>
          {!result ? (
            <Button
              variant="contained"
              onClick={() => void handleCreate()}
              disabled={!canCreate}
              startIcon={creating ? <CircularProgress size={16} color="inherit" /> : null}
            >
              {jobsMode ? `Create and link ${pluralJobs(ids.length)}` : "Create project"}
            </Button>
          ) : null}
        </DialogActions>
      )}
    </Dialog>
    {browse && browseRoot && listDir ? (
      <RemoteFileDialog
        open
        onClose={() => setBrowse(null)}
        title={browse === "processing"
          ? "Processing folder: open the parent folder and type the new name"
          : "Raw data folder: select the folder with the frames and mdoc files"}
        resolveBrowserPaths={resolveBrowserPaths}
        listRemoteDirectory={listDir}
        previewRemoteEntry={previewEntry}
        mode={browse === "processing" ? "save" : "select"}
        defaultFilename={browse === "processing" && values.processingPath.trim()
          ? values.processingPath.trim().replace(/\/+$/, "").split("/").pop() || "" : ""}
        filenameLabel="New folder name (or an existing project)"
        filenamePlaceholder="my_tomo_project"
        confirmLabel="Use this folder"
        onPick={onBrowsePick}
      />
    ) : null}
    </>
  );
}
