import type {
  ProtocolAddictionDetail,
  ProtocolAddictionSummary,
  ProtocolCorrectionStatus,
  ProtocolDocKind,
  ProtocolDocState,
  ProtocolDocStatus,
} from "@/lib/protocols/types";

export const DEFAULT_PROTOCOL_MODEL_ID = "or:openai--gpt-6-astra-pro";

/** Workspace refresh cadence while a draft is being written or revised. */
export const WORKSPACE_POLL_MS = 3_000;

/** Card list refresh cadence while any addiction has a run going. */
export const LIST_POLL_MS = 5_000;

/** Base items in the shared conditions list (doc 2), numbered 1–125. */
export const BASE_ITEM_COUNT = 125;

export const ADDICTION_PLACEHOLDER = "{{addiction}}";

const RUNNING: ReadonlySet<ProtocolDocStatus> = new Set(["queued", "generating", "revising"]);
const ACTIVE_CORRECTION: ReadonlySet<ProtocolCorrectionStatus> = new Set(["queued", "applying"]);

export function isDocRunning(status: ProtocolDocStatus | null | undefined): boolean {
  return status != null && RUNNING.has(status);
}

export function isCorrectionActive(status: ProtocolCorrectionStatus): boolean {
  return ACTIVE_CORRECTION.has(status);
}

export function summaryIsBusy(summary: ProtocolAddictionSummary): boolean {
  return isDocRunning(summary.framework?.status) || isDocRunning(summary.resource_plan?.status);
}

export function addictionIsBusy(detail: ProtocolAddictionDetail | undefined): boolean {
  if (!detail) return false;
  return (
    detail.documents.some((doc) => isDocRunning(doc.status)) ||
    detail.corrections.some((correction) => isCorrectionActive(correction.status)) ||
    summaryIsBusy(detail)
  );
}

export function kindLabel(kind: ProtocolDocKind): string {
  return kind === "framework" ? "Framework" : "Resource plan";
}

export function promptNumber(kind: ProtocolDocKind): 1 | 2 {
  return kind === "framework" ? 1 : 2;
}

export type StageTone = "done" | "review" | "running" | "failed" | "idle" | "locked";

export type StageView = {
  tone: StageTone;
  label: string;
  detail?: string;
  /** 0–100 while a run is going; null when the total is not known yet. */
  progress?: number | null;
};

function percent(done: number, total: number): number | null {
  if (total <= 0) return null;
  return Math.max(0, Math.min(100, Math.round((done / total) * 100)));
}

export function stageView(state: ProtocolDocState | null, locked: boolean): StageView {
  if (!state) {
    return locked
      ? { tone: "locked", label: "Locked until the framework is approved" }
      : { tone: "idle", label: "Not started" };
  }
  const draft = `Draft ${state.version}`;
  switch (state.status) {
    case "approved":
      return { tone: "done", label: "Approved", detail: draft };
    case "ready":
      return { tone: "review", label: "Needs your review", detail: draft };
    case "incomplete":
      return {
        tone: "review",
        label: "Needs your review",
        detail:
          state.missing_count > 0
            ? `${state.missing_count} ${state.missing_count === 1 ? "item" : "items"} missing`
            : draft,
      };
    case "queued":
      return { tone: "running", label: "Queued, starting soon", progress: null };
    case "generating":
      return {
        tone: "running",
        label:
          state.progress_total > 0
            ? `Writing… part ${Math.min(state.progress_done + 1, state.progress_total)} of ${state.progress_total}`
            : "Writing…",
        progress: percent(state.progress_done, state.progress_total),
      };
    case "revising":
      return {
        tone: "running",
        label: "Applying your correction…",
        progress: percent(state.progress_done, state.progress_total),
      };
    case "failed":
      return { tone: "failed", label: "Failed, open it to retry", detail: draft };
    case "superseded":
      return { tone: "idle", label: "Replaced by a newer draft", detail: draft };
  }
}

/** Short status word for pills in the workspace. */
export function docStatusLabel(status: ProtocolDocStatus): string {
  switch (status) {
    case "queued":
      return "Queued";
    case "generating":
      return "Writing";
    case "revising":
      return "Applying correction";
    case "ready":
      return "Needs your review";
    case "incomplete":
      return "Items missing";
    case "failed":
      return "Failed";
    case "approved":
      return "Approved";
    case "superseded":
      return "Replaced";
  }
}

export function docStatusTone(status: ProtocolDocStatus): StageTone {
  switch (status) {
    case "approved":
      return "done";
    case "ready":
    case "incomplete":
      return "review";
    case "queued":
    case "generating":
    case "revising":
      return "running";
    case "failed":
      return "failed";
    case "superseded":
      return "idle";
  }
}

export const TONE_STYLES: Record<
  StageTone,
  { text: string; pill: string; dot: string; border: string; bar: string }
> = {
  done: {
    text: "text-emerald-700",
    pill: "border-emerald-200 bg-emerald-50 text-emerald-800",
    dot: "border-emerald-500 bg-emerald-500 text-white",
    border: "border-emerald-200/90",
    bar: "bg-emerald-500",
  },
  review: {
    text: "text-amber-700",
    pill: "border-amber-200 bg-amber-50 text-amber-800",
    dot: "border-amber-400 bg-amber-50 text-amber-700",
    border: "border-amber-300/80",
    bar: "bg-amber-400",
  },
  running: {
    text: "text-primary",
    pill: "border-primary/25 bg-primary/10 text-primary",
    dot: "border-primary bg-primary/10 text-primary",
    border: "border-primary/35",
    bar: "bg-primary",
  },
  failed: {
    text: "text-rose-700",
    pill: "border-rose-200 bg-rose-50 text-rose-800",
    dot: "border-rose-400 bg-rose-50 text-rose-700",
    border: "border-rose-300/80",
    bar: "bg-rose-500",
  },
  idle: {
    text: "text-muted-foreground",
    pill: "border-border bg-muted/60 text-muted-foreground",
    dot: "border-border bg-card text-muted-foreground",
    border: "border-border/90",
    bar: "bg-muted-foreground/40",
  },
  locked: {
    text: "text-muted-foreground",
    pill: "border-border bg-muted/60 text-muted-foreground",
    dot: "border-dashed border-border bg-muted/50 text-muted-foreground",
    border: "border-border/90",
    bar: "bg-muted-foreground/40",
  },
};

export type AddictionOverall = { tone: StageTone; label: string };

export function addictionOverall(summary: ProtocolAddictionSummary): AddictionOverall {
  const framework = summary.framework?.status ?? null;
  const plan = summary.resource_plan?.status ?? null;
  if (framework === "approved" && plan === "approved") return { tone: "done", label: "Done" };
  if (isDocRunning(framework) || isDocRunning(plan)) return { tone: "running", label: "Writing" };
  if (framework === "failed" || plan === "failed") return { tone: "failed", label: "Failed" };
  const review: ProtocolDocStatus[] = ["ready", "incomplete"];
  if ((framework && review.includes(framework)) || (plan && review.includes(plan))) {
    return { tone: "review", label: "Needs your review" };
  }
  if (framework === "approved") return { tone: "idle", label: "Framework approved" };
  return { tone: "idle", label: "Not started" };
}

/** True when the resource plan cannot be started yet. An approved framework unlocks it,
 *  even while a newer framework draft waits for review. */
export function planIsLocked(summary: ProtocolAddictionSummary): boolean {
  return summary.approved_framework === null && !summary.resource_plan;
}

const FRAMEWORK_ROW = /^\|\s*(A?\d{1,3})\s*[—–-]\s*(Unchanged|Modified|Added|Removed)\b/gim;
const REGISTER_ROW = /^\|\s*(A?\d{1,3})\.\s/gm;
const ROW_LABEL = /^\s*(A?\d{1,3})\s*[—–-]\s*(Unchanged|Modified|Added|Removed)\b/i;

export type ItemLabel = "unchanged" | "modified" | "added" | "removed";

/** Reads the "13 — Modified for AUD" style label at the start of a framework row cell. */
export function parseItemLabel(cellText: string): ItemLabel | null {
  const match = ROW_LABEL.exec(cellText);
  return match ? (match[2].toLowerCase() as ItemLabel) : null;
}

export type FrameworkSummary = {
  baseFound: number;
  added: number;
  modified: number;
  removed: number;
  unchanged: number;
};

export function summarizeFramework(markdown: string): FrameworkSummary {
  const labels = new Map<string, ItemLabel>();
  for (const match of markdown.matchAll(FRAMEWORK_ROW)) {
    const id = match[1].toUpperCase();
    if (!labels.has(id)) labels.set(id, match[2].toLowerCase() as ItemLabel);
  }
  const summary: FrameworkSummary = {
    baseFound: 0,
    added: 0,
    modified: 0,
    removed: 0,
    unchanged: 0,
  };
  for (const [id, label] of labels) {
    if (id.startsWith("A")) {
      summary.added += 1;
      continue;
    }
    const n = Number(id);
    if (n >= 1 && n <= BASE_ITEM_COUNT) summary.baseFound += 1;
    if (label === "modified") summary.modified += 1;
    else if (label === "removed") summary.removed += 1;
    else if (label === "unchanged") summary.unchanged += 1;
  }
  return summary;
}

export function countRegisterItems(markdown: string): number {
  const ids = new Set<string>();
  for (const match of markdown.matchAll(REGISTER_ROW)) ids.add(match[1].toUpperCase());
  return ids.size;
}

export function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    year: date.getFullYear() !== new Date().getFullYear() ? "numeric" : undefined,
  });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return `${formatShortDate(iso)}, ${date.toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  })}`;
}

export function formatChars(chars: number): string {
  if (chars >= 1_000_000) return `${(chars / 1_000_000).toFixed(1)}M characters`;
  if (chars >= 1_000) return `${Math.round(chars / 1_000)}k characters`;
  return `${chars} characters`;
}

export function formatMissingIds(ids: string[], shown = 6): string {
  if (ids.length <= shown) return ids.join(", ");
  return `${ids.slice(0, shown).join(", ")} and ${ids.length - shown} more`;
}

/** DOM id of a document part, used by the parts list to jump to it. */
export function partAnchorId(key: string): string {
  return `protocol-part-${key}`;
}
