// Share an existing project: the users it is shared with (permission and
// remove) and a searchable picker of the existing users to add more
// (ShareUsersField). Nothing changes until Save.
// The host gives the transport as functions (load, listUsers, save), as for
// CreateTomoProjectDialog; mounted by EMhub's tomo project page and tomo
// projects list (EMFlow.mount("ShareProjectDialog")).
import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Typography,
} from "@mui/material";
import ShareUsersField, { type ShareRowInfo, type ShareUser, type TomoShareRow } from "./ShareUsersField";

export type ProjectSharing = { title?: string; share_table: ShareRowInfo[] };

export type ShareProjectDialogProps = {
  open: boolean;
  onClose: () => void;
  /** Name of the project, for the title (load's title if not given). */
  title?: string;
  /** Changes when another project is shared with the same mounted dialog. */
  projectKey?: string | number;
  /** Current sharing of the project. Throws the error. */
  load: () => Promise<ProjectSharing>;
  /** Users to pick from (the current user left out). */
  listUsers: () => Promise<ShareUser[]>;
  /** Store the whole share table; may return the stored sharing. */
  save: (rows: TomoShareRow[]) => Promise<ProjectSharing | void>;
  onSaved?: (rows: TomoShareRow[]) => void;
};

const errorMessage = (err: unknown) => (err instanceof Error ? err.message : String(err));

const signature = (rows: TomoShareRow[]) =>
  rows.map((r) => `${r.user_email.toLowerCase()}=${r.user_perms}`).sort().join("|");

export default function ShareProjectDialog({
  open, onClose, title, projectKey, load, listUsers, save, onSaved,
}: ShareProjectDialogProps) {
  const [rows, setRows] = useState<ShareRowInfo[] | null>(null);
  const [stored, setStored] = useState("");
  const [loadedTitle, setLoadedTitle] = useState("");
  const [users, setUsers] = useState<ShareUser[] | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  // The sharing and the users are loaded every time the dialog opens. The
  // functions are new objects on every host update(): not dependencies.
  useEffect(() => {
    if (!open) return;
    let alive = true;
    setRows(null);
    setUsers(null);
    setError("");
    setSaving(false);
    Promise.all([load(), listUsers()])
      .then(([sharing, u]) => {
        if (!alive) return;
        const table = sharing?.share_table ?? [];
        setRows(table);
        setStored(signature(table));
        setLoadedTitle(sharing?.title ?? "");
        setUsers(u ?? []);
      })
      .catch((err) => { if (alive) setError(errorMessage(err)); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, projectKey]);

  const changed = useMemo(() => rows !== null && signature(rows) !== stored, [rows, stored]);
  const name = title || loadedTitle;

  const handleSave = async () => {
    if (!rows) return;
    const table = rows.map(({ user_email, user_perms }) => ({ user_email, user_perms }));
    setSaving(true);
    setError("");
    try {
      await save(table);
      onSaved?.(table);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onClose={saving ? undefined : onClose} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ pb: 0.5 }}>
        Share project
        {name ? (
          <Typography sx={{ fontSize: 13, color: "text.secondary" }} noWrap>{name}</Typography>
        ) : null}
      </DialogTitle>
      <DialogContent sx={{ pt: "8px !important" }}>
        {error ? <Alert severity="error" sx={{ mb: 1.5 }}>{error}</Alert> : null}
        {rows === null ? (
          error ? null : (
            <Box sx={{ display: "flex", justifyContent: "center", py: 3 }}><CircularProgress size={24} /></Box>
          )
        ) : (
          <>
            <ShareUsersField rows={rows} onChange={setRows} users={users} variant="list"
                             disabled={saving} autoFocus />
            <Typography sx={{ fontSize: 11, color: "text.secondary", mt: 1 }}>
              view-only: can open the project and see its jobs and results. editor: can also
              run, change and delete jobs.
            </Typography>
          </>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={saving}>Cancel</Button>
        <Button variant="contained" onClick={() => void handleSave()} disabled={!changed || saving}
                startIcon={saving ? <CircularProgress size={16} color="inherit" /> : null}>
          Save
        </Button>
      </DialogActions>
    </Dialog>
  );
}
