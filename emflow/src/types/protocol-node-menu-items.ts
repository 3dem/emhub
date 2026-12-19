// NodeMenuItemIds.ts (or inside ProtocolNodeCard.tsx)
// Keep ids stable to avoid breaking callers.
export type NodeMenuItemId =
  | "open"
  | "browse"
  | "rename"
  | "duplicate"
  | "copyWorkflow"
  | "pasteWorkflow"
  | "delete"
  | "restart"
  | "continue"
  | "reset"
  | "stop"
  | "setStatus"
  | "selectFrom"
  | "selectTo"
  | "collapse"
  | "manageTags"
  | "export"
  | "computingSummary"
  | "newProject"
  | "upload"
  | "nextSteps";

export type NodeMenuVisibility = Partial<Record<NodeMenuItemId, boolean>>;