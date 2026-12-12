// New project from the selected protocols (node menu "Workflow > New Project
// from Selection"). The host creates a project with links to them (with the
// same ids, read-only there) and they are locked here while it uses them.
// The selection must include the protocols they need and only succeeded
// ones: the host checks it (checkNewProjectFromProtocols) when opened and
// the missing ones can be added in one click.
import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Link,
  TextField,
  Typography,
} from "@mui/material";

import { useProjectService } from "@/ProjectServiceContext";
import { useProjectRefresh } from "@/context/ProjectRefreshContext";
import type {
  Id,
  NewProjectFromProtocolsCheck,
  NewProjectFromProtocolsResult,
} from "@/services/ProjectService";

type NewProjectFromProtocolsDialogProps = {
  open: boolean;
  onClose: () => void;
  projectId: Id;
  protocolIds: string[];
};

const errorMessage = (err: unknown) =>
  err instanceof Error ? err.message : String(err);

export default function NewProjectFromProtocolsDialog({
  open,
  onClose,
  projectId,
  protocolIds,
}: NewProjectFromProtocolsDialogProps) {
  const svc = useProjectService();
  const refreshProject = useProjectRefresh();
  const [ids, setIds] = useState<string[]>(protocolIds);
  const [check, setCheck] = useState<NewProjectFromProtocolsCheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [path, setPath] = useState("");
  const [title, setTitle] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<NewProjectFromProtocolsResult | null>(null);

  useEffect(() => {
    if (open) setIds(protocolIds);
  }, [open, protocolIds]);

  useEffect(() => {
    if (!open || ids.length === 0 || !svc.checkNewProjectFromProtocols) return;
    let cancelled = false;
    setChecking(true);
    setError("");
    svc.checkNewProjectFromProtocols(projectId, ids)
      .then((c) => {
        if (cancelled) return;
        setCheck(c);
        // The suggested folder, unless one was typed
        setPath((p) => p || c.suggestedPath || "");
      })
      .catch((err) => { if (!cancelled) setError(errorMessage(err)); })
      .finally(() => { if (!cancelled) setChecking(false); });
    return () => { cancelled = true; };
  }, [open, ids, projectId, svc]);

  const missing = check?.missing ?? [];
  const notSucceeded = check?.notSucceeded ?? [];
  const canCreate = !!check && !checking && !creating && !result
    && missing.length === 0 && notSucceeded.length === 0 && path.trim() !== "";

  const handleAddMissing = useCallback(() => {
    setIds((current) => Array.from(new Set([...current, ...missing])));
  }, [missing]);

  const handleCreate = useCallback(async () => {
    if (!svc.createProjectFromProtocols) return;
    setCreating(true);
    setError("");
    try {
      const r = await svc.createProjectFromProtocols(projectId, {
        protocolIds: ids,
        path: path.trim(),
        title: title.trim(),
      });
      setResult(r || {});
      // The protocols are locked now (used by the new project)
      refreshProject();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCreating(false);
    }
  }, [svc, projectId, ids, path, title, refreshProject]);

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ fontWeight: 700 }}>New Project from Selection</DialogTitle>
      <DialogContent dividers>
        {result ? (
          <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}>
            <Alert severity="success">
              Created {result.title ? <b>{result.title}</b> : "the new project"} with{" "}
              {ids.length} job(s). They are read-only there and can not be
              changed here while it uses them.
            </Alert>
            {result.url ? (
              <Link href={result.url} target="_blank" rel="noopener">
                Open the new project
              </Link>
            ) : null}
          </Box>
        ) : (
          <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
            <Typography variant="body2">
              The new project will have links to these jobs, with the same ids,
              read-only there. New jobs can use them. While the new project uses
              them, they can not be changed or deleted in this project.
            </Typography>
            <Typography variant="body2" sx={{ fontFamily: "monospace", wordBreak: "break-word" }}>
              {ids.join(", ")}
            </Typography>

            {checking ? (
              <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                <CircularProgress size={18} />
                <Typography variant="body2">Checking the selected jobs...</Typography>
              </Box>
            ) : null}

            {missing.length > 0 ? (
              <Alert
                severity="warning"
                action={<Button color="inherit" size="small" onClick={handleAddMissing}>Add them</Button>}
              >
                These jobs are needed too: {missing.join(", ")}
              </Alert>
            ) : null}

            {notSucceeded.length > 0 ? (
              <Alert severity="error">
                Only succeeded jobs can be used: {notSucceeded.join(", ")}
              </Alert>
            ) : null}

            <TextField
              label="Title"
              size="small"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Name of the folder if empty"
              fullWidth
            />
            <TextField
              label="Folder of the new project"
              size="small"
              value={path}
              onChange={(e) => setPath(e.target.value)}
              helperText="Absolute path, it must not exist (its parent folder must)"
              fullWidth
              required
            />
          </Box>
        )}

        {error ? <Alert severity="error" sx={{ mt: 2, whiteSpace: "pre-wrap" }}>{error}</Alert> : null}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{result ? "Close" : "Cancel"}</Button>
        {!result ? (
          <Button
            variant="contained"
            onClick={() => void handleCreate()}
            disabled={!canCreate}
            startIcon={creating ? <CircularProgress size={16} color="inherit" /> : null}
          >
            Create
          </Button>
        ) : null}
      </DialogActions>
    </Dialog>
  );
}
