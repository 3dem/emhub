import { useCallback, useEffect, useState } from "react";
import {
    Box,
    Chip,
    Dialog,
    DialogContent,
    DialogTitle,
    IconButton,
    Typography,
} from "@mui/material";

import { CloseIcon } from "@/icons/index";
import type {
    TableViewerContext,
    TableViewerData,
    TableViewerEdit,
    TableViewerVariantData,
} from "@/services/ProjectService";
import TableViewerPane from "./TableViewerPane";
import { initialGalleryState } from "./TableViewerGallery";

type TableViewerDialogProps = {
    open: boolean;
    onClose: () => void;
    context: TableViewerContext;
    table: TableViewerData;
    title?: string;
    protocolLabel?: string;
};

export default function TableViewerDialog({
    open,
    onClose,
    context: givenContext,
    table: givenTable,
    title,
    protocolLabel = "",
}: TableViewerDialogProps) {
    // The shown version of the table (another iteration, see
    // TableViewerData.variants) replaces the given one with its context
    const [view, setView] = useState({ context: givenContext, table: givenTable });
    // A new pane per version of the table, but those of a pane's values
    // (in place: the pane stays open)
    const [paneKey, setPaneKey] = useState(0);
    // The unsaved edits of the table a link was followed from, for the
    // table it shows (TableViewerPane.initialEdits)
    const [carried, setCarried] = useState<TableViewerEdit[]>([]);
    const showVariant = useCallback((next: TableViewerVariantData, inPlace?: boolean) => {
        setView(next);
        if (!inPlace) {
            setCarried([]);
            setPaneKey((k) => k + 1);
        }
    }, []);
    // Another table in the place of the shown one (a link, e.g. the 3D
    // classes of an iteration from the Analyze Results of its job, and
    // back): a new pane, and its own title
    const [linked, setLinked] = useState(false);
    useEffect(() => {
        setView({ context: givenContext, table: givenTable });
        setLinked(false);
        setCarried([]);
    }, [givenContext, givenTable]);
    const { context, table } = view;
    // The gallery view settings stay when another version is shown
    const [galleryState, setGalleryState] = useState(() => initialGalleryState(givenTable.gallery));
    const showLink = useCallback((next: TableViewerVariantData, edits?: TableViewerEdit[]) => {
        setView(next);
        setCarried(edits ?? []);
        setLinked(true);
        setPaneKey((k) => k + 1);
        // The table or the gallery first, as the new table says
        setGalleryState((cur) => ({ ...cur, show: Boolean(next.table.gallery?.default) }));
    }, []);
    const resolvedTitle =
        (linked ? "" : title) ||
        table.title ||
        context.outputName;
    // Header: the job id, the data type in the chip; a title that says
    // something else (not the data type again) goes to the small line
    const jobId = String(context.protocolId ?? "");
    const showJobId = Boolean(jobId) && jobId !== "PROJECT";
    const subtitle = [
        protocolLabel && `Protocol: ${protocolLabel}`,
        showJobId && resolvedTitle !== context.pointerClass ? resolvedTitle : "",
    ].filter(Boolean).join(" · ");

    const handleClose = (
        _event: object,
        reason:
            | "backdropClick"
            | "escapeKeyDown",
    ) => {
        if (
            reason ===
            "backdropClick"
        ) {
            return;
        }

        onClose();
    };

    return (
        <Dialog
            open={open}
            onClose={handleClose}
            maxWidth={false}
            fullWidth
            PaperProps={{
                sx: {
                    width: "96vw",
                    maxWidth: "96vw",
                    height: "94vh",
                    maxHeight: "94vh",
                    minHeight: 650,
                    m: 0,
                    borderRadius: 2.5,
                    overflow: "hidden",
                    display: "flex",
                    flexDirection: "column",
                    border:
                        "1px solid var(--emf-slate-200)",
                    backgroundColor:
                        "var(--emf-white)",
                    boxShadow:
                        "0 24px 70px rgba(15,23,42,0.22)",
                },
            }}
            onDoubleClickCapture={(
                event,
            ) => {
                event.stopPropagation();
            }}
        >
            <DialogTitle
                component="div"
                sx={{
                    minHeight: 66,
                    px: 2.25,
                    py: 1.25,
                    display: "flex",
                    alignItems: "center",
                    gap: 1.25,
                    flexShrink: 0,
                    borderBottom:
                        "1px solid #475569",
                    background:
                        "linear-gradient(135deg, #1f2937 0%, #334155 58%, #475569 100%)",
                    boxShadow:
                        "0 1px 0 rgba(255,255,255,0.05)",
                }}
            >
                <Box
                    sx={{
                        minWidth: 0,
                        flex: 1,
                    }}
                >
                    <Box
                        sx={{
                            display: "flex",
                            alignItems:
                                "center",
                            gap: 1,
                            minWidth: 0,
                        }}
                    >
                        <Typography
                            sx={{
                                color: "#ffffff",
                                fontSize:
                                    "1.05rem",
                                lineHeight: 1.2,
                                fontWeight: 700,
                                overflow:
                                    "hidden",
                                textOverflow:
                                    "ellipsis",
                                whiteSpace:
                                    "nowrap",
                            }}
                        >
                            {showJobId ? jobId : resolvedTitle}
                        </Typography>

                        {context.pointerClass ? (
                            <Chip
                                size="small"
                                label={
                                    context.pointerClass
                                }
                                sx={{
                                    height: 22,
                                    borderRadius:
                                        1.25,
                                    color:
                                        "#e2e8f0",
                                    backgroundColor:
                                        "rgba(255,255,255,0.08)",
                                    border:
                                        "1px solid rgba(255,255,255,0.16)",
                                    fontSize:
                                        "0.66rem",
                                    fontWeight:
                                        600,
                                }}
                            />
                        ) : null}
                    </Box>

                    {subtitle ? (
                        <Typography
                            variant="caption"
                            sx={{
                                display: "block",
                                mt: 0.35,
                                color: "#cbd5e1",
                                fontSize:
                                    "0.68rem",
                                overflow:
                                    "hidden",
                                textOverflow:
                                    "ellipsis",
                                whiteSpace:
                                    "nowrap",
                            }}
                        >
                            {subtitle}
                        </Typography>
                    ) : null}
                </Box>

                <IconButton
                    size="small"
                    onClick={onClose}
                    aria-label="Close table viewer"
                    sx={{
                        color: "#e2e8f0",
                        border:
                            "1px solid rgba(255,255,255,0.18)",
                        backgroundColor:
                            "rgba(255,255,255,0.08)",

                        "&:hover": {
                            color: "#ffffff",
                            backgroundColor:
                                "rgba(255,255,255,0.16)",
                            borderColor:
                                "rgba(255,255,255,0.28)",
                        },
                    }}
                >
                    <CloseIcon fontSize="small" />
                </IconButton>
            </DialogTitle>

            <DialogContent
                sx={{
                    p: 0,
                    flex: 1,
                    minWidth: 0,
                    minHeight: 0,
                    overflow: "hidden",
                    display: "flex",
                }}
            >
                <TableViewerPane
                    key={paneKey}
                    context={context}
                    table={table}
                    onVariant={showVariant}
                    onLink={showLink}
                    initialEdits={carried}
                    galleryState={galleryState}
                    onGalleryStateChange={setGalleryState}
                />
            </DialogContent>
        </Dialog>
    );
}