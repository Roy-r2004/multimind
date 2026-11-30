import { Link } from "@tanstack/react-router";
import { Check, ChevronRight, Lock, Plus, TriangleAlert, X } from "lucide-react";
import { ProgressBar, StatusPill } from "@/components/protocols/ProtocolUi";
import {
  TONE_STYLES,
  addictionOverall,
  planIsLocked,
  stageView,
  type StageView,
} from "@/lib/protocols/status";
import type { ProtocolAddictionSummary } from "@/lib/protocols/types";
import { cn } from "@/lib/utils";

export function StageMarker({ step, view }: { step: 1 | 2; view: StageView }) {
  const icon =
    view.tone === "done" ? (
      <Check className="size-3.5" strokeWidth={3} aria-hidden />
    ) : view.tone === "locked" ? (
      <Lock className="size-3" aria-hidden />
    ) : view.tone === "failed" ? (
      <X className="size-3.5" strokeWidth={3} aria-hidden />
    ) : view.tone === "review" ? (
      <TriangleAlert className="size-3" aria-hidden />
    ) : (
      <span className="text-[11px] font-semibold tabular-nums">{step}</span>
    );
  return (
    <span
      className={cn(
        "relative z-[1] grid size-7 shrink-0 place-items-center rounded-full border-2",
        TONE_STYLES[view.tone].dot,
        view.tone === "running" && "dream-twinkle",
      )}
    >
      {icon}
    </span>
  );
}

function Stage({
  step,
  title,
  view,
  last,
  connectorDone,
}: {
  step: 1 | 2;
  title: string;
  view: StageView;
  last?: boolean;
  connectorDone?: boolean;
}) {
  return (
    <li className="relative flex gap-3 pb-4 last:pb-0">
      {!last && (
        <span
          aria-hidden
          className={cn(
            "absolute top-7 bottom-0 left-[13px] w-0.5 rounded-full",
            connectorDone ? "bg-emerald-400" : "bg-border",
          )}
        />
      )}
      <StageMarker step={step} view={view} />
      <div className="min-w-0 flex-1 pt-0.5">
        <div className="flex items-baseline justify-between gap-2">
          <p className="text-sm font-semibold text-foreground">{title}</p>
          {view.detail && (
            <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
              {view.detail}
            </span>
          )}
        </div>
        <p className={cn("mt-0.5 text-[13px] leading-snug", TONE_STYLES[view.tone].text)}>
          {view.label}
        </p>
        {view.tone === "running" && (
          <ProgressBar value={view.progress ?? null} label={view.label} className="mt-2" />
        )}
      </div>
    </li>
  );
}

export function AddictionCard({ addiction }: { addiction: ProtocolAddictionSummary }) {
  const overall = addictionOverall(addiction);
  const framework = stageView(addiction.framework, false);
  const plan = stageView(addiction.resource_plan, planIsLocked(addiction));
  const frameworkApproved = addiction.framework?.status === "approved";

  return (
    <Link
      to="/protocol-builder/$addictionId"
      params={{ addictionId: addiction.id }}
      className={cn(
        "group relative flex min-h-[15.5rem] flex-col overflow-hidden rounded-2xl border bg-card/95 p-5 shadow-[0_1px_0_oklch(1_0_0/0.8)_inset,0_8px_28px_oklch(0.45_0.04_240/0.06)] backdrop-blur-[2px] transition hover:-translate-y-0.5 hover:shadow-[0_14px_36px_oklch(0.55_0.08_240/0.12)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        addiction.is_example ? "border-primary/25" : TONE_STYLES[overall.tone].border,
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="truncate text-xl font-semibold leading-tight tracking-tight text-foreground">
            {addiction.name}
          </h2>
          {addiction.notes ? (
            <p className="mt-1 line-clamp-2 text-[13px] leading-snug text-muted-foreground">
              {addiction.notes}
            </p>
          ) : addiction.is_example ? (
            <p className="mt-1 text-[13px] leading-snug text-muted-foreground">
              The finished documents every new run follows.
            </p>
          ) : null}
        </div>
        {addiction.is_example ? (
          <span className="shrink-0 rounded-full border border-primary/25 bg-primary/8 px-2.5 py-0.5 text-xs font-medium text-primary">
            Example for all others
          </span>
        ) : (
          <StatusPill tone={overall.tone}>{overall.label}</StatusPill>
        )}
      </div>

      <ol className="mt-5 flex-1">
        <Stage step={1} title="Framework" view={framework} connectorDone={frameworkApproved} />
        <Stage step={2} title="Resource plan" view={plan} last />
      </ol>

      <span className="mt-4 inline-flex items-center gap-1 self-end text-xs font-medium text-muted-foreground transition group-hover:text-primary">
        Open
        <ChevronRight className="size-3.5 transition group-hover:translate-x-0.5" aria-hidden />
      </span>
    </Link>
  );
}

export function AddAddictionTile({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="group flex min-h-[15.5rem] flex-col items-center justify-center gap-3 rounded-2xl border-2 border-dashed border-border bg-card/50 p-6 text-center transition hover:border-primary/40 hover:bg-card/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <span className="grid size-11 place-items-center rounded-full bg-primary/10 text-primary transition group-hover:scale-105">
        <Plus className="size-5" aria-hidden />
      </span>
      <span className="text-sm font-semibold text-foreground">
        Add the next addiction you study
      </span>
      <span className="max-w-[16rem] text-xs leading-relaxed text-muted-foreground">
        Name it, add notes or your own files, and the AI writes its framework.
      </span>
    </button>
  );
}

export function AddictionCardSkeleton() {
  return (
    <div className="min-h-[15.5rem] rounded-2xl border border-border/80 bg-card/80 p-5">
      <div className="skeleton-shimmer h-5 w-28 rounded-md" />
      <div className="mt-6 space-y-5">
        {[0, 1].map((i) => (
          <div key={i} className="flex gap-3">
            <div className="skeleton-shimmer size-7 rounded-full" />
            <div className="flex-1 space-y-2 pt-1">
              <div className="skeleton-shimmer h-3.5 w-24 rounded" />
              <div className="skeleton-shimmer h-3 w-40 rounded" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
