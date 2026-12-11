// The tomograms of a wizard that works on one tomogram at a time (e.g.
// MaskDrawWizard, ManualPickWizard), in the order of the input set: the
// list (name, a status line, a bar and chips for those already worked on;
// the selected one is kept in view) and the Previous / Next row below it.
import { useEffect, useRef, type ReactNode } from "react";
import { Button, Box, List, ListItemButton, ListItemText, Typography, type SxProps, type Theme } from "@mui/material";

export type TomogramListItem = {
  name: string;
  /** The line under the name (e.g. what was drawn). */
  status: string;
  /** A green bar on the left: already worked on. */
  done?: boolean;
  /** The status in red (e.g. without a mask). */
  alert?: boolean;
  /** After the name (e.g. status chips). */
  chips?: ReactNode;
};

type ListProps = {
  items: TomogramListItem[];
  current: number;
  onSelect: (index: number) => void;
  /** Over the layout of the list (e.g. another flex, to leave room below). */
  sx?: SxProps<Theme>;
};

/** The list; it takes the room left in a column (flex). */
export function TomogramList({ items, current, onSelect, sx }: ListProps) {
  const listRef = useRef<HTMLUListElement>(null);
  useEffect(() => {
    listRef.current?.querySelector(".Mui-selected")?.scrollIntoView({ block: "nearest" });
  }, [current]);
  return (
    <List dense disablePadding ref={listRef}
          sx={[{ flex: "1 1 auto", flexShrink: "1 !important", minHeight: 80, overflow: "auto",
                 border: 1, borderColor: "divider", borderRadius: 1 },
               ...(Array.isArray(sx) ? sx : [sx])]}>
      {items.map((x, i) => (
        <ListItemButton key={x.name} selected={i === current} onClick={() => onSelect(i)}
                        sx={{ py: 0, pr: 0.5, borderLeft: 3,
                              borderLeftColor: x.done ? "success.main" : "transparent" }}>
          <ListItemText primary={x.name} secondary={x.status} sx={{ my: 0.25 }}
                        primaryTypographyProps={{ fontSize: 13, noWrap: true }}
                        secondaryTypographyProps={{ fontSize: 11,
                          ...(x.alert ? { color: "error.main", fontWeight: 600 } : {}) }} />
          {x.chips}
        </ListItemButton>
      ))}
    </List>
  );
}

type NavProps = {
  /** Name of the selected tomogram, and its tooltip (e.g. its path). */
  name: string;
  title?: string;
  current: number;
  count: number;
  onGo: (index: number) => void;
};

/** Previous, the name of the selected tomogram, Next. */
export function TomogramNav({ name, title, current, count, onGo }: NavProps) {
  return (
    <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}>
      <Button size="small" onClick={() => onGo(current - 1)} disabled={current === 0}
              sx={{ textTransform: "none" }}>Previous</Button>
      <Typography variant="body2" sx={{ flex: 1, textAlign: "center" }} noWrap title={title}>
        <b>{name}</b>
      </Typography>
      <Button size="small" onClick={() => onGo(current + 1)} disabled={current === count - 1}
              sx={{ textTransform: "none" }}>Next</Button>
    </Box>
  );
}
