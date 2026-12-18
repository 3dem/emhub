import type { ComponentType, SVGProps } from "react";
import { BarChart3, Boxes, ChartLine, ExternalLink, FileText, Table2, type LucideIcon } from "lucide-react";

import { BoxCubeIcon, TiltSeriesIcon } from "@/icons/index";

/**
 * Icons that the host can name in TableViewerAction.icon.  An action with a
 * known icon is drawn as an icon button (its label as tooltip); an unknown
 * name falls back to the text label.
 */
const TABLE_VIEWER_ACTION_ICONS: Record<
    string,
    ComponentType<SVGProps<SVGSVGElement>>
> = {
    "tilt-series": TiltSeriesIcon,
    tomogram: BoxCubeIcon,
    // A plot of the scores of the row (e.g. of the particles of a tomogram)
    scores: ChartLine as ComponentType<SVGProps<SVGSVGElement>>,
    // The metadata of the row (e.g. its STAR file), instead of its name
    metadata: FileText as ComponentType<SVGProps<SVGSVGElement>>,
};

/** Icons that the host can name in TableViewerLink.icon (the links to
 * other viewers: toolbar buttons of a table and of the volume viewer
 * dialog); an unknown name shows an external-link icon. */
const TABLE_VIEWER_LINK_ICONS: Record<string, LucideIcon> = {
    plots: BarChart3,
    classes: Boxes,
    table: Table2,
};

export function getTableViewerLinkIcon(name?: string): LucideIcon {
    return (name && TABLE_VIEWER_LINK_ICONS[name]) || ExternalLink;
}

/** Style of the link buttons (MUI Button `sx`), the same in the toolbar of
 * a table and in the title bar of the volume viewer dialog: filled with the
 * teal accent of the viewers (--emf-teal-600 of the light theme; fixed, so
 * it stands out on light and dark bars), white text. */
export const TABLE_VIEWER_LINK_BUTTON_SX = {
    flexShrink: 0,
    px: 1.75,
    borderRadius: 2,
    textTransform: "none",
    fontWeight: 600,
    letterSpacing: 0,
    whiteSpace: "nowrap",
    color: "#fff",
    backgroundColor: "#3f7f8a",
    border: "1px solid rgba(255,255,255,0.22)",
    boxShadow: "0 1px 2px rgba(0,0,0,0.25)",
    "& .MuiButton-startIcon": { mr: 0.75 },
    "&:hover": { backgroundColor: "#4c93a0", borderColor: "rgba(255,255,255,0.4)" },
    "&.Mui-disabled": { color: "rgba(255,255,255,0.6)", backgroundColor: "rgba(63,127,138,0.5)" },
} as const;

export function getTableViewerActionIcon(name?: string) {
    return name ? TABLE_VIEWER_ACTION_ICONS[name] : undefined;
}
