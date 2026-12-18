import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import {
    Box,
    Button,
    Checkbox,
    CircularProgress,
    IconButton,
    InputAdornment,
    Menu,
    MenuItem,
    Table,
    TableBody,
    TableCell,
    TableContainer,
    TableHead,
    TableRow,
    TableSortLabel,
    TextField,
    Tooltip,
    Typography,
} from "@mui/material";
import {
    ChevronDown, ChevronLeft, ChevronRight, LayoutGrid, Maximize, Minimize, MoreHorizontal, Search, Table2,
} from "lucide-react";
import { ESCAPE_OWNER_ATTR, ViewerExpandedContext } from "./ViewerExpandedContext";
import { useProjectRefresh } from "@/context/ProjectRefreshContext";
import { TableValuesContext } from "./TableValuesContext";
import {
    TableViewerSelectionMenu,
    type TableViewerSelectionCommand,
} from "./TableViewerSelectionMenu";

import type {
    TableViewerAction,
    TableViewerLinkTarget,
    TableViewerCell,
    TableViewerCellContext,
    TableViewerContext,
    TableViewerData,
    TableViewerRow,
    TableViewerPaneContent,
    TableViewerChildrenData,
    TableViewerRowChildren,
    TableViewerEdit,
    TableViewerEditAction,
    TableViewerGridSlot,
    TableViewerInitialAction,
    TableViewerVariantData,
    WizardOpenResult,
} from "@/services/ProjectService";
import {
    getTableViewerActionIcon,
    getTableViewerLinkIcon,
    TABLE_VIEWER_LINK_BUTTON_SX,
} from "./TableViewerActionIcons";
import TableViewerGrid from "./TableViewerGrid";
import TableViewerGallery, {
    initialGalleryState,
    TableViewerColorSwatch,
    type GalleryViewState,
} from "./TableViewerGallery";
import type { VolumeDensity } from "./volume/volumeMath";
import TableViewerContent, {
    isGenericTableViewerContent,
} from "./TableViewerContent";
import { useProjectService } from "@/ProjectServiceContext";
import toast from "react-hot-toast";
import WizardDialog from "@/components/wizards/WizardDialog";

type TableViewerPaneProps = {
    context: TableViewerContext;
    table: TableViewerData;
    /** Shows another version of the table (TableViewerData.variants);
     * inPlace: for values of a pane (TableValuesContext), the pane and the
     * selection stay. */
    onVariant?: (view: TableViewerVariantData, inPlace?: boolean) => void;
    /** Shows another table in the place of this one (TableViewerData.links
     * and the actions with a `link`); without it the links are not shown
     * and those actions show their pane. */
    onLink?: (view: TableViewerVariantData, edits?: TableViewerEdit[]) => void;
    /** The unsaved edits of the table this one was linked from: those of
     * the cells this table has too (see carriedEdits) are its edits at
     * first, e.g. the tomograms unchecked in the Analyze Results of a
     * picking job stay unchecked in its coordinates table, and back. */
    initialEdits?: TableViewerEdit[];
    /** Gallery view settings (TableViewerData.gallery), kept by the host
     * across versions of the table; the pane keeps its own if omitted. */
    galleryState?: GalleryViewState;
    onGalleryStateChange?: (state: GalleryViewState) => void;
};

// Gallery cards whose density is requested at the same time
const GALLERY_CONCURRENCY = 3;

type ActivePane =
    | {
        kind: "action";
        action: TableViewerAction;
        row?: TableViewerRow;
        columnId?: string;
        content: TableViewerPaneContent;
    }
    | null;

type TableViewerChildrenScope = {
    key: string;
    children: TableViewerRowChildren;
    columnId?: string;
    cellContext?: TableViewerCellContext;
};

function formatCellValue(value: TableViewerCell): string {
    if (value === null || value === undefined) return "";

    if (typeof value === "boolean") {
        return value ? "Yes" : "No";
    }

    if (typeof value === "number") {
        return Number.isInteger(value)
            ? String(value)
            : value.toLocaleString(undefined, {
                maximumFractionDigits: 4,
            });
    }

    return value;
}

/** Numbers compare by value and text in natural order (TS_2 before TS_10);
 * empty cells always go last. */
function compareCellValues(
    a: TableViewerCell,
    b: TableViewerCell,
    sign: number,
): number {
    const aEmpty = a === null || a === undefined || a === "";
    const bEmpty = b === null || b === undefined || b === "";

    if (aEmpty || bEmpty) {
        return aEmpty === bEmpty ? 0 : aEmpty ? 1 : -1;
    }

    if (typeof a === "number" && typeof b === "number") {
        return sign * (a - b);
    }

    return sign * String(a).localeCompare(String(b), undefined, {
        numeric: true,
        sensitivity: "base",
    });
}

/** The row and action of a table's initialAction (see
 * TableViewerInitialAction), or null if the row or action does not exist. */
function findInitialAction(
    table: TableViewerData,
    initial: TableViewerInitialAction,
): {
    row: TableViewerRow;
    action: TableViewerAction;
    columnId?: string;
    cellContext?: TableViewerCellContext;
} | null {
    const row = table.rows.find(
        (r) => String(r.id) === String(initial.rowId),
    );
    if (!row) return null;

    const columnId = initial.columnId;
    const cellContext = columnId
        ? row.cellContexts?.[columnId]
        : undefined;
    if (!initial.actionId) {
        const action = cellContext?.defaultAction ?? row.defaultAction;
        return action && !action.disabled
            ? { row, action, columnId, cellContext }
            : null;
    }

    const candidates: TableViewerAction[] = [
        ...(cellContext?.defaultAction ? [cellContext.defaultAction] : []),
        ...(cellContext?.actions ?? []),
        ...(columnId
            ? table.columns.find((c) => c.id === columnId)?.actions ?? []
            : []),
        ...(row.defaultAction ? [row.defaultAction] : []),
        ...(row.actions ?? []),
    ];
    const action = candidates.find(
        (a) => a.id === initial.actionId && !a.disabled,
    );
    return action ? { row, action, columnId, cellContext } : null;
}

/** The edits of another table (the one this was linked from) that are also
 * edits of this one: of a row with the same id and a boolean edit, not
 * disabled, in the same column, with another value than the cell's. */
function carriedEdits(
    table: TableViewerData,
    edits: TableViewerEdit[] | undefined,
): Record<string, TableViewerEdit> {
    const carried: Record<string, TableViewerEdit> = {};
    for (const e of edits ?? []) {
        if (e.parentRowId !== undefined || e.childrenId !== undefined) continue;
        const row = table.rows.find((r) => String(r.id) === String(e.rowId));
        const cellEdit = row?.cellContexts?.[e.columnId]?.edit;
        if (!row || cellEdit?.type !== "boolean" || cellEdit.disabled || cellEdit.selectAll) continue;
        const original = cellEdit.checked !== undefined ? cellEdit.checked : Boolean(row.cells[e.columnId]);
        if (Boolean(e.value) === original) continue;
        // As buildEditKey of the pane, for a row of the table itself
        carried[["root", "root", String(row.id), e.columnId].join("|")] = {
            rowId: row.id, columnId: e.columnId, field: cellEdit.field, value: Boolean(e.value),
        };
    }
    return carried;
}

export default function TableViewerPane({
    context,
    table,
    onVariant,
    onLink,
    initialEdits,
    galleryState: givenGalleryState,
    onGalleryStateChange,
}: TableViewerPaneProps) {
    const svc = useProjectService();
    // Gallery view (TableViewerData.gallery), instead of the table
    const [ownGalleryState, setOwnGalleryState] = useState<GalleryViewState>(
        () => initialGalleryState(table.gallery),
    );
    const galleryState = givenGalleryState ?? ownGalleryState;
    const setGalleryState = onGalleryStateChange ?? setOwnGalleryState;
    const showGallery = Boolean(table.gallery) && galleryState.show;
    // Another version of the table (e.g. an iteration), loaded by the host
    const variants = onVariant ? table.variants : undefined;
    const [variantLoading, setVariantLoading] = useState<string | null>(null);
    // The open menu of an edit action with options (its button)
    const [editMenu, setEditMenu] = useState<{
        anchor: HTMLElement;
        action: TableViewerEditAction;
    } | null>(null);
    const chooseVariant = async (id: string) => {
        if (!variants || id === variants.value) return;
        setVariantLoading(id);
        try {
            const view = await svc.loadTableViewerVariant(context, id);
            if (!view) throw new Error(`The host cannot load this ${variants.label.toLowerCase()}.`);
            onVariant!(view);
        } catch (error) {
            toast.error(error instanceof Error ? error.message : String(error));
            setVariantLoading(null);
        }
    };
    // Another table in the place of this one (a link of the toolbar or of
    // an action), resolved by the host
    const links = onLink ? table.links : undefined;
    const [linkLoading, setLinkLoading] = useState(false);
    const openLink = async (target: TableViewerLinkTarget, label: string) => {
        if (!onLink || linkLoading) return;
        setLinkLoading(true);
        try {
            const decision = await svc.resolveViewerLink(context, target);
            if (decision?.handled && decision.viewer === "table") {
                // With the unsaved edits: the new table keeps those of
                // the cells it has too
                onLink({ context: decision.context, table: decision.table }, draftEditList);
            } else {
                throw new Error(`The host cannot show ${label}.`);
            }
        } catch (error) {
            toast.error(error instanceof Error ? error.message : String(error));
            setLinkLoading(false);
        }
    };
    // Values chosen in the pane (TableValuesContext): the version of the
    // table for them (variants.template), loaded in place; the last request wins
    const valuesRequest = useRef(0);
    const applyPaneValues = useCallback(async (values: Record<string, number>) => {
        if (!variants?.template) return;
        const all = { ...variants.values, ...values };
        const id = variants.template.replace(/\{(\w+)\}/g, (m, k) => (k in all ? String(all[k]) : m));
        if (id === variants.value) return;
        const request = ++valuesRequest.current;
        try {
            const view = await svc.loadTableViewerVariant(context, id);
            if (!view || request !== valuesRequest.current) return;
            // Not its initial action: the pane shows it already
            onVariant!({ ...view, table: { ...view.table, initialAction: undefined } }, true);
        } catch (error) {
            if (request === valuesRequest.current) {
                toast.error(error instanceof Error ? error.message : String(error));
            }
        }
    }, [variants, svc, context, onVariant]);
    const refreshProject = useProjectRefresh();
    const [searchValue, setSearchValue] = useState("");
    const [selectedRowId, setSelectedRowId] = useState<string | number | null>(
        null,
    );
    const [activePane, setActivePane] = useState<ActivePane>(null);
    // Kept across rows, so the same grid pane stays expanded
    const [gridExpandedSlot, setGridExpandedSlot] =
        useState<TableViewerGridSlot | null>(null);
    // ... and the optional cells opened (e.g. the score map of a tomogram)
    const [gridOpenSlots, setGridOpenSlots] = useState<TableViewerGridSlot[]>([]);
    // The viewer being resolved; only the last request updates the pane
    const [paneLoading, setPaneLoading] = useState(false);
    const paneRequestRef = useRef(0);

    const [draftEdits, setDraftEdits] = useState<
        Record<string, TableViewerEdit>
    >(() => carriedEdits(table, initialEdits));

    const [
        editActionBusyId,
        setEditActionBusyId,
    ] = useState<string | null>(
        null,
    );

    const draftEditList =
        useMemo(
            () =>
                Object.values(
                    draftEdits,
                ),
            [draftEdits],
        );

    const [
        expandedChildrenKeys,
        setExpandedChildrenKeys,
    ] = useState<Set<string>>(
        () => new Set(),
    );

    const [
        childrenByScopeKey,
        setChildrenByScopeKey,
    ] = useState<
        Record<string, TableViewerChildrenData>
    >({});

    const [
        childrenLoading,
        setChildrenLoading,
    ] = useState<Set<string>>(
        () => new Set(),
    );

    const [rowMenuAnchor, setRowMenuAnchor] =
        useState<HTMLElement | null>(null);
    const [rowMenuRow, setRowMenuRow] =
        useState<TableViewerRow | null>(null);

    // Sorts the loaded rows by a column the backend marked sortable
    const [sortState, setSortState] = useState<{
        columnId: string;
        direction: "asc" | "desc";
    } | null>(null);

    const handleSortClick = (columnId: string) => {
        setSortState((current) =>
            current?.columnId === columnId
                ? {
                    columnId,
                    direction:
                        current.direction === "asc" ? "desc" : "asc",
                }
                : { columnId, direction: "asc" },
        );
    };

    const filteredRows = useMemo(() => {
        const query = searchValue.trim().toLowerCase();

        const rows = !query
            ? table.rows
            : table.rows.filter((row) =>
                table.columns.some((column) => {
                    const value = row.cells[column.id];
                    return formatCellValue(value)
                        .toLowerCase()
                        .includes(query);
                }),
            );

        const sortColumn = sortState
            ? table.columns.find(
                (column) =>
                    column.id === sortState.columnId &&
                    column.sortable,
            )
            : undefined;

        if (!sortState || !sortColumn) {
            return rows;
        }

        const sign = sortState.direction === "asc" ? 1 : -1;

        // Pinned rows (All, Overall) first, out of the sort
        return [
            ...rows.filter((row) => row.pinned),
            ...rows.filter((row) => !row.pinned).sort((a, b) =>
                compareCellValues(
                    a.cells[sortColumn.id],
                    b.cells[sortColumn.id],
                    sign,
                ),
            ),
        ];
    }, [searchValue, sortState, table.columns, table.rows]);

    const hasRowActions = useMemo(
        () =>
            table.rows.some(
                (row) =>
                    Array.isArray(row.actions) &&
                    row.actions.length > 0,
            ),
        [table.rows],
    );

    const totalRows =
        table.page?.total ??
        table.rows.length;

    const loadedStart =
        table.rows.length > 0
            ? (table.page?.offset ?? 0) + 1
            : 0;

    const loadedEnd =
        (table.page?.offset ?? 0) +
        table.rows.length;

    const buildChildrenScopeKey = (
        row: TableViewerRow,
        childrenId: string,
        columnId?: string,
    ): string => {
        return [
            String(row.id),
            columnId ?? "row",
            childrenId,
        ].join("|");
    };

    const getRowChildrenScopes = (
        row: TableViewerRow,
    ): TableViewerChildrenScope[] => {
        const scopes:
            TableViewerChildrenScope[] = [];

        if (row.children) {
            scopes.push({
                key:
                    buildChildrenScopeKey(
                        row,
                        row.children.id,
                    ),
                children:
                    row.children,
            });
        }

        for (const column of table.columns) {
            const cellContext =
                row.cellContexts?.[
                column.id
                ];

            const children =
                cellContext?.children;

            if (!children) {
                continue;
            }

            scopes.push({
                key:
                    buildChildrenScopeKey(
                        row,
                        children.id,
                        column.id,
                    ),
                children,
                columnId:
                    column.id,
                cellContext,
            });
        }

        return scopes;
    };

    // The density of each gallery card (its gallery action), requested once
    // per row, a few at a time
    const galleryDensitiesRef = useRef(new Map<string, Promise<VolumeDensity>>());
    const galleryQueueRef = useRef({ active: 0, waiting: [] as (() => void)[] });
    const loadGalleryDensity = useCallback((row: TableViewerRow) => {
        const key = String(row.id);
        let p = galleryDensitiesRef.current.get(key);
        if (p) return p;
        const queue = galleryQueueRef.current;
        p = (async () => {
            if (queue.active >= GALLERY_CONCURRENCY) {
                await new Promise<void>((resolve) => queue.waiting.push(resolve));
            }
            queue.active++;
            try {
                const content = await svc.resolveTableViewerAction(context, {
                    actionId: table.gallery!.actionId,
                    rowId: row.id,
                    rowData: row.data,
                });
                const density = (content as { density?: VolumeDensity }).density;
                if (density && typeof density === "object" && "data" in density) return density;
                throw new Error(content.kind === "empty" && content.message
                    ? content.message : "No volume for this item");
            } finally {
                queue.active--;
                queue.waiting.shift()?.();
            }
        })();
        galleryDensitiesRef.current.set(key, p);
        // A failed request is tried again the next time the card is shown
        p.catch(() => galleryDensitiesRef.current.delete(key));
        return p;
    }, [svc, context, table.gallery]);

    // The last action chosen (row, cell or column action), run again when
    // another row is clicked if that row has it (see handleRowClick)
    const lastActionRef = useRef<{ actionId: string; columnId?: string } | null>(null);

    const handleAction = async (
        action: TableViewerAction,
        row?: TableViewerRow,
        columnId?: string,
        cellContext?: TableViewerCellContext,
        remember = true,
    ) => {
        if (action.disabled) return;
        // Another table instead of a pane
        if (action.link && onLink) {
            void openLink(action.link, action.label);
            return;
        }
        if (remember && row) {
            lastActionRef.current = { actionId: action.id, columnId };
        }

        const requestId = ++paneRequestRef.current;

        setPaneLoading(true);
        try {
            const content =
                await svc.resolveTableViewerAction(
                    context,
                    {
                        actionId: action.id,
                        rowId: row?.id,
                        columnId,
                        rowData: row?.data,
                        cellContext: cellContext
                            ? {
                                target:
                                    cellContext.target,
                                data:
                                    cellContext.data,
                            }
                            : undefined,
                    },
                );

            if (requestId !== paneRequestRef.current) return;
            setActivePane({
                kind: "action",
                action,
                row,
                columnId,
                content,
            });
        } catch (error) {
            if (requestId !== paneRequestRef.current) return;
            setActivePane({
                kind: "action",
                action,
                row,
                columnId,
                content: {
                    kind: "empty",
                    message:
                        error instanceof Error
                            ? error.message
                            : "Failed to load viewer.",
                },
            });
        } finally {
            if (requestId === paneRequestRef.current) {
                setPaneLoading(false);
            }
        }
    };

    // A click on a row: the last action chosen, if the row has it, or its
    // default action (the last action is still remembered for other rows)
    const handleRowClick = (row: TableViewerRow) => {
        setSelectedRowId(row.id);
        const last = lastActionRef.current;
        const found = last
            ? findInitialAction(table, { rowId: row.id, ...last })
            : null;
        if (found) {
            void handleAction(found.action, row, found.columnId, found.cellContext);
        } else if (row.defaultAction) {
            void handleAction(row.defaultAction, row, undefined, undefined, false);
        }
    };

    // table.initialAction: select its row and resolve its action once per
    // table shown
    const initialActionTableRef = useRef<TableViewerData | null>(null);
    useEffect(() => {
        const initial = table.initialAction;
        if (!initial || initialActionTableRef.current === table) return;
        initialActionTableRef.current = table;
        const found = findInitialAction(table, initial);
        if (!found) return;
        setSelectedRowId(found.row.id);
        void handleAction(
            found.action,
            found.row,
            found.columnId,
            found.cellContext,
        );
        // handleAction only depends on the context and the service
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [table]);

    // The viewer over the whole browser window (all its cells, e.g. a
    // tomogram and its score map side by side), with the previous and the
    // next row from there
    const [paneFull, setPaneFull] = useState(false);
    useEffect(() => {
        if (!paneFull) return undefined;
        // Captured: Esc leaves the full screen and does not reach a dialog
        // around it; an expanded viewer or an open panel inside takes it first
        const onKey = (e: KeyboardEvent) => {
            if (e.key !== "Escape" || document.querySelector(`[${ESCAPE_OWNER_ATTR}]`)) return;
            e.stopPropagation();
            e.preventDefault();
            setPaneFull(false);
        };
        document.addEventListener("keydown", onKey, true);
        return () => document.removeEventListener("keydown", onKey, true);
    }, [paneFull]);
    // The rows before and after the one of the viewer, as the table shows
    // them (search, sort), that have its action
    const paneSteps = (() => {
        if (!activePane?.row) return null;
        const { action, columnId, row } = activePane;
        const index = filteredRows.findIndex((r) => r.id === row.id);
        if (index < 0) return null;
        const find = (step: 1 | -1) => {
            for (let j = index + step; j >= 0 && j < filteredRows.length; j += step) {
                const found = findInitialAction(table, {
                    rowId: filteredRows[j].id, actionId: action.id, columnId });
                if (found) return found;
            }
            return null;
        };
        return { index, total: filteredRows.length, previous: find(-1), next: find(1) };
    })();
    const stepPane = (found: NonNullable<ReturnType<typeof findInitialAction>> | null) => {
        if (!found) return;
        setSelectedRowId(found.row.id);
        void handleAction(found.action, found.row, found.columnId, found.cellContext);
    };

    // The open wizard of an edit action with one (TableViewerEditAction.wizard)
    const [editWizard, setEditWizard] = useState<{
        action: TableViewerEditAction;
        wizard: WizardOpenResult;
        // Those of the action, with the rows left checked (selectionParam)
        params: Record<string, any>;
    } | null>(null);

    // The params a wizard is opened with: those of the action and, with
    // rows unchecked in the selection column, the ids of the others
    // (wizard.selectionParam). null (and a message) with no row checked
    const editWizardParams = (
        spec: NonNullable<TableViewerEditAction["wizard"]>,
    ): Record<string, any> | null => {
        const params = { ...(spec.params ?? {}) } as Record<string, any>;
        if (!spec.selectionParam || !selectionColumnId) return params;
        const rows = selectAllTargets(selectionColumnId);
        const checked = rows.filter((row) => getEditableBooleanValue(row, selectionColumnId));
        if (rows.length > 0 && checked.length === 0) {
            toast.error("Select at least one row.");
            return null;
        }
        if (checked.length < rows.length)
            params[spec.selectionParam] = checked.map((row) => String(row.id)).join(" ");
        return params;
    };

    // An action with a wizard: the wizard of the form of a new job is opened
    // with the params of the action; its OK runs the action with the params
    // the wizard returns over them (e.g. the host launches the job)
    const openEditWizard = async (action: TableViewerEditAction) => {
        const spec = action.wizard;
        if (!spec || action.disabled || editActionBusyId !== null) return;
        if (!svc.openWizard || !svc.applyWizard) {
            toast.error("The host has no wizards.");
            return;
        }
        const params = editWizardParams(spec);
        if (!params) return;
        setEditActionBusyId(action.id);
        try {
            const res = await svc.openWizard(
                context.projectId, null, spec.jobType, spec.wizardId, params,
            );
            if (res?.errors?.length) throw new Error(res.errors.join("\n"));
            setEditWizard({ action, wizard: { ...res, id: res?.id ?? spec.wizardId }, params });
        } catch (error) {
            toast.error(error instanceof Error ? error.message : "The wizard could not be opened.");
        } finally {
            setEditActionBusyId(null);
        }
    };

    const previewEditWizard = svc.previewWizard && editWizard?.action.wizard
        ? (outputs: Record<string, any>) => {
            const spec = editWizard.action.wizard!;
            return svc.previewWizard!(
                context.projectId, null, spec.jobType, spec.wizardId,
                editWizard.params, outputs);
        }
        : undefined;

    const applyEditWizard = async (outputs: Record<string, any>): Promise<string[] | void> => {
        const spec = editWizard?.action.wizard;
        if (!editWizard || !spec || !svc.applyWizard) return;
        const params = editWizard.params;
        const res = await svc.applyWizard(
            context.projectId, null, spec.jobType, spec.wizardId, params, outputs);
        if (res?.errors?.length) return res.errors;
        (res?.warnings ?? []).forEach((w) => toast(w, { icon: "⚠️", duration: 8000 }));
        const action = editWizard.action;
        setEditWizard(null);
        await handleEditAction(action, { ...params, ...(res?.params ?? {}) });
    };

    const handleEditAction = async (
        action: TableViewerEditAction,
        params?: Record<string, unknown>,
    ) => {
        if (
            action.disabled ||
            editActionBusyId !== null
        ) {
            return;
        }

        if (
            action.requiresChanges &&
            draftEditList.length === 0
        ) {
            return;
        }

        setEditActionBusyId(
            action.id,
        );

        try {
            const result =
                await svc
                    .executeTableViewerEditAction(
                        context,
                        {
                            actionId:
                                action.id,

                            edits:
                                draftEditList,

                            ...(params ? { params } : {}),
                        },
                    );

            if (!result.success) {
                throw new Error(
                    result.message ||
                    "The action could not be completed.",
                );
            }

            if (
                result.clearEdits
            ) {
                setDraftEdits({});
            }

            // E.g. a new job launched with the selected items
            if (
                result.refreshProject
            ) {
                refreshProject();
            }

            toast.success(
                result.message ||
                `${action.label} completed.`,
            );
        } catch (error) {
            toast.error(
                error instanceof Error
                    ? error.message
                    : "The action failed.",
            );
        } finally {
            setEditActionBusyId(
                null,
            );
        }
    };

    const handleToggleChildren = async (
        event: MouseEvent<HTMLButtonElement>,
        row: TableViewerRow,
        children: TableViewerRowChildren,
        columnId?: string,
        cellContext?: TableViewerCellContext,
    ) => {
        event.preventDefault();
        event.stopPropagation();

        const scopeKey =
            buildChildrenScopeKey(
                row,
                children.id,
                columnId,
            );

        if (
            expandedChildrenKeys.has(
                scopeKey,
            )
        ) {
            setExpandedChildrenKeys(
                (prev) => {
                    const next =
                        new Set(prev);

                    next.delete(
                        scopeKey,
                    );

                    return next;
                },
            );

            return;
        }

        if (
            childrenByScopeKey[
            scopeKey
            ]
        ) {
            setExpandedChildrenKeys(
                (prev) => {
                    const next =
                        new Set(prev);

                    next.add(
                        scopeKey,
                    );

                    return next;
                },
            );

            return;
        }

        setChildrenLoading(
            (prev) => {
                const next =
                    new Set(prev);

                next.add(
                    scopeKey,
                );

                return next;
            },
        );

        try {
            const result =
                await svc
                    .resolveTableViewerChildren(
                        context,
                        {
                            rowId:
                                row.id,
                            childrenId:
                                children.id,
                            rowData:
                                row.data,
                            cellContext:
                                cellContext
                                    ? {
                                        target:
                                            cellContext.target,
                                        data:
                                            cellContext.data,
                                    }
                                    : undefined,
                        },
                    );

            setChildrenByScopeKey(
                (prev) => ({
                    ...prev,
                    [scopeKey]:
                        result,
                }),
            );

            setExpandedChildrenKeys(
                (prev) => {
                    const next =
                        new Set(prev);

                    next.add(
                        scopeKey,
                    );

                    return next;
                },
            );

        } catch (error) {
            toast.error(
                error instanceof Error
                    ? error.message
                    : "Failed to load table children.",
            );

        } finally {
            setChildrenLoading(
                (prev) => {
                    const next =
                        new Set(prev);

                    next.delete(
                        scopeKey,
                    );

                    return next;
                },
            );
        }
    };

    const handleRowMenuOpen = (
        event: MouseEvent<HTMLButtonElement>,
        row: TableViewerRow,
    ) => {
        event.preventDefault();
        event.stopPropagation();

        setSelectedRowId(row.id);
        setRowMenuRow(row);
        setRowMenuAnchor(event.currentTarget);
    };

    const handleRowMenuClose = () => {
        setRowMenuAnchor(null);
        setRowMenuRow(null);
    };

    // The first boolean edit column (e.g. the host's "Selected") is the one
    // the row's right-click menu changes
    const selectionColumnId = useMemo(
        () =>
            table.columns.find((column) =>
                table.rows.some(
                    (row) =>
                        row.cellContexts?.[column.id]?.edit?.type ===
                        "boolean",
                ),
            )?.id ?? null,
        [table.columns, table.rows],
    );

    const [selectionMenu, setSelectionMenu] = useState<{
        row: TableViewerRow;
        top: number;
        left: number;
    } | null>(null);

    const handleRowContextMenu = (
        event: MouseEvent<HTMLElement>,
        row: TableViewerRow,
    ) => {
        if (!selectionColumnId) {
            return;
        }

        event.preventDefault();
        setSelectedRowId(row.id);
        setSelectionMenu({
            row,
            top: event.clientY,
            left: event.clientX,
        });
    };

    const buildEditKey = (
        row: TableViewerRow,
        columnId: string,
        parentRow?: TableViewerRow,
        childrenId?: string,
    ): string => {
        return [
            parentRow
                ? String(parentRow.id)
                : "root",
            childrenId ?? "root",
            String(row.id),
            columnId,
        ].join("|");
    };

    const getOriginalBooleanValue = (
        row: TableViewerRow,
        columnId: string,
    ): boolean => {
        const checked =
            row.cellContexts?.[columnId]?.edit?.checked;

        return checked !== undefined
            ? checked
            : Boolean(
                row.cells[columnId],
            );
    };

    const getActiveParentCascadeValue = (
        parentRow: TableViewerRow | undefined,
        childColumnId: string,
        childrenId: string | undefined,
    ): boolean | undefined => {
        if (
            !parentRow ||
            !childrenId
        ) {
            return undefined;
        }

        const cellContexts =
            parentRow.cellContexts ?? {};

        for (
            const [
                parentColumnId,
                cellContext,
            ] of Object.entries(
                cellContexts,
            )
        ) {
            const edit =
                cellContext.edit;

            if (
                edit?.type !== "boolean" ||
                !edit.cascadeToChildren
            ) {
                continue;
            }

            const cascade =
                edit.cascadeToChildren;

            if (
                cascade.childrenId !==
                childrenId
            ) {
                continue;
            }

            const targetColumnId =
                cascade.columnId ??
                parentColumnId;

            if (
                targetColumnId !==
                childColumnId
            ) {
                continue;
            }

            const parentEditKey =
                buildEditKey(
                    parentRow,
                    parentColumnId,
                );

            const parentDraftEdit =
                draftEdits[
                parentEditKey
                ];

            if (
                parentDraftEdit !==
                undefined
            ) {
                return Boolean(
                    parentDraftEdit.value,
                );
            }
        }

        return undefined;
    };

    // The checkbox of an All row (edit.selectAll) and the rows it sets: the
    // other rows with a boolean edit in the column, not disabled
    const isSelectAll = (row: TableViewerRow, columnId: string): boolean =>
        Boolean(row.cellContexts?.[columnId]?.edit?.selectAll);

    const selectAllTargets = (columnId: string): TableViewerRow[] =>
        table.rows.filter((row) => {
            const cellEdit = row.cellContexts?.[columnId]?.edit;
            return cellEdit?.type === "boolean" && !cellEdit.disabled
                && !cellEdit.selectAll;
        });

    // Sets the column of these rows as draft edits (a value equal to the
    // original one removes the edit); All rows are skipped (derived)
    const setRowsSelection = (
        rows: TableViewerRow[],
        columnId: string,
        valueOf: (current: boolean) => boolean,
    ) => {
        setDraftEdits((prev) => {
            const next = { ...prev };

            for (const row of rows) {
                const cellEdit = row.cellContexts?.[columnId]?.edit;

                if (
                    cellEdit?.type !== "boolean" ||
                    cellEdit.disabled ||
                    cellEdit.selectAll
                ) {
                    continue;
                }

                const editKey = buildEditKey(row, columnId);
                const originalValue = getOriginalBooleanValue(
                    row,
                    columnId,
                );
                const currentValue =
                    next[editKey] !== undefined
                        ? Boolean(next[editKey].value)
                        : originalValue;
                const nextValue = valueOf(currentValue);

                if (nextValue === originalValue) {
                    delete next[editKey];
                    continue;
                }

                next[editKey] = {
                    rowId: row.id,
                    columnId,
                    field: cellEdit.field,
                    value: nextValue,
                    rowData: row.data,
                };
            }

            return next;
        });
    };

    const getEditableBooleanValue = (
        row: TableViewerRow,
        columnId: string,
        parentRow?: TableViewerRow,
        childrenId?: string,
    ): boolean => {
        const cascadeValue =
            getActiveParentCascadeValue(
                parentRow,
                columnId,
                childrenId,
            );

        if (
            cascadeValue !== undefined
        ) {
            return cascadeValue;
        }

        // An All row: checked when all the others are
        if (!parentRow && isSelectAll(row, columnId)) {
            const others = selectAllTargets(columnId);
            return others.length > 0 && others.every(
                (other) => getEditableBooleanValue(other, columnId),
            );
        }

        const editKey = buildEditKey(
            row,
            columnId,
            parentRow,
            childrenId,
        );

        const draftEdit =
            draftEdits[editKey];

        if (draftEdit) {
            return Boolean(
                draftEdit.value,
            );
        }

        return getOriginalBooleanValue(
            row,
            columnId,
        );
    };

    const isBooleanEditDisabled = (
        row: TableViewerRow,
        columnId: string,
        parentRow?: TableViewerRow,
        childrenId?: string,
    ): boolean => {
        const cellEdit =
            row.cellContexts?.[
                columnId
            ]?.edit;

        if (
            cellEdit?.disabled
        ) {
            return true;
        }

        return (
            getActiveParentCascadeValue(
                parentRow,
                columnId,
                childrenId,
            ) !== undefined
        );
    };

    const handleBooleanEdit = (
        event: MouseEvent<HTMLButtonElement>,
        row: TableViewerRow,
        columnId: string,
        parentRow?: TableViewerRow,
        childrenId?: string,
    ) => {
        event.preventDefault();
        event.stopPropagation();

        const cellEdit =
            row.cellContexts?.[
                columnId
            ]?.edit;

        if (
            cellEdit?.type !== "boolean" ||
            cellEdit.disabled
        ) {
            return;
        }

        if (
            getActiveParentCascadeValue(
                parentRow,
                columnId,
                childrenId,
            ) !== undefined
        ) {
            return;
        }

        const editKey = buildEditKey(
            row,
            columnId,
            parentRow,
            childrenId,
        );

        const originalValue =
            getOriginalBooleanValue(
                row,
                columnId,
            );

        const currentValue =
            getEditableBooleanValue(
                row,
                columnId,
                parentRow,
                childrenId,
            );

        const nextValue =
            !currentValue;

        // An All row checks or unchecks all the others
        if (!parentRow && cellEdit.selectAll) {
            setRowsSelection(
                selectAllTargets(columnId),
                columnId,
                () => nextValue,
            );
            return;
        }

        setDraftEdits((prev) => {
            const next = {
                ...prev,
            };

            if (
                nextValue ===
                originalValue
            ) {
                delete next[
                    editKey
                ];

                return next;
            }

            next[editKey] = {
                rowId: row.id,
                columnId,
                field:
                    cellEdit.field,
                value:
                    nextValue,
                parentRowId:
                    parentRow?.id,
                childrenId,
                rowData:
                    row.data,
            };

            return next;
        });
    };

    // Sets the selection column of the shown rows (search and sort apply),
    // as draft edits like the checkbox clicks
    const handleSelectionCommand = (
        command: TableViewerSelectionCommand,
    ) => {
        const columnId = selectionColumnId;
        const clickedRow = selectionMenu?.row;

        if (!columnId || !clickedRow) {
            return;
        }

        const clickedIndex = filteredRows.findIndex(
            (row) => row.id === clickedRow.id,
        );
        const [action, range] = command.split("-") as [
            "select" | "deselect" | "invert",
            "all" | "to" | "from" | undefined,
        ];
        const targetRows =
            range === "to"
                ? filteredRows.slice(0, clickedIndex + 1)
                : range === "from"
                    ? filteredRows.slice(Math.max(clickedIndex, 0))
                    : filteredRows;

        setRowsSelection(
            targetRows,
            columnId,
            (current) =>
                action === "invert"
                    ? !current
                    : action === "select",
        );
    };

    // Actions naming a known icon are drawn as icon buttons, the others as text
    const renderActionButton = (
        action: TableViewerAction,
        row: TableViewerRow,
        columnId: string,
        cellContext?: TableViewerCellContext,
    ) => {
        const onClick = (event: MouseEvent) => {
            event.stopPropagation();

            void handleAction(
                action,
                row,
                columnId,
                cellContext,
            );
        };

        const ActionIcon =
            getTableViewerActionIcon(action.icon);

        if (ActionIcon) {
            const active =
                activePane?.kind === "action" &&
                activePane.action.id === action.id &&
                activePane.row?.id === row.id;

            return (
                <Tooltip
                    key={action.id}
                    title={action.label}
                >
                    <IconButton
                        size="small"
                        aria-label={action.label}
                        onClick={onClick}
                        sx={{
                            width: 24,
                            height: 24,
                            p: 0.25,
                            flexShrink: 0,
                            color: active
                                ? "#2563eb"
                                : "var(--emf-slate-600)",
                            backgroundColor: active
                                ? "var(--emf-indigo-100)"
                                : "transparent",

                            "&:hover": {
                                backgroundColor: "var(--emf-surface-soft)",
                                color: "#2563eb",
                            },

                            "& svg": {
                                width: 18,
                                height: 18,
                            },
                        }}
                    >
                        <ActionIcon />
                    </IconButton>
                </Tooltip>
            );
        }

        return (
            <Button
                key={action.id}
                size="small"
                variant="text"
                onClick={onClick}
                sx={{
                    minWidth: 0,
                    px: 0.5,
                    py: 0,
                    textTransform:
                        "none",
                    fontSize:
                        "0.68rem",
                    whiteSpace:
                        "nowrap",
                }}
            >
                {action.label}
            </Button>
        );
    };

    const renderCell = (
        row: TableViewerRow,
        columnId: string,
        columnActions?: TableViewerAction[],
        parentRow?: TableViewerRow,
        childrenId?: string,
        forceEditDisabled = false,
    ) => {
        const text = formatCellValue(
            row.cells[columnId],
        );

        const cellContext =
            row.cellContexts?.[columnId];

        const cellEdit =
            cellContext?.edit;

        const cellChildren =
            cellContext?.children;

        const cellChildrenKey =
            cellChildren
                ? buildChildrenScopeKey(
                    row,
                    cellChildren.id,
                    columnId,
                )
                : null;

        const childrenToggle =
            cellChildren &&
                cellChildrenKey ? (
                <IconButton
                    size="small"
                    onClick={(event) =>
                        void handleToggleChildren(
                            event,
                            row,
                            cellChildren,
                            columnId,
                            cellContext,
                        )
                    }
                    sx={{
                        width: 20,
                        height: 20,
                        p: 0,
                        flexShrink: 0,
                        color: "var(--emf-slate-500)",
                    }}
                >
                    {childrenLoading.has(
                        cellChildrenKey,
                    ) ? (
                        <CircularProgress
                            size={11}
                        />
                    ) : expandedChildrenKeys.has(
                        cellChildrenKey,
                    ) ? (
                        <ChevronDown
                            size={13}
                            strokeWidth={1.8}
                        />
                    ) : (
                        <ChevronRight
                            size={13}
                            strokeWidth={1.8}
                        />
                    )}
                </IconButton>
            ) : null;

        if (
            cellEdit?.type === "boolean"
        ) {
            const checked =
                getEditableBooleanValue(
                    row,
                    columnId,
                    parentRow,
                    childrenId,
                );

            const checkbox = (
                <Checkbox
                    size="small"
                    checked={checked}
                    disabled={
                        forceEditDisabled ||
                        isBooleanEditDisabled(
                            row,
                            columnId,
                            parentRow,
                            childrenId,
                        )
                    }
                    onClick={(event) =>
                        handleBooleanEdit(
                            event,
                            row,
                            columnId,
                            parentRow,
                            childrenId,
                        )
                    }
                    sx={{
                        p: 0.25,
                        color: "var(--emf-slate-400)",

                        "&.Mui-checked": {
                            color: "var(--emf-teal-600)",
                        },

                        "&.Mui-disabled": {
                            color: "var(--emf-slate-300)",
                        },

                        "&.Mui-disabled.Mui-checked": {
                            color: "var(--emf-teal-muted)",
                        },
                    }}
                />
            );

            // A checkbox next to the cell value (edit.checked)
            return cellEdit.checked !== undefined ? (
                <Box
                    component="span"
                    sx={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 0.5,
                    }}
                >
                    {checkbox}
                    {text}
                </Box>
            ) : (
                checkbox
            );
        }

        const enabledActions = (
            cellContext?.actions ??
            columnActions ??
            []
        ).filter(
            (action) => !action.disabled,
        );

        const explicitDefaultAction =
            cellContext?.defaultAction;

        const defaultAction =
            explicitDefaultAction &&
                !explicitDefaultAction.disabled
                ? explicitDefaultAction
                : enabledActions.length === 1 &&
                    !getTableViewerActionIcon(
                        enabledActions[0].icon,
                    )
                    ? enabledActions[0]
                    : undefined;

        const secondaryActions =
            defaultAction
                ? enabledActions.filter(
                    (action) =>
                        action.id !==
                        defaultAction.id,
                )
                : enabledActions;

        if (
            defaultAction &&
            text
        ) {
            return (
                <Box
                    sx={{
                        display: "flex",
                        alignItems: "center",
                        gap: 0.5,
                        minWidth: 0,
                    }}
                >
                    {childrenToggle}

                    <Button
                        variant="text"
                        size="small"
                        onClick={(event) => {
                            event.stopPropagation();

                            void handleAction(
                                defaultAction,
                                row,
                                columnId,
                                cellContext,
                            );
                        }}
                        sx={{
                            minWidth: 0,
                            p: 0,
                            justifyContent:
                                "flex-start",
                            textTransform: "none",
                            fontSize: "0.76rem",
                            fontWeight: 500,
                            color: "var(--emf-slate-700)",
                            overflow: "hidden",
                            textOverflow:
                                "ellipsis",
                            whiteSpace: "nowrap",

                            "&:hover": {
                                backgroundColor:
                                    "transparent",
                                color: "#2563eb",
                                textDecoration:
                                    "underline",
                            },
                        }}
                    >
                        {text}
                    </Button>

                    {secondaryActions.map(
                        (action) => (
                            renderActionButton(
                                action,
                                row,
                                columnId,
                                cellContext,
                            )
                        ),
                    )}
                </Box>
            );
        }

        if (
            enabledActions.length > 0
        ) {
            return (
                <Box
                    sx={{
                        display: "flex",
                        flexWrap: "wrap",
                        alignItems: "center",
                        columnGap: 0.75,
                        rowGap: 0.25,
                        minWidth: 0,
                    }}
                >
                    {childrenToggle}
                    {text && (
                        <Typography
                            component="span"
                            sx={{
                                fontSize:
                                    "0.76rem",
                                overflow:
                                    "hidden",
                                textOverflow:
                                    "ellipsis",
                                whiteSpace:
                                    "nowrap",
                            }}
                        >
                            {text}
                        </Typography>
                    )}

                    {enabledActions.map(
                        (action) => (
                            renderActionButton(
                                action,
                                row,
                                columnId,
                                cellContext,
                            )
                        ),
                    )}
                </Box>
            );
        }

        return (
            <Box
                sx={{
                    display: "flex",
                    alignItems: "center",
                    gap: 0.5,
                    minWidth: 0,
                }}
            >
                {childrenToggle}

                <Typography
                    component="span"
                    sx={{
                        fontSize:
                            "0.76rem",
                        color:
                            "var(--emf-slate-700)",
                        overflow:
                            "hidden",
                        textOverflow:
                            "ellipsis",
                        whiteSpace:
                            "nowrap",
                    }}
                >
                    {text}
                </Typography>
            </Box>
        );
    };

    return (
        <TableValuesContext.Provider value={variants?.template ? applyPaneValues : null}>
        <ViewerExpandedContext.Provider value={paneFull}>
        <Box
            sx={{
                display: "grid",
                // The gallery takes more width than the table
                gridTemplateColumns: showGallery
                    ? "minmax(520px, 56%) minmax(0, 1fr)"
                    : "minmax(520px, 44%) minmax(0, 1fr)",
                flex: 1,
                height: "100%",
                minHeight: 0,
                minWidth: 0,
                backgroundColor: "var(--emf-pane-bg)",
            }}
        >
            {/* LEFT PANEL */}
            <Box
                sx={{
                    minWidth: 0,
                    minHeight: 0,
                    display: "flex",
                    flexDirection: "column",
                    backgroundColor: "var(--emf-white)",
                    borderRight:
                        "1px solid var(--emf-gray-200)",
                }}
            >
                {/* Toolbar */}
                <Box
                    sx={{
                        px: 2,
                        py: 1.25,
                        minHeight: 58,
                        display: "flex",
                        alignItems: "center",
                        // The search field gives its width first; then, on
                        // a second line what does not fit (a link, the
                        // changes and several actions in a narrow table),
                        // not over the viewer beside
                        flexWrap: "wrap",
                        columnGap: 1,
                        rowGap: 0.75,
                        borderBottom:
                            "1px solid var(--emf-gray-200)",
                        background:
                            "linear-gradient(180deg, var(--emf-white) 0%, var(--emf-surface-tint) 100%)",
                    }}
                >
                    <TextField
                        size="small"
                        value={searchValue}
                        onChange={(event) =>
                            setSearchValue(
                                event.target.value,
                            )
                        }
                        placeholder="Search..."
                        sx={{
                            // Wide when there is room (before the spacer
                            // of the toolbar), narrow before anything wraps
                            flex: "1000 1 72px",
                            minWidth: 72,
                            maxWidth: 240,
                            "& .MuiOutlinedInput-root": {
                                height: 34,
                                borderRadius: 2,
                                backgroundColor: "var(--emf-white)",
                                fontSize: "0.76rem",

                                "& fieldset": {
                                    borderColor: "var(--emf-border-soft)",
                                },

                                "&:hover fieldset": {
                                    borderColor: "var(--emf-teal-300)",
                                },

                                "&.Mui-focused fieldset": {
                                    borderColor: "var(--emf-teal-600)",
                                    borderWidth: 1,
                                },
                            },
                        }}
                        InputProps={{
                            startAdornment: (
                                <InputAdornment position="start">
                                    <Search
                                        size={15}
                                        strokeWidth={1.8}
                                        color="var(--emf-teal-600)"
                                    />
                                </InputAdornment>
                            ),
                        }}
                    />

                    <Typography
                        variant="caption"
                        sx={{
                            color: "var(--emf-slate-500)",
                            fontSize: "0.7rem",
                            whiteSpace: "nowrap",
                        }}
                    >
                        {totalRows ===
                            table.rows.length
                            ? `${totalRows} items`
                            : `${table.rows.length} / ${totalRows} loaded`}
                    </Typography>

                    {links?.map((link) => {
                        const LinkIcon = getTableViewerLinkIcon(link.icon);
                        return (
                            <Tooltip key={link.id} title={link.title ?? `Show ${link.label}`}>
                                <span>
                                    <Button
                                        variant="contained"
                                        disableElevation
                                        disabled={linkLoading}
                                        startIcon={<LinkIcon size={15} />}
                                        onClick={() => void openLink(link.target, link.label)}
                                        sx={{ ...TABLE_VIEWER_LINK_BUTTON_SX, height: 34, fontSize: "0.78rem" }}
                                    >
                                        {link.label}
                                    </Button>
                                </span>
                            </Tooltip>
                        );
                    })}
                    {linkLoading && <CircularProgress size={16} />}

                    {variants && variants.options.length > 1 && (
                        <TextField
                            select
                            size="small"
                            label={variants.label}
                            value={variantLoading ?? variants.value}
                            disabled={Boolean(variantLoading)}
                            onChange={(event) => chooseVariant(event.target.value)}
                            sx={{
                                minWidth: 150,
                                "& .MuiOutlinedInput-root": {
                                    height: 34,
                                    borderRadius: 2,
                                    backgroundColor: "var(--emf-white)",
                                    fontSize: "0.76rem",
                                },
                                "& .MuiInputLabel-root": { fontSize: "0.76rem" },
                            }}
                            SelectProps={{ MenuProps: { PaperProps: { sx: { maxHeight: 360 } } } }}
                        >
                            {variants.options.map((option) => (
                                <MenuItem key={option.id} value={option.id} sx={{ fontSize: "0.76rem" }}>
                                    {option.label}
                                </MenuItem>
                            ))}
                        </TextField>
                    )}
                    {variantLoading && <CircularProgress size={16} />}

                    {table.gallery && (
                        <Box
                            sx={{
                                display: "flex",
                                border: "1px solid var(--emf-border-soft)",
                                borderRadius: 2,
                                overflow: "hidden",
                                flexShrink: 0,
                            }}
                        >
                            {([
                                [false, "Table", Table2],
                                [true, "Gallery", LayoutGrid],
                            ] as const).map(([gallery, label, Icon]) => (
                                <Tooltip key={label} title={label}>
                                    <IconButton
                                        size="small"
                                        aria-label={label}
                                        aria-pressed={showGallery === gallery}
                                        onClick={() => setGalleryState({ ...galleryState, show: gallery })}
                                        sx={{
                                            borderRadius: 0,
                                            px: 0.9,
                                            height: 32,
                                            color: showGallery === gallery
                                                ? "var(--emf-teal-800)"
                                                : "var(--emf-slate-500)",
                                            backgroundColor: showGallery === gallery
                                                ? "var(--emf-teal-110)"
                                                : "var(--emf-white)",
                                        }}
                                    >
                                        <Icon size={16} strokeWidth={1.8} />
                                    </IconButton>
                                </Tooltip>
                            ))}
                        </Box>
                    )}

                    {draftEditList.length > 0 && (
                        <Typography
                            variant="caption"
                            sx={{
                                color: "var(--emf-teal-800)",
                                fontSize: "0.7rem",
                                fontWeight: 700,
                                whiteSpace:
                                    "nowrap",
                            }}
                        >
                            {draftEditList.length === 1
                                ? "1 change"
                                : `${draftEditList.length} changes`}
                        </Typography>
                    )}

                    {/* Spacer (without a gap of its own) */}
                    <Box
                        sx={{
                            flex: 1,
                            ml: -1,
                        }}
                    />

                    {(table.actions ?? []).map(
                        (action) => (
                            <Button
                                key={action.id}
                                size="small"
                                variant="outlined"
                                disabled={action.disabled}
                                onClick={() =>
                                    handleAction(action)
                                }
                                sx={{
                                    height: 32,
                                    px: 1.25,
                                    borderRadius: 1.5,
                                    textTransform: "none",
                                    fontSize: "0.72rem",
                                    fontWeight: 600,
                                    color: "var(--emf-teal-800)",
                                    borderColor: "var(--emf-teal-border-strong)",
                                    backgroundColor: "var(--emf-teal-110)",

                                    "&:hover": {
                                        color: "var(--emf-teal-900)",
                                        borderColor: "var(--emf-teal-300)",
                                        backgroundColor: "var(--emf-teal-200)",
                                    },
                                }}
                            >
                                {action.label}
                            </Button>
                        ),
                    )}

                    {draftEditList.length >
                        0 && (
                            <Button
                                size="small"
                                variant="text"
                                disabled={
                                    editActionBusyId !==
                                    null
                                }
                                onClick={() =>
                                    setDraftEdits({})
                                }
                                sx={{
                                    height: 32,
                                    px: 1,
                                    textTransform:
                                        "none",
                                    fontSize:
                                        "0.72rem",
                                    color:
                                        "var(--emf-slate-500)",

                                    "&:hover": {
                                        backgroundColor:
                                            "var(--emf-slate-100)",
                                        color:
                                            "var(--emf-slate-700)",
                                    },
                                }}
                            >
                                Reset
                            </Button>
                        )}

                    {(
                        table.editActions ??
                        []
                    ).map(
                        (action) => {
                            const busy =
                                editActionBusyId ===
                                action.id ||
                                Boolean(
                                    action.options?.some(
                                        (o) =>
                                            o.id ===
                                            editActionBusyId,
                                    ),
                                );

                            const disabled =
                                Boolean(
                                    action.disabled,
                                ) ||
                                editActionBusyId !==
                                null ||
                                (
                                    Boolean(
                                        action.requiresChanges,
                                    ) &&
                                    draftEditList.length ===
                                    0
                                );

                            return (
                                <Button
                                    key={
                                        action.id
                                    }
                                    size="small"
                                    variant="outlined"
                                    disabled={
                                        disabled
                                    }
                                    title={
                                        action.title
                                    }
                                    onClick={(event) =>
                                        action.options
                                            ?.length
                                            ? setEditMenu({
                                                anchor: event.currentTarget,
                                                action,
                                            })
                                            : action.wizard
                                                ? void openEditWizard(action)
                                                : void handleEditAction(
                                                    action,
                                                )
                                    }
                                    sx={{
                                        height: 32,
                                        minWidth: 72,
                                        flexShrink: 0,
                                        whiteSpace: "nowrap",
                                        px: 1.25,
                                        borderRadius:
                                            1.5,
                                        textTransform:
                                            "none",
                                        fontSize:
                                            "0.72rem",
                                        fontWeight:
                                            700,
                                        color:
                                            "var(--emf-teal-800)",
                                        borderColor:
                                            "var(--emf-teal-300)",
                                        backgroundColor:
                                            "var(--emf-teal-50)",

                                        "&:hover": {
                                            color:
                                                "var(--emf-teal-900)",
                                            borderColor:
                                                "var(--emf-teal-400)",
                                            backgroundColor:
                                                "var(--emf-teal-200)",
                                        },
                                    }}
                                >
                                    {busy ? (
                                        <CircularProgress
                                            size={14}
                                        />
                                    ) : action.options
                                          ?.length ? (
                                        <>
                                            {action.label}
                                            <ChevronDown
                                                size={14}
                                                style={{ marginLeft: 4 }}
                                            />
                                        </>
                                    ) : (
                                        action.label
                                    )}
                                </Button>
                            );
                        },
                    )}

                    {/* The options of an action with a menu */}
                    <Menu
                        anchorEl={editMenu?.anchor}
                        open={Boolean(editMenu)}
                        onClose={() => setEditMenu(null)}
                    >
                        {(editMenu?.action.options ?? []).map((option) => {
                            // An option that needs changes (e.g. rows
                            // unchecked) is greyed without them; its tooltip
                            // is on the item around it (a disabled item has
                            // no pointer events)
                            const off = Boolean(option.disabled)
                                || (Boolean(option.requiresChanges) && draftEditList.length === 0);
                            return (
                                <Box key={option.id} component="li" title={option.title}
                                     sx={{ listStyle: "none" }}>
                                    <MenuItem
                                        component="div"
                                        disabled={off}
                                        sx={{ fontSize: "0.76rem" }}
                                        onClick={() => {
                                            const action: TableViewerEditAction = {
                                                ...editMenu!.action,
                                                id: option.id,
                                                label: option.label,
                                                title: option.title,
                                                disabled: option.disabled,
                                                requiresChanges: option.requiresChanges,
                                                wizard: option.wizard,
                                                options: undefined,
                                            };
                                            setEditMenu(null);
                                            if (action.wizard) void openEditWizard(action);
                                            else void handleEditAction(action);
                                        }}
                                    >
                                        {option.label}
                                    </MenuItem>
                                </Box>
                            );
                        })}
                    </Menu>

                </Box>

                {showGallery && table.gallery && (
                    <TableViewerGallery
                        gallery={table.gallery}
                        rows={filteredRows.filter((row) => row.gallery !== false)}
                        state={galleryState}
                        onStateChange={setGalleryState}
                        loadDensity={loadGalleryDensity}
                        selectedRowId={selectedRowId}
                        onOpen={handleRowClick}
                        selection={selectionColumnId ? {
                            isChecked: (row) => getEditableBooleanValue(row, selectionColumnId),
                            onToggle: (event, row) => handleBooleanEdit(event, row, selectionColumnId),
                        } : null}
                        onContextMenu={handleRowContextMenu}
                    />
                )}

                {/* Table */}
                {!showGallery && <TableContainer
                    sx={{
                        flex: 1,
                        minHeight: 0,
                        overflow: "auto",
                    }}
                >
                    <Table
                        stickyHeader
                        size="small"
                        sx={{
                            // The columns with a width keep it: the others
                            // (they share what is left) are never squeezed
                            // out by them, the table scrolls instead
                            minWidth: Math.max(620, 34 + table.columns.reduce(
                                (sum, c) => sum + (typeof c.width === "number" ? c.width : 64), 0)),
                            tableLayout: "fixed",
                        }}
                    >
                        <TableHead>
                            <TableRow>
                                <TableCell
                                    sx={{
                                        width: 34,
                                        px: 1,
                                        py: 1,
                                        backgroundColor: "var(--emf-teal-150)",
                                        borderBottom:
                                            "1px solid var(--emf-teal-border-strong)",
                                    }}
                                />

                                {table.columns.map(
                                    (column) => (
                                        <TableCell
                                            key={column.id}
                                            align="left"
                                            sx={{
                                                width:
                                                    column.width,
                                                px: 1.25,
                                                py: 1,
                                                backgroundColor: "var(--emf-teal-150)",
                                                borderBottom: "1px solid var(--emf-teal-border-strong)",
                                                color: "var(--emf-teal-800)",
                                                fontSize: "0.7rem",
                                                fontWeight: 700,
                                                letterSpacing: "0.01em",
                                                whiteSpace: "nowrap",
                                            }}
                                        >
                                            {column.sortable ? (
                                                <TableSortLabel
                                                    active={
                                                        sortState?.columnId ===
                                                        column.id
                                                    }
                                                    direction={
                                                        sortState?.columnId ===
                                                            column.id
                                                            ? sortState.direction
                                                            : "asc"
                                                    }
                                                    onClick={() =>
                                                        handleSortClick(
                                                            column.id,
                                                        )
                                                    }
                                                    sx={{
                                                        color: "inherit",
                                                        "&.Mui-active": {
                                                            color: "inherit",
                                                        },
                                                        "& .MuiTableSortLabel-icon":
                                                        {
                                                            fontSize: "0.9rem",
                                                        },
                                                    }}
                                                >
                                                    {column.label}
                                                </TableSortLabel>
                                            ) : (
                                                column.label
                                            )}
                                        </TableCell>
                                    ),
                                )}

                                {hasRowActions && (
                                    <TableCell
                                        sx={{
                                            width: 48,
                                            p: 0,
                                            backgroundColor: "var(--emf-teal-150)",
                                            borderBottom: "1px solid var(--emf-teal-border-strong)",
                                        }}
                                    />
                                )}
                            </TableRow>
                        </TableHead>

                        <TableBody>
                            {filteredRows.map(
                                (row) => {
                                    const selected =
                                        selectedRowId ===
                                        row.id;

                                    const rowChildrenKey =
                                        row.children
                                            ? buildChildrenScopeKey(
                                                row,
                                                row.children.id,
                                            )
                                            : null;

                                    const expandedScopes =
                                        getRowChildrenScopes(
                                            row,
                                        ).filter(
                                            (scope) =>
                                                expandedChildrenKeys.has(
                                                    scope.key,
                                                ) &&
                                                Boolean(
                                                    childrenByScopeKey[
                                                    scope.key
                                                    ],
                                                ),
                                        );

                                    return (
                                        <Fragment key={String(row.id)}>
                                            <TableRow
                                                hover
                                                selected={
                                                    selected
                                                }
                                                onContextMenu={(event) =>
                                                    handleRowContextMenu(
                                                        event,
                                                        row,
                                                    )
                                                }
                                                onClick={() =>
                                                    handleRowClick(row)
                                                }
                                                sx={{
                                                    cursor:
                                                        "pointer",
                                                    height: 42,

                                                    "& td": {
                                                        backgroundColor:
                                                            selected
                                                                ? "var(--emf-row-selected)"
                                                                : "var(--emf-white)",
                                                        borderBottom:
                                                            "1px solid var(--emf-slate-100)",
                                                    },

                                                    "&:hover td": {
                                                        backgroundColor:
                                                            selected
                                                                ? "var(--emf-row-selected-hover)"
                                                                : "var(--emf-slate-50)",
                                                    },

                                                    ...(selected
                                                        ? {
                                                            "& td:first-of-type":
                                                            {
                                                                boxShadow:
                                                                    "inset 3px 0 0 var(--emf-row-selected-accent)",
                                                            },
                                                        }
                                                        : {}),
                                                }}
                                            >
                                                <TableCell
                                                    sx={{
                                                        px: 1,
                                                        py: 0.75,
                                                        textAlign:
                                                            "center",
                                                    }}
                                                >
                                                    {row.children &&
                                                        rowChildrenKey ? (
                                                        <IconButton
                                                            size="small"
                                                            onClick={(event) =>
                                                                void handleToggleChildren(
                                                                    event,
                                                                    row,
                                                                    row.children!,
                                                                )
                                                            }
                                                            sx={{
                                                                width: 24,
                                                                height: 24,
                                                                p: 0,
                                                            }}
                                                        >
                                                            {childrenLoading.has(
                                                                rowChildrenKey,
                                                            ) ? (
                                                                <CircularProgress
                                                                    size={12}
                                                                />
                                                            ) : expandedChildrenKeys.has(
                                                                rowChildrenKey,
                                                            ) ? (
                                                                <ChevronDown
                                                                    size={14}
                                                                    strokeWidth={1.8}
                                                                />
                                                            ) : (
                                                                <ChevronRight
                                                                    size={14}
                                                                    strokeWidth={1.8}
                                                                />
                                                            )}
                                                        </IconButton>
                                                    ) : (
                                                        <Box sx={{ width: 14, height: 14 }} />
                                                    )}
                                                </TableCell>

                                                {table.columns.map(
                                                    (column) => (
                                                        <TableCell
                                                            key={
                                                                column.id
                                                            }
                                                            align="left"
                                                            sx={{
                                                                px: 1.25,
                                                                py: 0.75,
                                                                minWidth: 0,
                                                                overflow:
                                                                    "hidden",
                                                            }}
                                                        >
                                                            {row.color && column.id === table.colorColumn ? (
                                                                // The color of the row's item (of its 3D volume)
                                                                <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, minWidth: 0 }}>
                                                                    <TableViewerColorSwatch color={row.color} />
                                                                    <Box sx={{ minWidth: 0 }}>
                                                                        {renderCell(row, column.id, column.actions)}
                                                                    </Box>
                                                                </Box>
                                                            ) : renderCell(
                                                                row,
                                                                column.id,
                                                                column.actions,
                                                            )}
                                                        </TableCell>
                                                    ),
                                                )}

                                                {hasRowActions && (
                                                    <TableCell
                                                        align="center"
                                                        sx={{
                                                            p: 0.5,
                                                        }}
                                                    >
                                                        {row.actions
                                                            ?.length ? (
                                                            <IconButton
                                                                size="small"
                                                                onClick={(
                                                                    event,
                                                                ) =>
                                                                    handleRowMenuOpen(
                                                                        event,
                                                                        row,
                                                                    )
                                                                }
                                                                sx={{
                                                                    color:
                                                                        "var(--emf-slate-500)",
                                                                    "&:hover":
                                                                    {
                                                                        backgroundColor:
                                                                            "var(--emf-surface-soft)",
                                                                        color:
                                                                            "var(--emf-slate-900)",
                                                                    },
                                                                }}
                                                            >
                                                                <MoreHorizontal
                                                                    size={
                                                                        16
                                                                    }
                                                                />
                                                            </IconButton>
                                                        ) : null}
                                                    </TableCell>
                                                )}
                                            </TableRow>
                                            {
                                                expandedScopes.map(
                                                    (scope) => {
                                                        const childrenData =
                                                            childrenByScopeKey[
                                                            scope.key
                                                            ];

                                                        return (
                                                            <TableRow
                                                                key={
                                                                    `children-${scope.key}`
                                                                }
                                                            >
                                                                <TableCell
                                                                    colSpan={
                                                                        table.columns.length +
                                                                        1 +
                                                                        (hasRowActions
                                                                            ? 1
                                                                            : 0)
                                                                    }
                                                                    sx={{
                                                                        p: 0,
                                                                        backgroundColor:
                                                                            "var(--emf-slate-50)",
                                                                        borderBottom:
                                                                            "1px solid var(--emf-slate-200)",
                                                                    }}
                                                                >
                                                                    <Box
                                                                        sx={{
                                                                            ml: 4,
                                                                            mr: 1,
                                                                            my: 1,
                                                                            border:
                                                                                "1px solid var(--emf-slate-200)",
                                                                            borderRadius:
                                                                                1.5,
                                                                            overflow:
                                                                                "hidden",
                                                                            backgroundColor:
                                                                                "var(--emf-white)",
                                                                        }}
                                                                    >
                                                                        {childrenData.title && (
                                                                            <Box
                                                                                sx={{
                                                                                    px: 1.5,
                                                                                    py: 0.75,
                                                                                    borderBottom:
                                                                                        "1px solid var(--emf-teal-border)",
                                                                                    background:
                                                                                        "linear-gradient(90deg, var(--emf-teal-75) 0%, var(--emf-teal-120) 100%)",
                                                                                }}
                                                                            >
                                                                                <Typography
                                                                                    sx={{
                                                                                        fontSize:
                                                                                            "0.72rem",
                                                                                        fontWeight:
                                                                                            700,
                                                                                        color:
                                                                                            "var(--emf-teal-800)",
                                                                                    }}
                                                                                >
                                                                                    {
                                                                                        childrenData.title
                                                                                    }
                                                                                </Typography>
                                                                            </Box>
                                                                        )}

                                                                        <Table
                                                                            size="small"
                                                                            sx={{
                                                                                tableLayout:
                                                                                    "fixed",
                                                                                width:
                                                                                    "100%",
                                                                            }}
                                                                        >
                                                                            <TableHead>
                                                                                <TableRow>
                                                                                    {childrenData.columns.map(
                                                                                        (
                                                                                            column,
                                                                                        ) => (
                                                                                            <TableCell
                                                                                                key={
                                                                                                    column.id
                                                                                                }
                                                                                                align="left"
                                                                                                sx={{
                                                                                                    width:
                                                                                                        column.width,
                                                                                                    px: 1,
                                                                                                    py: 0.65,
                                                                                                    backgroundColor:
                                                                                                        "var(--emf-teal-75)",
                                                                                                    color:
                                                                                                        "var(--emf-teal-700)",
                                                                                                    borderBottom:
                                                                                                        "1px solid var(--emf-teal-border)",
                                                                                                    fontSize:
                                                                                                        "0.67rem",
                                                                                                    fontWeight:
                                                                                                        700,
                                                                                                    letterSpacing:
                                                                                                        "0.01em",
                                                                                                    whiteSpace:
                                                                                                        "nowrap",
                                                                                                }}
                                                                                            >
                                                                                                {
                                                                                                    column.label
                                                                                                }
                                                                                            </TableCell>
                                                                                        ),
                                                                                    )}
                                                                                </TableRow>
                                                                            </TableHead>

                                                                            <TableBody>
                                                                                {childrenData.rows.map(
                                                                                    (
                                                                                        childRow,
                                                                                    ) => {
                                                                                        const childSelected =
                                                                                            selectedRowId ===
                                                                                            childRow.id;

                                                                                        return (
                                                                                            <TableRow
                                                                                                key={String(
                                                                                                    childRow.id,
                                                                                                )}
                                                                                                hover
                                                                                                selected={
                                                                                                    childSelected
                                                                                                }
                                                                                                onClick={() => {
                                                                                                    setSelectedRowId(
                                                                                                        childRow.id,
                                                                                                    );

                                                                                                    if (
                                                                                                        childRow.defaultAction
                                                                                                    ) {
                                                                                                        void handleAction(
                                                                                                            childRow.defaultAction,
                                                                                                            childRow,
                                                                                                            scope.columnId,
                                                                                                            scope.cellContext,
                                                                                                        );
                                                                                                    }
                                                                                                }}
                                                                                                sx={{
                                                                                                    cursor:
                                                                                                        "pointer",
                                                                                                    height: 34,

                                                                                                    "& td":
                                                                                                    {
                                                                                                        borderBottom:
                                                                                                            "1px solid var(--emf-slate-100)",
                                                                                                    },

                                                                                                    "&.Mui-selected td, &.Mui-selected:hover td":
                                                                                                    {
                                                                                                        backgroundColor:
                                                                                                            "var(--emf-row-selected)",
                                                                                                    },
                                                                                                }}
                                                                                            >
                                                                                                {childrenData.columns.map(
                                                                                                    (
                                                                                                        column,
                                                                                                    ) => (
                                                                                                        <TableCell
                                                                                                            key={
                                                                                                                column.id
                                                                                                            }
                                                                                                            align="left"
                                                                                                            sx={{
                                                                                                                px: 1,
                                                                                                                py: 0.5,
                                                                                                                minWidth: 0,
                                                                                                                overflow:
                                                                                                                    "hidden",
                                                                                                            }}
                                                                                                        >
                                                                                                            {renderCell(
                                                                                                                childRow,
                                                                                                                column.id,
                                                                                                                column.actions,
                                                                                                                row,
                                                                                                                scope.children.id,
                                                                                                                scope.children.readOnly ===
                                                                                                                true,
                                                                                                            )}
                                                                                                        </TableCell>
                                                                                                    ),
                                                                                                )}
                                                                                            </TableRow>
                                                                                        );
                                                                                    },
                                                                                )}
                                                                            </TableBody>
                                                                        </Table>
                                                                    </Box>
                                                                </TableCell>
                                                            </TableRow>
                                                        );
                                                    },
                                                )
                                            }

                                        </Fragment>
                                    );
                                },
                            )}

                            {filteredRows.length ===
                                0 && (
                                    <TableRow>
                                        <TableCell
                                            colSpan={
                                                table.columns
                                                    .length +
                                                1 +
                                                (hasRowActions
                                                    ? 1
                                                    : 0)
                                            }
                                            sx={{
                                                py: 6,
                                                textAlign:
                                                    "center",
                                                borderBottom:
                                                    "none",
                                            }}
                                        >
                                            <Typography
                                                variant="body2"
                                                sx={{
                                                    color:
                                                        "var(--emf-slate-400)",
                                                    fontSize:
                                                        "0.78rem",
                                                }}
                                            >
                                                No rows match
                                                the current
                                                search.
                                            </Typography>
                                        </TableCell>
                                    </TableRow>
                                )}
                        </TableBody>
                    </Table>
                </TableContainer>}

                {/* Footer */}
                <Box
                    sx={{
                        minHeight: 42,
                        px: 2,
                        display: "flex",
                        alignItems: "center",
                        justifyContent:
                            "space-between",
                        gap: 2,
                        borderTop:
                            "1px solid var(--emf-gray-200)",
                        backgroundColor:
                            "var(--emf-white)",
                    }}
                >
                    <Typography
                        variant="caption"
                        sx={{
                            color: "var(--emf-slate-500)",
                            fontSize: "0.68rem",
                        }}
                    >
                        {searchValue.trim()
                            ? `${filteredRows.length} matches in loaded rows`
                            : `${loadedStart}–${loadedEnd} of ${totalRows}`}
                    </Typography>

                    {selectedRowId !==
                        null && (
                            <Typography
                                variant="caption"
                                sx={{
                                    color: "var(--emf-slate-500)",
                                    fontSize:
                                        "0.68rem",
                                }}
                            >
                                Selected:{" "}
                                <strong>
                                    {String(
                                        selectedRowId,
                                    )}
                                </strong>
                            </Typography>
                        )}
                </Box>
            </Box>

            {/* RIGHT PANEL */}
            <Box
                sx={{
                    minWidth: 0,
                    minHeight: 0,
                    display: "flex",
                    flexDirection: "column",
                    backgroundColor: "var(--emf-slate-50)",
                    // Full screen: over the whole browser window (as an
                    // expanded VolumeViewer, just under it)
                    ...(paneFull
                        ? { position: "fixed", inset: 0, zIndex: 2999 }
                        : {}),
                }}
            >
                <Box
                    sx={{
                        minHeight: 58,
                        px: 2,
                        display: "flex",
                        alignItems: "center",
                        gap: 1,
                        borderBottom:
                            "1px solid var(--emf-border-soft)",
                        background:
                            "linear-gradient(90deg, var(--emf-slate-50) 0%, var(--emf-white) 100%)",
                        boxShadow:
                            "inset 3px 0 0 var(--emf-teal-600)",
                    }}
                >
                    <Typography
                        sx={{
                            flex: 1,
                            minWidth: 0,
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                            fontSize: "0.78rem",
                            fontWeight: 700,
                            color: "var(--emf-slate-700)",
                        }}
                    >
                        {activePane?.kind === "action"
                            ? activePane.content.title ?? activePane.action.label
                            : "Viewer"}
                    </Typography>
                    {/* The previous / next row in the same viewer, and the
                        viewer over the whole window */}
                    {activePane?.kind === "action" && paneSteps && (paneSteps.previous || paneSteps.next) ? (
                        <Box sx={{ display: "flex", alignItems: "center", flexShrink: 0 }}>
                            <Tooltip title={paneSteps.previous ? `Previous: ${String(paneSteps.previous.row.id)}` : ""}>
                                <span>
                                    <IconButton
                                        size="small"
                                        aria-label="Previous row"
                                        disabled={!paneSteps.previous || paneLoading}
                                        onClick={() => stepPane(paneSteps.previous)}
                                        sx={{ color: "var(--emf-slate-600)" }}
                                    >
                                        <ChevronLeft size={18} />
                                    </IconButton>
                                </span>
                            </Tooltip>
                            <Typography
                                sx={{
                                    fontSize: "0.72rem",
                                    color: "var(--emf-slate-500)",
                                    fontVariantNumeric: "tabular-nums",
                                    whiteSpace: "nowrap",
                                }}
                            >
                                {paneSteps.index + 1} / {paneSteps.total}
                            </Typography>
                            <Tooltip title={paneSteps.next ? `Next: ${String(paneSteps.next.row.id)}` : ""}>
                                <span>
                                    <IconButton
                                        size="small"
                                        aria-label="Next row"
                                        disabled={!paneSteps.next || paneLoading}
                                        onClick={() => stepPane(paneSteps.next)}
                                        sx={{ color: "var(--emf-slate-600)" }}
                                    >
                                        <ChevronRight size={18} />
                                    </IconButton>
                                </span>
                            </Tooltip>
                        </Box>
                    ) : null}
                    {activePane?.kind === "action" ? (
                        <Tooltip title={paneFull ? "Back to the table (Esc)" : "Expand to the browser window"}>
                            <IconButton
                                size="small"
                                aria-label={paneFull ? "Back to the table" : "Expand to the browser window"}
                                onClick={() => setPaneFull((v) => !v)}
                                sx={{ flexShrink: 0, color: "var(--emf-slate-600)" }}
                            >
                                {/* The icons of the same button of the volume viewer */}
                                {paneFull ? <Minimize size={16} /> : <Maximize size={16} />}
                            </IconButton>
                        </Tooltip>
                    ) : null}

                </Box>

                <Box
                    sx={{
                        position: "relative",
                        flex: 1,
                        minHeight: 0,
                        minWidth: 0,
                        overflow: "hidden",
                        p: activePane?.kind === "action" ? 0 : 2,
                    }}
                >
                    {activePane?.kind === "action" ? (
                        activePane.content.kind === "grid" ? (
                            <TableViewerGrid
                                content={activePane.content}
                                expandedSlot={gridExpandedSlot}
                                onExpandedSlotChange={setGridExpandedSlot}
                                openSlots={gridOpenSlots}
                                onOpenSlotsChange={setGridOpenSlots}
                            />
                        ) : isGenericTableViewerContent(activePane.content) ? (
                            <TableViewerContent
                                content={activePane.content}
                                // Sliders and plots fit the pane, without scrolling
                                fit
                            />
                        ) : (
                            <Box
                                sx={{
                                    height: "100%",
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "center",
                                    px: 3,
                                }}
                            >
                                <Typography
                                    variant="body2"
                                    sx={{
                                        color: "var(--emf-slate-400)",
                                        textAlign: "center",
                                    }}
                                >
                                    {activePane.content.message ??
                                        "No viewer content available."}
                                </Typography>
                            </Box>
                        )
                    ) : (
                        <Box
                            sx={{
                                height: "100%",
                                display: "flex",
                                alignItems:
                                    "center",
                                justifyContent:
                                    "center",
                            }}
                        >
                            <Box
                                sx={{
                                    maxWidth: 360,
                                    textAlign:
                                        "center",
                                }}
                            >
                                <Typography
                                    sx={{
                                        fontSize:
                                            "0.85rem",
                                        fontWeight:
                                            600,
                                        color:
                                            "var(--emf-slate-600)",
                                        mb: 0.5,
                                    }}
                                >
                                    Select an item or
                                    action
                                </Typography>

                                <Typography
                                    variant="caption"
                                    sx={{
                                        color:
                                            "var(--emf-slate-400)",
                                        lineHeight:
                                            1.6,
                                    }}
                                >
                                    Row and column
                                    actions can open
                                    contextual viewers
                                    here without
                                    leaving the table.
                                </Typography>
                            </Box>
                        </Box>
                    )}

                    {paneLoading && (
                        // Over the previous viewer, until the new one is resolved
                        <Box
                            sx={{
                                position: "absolute",
                                inset: 0,
                                zIndex: 2,
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "center",
                                gap: 1.25,
                                backgroundColor:
                                    "rgba(248,250,252,0.75)",
                            }}
                        >
                            <CircularProgress
                                size={22}
                                thickness={4.5}
                                sx={{ color: "var(--emf-teal-600)" }}
                            />
                            <Typography
                                sx={{
                                    fontSize: "0.8rem",
                                    fontWeight: 600,
                                    color: "var(--emf-slate-600)",
                                }}
                            >
                                Loading...
                            </Typography>
                        </Box>
                    )}
                </Box>
            </Box>

            <Menu
                anchorEl={rowMenuAnchor}
                open={Boolean(
                    rowMenuAnchor,
                )}
                onClose={
                    handleRowMenuClose
                }
                PaperProps={{
                    sx: {
                        minWidth: 170,
                        border:
                            "1px solid var(--emf-slate-200)",
                        boxShadow:
                            "0 10px 25px rgba(15,23,42,0.12)",
                    },
                }}
            >
                {(rowMenuRow?.actions ??
                    []).map((action) => (
                        <MenuItem
                            key={action.id}
                            disabled={
                                action.disabled
                            }
                            onClick={() => {
                                if (rowMenuRow) {
                                    handleAction(
                                        action,
                                        rowMenuRow,
                                    );
                                }

                                handleRowMenuClose();
                            }}
                            sx={{
                                fontSize: "0.76rem",
                                minHeight: 34,
                            }}
                        >
                            {action.label}
                        </MenuItem>
                    ))}
            </Menu>

            <TableViewerSelectionMenu
                anchorPosition={
                    selectionMenu
                        ? {
                            top: selectionMenu.top,
                            left: selectionMenu.left,
                        }
                        : null
                }
                onClose={() => setSelectionMenu(null)}
                onCommand={handleSelectionCommand}
            />

            {/* Wizard of an edit action (its OK runs the action) */}
            <WizardDialog
                wizard={editWizard?.wizard ?? null}
                onClose={() => setEditWizard(null)}
                onApply={applyEditWizard}
                onPreview={previewEditWizard}
                okLabel={editWizard?.action.wizard?.okLabel ?? "Launch job"}
            />
        </Box >
        </ViewerExpandedContext.Provider>
        </TableValuesContext.Provider>
    );
}