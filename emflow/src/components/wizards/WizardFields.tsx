// src/components/wizards/WizardFields.tsx
//
// Authors: Daniel Marchan Torres (danielmarchan3@gmail.com)
//
// The form parts shared by the wizards with a column of parameters next to
// a viewer (e.g. MaskCreateWizard, PyTomTemplateWizard): the text field,
// the checkbox and the line of the input map. They set their own sizes, so
// they look the same in any host page.
import type { ReactNode } from "react";
import { Box, Checkbox, FormControlLabel, TextField, Typography, type TextFieldProps } from "@mui/material";

// Sizes of the text, the box (35 px) and the helper text of a field
export const WIZARD_FIELD_SX = {
  "& .MuiInputBase-input": { fontSize: 13, padding: "8px 14px" },
  "& .MuiFormHelperText-root": { fontSize: 11.5, lineHeight: 1.35, margin: "4px 2px 0" },
} as const;

/** A small outlined text field with a 13 px text; the label stays on the
 * border, so an empty field shows its placeholder. */
export function WizardField({ sx, ...props }: TextFieldProps) {
  return (
    <TextField size="small" InputLabelProps={{ shrink: true }} {...props}
               sx={[WIZARD_FIELD_SX, ...(Array.isArray(sx) ? sx : [sx])]} />
  );
}

/** A checkbox with its label, in the text size of the fields. */
export function WizardFlag({ label, checked, onChange }: {
  label: string; checked: boolean; onChange: (checked: boolean) => void;
}) {
  return (
    <FormControlLabel label={label}
                      sx={{ m: 0, mr: 1.5, "& .MuiFormControlLabel-label": { fontSize: 13, color: "text.primary" } }}
                      control={<Checkbox size="small" checked={checked} sx={{ p: 0.5, ml: -0.5 }}
                                         onChange={(e) => onChange(e.target.checked)} />} />
  );
}

/** The input map of the wizard: its path, and its size below. */
export function WizardMapLine({ path, details }: { path?: string; details?: ReactNode }) {
  return (
    <Box>
      <Typography sx={{ fontSize: 13, lineHeight: 1.35, wordBreak: "break-all" }}>
        <b>Map:</b> {path}
      </Typography>
      {details && <Typography variant="caption" color="text.secondary">{details}</Typography>}
    </Box>
  );
}

/** The last group of the column: Re-calculate, its status and the note
 * about the preview, closer to each other than the groups of fields. */
export function WizardStatus({ children }: { children: ReactNode }) {
  return <Box sx={{ display: "flex", flexDirection: "column", gap: 1, mt: 0.5 }}>{children}</Box>;
}

/** "64 × 64 × 64 px, 2 Å/px" (what is known of it). */
export function mapDetails(dimensions?: number[] | null, angpix?: string | null) {
  return [dimensions ? `${dimensions.join(" × ")} px` : "", angpix ? `${angpix} Å/px` : ""]
    .filter(Boolean).join(", ");
}
