// src/components/projects/ProjectHeader.tsx
//
// Header card of the project page when the host gives a `header` (see
// mountProjectPage): row 1 is the project (back link, title, live job counts,
// path, host tags, actions and refresh), row 2 the page toolbar given as
// children (search, tags filter, Jobs, Workflows, view switch).
import React, { useMemo, useState } from "react";
import Popover from "@mui/material/Popover";
import {
  Boxes,
  ChevronDown,
  Check,
  ChevronLeft,
  Copy,
  ExternalLink,
  LayoutDashboard,
  Moon,
  Pencil,
  RefreshCw,
  Search,
  Settings2,
  Sun,
  Tags,
  Trash2,
  Workflow,
} from "lucide-react";
import type { ProtocolTag } from "@/components/tags/tagTypes";
import { useTheme } from "@/context/ThemeContext";
import styles from "./ProjectHeader.module.css";

/** A button of the header. */
export type ProjectHeaderAction = {
  label: string;
  /** One of: "dashboard", "edit", "delete", "link". */
  icon?: string;
  /** Link to open; otherwise onClick is called. */
  href?: string;
  target?: string;
  onClick?: () => void;
  /** Shown in red. */
  danger?: boolean;
  title?: string;
};

/** Project data the host shows in the header (mountProjectPage `header`). */
export type ProjectHeaderInfo = {
  title: string;
  /** Project folder, shown (from its end) with a copy button. */
  path?: string;
  /** Link back to the list of projects. */
  back?: { href: string; label?: string };
  /** Host tags of the project (e.g. EMhub workspaces): read-only chips. */
  tags?: { name: string; color?: string }[];
  /** Extra text at the end of the job counts, e.g. "last activity Dec 13". */
  info?: string;
  /** Buttons at the right of row 1. */
  actions?: ProjectHeaderAction[];
  /** Icon of the tile: "project" (default) or "workflow". */
  icon?: "project" | "workflow";
  /** Job counts: per status (default), only the total (e.g. a workflow
   *  template, whose jobs never run) or none. */
  jobCounts?: "status" | "total" | "none";
  /** Toolbar controls to show (all by default): e.g. {tags: false,
   *  workflows: false} in the workflow editor. `protocols` is the Jobs
   *  drawer. */
  toolbar?: { tags?: boolean; protocols?: boolean; workflows?: boolean };
};

const ACTION_ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  dashboard: LayoutDashboard,
  edit: Pencil,
  delete: Trash2,
  link: ExternalLink,
};

type JobCounts = { total: number; finished: number; running: number; failed: number; saved: number };

/** Job counts of the project protocols (the PROJECT root is not a job). */
export function countProjectJobs(protocols?: Record<string, { status?: string }> | null): JobCounts {
  const counts: JobCounts = { total: 0, finished: 0, running: 0, failed: 0, saved: 0 };
  for (const [id, p] of Object.entries(protocols ?? {})) {
    const status = String(p?.status ?? "").toLowerCase();
    if (id === "PROJECT" || status === "root") continue;
    counts.total += 1;
    if (status === "finished") counts.finished += 1;
    else if (status === "running" || status === "launched") counts.running += 1;
    else if (status === "failed" || status === "aborted") counts.failed += 1;
    else counts.saved += 1;
  }
  return counts;
}

function ActionContent({ action }: { action: ProjectHeaderAction }) {
  const Icon = action.icon ? ACTION_ICONS[action.icon] : undefined;
  return (
    <>
      {Icon ? <Icon className={styles.actionIcon} /> : null}
      <span>{action.label}</span>
    </>
  );
}

function HeaderAction({ action, className }: { action: ProjectHeaderAction; className: string }) {
  const cls = `${className} ${action.danger ? styles.danger : ""}`;
  if (action.href) {
    return (
      <a className={cls} href={action.href} target={action.target} title={action.title}>
        <ActionContent action={action} />
      </a>
    );
  }
  return (
    <button type="button" className={cls} onClick={() => action.onClick?.()} title={action.title}>
      <ActionContent action={action} />
    </button>
  );
}

type ProjectHeaderProps = {
  info: ProjectHeaderInfo;
  protocols?: Record<string, { status?: string }> | null;
  /** Row 2: the toolbar of the page. */
  children?: React.ReactNode;
  /** Refresh button at the end of row 1 (spins while `refreshing`). */
  onRefresh?: () => void;
  refreshing?: boolean;
};

export default function ProjectHeader({ info, protocols, children, onRefresh, refreshing }: ProjectHeaderProps) {
  const counts = useMemo(() => countProjectJobs(protocols), [protocols]);
  const jobCounts = info.jobCounts ?? "status";
  const [copied, setCopied] = useState(false);
  // The icon tile is the theme switch: a moon (light) or sun (dark) badge
  const { theme, toggleTheme } = useTheme();
  const isDark = theme === "dark";
  const themeLabel = isDark ? "Light theme" : "Dark theme";

  const copyPath = () => {
    if (!info.path || !navigator.clipboard) return;
    void navigator.clipboard.writeText(info.path).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1200);
    });
  };

  const stat = (n: number, label: string, cls?: string) => (
    <span className={n ? "" : styles.zero}>
      <b className={n && cls ? cls : ""}>{n}</b> {label}
    </span>
  );

  return (
    <div className={styles.card}>
      <div className={styles.row}>
        {info.back ? (
          <a className={styles.back} href={info.back.href} title={info.back.label ?? "Back"}
             aria-label={info.back.label ?? "Back"}>
            <ChevronLeft className={styles.backIcon} />
          </a>
        ) : null}
        <button type="button" className={styles.icon} onClick={toggleTheme}
                title={themeLabel} aria-label={`Switch to ${themeLabel.toLowerCase()}`} aria-pressed={isDark}>
          {info.icon === "workflow" ? <Workflow aria-hidden="true" /> : <Boxes aria-hidden="true" />}
          <span className={styles.themeBadge} aria-hidden="true">{isDark ? <Sun /> : <Moon />}</span>
        </button>

        <div className={styles.titleBox}>
          <div className={styles.title} title={info.title}>{info.title}</div>
          <div className={styles.sub}>
            {jobCounts !== "none" ? (
              <span className={styles.counts}>
                {stat(counts.total, counts.total === 1 ? "job" : "jobs")}
                {jobCounts === "status" ? (
                  <>
                    <span className={styles.dot}>·</span>
                    {stat(counts.finished, "finished", styles.ok)}
                    <span className={styles.dot}>·</span>
                    {stat(counts.running, "running", styles.run)}
                    <span className={styles.dot}>·</span>
                    {stat(counts.failed, "failed", styles.fail)}
                  </>
                ) : null}
              </span>
            ) : null}
            {info.info ? (
              <>
                {jobCounts !== "none" ? <span className={styles.dot}>·</span> : null}
                <span className={styles.info} title={info.info}>{info.info}</span>
              </>
            ) : null}
            {info.path ? (
              <>
                {jobCounts !== "none" || info.info ? <span className={styles.dot}>·</span> : null}
                <span className={styles.path} title={info.path}><bdi>{info.path}</bdi></span>
                <button type="button" className={styles.copy} onClick={copyPath}
                        title={copied ? "Copied" : "Copy path"} aria-label="Copy path">
                  {copied ? <Check /> : <Copy />}
                </button>
              </>
            ) : null}
          </div>
        </div>

        {(info.tags ?? []).map((t) => (
          <span key={t.name} className={styles.tag} title={t.name} style={{ "--tag": t.color || "#71748d" } as React.CSSProperties}>
            {t.name}
          </span>
        ))}

        {(info.actions ?? []).map((a) => (
          <HeaderAction key={a.label} action={a} className={styles.btn} />
        ))}

        {onRefresh ? (
          <button type="button" className={`${styles.btn} ${styles.btnIcon}`} onClick={onRefresh}
                  disabled={refreshing} title="Refresh project" aria-label="Refresh project">
            <RefreshCw className={`${styles.actionIcon} ${refreshing ? styles.spin : ""}`} />
          </button>
        ) : null}
      </div>

      {children ? <div className={`${styles.row} ${styles.toolbar}`}>{children}</div> : null}
    </div>
  );
}

type HeaderTagsFilterProps = {
  allTags: ProtocolTag[];
  selectedTagIds: string[];
  onChange: (ids: string[]) => void;
  onManage: () => void;
  /** Jobs per tag id, shown at the end of each row. */
  counts?: Record<string, number>;
};

/** "Tags" button with a menu like the one of the Tomography projects page:
 *  one click on a row checks or unchecks that tag (jobs with any of the
 *  checked tags are shown), Manage tags and Clear at the bottom. */
export function HeaderTagsFilter({ allTags, selectedTagIds, onChange, onManage, counts }: HeaderTagsFilterProps) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [query, setQuery] = useState("");
  const n = selectedTagIds.length;
  const selected = new Set(selectedTagIds);
  const q = query.trim().toLowerCase();
  const tags = [...allTags]
    .sort((a, b) => a.title.localeCompare(b.title))
    .filter((t) => !q || t.title.toLowerCase().includes(q));
  const maxN = Math.max(1, ...allTags.map((t) => counts?.[t.id] ?? 0));

  const toggle = (id: string) =>
    onChange(selected.has(id) ? selectedTagIds.filter((x) => x !== id) : [...selectedTagIds, id]);

  return (
    <>
      <button type="button" className={`${styles.btn} ${n ? styles.btnOn : ""}`}
              onClick={(e) => setAnchor(e.currentTarget)} aria-haspopup="dialog" aria-expanded={Boolean(anchor)}>
        <Tags className={styles.actionIcon} />
        <span>Tags</span>
        {n ? <span className={styles.badge}>{n}</span> : null}
        <ChevronDown className={styles.actionIcon} />
      </button>
      <Popover
        open={Boolean(anchor)}
        anchorEl={anchor}
        onClose={() => { setAnchor(null); setQuery(""); }}
        anchorOrigin={{ vertical: "bottom", horizontal: "left" }}
        transformOrigin={{ vertical: "top", horizontal: "left" }}
        slotProps={{ paper: { sx: { mt: 0.75, borderRadius: "10px", backgroundImage: "none", bgcolor: "transparent" } } }}
      >
        <div className={styles.tagsPanel}>
          {allTags.length > 6 ? (
            <label className={styles.tagsSearch}>
              <Search />
              <input type="text" value={query} onChange={(e) => setQuery(e.target.value)}
                     placeholder="Find a tag…" aria-label="Find a tag" autoFocus />
            </label>
          ) : null}
          <div className={styles.tagRows} role="group" aria-label="Filter the jobs by tags">
            {tags.map((t) => {
              const c = counts?.[t.id] ?? 0;
              return (
                <label key={t.id} className={styles.tagRow} title={t.description || t.title}>
                  <input type="checkbox" checked={selected.has(t.id)} onChange={() => toggle(t.id)} />
                  <span className={styles.tagDot} style={{ background: t.color }} />
                  <span className={styles.tagName}>{t.title}</span>
                  <span className={styles.tagMeter}><span style={{ width: `${(100 * c) / maxN}%`, background: t.color }} /></span>
                  <span className={styles.tagN}>{c}</span>
                </label>
              );
            })}
            {!allTags.length ? <div className={styles.tagsEmpty}>No tags yet: create them with Manage tags.</div> : null}
            {allTags.length && !tags.length ? <div className={styles.tagsEmpty}>No tags match.</div> : null}
          </div>
          <div className={styles.tagsFoot}>
            <button type="button" className={styles.linkBtn}
                    onClick={() => { setAnchor(null); onManage(); }}>
              <Settings2 />Manage tags
            </button>
            {n ? (
              <button type="button" className={`${styles.linkBtn} ${styles.linkMuted}`} onClick={() => onChange([])}>
                Clear
              </button>
            ) : null}
          </div>
        </div>
      </Popover>
    </>
  );
}

export type HeaderViewOption = {
  id: string;
  label: string;
  icon?: React.ComponentType<{ className?: string }>;
  active: boolean;
  onSelect: () => void;
};

/** Segmented switch of the views (Tree, Table...). */
export function HeaderViewSwitch({ options }: { options: HeaderViewOption[] }) {
  return (
    <div className={styles.switch} role="group" aria-label="View mode">
      {options.map(({ id, label, icon: Icon, active, onSelect }) => (
        <button key={id} type="button" aria-pressed={active} onClick={onSelect}>
          {Icon ? <Icon /> : null}
          {label}
        </button>
      ))}
    </div>
  );
}

/** Small pieces of the toolbar row. */
export const headerToolbarClasses = {
  button: styles.btn,
  /** A toolbar button whose panel is open. */
  active: styles.btnActive,
  icon: styles.actionIcon,
  sep: styles.sep,
  spacer: styles.spacer,
};
