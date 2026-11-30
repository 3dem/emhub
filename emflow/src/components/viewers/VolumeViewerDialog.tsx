// src/components/viewers/VolumeViewerDialog.tsx
//
// The "volume" analyze viewer: a map or a mask output in a VolumeViewer, in
// a dialog like TableViewerDialog's. The host's decision gives the
// VolumeViewer pane content inline (`data`) or a request for it (`source`,
// loaded with the DataLoader; EMhub: /api/get_volume_viewer), and its
// viewerConfig sets the viewer: for a mask, its map with the mask over it.
// The pane may have links to other viewers (`links`: TableViewerLink[], e.g.
// the Analyze Results of the job of a Relion map): buttons of the title bar
// that show them in the place of this dialog (resolveViewerLink, onDecision).
import { useState } from "react";
import toast from "react-hot-toast";
import { Box, Button, Chip, Dialog, DialogContent, DialogTitle, IconButton, Typography } from "@mui/material";
import { CloseIcon } from "@/icons/index";
import { useLoad } from "@/data/DataLoaderContext";
import { useProjectService } from "@/ProjectServiceContext";
import type { AnalyzeViewerResolveDecision, TableViewerLink } from "@/services/ProjectService";
import type { VolumeViewerDecision } from "@/utils/analyze-viewer-decision";
import { getTableViewerLinkIcon } from "./TableViewerActionIcons";
import VolumeViewer from "./VolumeViewer";

type VolumeViewerDialogProps = {
  decision: VolumeViewerDecision;
  onClose: () => void;
  protocolLabel?: string;
  /** Shows the viewer of a link of the pane in the place of this dialog;
   * without it the links are not shown. */
  onDecision?: (decision: AnalyzeViewerResolveDecision) => void;
};

/** Colors of the link buttons of the title bar: the teal accent of the
 * viewers (--emf-teal-600 / 700 of the light theme), fixed since the title
 * bar is dark in both themes. */
const LINK_BUTTON = { bg: "#3f7f8a", hover: "#4c93a0", disabled: "rgba(63,127,138,0.5)" };

/** The pane content of a response: {paneContent} or the pane itself. */
const paneOf = (r: any) => (r && typeof r === "object" && "paneContent" in r ? r.paneContent : r);

export default function VolumeViewerDialog({ decision, onClose, protocolLabel = "", onDecision }: VolumeViewerDialogProps) {
  const svc = useProjectService();
  const source = decision.data ? null : decision.source ?? null;
  // Not cached: the pane is small and carries the version of the files
  // (their density requests are cached by it), so a re-run job shows its
  // new volume
  const loaded = useLoad<unknown>(source?.path, source?.payload, { cache: false });
  const pane = decision.data ?? (loaded.status === "ready" ? paneOf(loaded.data) : null);

  // Links of the pane to other viewers (e.g. the Analyze Results of its job)
  const links: TableViewerLink[] = onDecision && Array.isArray(pane?.links) ? pane.links : [];
  const [linkLoading, setLinkLoading] = useState(false);
  const openLink = async (link: TableViewerLink) => {
    if (!onDecision || linkLoading) return;
    setLinkLoading(true);
    try {
      const next = await svc.resolveViewerLink(decision.context ?? {}, link.target);
      if (!next?.handled || (next.viewer !== "table" && next.viewer !== "volume")) {
        throw new Error(`The host cannot show ${link.label}.`);
      }
      onDecision(next);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : String(error));
    } finally {
      setLinkLoading(false);
    }
  };

  let body;
  if (pane) {
    body = (
      <VolumeViewer key={JSON.stringify(source ?? null)} data={pane} height="fill" {...(pane.viewerConfig ?? {})} />
    );
  } else {
    body = (
      <Typography sx={{ m: "auto", color: loaded.status === "error" ? "error.main" : "text.secondary" }}>
        {loaded.status === "error" ? loaded.error.message : source ? "Loading…" : "No volume to show."}
      </Typography>
    );
  }

  return (
    <Dialog
      open
      onClose={(_e, reason) => reason !== "backdropClick" && onClose()}
      maxWidth={false}
      fullWidth
      PaperProps={{
        sx: {
          width: "92vw", maxWidth: "92vw", height: "92vh", maxHeight: "92vh", m: 0, borderRadius: 2.5,
          overflow: "hidden", display: "flex", flexDirection: "column", border: "1px solid var(--emf-slate-200)",
          backgroundColor: "var(--emf-white)", boxShadow: "0 24px 70px rgba(15,23,42,0.22)",
        },
      }}
      onDoubleClickCapture={(event) => event.stopPropagation()}
    >
      <DialogTitle
        component="div"
        sx={{
          minHeight: 58, px: 2.25, py: 1, display: "flex", alignItems: "center", gap: 1.25, flexShrink: 0,
          borderBottom: "1px solid #475569",
          background: "linear-gradient(135deg, #1f2937 0%, #334155 58%, #475569 100%)",
        }}
      >
        <Box sx={{ minWidth: 0, flex: 1 }}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1, minWidth: 0 }}>
            <Typography sx={{ color: "#fff", fontSize: "1.05rem", fontWeight: 700, overflow: "hidden",
                              textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {decision.title || pane?.title || "Volume"}
            </Typography>
            {decision.pointerClass ? (
              <Chip size="small" label={decision.pointerClass}
                    sx={{ height: 22, borderRadius: 1.25, color: "#e2e8f0", backgroundColor: "rgba(255,255,255,0.08)",
                          border: "1px solid rgba(255,255,255,0.16)", fontSize: "0.66rem", fontWeight: 600 }} />
            ) : null}
          </Box>
          {(pane?.title || protocolLabel) && (
            <Typography variant="caption"
                        sx={{ display: "block", mt: 0.35, color: "#cbd5e1", fontSize: "0.68rem", overflow: "hidden",
                              textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {[protocolLabel && `Protocol: ${protocolLabel}`, pane?.title].filter(Boolean).join(" · ")}
            </Typography>
          )}
        </Box>
        {links.map((link) => {
          const LinkIcon = getTableViewerLinkIcon(link.icon);
          return (
            // The accent of the viewers (the teal of the table headers), filled:
            // it stands out on the dark title bar in both themes
            <Button key={link.id} variant="contained" disableElevation disabled={linkLoading}
                    title={link.title ?? `Show ${link.label}`}
                    startIcon={<LinkIcon size={16} />} onClick={() => void openLink(link)}
                    sx={{ flexShrink: 0, height: 36, px: 1.75, borderRadius: 2, textTransform: "none",
                          fontSize: "0.84rem", fontWeight: 600, letterSpacing: 0, whiteSpace: "nowrap",
                          color: "#fff", backgroundColor: LINK_BUTTON.bg,
                          border: "1px solid rgba(255,255,255,0.22)",
                          boxShadow: "0 1px 2px rgba(0,0,0,0.25)",
                          "& .MuiButton-startIcon": { mr: 0.75 },
                          "&:hover": { backgroundColor: LINK_BUTTON.hover, borderColor: "rgba(255,255,255,0.4)" },
                          "&.Mui-disabled": { color: "rgba(255,255,255,0.6)", backgroundColor: LINK_BUTTON.disabled } }}>
              {link.label}
            </Button>
          );
        })}
        <IconButton size="small" onClick={onClose} aria-label="Close volume viewer"
                    sx={{ color: "#e2e8f0", border: "1px solid rgba(255,255,255,0.18)",
                          backgroundColor: "rgba(255,255,255,0.08)",
                          "&:hover": { color: "#fff", backgroundColor: "rgba(255,255,255,0.16)" } }}>
          <CloseIcon fontSize="small" />
        </IconButton>
      </DialogTitle>
      <DialogContent sx={{ p: 2, flex: 1, minWidth: 0, minHeight: 0, overflow: "auto", display: "flex",
                           flexDirection: "column" }}>
        {body}
      </DialogContent>
    </Dialog>
  );
}
