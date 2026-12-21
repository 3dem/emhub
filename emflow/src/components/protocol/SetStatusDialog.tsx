// src/components/protocol/SetStatusDialog.tsx
// Set by hand the status recorded for a protocol, when the one shown does
// not match what happened (e.g. running after its process died, or aborted
// while it is still running). Only the status changes: the host does not
// stop the job nor touch its outputs. The host refuses a status that does
// not agree with the job process (alive or not): its reason is shown, with
// the option of setting the status anyway (force).
import { useEffect, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
} from "@mui/material";

/** Statuses that can be set: the name for the host, the label and the
 *  status of the protocol nodes (lower case) each one becomes */
export const MANUAL_STATUSES = [
  { value: "Running", label: "Running", nodeStatus: "running" },
  { value: "Succeeded", label: "Finished", nodeStatus: "finished" },
  { value: "Failed", label: "Failed", nodeStatus: "failed" },
  { value: "Aborted", label: "Aborted", nodeStatus: "aborted" },
  { value: "Saved", label: "Saved", nodeStatus: "saved" },
];

type SetStatusDialogProps = {
  open: boolean;
  protocolId: string | null;
  /** Status shown now for the protocol (as in its node, e.g. "running") */
  currentStatus?: string;
  onClose: () => void;
  /** Rejects with the reason when the host refuses the status */
  setStatus?: (protocolId: string, status: string, force: boolean) => Promise<unknown>;
  /** The status was set (the label of the new one) */
  onDone?: (label: string) => void;
};

export default function SetStatusDialog({
  open,
  protocolId,
  currentStatus,
  onClose,
  setStatus,
  onDone,
}: SetStatusDialogProps) {
  const [status, setStatusValue] = useState<string | null>(null);
  const [force, setForce] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setStatusValue(null);
    setForce(false);
    setBusy(false);
    setError(null);
  }, [open, protocolId]);

  const current = String(currentStatus ?? "").trim().toLowerCase();
  const selected = MANUAL_STATUSES.find((s) => s.value === status);

  const submit = async () => {
    if (!protocolId || !selected || !setStatus || busy) return;
    setBusy(true);
    try {
      await setStatus(protocolId, selected.value, force);
      onDone?.(selected.label);
    } catch (e: any) {
      setError(String(e?.message || e || "The status could not be set."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={() => !busy && onClose()} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ display: "flex", alignItems: "center", gap: 1.5, py: 1.5 }}>
        <Box component="span" sx={{ flex: 1, fontWeight: 700 }}>
          Set status of {protocolId ?? ""}
        </Box>
        {current && <Chip size="small" label={current} title="Status shown now" />}
      </DialogTitle>
      <DialogContent dividers>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <Typography variant="body2">
            Use this when the status shown is not what happened to the job.
            Only the recorded status changes: the job is not stopped and its
            outputs are kept.
          </Typography>
          <ToggleButtonGroup
            exclusive
            size="small"
            color="primary"
            value={status}
            onChange={(_e, value) => {
              if (value == null) return;
              setStatusValue(value);
              setForce(false);
              setError(null);
            }}
            aria-label="New status"
          >
            {MANUAL_STATUSES.map((s) => (
              <ToggleButton
                key={s.value}
                value={s.value}
                disabled={busy || s.nodeStatus === current}
                sx={{ textTransform: "none", px: 2 }}
              >
                {s.label}
              </ToggleButton>
            ))}
          </ToggleButtonGroup>
          {status === "Succeeded" && (
            <Alert severity="info" sx={{ py: 0 }}>
              Jobs scheduled to run after this one will be launched.
            </Alert>
          )}
          {error && (
            <Alert severity="warning">
              <Box sx={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>{error}</Box>
              <FormControlLabel
                sx={{ mt: 0.5 }}
                control={
                  <Checkbox
                    size="small"
                    checked={force}
                    disabled={busy}
                    onChange={(e) => setForce(e.target.checked)}
                  />
                }
                label={
                  <Typography variant="body2">
                    Set it anyway, without checking the job process
                  </Typography>
                }
              />
            </Alert>
          )}
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>Cancel</Button>
        <Button
          onClick={submit}
          variant="contained"
          disabled={busy || !selected || (!!error && !force)}
        >
          {busy ? "Setting…" : selected ? `Set as ${selected.label}` : "Set status"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
