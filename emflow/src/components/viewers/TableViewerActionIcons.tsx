import type { ComponentType, SVGProps } from "react";
import { BarChart3, Boxes, ExternalLink, type LucideIcon } from "lucide-react";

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
};

/** Icons that the host can name in TableViewerLink.icon (the links to
 * other viewers: toolbar buttons of a table and of the volume viewer
 * dialog); an unknown name shows an external-link icon. */
const TABLE_VIEWER_LINK_ICONS: Record<string, LucideIcon> = {
    plots: BarChart3,
    classes: Boxes,
};

export function getTableViewerLinkIcon(name?: string): LucideIcon {
    return (name && TABLE_VIEWER_LINK_ICONS[name]) || ExternalLink;
}

export function getTableViewerActionIcon(name?: string) {
    return name ? TABLE_VIEWER_ACTION_ICONS[name] : undefined;
}
