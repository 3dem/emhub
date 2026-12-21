// Users a project is shared with: a searchable list of the existing users
// (name, email and lab) where the ones it is shared with are ticked (click
// to add or remove, the list stays open to pick several), and a pill per
// user with its permission: new users are added as view-only and a click on
// the pill's permission switches view-only / editor; the pill's x removes
// the user. Used by CreateTomoProjectDialog (new project and edit).
// Without `users` support (no listUsers in the host) the email is typed
// instead.
import { useMemo, useState } from "react";
import {
  Autocomplete,
  Box,
  IconButton,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import CheckIcon from "@mui/icons-material/Check";
import CloseIcon from "@mui/icons-material/Close";

export type SharePerms = "view-only" | "editor";

export type TomoShareRow = { user_email: string; user_perms: SharePerms };

/** A user to share with; lab is the name of its PI. */
export type ShareUser = { id?: string | number; name: string; email: string; lab?: string };

export type ShareUsersFieldProps = {
  rows: TomoShareRow[];
  onChange: (rows: TomoShareRow[]) => void;
  /** Users to pick from: null while loading, undefined to type the email. */
  users?: ShareUser[] | null;
  disabled?: boolean;
  autoFocus?: boolean;
};

const lower = (s: string) => s.trim().toLowerCase();

/** Permission of the users just added: changed from their pill. */
const NEW_PERMS: SharePerms = "view-only";

const SHARE_PERMS: SharePerms[] = ["view-only", "editor"];

export default function ShareUsersField({
  rows, onChange, users: allUsers, disabled, autoFocus,
}: ShareUsersFieldProps) {
  const [text, setText] = useState("");
  const search = allUsers !== undefined;
  // One user per email (ignoring the case, as the sharing does): two
  // accounts with the same email would be ticked and removed together
  const users = useMemo(() => {
    if (!allUsers) return allUsers;
    const seen = new Set<string>();
    return allUsers.filter((u) => {
      const key = lower(u.email);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [allUsers]);

  const userByEmail = useMemo(
    () => new Map((users ?? []).map((u) => [lower(u.email), u])), [users]);
  // The ticked users: the ones of the rows (a row can also be an email
  // that is not of a listed user, kept as it is)
  const picked = useMemo(() => {
    const emails = new Set(rows.map((r) => lower(r.user_email)));
    return (users ?? []).filter((u) => emails.has(lower(u.email)));
  }, [users, rows]);

  const setPicked = (next: ShareUser[]) => {
    const emails = new Set(next.map((u) => lower(u.email)));
    const current = new Set(rows.map((r) => lower(r.user_email)));
    onChange([
      // Unticked users leave; rows that are not of a listed user stay
      ...rows.filter((r) => emails.has(lower(r.user_email)) || !userByEmail.has(lower(r.user_email))),
      ...next.filter((u) => !current.has(lower(u.email)))
        .map((u) => ({ user_email: u.email, user_perms: NEW_PERMS })),
    ]);
  };
  const addTyped = () => {
    const email = text.trim();
    if (!email) return;
    if (!rows.some((r) => lower(r.user_email) === lower(email)))
      onChange([...rows, { user_email: email, user_perms: NEW_PERMS }]);
    setText("");
  };
  const togglePerms = (email: string) =>
    onChange(rows.map((r) => (r.user_email === email
      ? { ...r, user_perms: r.user_perms === "editor" ? "view-only" : "editor" } : r)));
  const remove = (email: string) => onChange(rows.filter((r) => r.user_email !== email));

  const rowName = (r: TomoShareRow) => userByEmail.get(lower(r.user_email))?.name || r.user_email;
  const rowLab = (r: TomoShareRow) => userByEmail.get(lower(r.user_email))?.lab ?? "";

  return (
    <Box>
      <Box sx={{ display: "flex", gap: 1 }}>
        {search ? (
          <Autocomplete<ShareUser, true, true>
            multiple
            size="small"
            fullWidth
            disabled={disabled}
            disableCloseOnSelect
            disableClearable
            options={users ?? []}
            value={picked}
            renderTags={() => null}
            inputValue={text}
            // The text stays after a pick, to pick several of one search
            onInputChange={(_e, v, reason) => { if (reason === "input" || reason === "clear") setText(v); }}
            onChange={(_e, next) => setPicked(next)}
            loading={users === null}
            getOptionLabel={(u) => (u.name ? `${u.name} <${u.email}>` : u.email)}
            isOptionEqualToValue={(a, b) => lower(a.email) === lower(b.email)}
            filterOptions={(opts, { inputValue }) => {
              const q = lower(inputValue);
              const hits = q
                ? opts.filter((u) => u.name.toLowerCase().includes(q) || u.email.toLowerCase().includes(q)
                                     || (u.lab ?? "").toLowerCase().includes(q))
                : opts;
              return hits.slice(0, 50);
            }}
            noOptionsText={text.trim() ? "No user matches" : "No users"}
            renderOption={(props, u, { selected }) => {
              const { key, ...rest } = props as typeof props & { key: string };
              const detail = [u.name ? u.email : "", u.lab && u.lab !== u.name ? `${u.lab} lab` : ""]
                .filter(Boolean).join(" · ");
              return (
                <li key={key} {...rest}>
                  <CheckIcon sx={{ fontSize: 16, mr: 1, flexShrink: 0, color: "primary.main",
                                   visibility: selected ? "visible" : "hidden" }} />
                  <Box sx={{ minWidth: 0 }}>
                    <Typography sx={{ fontSize: 13 }} noWrap>{u.name || u.email}</Typography>
                    {detail ? (
                      <Typography sx={{ fontSize: 11, color: "text.secondary" }} noWrap>{detail}</Typography>
                    ) : null}
                  </Box>
                </li>
              );
            }}
            renderInput={(params) => (
              <TextField {...params} autoFocus={autoFocus} placeholder="Search users by name, email or lab"
                         // Backspace in the empty box would remove the last user
                         onKeyDown={(e) => {
                           if (e.key === "Backspace" && !text)
                             (e as typeof e & { defaultMuiPrevented?: boolean }).defaultMuiPrevented = true;
                         }}
                         inputProps={{ ...params.inputProps, "aria-label": "Search users" }} />
            )}
          />
        ) : (
          <>
            <TextField size="small" fullWidth value={text} placeholder="name@stjude.org" disabled={disabled}
                       autoFocus={autoFocus}
                       onChange={(e) => setText(e.target.value)}
                       onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addTyped(); } }}
                       inputProps={{ "aria-label": "User email" }} />
            <IconButton onClick={addTyped} aria-label="Add user" disabled={disabled || !text.trim()}>
              <AddIcon fontSize="small" />
            </IconButton>
          </>
        )}
      </Box>

      {rows.length > 0 ? (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, mt: 0.75 }}>
          {rows.map((r) => (
            <Box key={r.user_email} data-share-row={r.user_email}
                 sx={{ display: "inline-flex", alignItems: "center", gap: 0.5,
                       fontSize: 12, px: 1, py: 0.25, borderRadius: 1, bgcolor: "action.hover" }}>
              <Tooltip title={[r.user_email, rowLab(r) ? `${rowLab(r)} lab` : ""].filter(Boolean).join(" · ")}>
                <span>{rowName(r)}</span>
              </Tooltip>
              {" · "}
              <Box component="span"
                   role="button"
                   tabIndex={0}
                   aria-label={`Permission of ${r.user_email}: ${r.user_perms}`}
                   title="Click to switch view-only / editor"
                   // Both labels share one cell: the width is the same for
                   // the two permissions, so a switch does not move the pills
                   sx={{ cursor: "pointer", display: "inline-grid", textAlign: "center",
                         verticalAlign: "bottom" }}
                   onClick={() => { if (!disabled) togglePerms(r.user_email); }}
                   onKeyDown={(e) => {
                     if (!disabled && (e.key === "Enter" || e.key === " ")) {
                       e.preventDefault();
                       togglePerms(r.user_email);
                     }
                   }}>
                {SHARE_PERMS.map((p) => (
                  <Box key={p} component="span" aria-hidden={p !== r.user_perms}
                       sx={{ gridArea: "1 / 1", textDecoration: "underline dotted",
                             fontWeight: p === "editor" ? 600 : 400,
                             visibility: p === r.user_perms ? "visible" : "hidden" }}>
                    {p}
                  </Box>
                ))}
              </Box>
              <IconButton size="small" sx={{ p: 0.25 }} aria-label={`Remove ${r.user_email}`} disabled={disabled}
                          onClick={() => remove(r.user_email)}>
                <CloseIcon sx={{ fontSize: 14 }} />
              </IconButton>
            </Box>
          ))}
        </Box>
      ) : null}
    </Box>
  );
}
