// Users a project is shared with: a searchable picker of the existing users
// (name, email and lab; several can be picked without closing the list) and
// the users picked so far, each with its permission (view-only / editor) and
// a remove button. Used by CreateTomoProjectDialog ("chips") and
// ShareProjectDialog ("list"). Without `users` support (no listUsers in the
// host) the email is typed instead.
import { useMemo, useState } from "react";
import {
  Autocomplete,
  Box,
  IconButton,
  MenuItem,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import CloseIcon from "@mui/icons-material/Close";

export type SharePerms = "view-only" | "editor";

export type TomoShareRow = { user_email: string; user_perms: SharePerms };

/** A user to share with; lab is the name of its PI. */
export type ShareUser = { id?: string | number; name: string; email: string; lab?: string };

/** A row of a stored share table, with the user it refers to (if any). */
export type ShareRowInfo = TomoShareRow & {
  name?: string;
  lab?: string;
  /** "unknown": no user has that email. */
  user_status?: "active" | "inactive" | "unknown";
};

export type ShareUsersFieldProps = {
  rows: ShareRowInfo[];
  onChange: (rows: ShareRowInfo[]) => void;
  /** Users to pick from: null while loading, undefined to type the email. */
  users?: ShareUser[] | null;
  /** "chips" (default): the picked users in a wrapping line; "list": a row each. */
  variant?: "chips" | "list";
  disabled?: boolean;
  autoFocus?: boolean;
};

const lower = (s: string) => s.trim().toLowerCase();

const PERMS: SharePerms[] = ["view-only", "editor"];

function PermsSelect({ value, onChange, label, disabled, width = 130 }: {
  value: SharePerms; onChange: (v: SharePerms) => void; label: string; disabled?: boolean; width?: number;
}) {
  return (
    <TextField select size="small" value={value} disabled={disabled} sx={{ width, flexShrink: 0 }}
               inputProps={{ "aria-label": label }}
               onChange={(e) => onChange(e.target.value as SharePerms)}>
      {PERMS.map((p) => <MenuItem key={p} value={p}>{p}</MenuItem>)}
    </TextField>
  );
}

export default function ShareUsersField({
  rows, onChange, users, variant = "chips", disabled, autoFocus,
}: ShareUsersFieldProps) {
  const [text, setText] = useState("");
  const [perms, setPerms] = useState<SharePerms>("view-only");
  const search = users !== undefined;

  const userByEmail = useMemo(
    () => new Map((users ?? []).map((u) => [lower(u.email), u])), [users]);
  const options = useMemo(() => {
    const taken = new Set(rows.map((r) => lower(r.user_email)));
    return (users ?? []).filter((u) => !taken.has(lower(u.email)));
  }, [users, rows]);

  const add = (emails: string[]) => {
    const added = emails.map((e) => e.trim()).filter(Boolean);
    if (!added.length) return;
    const keys = new Set(added.map(lower));
    onChange([
      ...rows.filter((r) => !keys.has(lower(r.user_email))),
      ...added.map((email) => {
        const u = userByEmail.get(lower(email));
        return { user_email: email, user_perms: perms,
                 ...(u ? { name: u.name, lab: u.lab, user_status: "active" as const } : {}) };
      }),
    ]);
    setText("");
  };
  const setRowPerms = (email: string, p: SharePerms) =>
    onChange(rows.map((r) => (r.user_email === email ? { ...r, user_perms: p } : r)));
  const remove = (email: string) => onChange(rows.filter((r) => r.user_email !== email));

  const rowName = (r: ShareRowInfo) => r.name || userByEmail.get(lower(r.user_email))?.name || r.user_email;
  const rowLab = (r: ShareRowInfo) => r.lab ?? userByEmail.get(lower(r.user_email))?.lab ?? "";
  // Only once the users are known: a row without a user is not one of them
  const rowNote = (r: ShareRowInfo) => {
    if (r.user_status === "inactive") return "inactive user";
    if (r.user_status === "unknown") return "not an EMhub user";
    return "";
  };

  return (
    <Box>
      <Box sx={{ display: "flex", gap: 1 }}>
        {search ? (
          <Autocomplete<ShareUser, true>
            multiple
            size="small"
            fullWidth
            disabled={disabled}
            disableCloseOnSelect
            options={options}
            value={[]}
            renderTags={() => null}
            inputValue={text}
            onInputChange={(_e, v, reason) => { if (reason !== "reset") setText(v); }}
            onChange={(_e, picked) => add(picked.map((u) => u.email))}
            loading={users === null}
            getOptionLabel={(u) => (u.name ? `${u.name} <${u.email}>` : u.email)}
            isOptionEqualToValue={(a, b) => a.email === b.email}
            filterOptions={(opts, { inputValue }) => {
              const q = lower(inputValue);
              const hits = q
                ? opts.filter((u) => u.name.toLowerCase().includes(q) || u.email.toLowerCase().includes(q)
                                     || (u.lab ?? "").toLowerCase().includes(q))
                : opts;
              return hits.slice(0, 50);
            }}
            noOptionsText={text.trim() ? "No user matches" : "No users"}
            renderOption={(props, u) => {
              const { key, ...rest } = props as typeof props & { key: string };
              const detail = [u.name ? u.email : "", u.lab && u.lab !== u.name ? `${u.lab} lab` : ""]
                .filter(Boolean).join(" · ");
              return (
                <li key={key} {...rest}>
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
                         inputProps={{ ...params.inputProps, "aria-label": "Search users" }} />
            )}
          />
        ) : (
          <TextField size="small" fullWidth value={text} placeholder="name@stjude.org" disabled={disabled}
                     autoFocus={autoFocus}
                     onChange={(e) => setText(e.target.value)}
                     onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add([text]); } }}
                     inputProps={{ "aria-label": "User email" }} />
        )}
        <Tooltip title="Permission of the users added next" placement="top">
          <span>
            <PermsSelect value={perms} onChange={setPerms} label="Permission" disabled={disabled} />
          </span>
        </Tooltip>
        {search ? null : (
          <IconButton onClick={() => add([text])} aria-label="Add user" disabled={disabled || !text.trim()}>
            <AddIcon fontSize="small" />
          </IconButton>
        )}
      </Box>

      {rows.length > 0 && variant === "chips" ? (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, mt: 0.75 }}>
          {rows.map((r) => (
            <Box key={r.user_email} sx={{ display: "inline-flex", alignItems: "center", gap: 0.5,
                                           fontSize: 12, px: 1, py: 0.25, borderRadius: 1,
                                           bgcolor: "action.hover" }}>
              <Tooltip title={[r.user_email, rowLab(r) ? `${rowLab(r)} lab` : ""].filter(Boolean).join(" · ")}>
                <span>{rowName(r)}</span>
              </Tooltip>
              {" · "}
              <Box component="span"
                   role="button"
                   tabIndex={0}
                   title="Click to switch view-only / editor"
                   sx={{ cursor: "pointer", textDecoration: "underline dotted" }}
                   onClick={() => setRowPerms(r.user_email, r.user_perms === "editor" ? "view-only" : "editor")}>
                {r.user_perms}
              </Box>
              <IconButton size="small" sx={{ p: 0.25 }} aria-label={`Remove ${r.user_email}`}
                          onClick={() => remove(r.user_email)}>
                <CloseIcon sx={{ fontSize: 14 }} />
              </IconButton>
            </Box>
          ))}
        </Box>
      ) : null}

      {variant === "list" ? (
        <Box sx={{ mt: 1.25, maxHeight: 280, overflowY: "auto" }}>
          {rows.length === 0 ? (
            <Typography sx={{ fontSize: 13, color: "text.secondary", py: 1 }}>
              Not shared with anyone yet.
            </Typography>
          ) : rows.map((r) => {
            const name = rowName(r);
            const detail = [name !== r.user_email ? r.user_email : "",
                            rowLab(r) && rowLab(r) !== name ? `${rowLab(r)} lab` : "",
                            rowNote(r)].filter(Boolean).join(" · ");
            return (
              <Box key={r.user_email} data-share-row={r.user_email}
                   sx={{ display: "flex", alignItems: "center", gap: 1, py: 0.5,
                         borderBottom: "1px solid", borderColor: "divider" }}>
                <Box sx={{ minWidth: 0, flex: 1 }}>
                  <Typography sx={{ fontSize: 13 }} noWrap>{name}</Typography>
                  {detail ? (
                    <Typography sx={{ fontSize: 11, color: rowNote(r) ? "warning.main" : "text.secondary" }} noWrap>
                      {detail}
                    </Typography>
                  ) : null}
                </Box>
                <PermsSelect value={r.user_perms} disabled={disabled} width={120}
                             label={`Permission of ${r.user_email}`}
                             onChange={(p) => setRowPerms(r.user_email, p)} />
                <Tooltip title="Stop sharing with this user">
                  <span>
                    <IconButton size="small" disabled={disabled} aria-label={`Remove ${r.user_email}`}
                                onClick={() => remove(r.user_email)}>
                      <CloseIcon sx={{ fontSize: 16 }} />
                    </IconButton>
                  </span>
                </Tooltip>
              </Box>
            );
          })}
        </Box>
      ) : null}
    </Box>
  );
}
