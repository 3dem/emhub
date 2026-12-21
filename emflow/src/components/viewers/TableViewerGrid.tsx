import { useMemo, useState } from "react";
import { Box, Button, IconButton, Tooltip, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import CloseFullscreenIcon from "@mui/icons-material/CloseFullscreen";
import OpenInFullIcon from "@mui/icons-material/OpenInFull";

import type {
    TableViewerGridContent,
    TableViewerGridLayout,
    TableViewerGridOptionalCell,
    TableViewerGridSlot,
    TableViewerPaneContent,
} from "@/services/ProjectService";
import { useLoad } from "@/data/DataLoaderContext";
import TableViewerContent, {
    isGenericTableViewerContent,
} from "./TableViewerContent";
import { createPositionLink, PositionLinkContext } from "./PositionLink";

// CSS grid areas of each layout (slot names are the area names)
const GRID_LAYOUTS: Record<
    TableViewerGridLayout,
    { areas: string[]; slots: TableViewerGridSlot[] }
> = {
    "2x2": {
        areas: ["topLeft topRight", "bottomLeft bottomRight"],
        slots: ["topLeft", "topRight", "bottomLeft", "bottomRight"],
    },
    cols: {
        areas: ["left right"],
        slots: ["left", "right"],
    },
    rows: {
        areas: ["top", "bottom"],
        slots: ["top", "bottom"],
    },
    "span-top": {
        areas: ["top top", "bottomLeft bottomRight"],
        slots: ["top", "bottomLeft", "bottomRight"],
    },
    "span-bottom": {
        areas: ["topLeft topRight", "bottom bottom"],
        slots: ["topLeft", "topRight", "bottom"],
    },
    "span-left": {
        areas: ["left topRight", "left bottomRight"],
        slots: ["left", "topRight", "bottomRight"],
    },
    "span-right": {
        areas: ["topLeft right", "bottomLeft right"],
        slots: ["topLeft", "bottomLeft", "right"],
    },
};

function GridCellMessage({ message }: { message: string }) {
    return (
        <Box
            sx={{
                height: "100%",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                px: 2,
            }}
        >
            <Typography
                variant="body2"
                sx={{
                    color: "var(--emf-slate-400)",
                    textAlign: "center",
                    fontSize: "0.76rem",
                }}
            >
                {message}
            </Typography>
        </Box>
    );
}

function GridCell({
    slot,
    content,
    expanded,
    hidden = false,
    onToggleExpand,
    openers,
    closeLabel,
    onClose,
}: {
    slot: TableViewerGridSlot;
    content?: TableViewerPaneContent;
    expanded: boolean;
    /** Kept mounted (its state) but not shown: another cell is expanded. */
    hidden?: boolean;
    onToggleExpand: () => void;
    /** Buttons that open the optional cells still closed (first cell). */
    openers?: { label: string; onOpen: () => void }[];
    /** An optional cell: its button to close it. */
    closeLabel?: string;
    onClose?: () => void;
}) {
    const title = content?.title;
    const expandLabel = expanded ? "Collapse" : "Expand";
    // The title is shown in the cell header. The same object while the
    // content is the same: a viewer rebuilds what it makes from its content
    // (e.g. the 3D scene of a volume, losing its view) when it changes
    const untitled = useMemo(
        () => (content ? { ...content, title: undefined } : undefined),
        [content],
    );

    return (
        <Box
            sx={{
                gridArea: slot,
                minWidth: 0,
                minHeight: 0,
                display: hidden ? "none" : "flex",
                flexDirection: "column",
                backgroundColor: "var(--emf-white)",
                border: "1px solid var(--emf-slate-200)",
                borderRadius: 1,
                overflow: "hidden",
            }}
        >
            <Box
                sx={{
                    display: "flex",
                    alignItems: "center",
                    pl: 1.25,
                    pr: 0.25,
                    minHeight: 26,
                    borderBottom: "1px solid var(--emf-surface-soft)",
                    flexShrink: 0,
                }}
            >
                <Typography
                    sx={{
                        flex: 1,
                        minWidth: 0,
                        fontSize: "0.72rem",
                        fontWeight: 600,
                        color: "var(--emf-slate-700)",
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                    }}
                >
                    {title}
                </Typography>
                {openers?.map((o) => (
                    <Button
                        key={o.label}
                        size="small"
                        variant="outlined"
                        onClick={o.onOpen}
                        // As the buttons of the table toolbar (e.g.
                        // Extract coordinates), a little smaller
                        sx={{
                            mr: 0.5,
                            my: 0.4,
                            height: 26,
                            px: 1.25,
                            borderRadius: 1.5,
                            fontSize: "0.72rem",
                            fontWeight: 700,
                            textTransform: "none",
                            whiteSpace: "nowrap",
                            flexShrink: 0,
                            color: "var(--emf-teal-800)",
                            borderColor: "var(--emf-teal-300)",
                            backgroundColor: "var(--emf-teal-50)",
                            "&:hover": {
                                color: "var(--emf-teal-900)",
                                borderColor: "var(--emf-teal-400)",
                                backgroundColor: "var(--emf-teal-200)",
                            },
                        }}
                    >
                        {o.label}
                    </Button>
                ))}
                {onClose ? (
                    <Tooltip title={closeLabel ?? "Close"}>
                        <IconButton
                            size="small"
                            aria-label={closeLabel ?? "Close"}
                            onClick={onClose}
                            sx={{ p: 0.4, color: "var(--emf-slate-500)" }}
                        >
                            <CloseIcon sx={{ fontSize: 14 }} />
                        </IconButton>
                    </Tooltip>
                ) : null}
                <Tooltip title={expandLabel}>
                    <IconButton
                        size="small"
                        aria-label={expandLabel}
                        onClick={onToggleExpand}
                        sx={{ p: 0.4, color: "var(--emf-slate-500)" }}
                    >
                        {expanded ? (
                            <CloseFullscreenIcon sx={{ fontSize: 14 }} />
                        ) : (
                            <OpenInFullIcon sx={{ fontSize: 14 }} />
                        )}
                    </IconButton>
                </Tooltip>
            </Box>

            <Box sx={{ flex: 1, minHeight: 0, overflow: "hidden" }}>
                {!content ? null : isGenericTableViewerContent(content) ? (
                    <TableViewerContent
                        content={untitled as typeof content}
                        fit
                    />
                ) : content.kind === "empty" ? (
                    <GridCellMessage
                        message={content.message ?? "No content."}
                    />
                ) : (
                    <GridCellMessage
                        message={`Viewer '${content.kind}' is not supported in a grid.`}
                    />
                )}
            </Box>
        </Box>
    );
}

/** A cell opened by the user (TableViewerGridContent.optional): its content
 * is loaded when it shows. */
function OptionalGridCell({
    slot,
    spec,
    expanded,
    hidden,
    onToggleExpand,
    onClose,
}: {
    slot: TableViewerGridSlot;
    spec: TableViewerGridOptionalCell;
    expanded: boolean;
    hidden: boolean;
    onToggleExpand: () => void;
    onClose: () => void;
}) {
    const load = useLoad<any>(spec.source.path, spec.source.payload);
    const name = spec.title ?? spec.label;
    const content = useMemo<TableViewerPaneContent>(() => {
        if (load.status === "error")
            return { kind: "empty", title: name, message: load.error.message };
        const found = load.status === "ready" ? load.data?.paneContent ?? load.data : null;
        if (!found?.kind)
            return {
                kind: "empty",
                title: name,
                message: load.status === "ready" ? "Could not load viewer content." : "Loading…",
            };
        return spec.title ? { ...found, title: spec.title } : found;
    }, [load, name, spec.title]);
    return (
        <GridCell
            // As the other cells: remounted when expanded or collapsed
            // unless its viewer keeps its state
            key={keepsState(content) ? "kept" : expanded ? "expanded" : "grid"}
            slot={slot}
            content={content}
            expanded={expanded}
            hidden={hidden}
            onToggleExpand={onToggleExpand}
            closeLabel={name ? `Close ${name[0].toLowerCase()}${name.slice(1)}` : undefined}
            onClose={onClose}
        />
    );
}

/** Cells that keep their state when a grid cell is expanded or collapsed:
 * viewers that fit their new size by themselves. They are not remounted
 * when they are expanded, and stay mounted (hidden) while another cell is. */
function keepsState(cell: TableViewerPaneContent | undefined): boolean {
    return cell?.kind === "tiltSeries"
        || (cell?.kind === "imageSlider" && cell.layout === "volume");
}

/**
 * Up to 4 panes in a 2 x 2 grid, a pane may span two columns or two rows
 * (see TableViewerGridLayout). Each pane can be expanded to the whole grid.
 * Pass expandedSlot / onExpandedSlotChange to keep the expanded pane when the
 * grid content changes (e.g. another row); otherwise it is kept internally.
 * The same for the optional cells the user opened (openSlots).
 */
export default function TableViewerGrid({
    content,
    expandedSlot,
    onExpandedSlotChange,
    openSlots: givenOpenSlots,
    onOpenSlotsChange,
}: {
    content: TableViewerGridContent;
    expandedSlot?: TableViewerGridSlot | null;
    onExpandedSlotChange?: (slot: TableViewerGridSlot | null) => void;
    /** The optional cells opened (content.optional), kept by the host as
     * the expanded slot; otherwise kept internally. */
    openSlots?: TableViewerGridSlot[];
    onOpenSlotsChange?: (slots: TableViewerGridSlot[]) => void;
}) {
    const [ownExpandedSlot, setOwnExpandedSlot] =
        useState<TableViewerGridSlot | null>(null);
    const isControlled = onExpandedSlotChange !== undefined;
    const requestedSlot = isControlled ? expandedSlot ?? null : ownExpandedSlot;
    const setExpandedSlot = isControlled
        ? onExpandedSlotChange
        : setOwnExpandedSlot;

    // The optional cells the user opened: kept for the next contents (e.g.
    // another row), by the slot
    const [ownOpenSlots, setOwnOpenSlots] = useState<TableViewerGridSlot[]>([]);
    const openSlots = onOpenSlotsChange ? givenOpenSlots ?? [] : ownOpenSlots;
    const setOpenSlots = onOpenSlotsChange ?? setOwnOpenSlots;
    const optional = content.optional ?? {};
    const closed = (Object.keys(optional) as TableViewerGridSlot[]).filter(
        (slot) => !openSlots.includes(slot),
    );
    const givenLayout = GRID_LAYOUTS[content.layout] ?? GRID_LAYOUTS["2x2"];
    // Without the closed cells, when what is left is still a grid (cols,
    // rows); else their places stay empty
    const openAreas = givenLayout.areas
        .map((row) => row.split(" ").filter((s) => !closed.includes(s as TableViewerGridSlot)))
        .filter((row) => row.length > 0);
    const fullLayout = {
        areas: openAreas.length > 0 && openAreas.every((row) => row.length === openAreas[0].length)
            ? openAreas.map((row) => row.join(" "))
            : givenLayout.areas,
        slots: givenLayout.slots.filter((slot) => !closed.includes(slot)),
    };
    // The buttons that open the closed cells: in the first cell
    const openers = closed.map((slot) => ({
        label: optional[slot]!.label,
        onOpen: () => setOpenSlots([...openSlots, slot]),
    }));
    // A slot not in this layout (another grid) shows the whole grid
    const expanded =
        requestedSlot && fullLayout.slots.includes(requestedSlot)
            ? requestedSlot
            : null;
    const layout = expanded
        ? { areas: [expanded], slots: [expanded] }
        : fullLayout;
    const nCols = layout.areas[0].split(" ").length;
    // The first cell shown has the buttons that open the closed ones
    const anchor = layout.slots.find((slot) => !optional[slot]);
    // The volume viewers of a linked grid show the same position
    const link = useMemo(
        () => (content.linked ? createPositionLink() : null),
        [content.linked],
    );

    return (
        <PositionLinkContext.Provider value={link}>
        <Box
            sx={{
                height: "100%",
                minHeight: 0,
                p: 1,
                display: "grid",
                gap: 1,
                gridTemplateAreas: layout.areas
                    .map((row) => `"${row}"`)
                    .join(" "),
                gridTemplateColumns: `repeat(${nCols}, minmax(0, 1fr))`,
                gridTemplateRows: `repeat(${layout.areas.length}, minmax(0, 1fr))`,
                backgroundColor: "var(--emf-pane-bg)",
            }}
        >
            {fullLayout.slots
                // Hidden while another cell is expanded: only the cells that
                // keep their state stay (mounted, not shown)
                .filter((slot) => layout.slots.includes(slot) || keepsState(content.cells[slot])
                    || Boolean(optional[slot]))
                .map((slot) => optional[slot] ? (
                <OptionalGridCell
                    key={slot}
                    slot={slot}
                    spec={optional[slot]!}
                    expanded={expanded === slot}
                    hidden={!layout.slots.includes(slot)}
                    onToggleExpand={() =>
                        setExpandedSlot(expanded === slot ? null : slot)
                    }
                    onClose={() => {
                        if (expanded === slot) setExpandedSlot(null);
                        setOpenSlots(openSlots.filter((s) => s !== slot));
                    }}
                />
                ) : (
                <GridCell
                    // Remount when expanding/collapsing so plots fit the new
                    // size; a tilt series viewer or a volume viewer keeps its
                    // state (the tilt, the alignment applied, zoom; the
                    // threshold, mask, resolution coloring...) and fits by
                    // itself
                    key={keepsState(content.cells[slot])
                        ? slot
                        : `${slot}-${expanded ? "expanded" : "grid"}`}
                    slot={slot}
                    content={content.cells[slot]}
                    expanded={expanded === slot}
                    hidden={!layout.slots.includes(slot)}
                    onToggleExpand={() =>
                        setExpandedSlot(expanded === slot ? null : slot)
                    }
                    openers={slot === anchor && openers.length > 0 ? openers : undefined}
                />
            ))}
        </Box>
        </PositionLinkContext.Provider>
    );
}
