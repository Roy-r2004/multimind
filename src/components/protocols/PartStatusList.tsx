import { CheckCircle2, ChevronDown, Circle, Loader2, TriangleAlert } from "lucide-react";
import { formatMissingIds, isDocRunning, partAnchorId } from "@/lib/protocols/status";
import type { ProtocolDocument, ProtocolDocumentPart } from "@/lib/protocols/types";
import { cn } from "@/lib/utils";

function jumpTo(key: string) {
  window.document
    .getElementById(partAnchorId(key))
    ?.scrollIntoView({ behavior: "smooth", block: "start" });
}

type PartState = "done" | "missing" | "working" | "waiting";

function partState(
  part: ProtocolDocumentPart,
  doc: ProtocolDocument,
  firstPending: number,
  i: number,
) {
  if (part.status === "done") return "done" as const;
  if (part.status === "incomplete") return "missing" as const;
  if (doc.status === "revising") return "working" as const;
  if (isDocRunning(doc.status) && i === firstPending) return "working" as const;
  return "waiting" as const;
}

const STATE_ICON: Record<PartState, { icon: typeof Circle; className: string; label: string }> = {
  done: { icon: CheckCircle2, className: "text-emerald-600", label: "Written" },
  missing: { icon: TriangleAlert, className: "text-amber-600", label: "Items missing" },
  working: { icon: Loader2, className: "animate-spin text-primary", label: "Being written" },
  waiting: { icon: Circle, className: "text-muted-foreground/50", label: "Waiting" },
};

function PartRows({ doc }: { doc: ProtocolDocument }) {
  const firstPending = doc.parts.findIndex((part) => part.status === "pending");
  return (
    <ol className="space-y-0.5">
      {doc.parts.map((part, index) => {
        const state = partState(part, doc, firstPending, index);
        const { icon: Icon, className, label } = STATE_ICON[state];
        return (
          <li key={part.key}>
            <button
              type="button"
              onClick={() => jumpTo(part.key)}
              className="flex w-full items-start gap-2.5 rounded-lg px-2 py-1.5 text-left transition hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Icon className={cn("mt-0.5 size-4 shrink-0", className)} aria-label={label} />
              <span className="min-w-0 flex-1">
                <span
                  className={cn(
                    "block text-[13px] leading-snug",
                    state === "waiting" ? "text-muted-foreground" : "text-foreground",
                  )}
                >
                  {part.title}
                </span>
                {state === "missing" && part.missing_ids.length > 0 && (
                  <span className="mt-0.5 block text-xs leading-snug text-amber-700">
                    Missing {formatMissingIds(part.missing_ids)}
                  </span>
                )}
                {state === "working" && (
                  <span className="mt-0.5 block text-xs text-primary">
                    {doc.status === "revising" ? "Being revised…" : "Being written…"}
                  </span>
                )}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function headline(doc: ProtocolDocument) {
  const done = doc.parts.filter((part) => part.status === "done").length;
  const missing = doc.parts.filter((part) => part.status === "incomplete").length;
  const base = `${done} of ${doc.parts.length} parts written`;
  return missing > 0 ? `${base}, ${missing} with items missing` : base;
}

/** The document's parts (intro, categories, closing) with their check status. */
export function PartStatusList({
  doc,
  variant = "panel",
  className,
}: {
  doc: ProtocolDocument;
  variant?: "panel" | "compact";
  className?: string;
}) {
  if (doc.parts.length === 0) return null;

  if (variant === "compact") {
    return (
      <details
        className={cn(
          "group rounded-2xl border border-border/90 bg-card/95 shadow-[0_8px_28px_oklch(0.45_0.04_240/0.06)]",
          className,
        )}
      >
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 text-sm [&::-webkit-details-marker]:hidden">
          <span>
            <span className="font-semibold text-foreground">Parts</span>
            <span className="ml-2 text-muted-foreground">{headline(doc)}</span>
          </span>
          <ChevronDown className="size-4 shrink-0 text-muted-foreground transition group-open:rotate-180" />
        </summary>
        <div className="border-t border-border/80 px-2 py-2">
          <PartRows doc={doc} />
        </div>
      </details>
    );
  }

  return (
    <section
      aria-label="Parts of this draft"
      className={cn(
        "rounded-2xl border border-border/90 bg-card/95 p-3 shadow-[0_8px_28px_oklch(0.45_0.04_240/0.06)]",
        className,
      )}
    >
      <div className="px-2 pb-2 pt-1">
        <h3 className="font-sans text-sm font-semibold text-foreground">Parts</h3>
        <p className="text-xs text-muted-foreground">{headline(doc)}</p>
      </div>
      <PartRows doc={doc} />
    </section>
  );
}
