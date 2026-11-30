import { useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate } from "@tanstack/react-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  Check,
  CheckCircle2,
  Download,
  FlaskConical,
  Loader2,
  Lock,
  MessageSquareText,
  RefreshCw,
  RotateCcw,
  TriangleAlert,
} from "lucide-react";
import { toast } from "sonner";
import { GlassCard } from "@/components/cinematic/PageChrome";
import { Modal } from "@/components/Modal";
import { StageMarker } from "@/components/protocols/AddictionCard";
import { CorrectionsPanel } from "@/components/protocols/CorrectionsPanel";
import { DocumentReader } from "@/components/protocols/DocumentReader";
import { PartStatusList } from "@/components/protocols/PartStatusList";
import { ModelSelect, ProgressBar, StatusPill } from "@/components/protocols/ProtocolUi";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { formatCost } from "@/lib/cost";
import { useModels } from "@/lib/models";
import {
  approveDocument,
  downloadDocumentWord,
  generateDocument,
  retryDocument,
} from "@/lib/protocols/api";
import {
  protocolErrorMessage,
  protocolKeys,
  useDocumentVersions,
  usePrompts,
  useProtocolDocument,
  useProtocolSession,
  useRules,
} from "@/lib/protocols/queries";
import {
  BASE_ITEM_COUNT,
  DEFAULT_PROTOCOL_MODEL_ID,
  TONE_STYLES,
  addictionIsBusy,
  countRegisterItems,
  docStatusLabel,
  docStatusTone,
  formatMissingIds,
  formatShortDate,
  isDocRunning,
  kindLabel,
  partAnchorId,
  planIsLocked,
  promptNumber,
  stageView,
  summarizeFramework,
} from "@/lib/protocols/status";
import type {
  ProtocolAddictionDetail,
  ProtocolDocKind,
  ProtocolDocument,
  ProtocolDocumentPart,
} from "@/lib/protocols/types";
import { cn } from "@/lib/utils";

/** A correction draft can't be retried: a retry would rewrite its parts without the correction. */
const CORRECTION_DRAFT_RETRY =
  "This draft came from a correction. Send the correction again to retry it.";

/* ------------------------------------------------------------------ */
/* Step tabs                                                           */
/* ------------------------------------------------------------------ */

function StageTabs({
  detail,
  kind,
  locked,
  onChange,
}: {
  detail: ProtocolAddictionDetail;
  kind: ProtocolDocKind;
  locked: boolean;
  onChange: (kind: ProtocolDocKind) => void;
}) {
  const stages = [
    { kind: "framework" as const, step: 1 as const, view: stageView(detail.framework, false) },
    {
      kind: "resource_plan" as const,
      step: 2 as const,
      view: stageView(detail.resource_plan, locked),
    },
  ];
  return (
    <div
      role="tablist"
      aria-label="Documents for this addiction"
      className="grid grid-cols-2 gap-1.5 rounded-2xl border border-border/80 bg-card/85 p-1.5 shadow-sm sm:inline-grid sm:min-w-[36rem]"
    >
      {stages.map((stage) => {
        const active = stage.kind === kind;
        const disabled = stage.kind === "resource_plan" && locked;
        return (
          <button
            key={stage.kind}
            type="button"
            role="tab"
            aria-selected={active}
            disabled={disabled}
            onClick={() => onChange(stage.kind)}
            className={cn(
              "flex min-w-0 items-center gap-3 rounded-xl px-3 py-2.5 text-left transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              active
                ? "bg-accent shadow-[inset_0_0_0_1px_var(--color-border)]"
                : "hover:bg-accent/60",
              disabled && "cursor-not-allowed hover:bg-transparent",
            )}
          >
            <StageMarker step={stage.step} view={stage.view} />
            <span className="min-w-0">
              <span className="block text-sm font-semibold text-foreground">
                {kindLabel(stage.kind)}
              </span>
              <span
                className={cn(
                  "line-clamp-2 text-xs leading-snug",
                  TONE_STYLES[stage.view.tone].text,
                )}
              >
                {stage.view.label}
              </span>
            </span>
          </button>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Inputs, empty and locked states                                     */
/* ------------------------------------------------------------------ */

function InputsList({ detail, kind }: { detail: ProtocolAddictionDetail; kind: ProtocolDocKind }) {
  const prompts = usePrompts();
  const rules = useRules();
  const prompt = prompts.data?.[kind];
  const ruleCount =
    rules.data?.filter(
      (rule) => rule.is_active && (rule.scope === "global" || rule.addiction_id === detail.id),
    ).length ?? null;
  const items = [
    `Prompt ${promptNumber(kind)}${prompt ? `, version ${prompt.version}` : ""}`,
    "Causes",
    "Conditions",
    kind === "resource_plan" ? `${detail.name} framework, as approved` : null,
    `Alcohol ${kind === "framework" ? "framework" : "resource plan"}, as the example`,
    ruleCount === null
      ? "Your saved rules"
      : `${ruleCount} saved ${ruleCount === 1 ? "rule" : "rules"}`,
    detail.notes ? "Your notes" : null,
    detail.extra_files.length > 0
      ? `${detail.extra_files.length} of your ${detail.extra_files.length === 1 ? "file" : "files"}`
      : null,
  ].filter((item): item is string => Boolean(item));
  return (
    <ul className="mt-2.5 flex flex-wrap gap-1.5">
      {items.map((item) => (
        <li
          key={item}
          className="inline-flex items-center gap-1.5 rounded-full border border-border bg-muted/40 px-2.5 py-1 text-xs text-foreground/85"
        >
          <Check className="size-3 text-emerald-600" strokeWidth={3} aria-hidden />
          {item}
        </li>
      ))}
    </ul>
  );
}

function LockedState({ onGoToFramework }: { onGoToFramework: () => void }) {
  return (
    <GlassCard className="flex flex-col items-center px-6 py-14 text-center">
      <span className="grid size-12 place-items-center rounded-full bg-muted text-muted-foreground">
        <Lock className="size-5" aria-hidden />
      </span>
      <p className="mt-4 text-lg font-semibold text-foreground">
        Locked until the framework is approved
      </p>
      <p className="mt-1.5 max-w-md text-sm leading-relaxed text-muted-foreground">
        The resource plan uses the approved framework's exact problem list, so it starts after you
        approve the framework.
      </p>
      <Button variant="outline" className="mt-5" onClick={onGoToFramework}>
        <ArrowLeft />
        Go to the framework
      </Button>
    </GlassCard>
  );
}

/* ------------------------------------------------------------------ */
/* Document body                                                       */
/* ------------------------------------------------------------------ */

function PendingPart({ part, working }: { part: ProtocolDocumentPart; working: boolean }) {
  return (
    <div className="rounded-xl border border-dashed border-border bg-muted/25 px-4 py-5">
      <p className="text-sm font-semibold text-foreground">{part.title}</p>
      <p
        className={cn(
          "mt-1 flex items-center gap-2 text-xs",
          working ? "text-primary" : "text-muted-foreground",
        )}
      >
        {working && <Loader2 className="size-3.5 animate-spin" aria-hidden />}
        {working ? "Being written…" : "Not written yet"}
      </p>
      {working && (
        <div className="mt-4 space-y-2" aria-hidden>
          <div className="skeleton-shimmer h-3 w-11/12 rounded" />
          <div className="skeleton-shimmer h-3 w-4/5 rounded" />
          <div className="skeleton-shimmer h-3 w-2/3 rounded" />
        </div>
      )}
    </div>
  );
}

function DocumentBody({ doc }: { doc: ProtocolDocument }) {
  if (doc.parts.length === 0) {
    if (doc.content_markdown.trim()) return <DocumentReader markdown={doc.content_markdown} />;
    return isDocRunning(doc.status) ? (
      <div className="flex items-center gap-2 py-10 text-sm text-primary">
        <Loader2 className="size-4 animate-spin" aria-hidden />
        The first part is being written…
      </div>
    ) : (
      <p className="py-10 text-center text-sm text-muted-foreground">This draft has no text.</p>
    );
  }

  const firstPending = doc.parts.findIndex((part) => part.status === "pending");
  const nextStep =
    doc.parent_document_id !== null
      ? "Send the correction again, or name them in a new correction."
      : "Retry missing parts, or name them in a correction.";
  return (
    <div className="divide-y divide-border/60">
      {doc.parts.map((part, index) => {
        const working =
          part.status === "pending" &&
          (doc.status === "revising" || (isDocRunning(doc.status) && index === firstPending));
        return (
          <section
            key={part.key}
            id={partAnchorId(part.key)}
            className="scroll-mt-6 py-8 first:pt-0 last:pb-0"
          >
            {part.status === "incomplete" && (
              <p className="mb-4 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2.5 text-sm leading-relaxed text-amber-900">
                <TriangleAlert className="mt-0.5 size-4 shrink-0 text-amber-600" aria-hidden />
                <span>
                  <span className="font-semibold">{part.title}</span> is missing{" "}
                  {part.missing_ids.length > 0
                    ? `items ${formatMissingIds(part.missing_ids, 12)}`
                    : "items"}
                  . {nextStep}
                </span>
              </p>
            )}
            {part.markdown.trim() ? (
              <DocumentReader markdown={part.markdown} />
            ) : (
              <PendingPart part={part} working={working} />
            )}
          </section>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Status bar                                                          */
/* ------------------------------------------------------------------ */

function documentText(doc: ProtocolDocument): string {
  return doc.parts.length > 0
    ? doc.parts.map((part) => part.markdown).join("\n\n")
    : doc.content_markdown;
}

/** Downloads the draft on screen as an A3 Word file laid out like the alcohol originals. */
function WordDownloadButton({
  doc,
  addictionName,
}: {
  doc: ProtocolDocument;
  addictionName: string;
}) {
  const { requireAuth } = useProtocolSession();
  const download = useMutation({
    mutationFn: () =>
      downloadDocumentWord(
        requireAuth(),
        doc.id,
        `${addictionName} - ${kindLabel(doc.kind)} v${doc.version}.docx`,
      ),
    onError: (err) =>
      toast.error(protocolErrorMessage(err, "The Word file couldn't be downloaded.")),
  });
  return (
    <Button
      size="sm"
      variant="outline"
      disabled={download.isPending}
      onClick={() => download.mutate()}
      title={`Download Draft ${doc.version} as a Word file (A3 landscape)`}
    >
      {download.isPending ? <Loader2 className="animate-spin" /> : <Download />}
      Word
    </Button>
  );
}

function Chip({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium tabular-nums",
        className,
      )}
    >
      {children}
    </span>
  );
}

function CompletenessChips({ doc }: { doc: ProtocolDocument }) {
  const text = useMemo(() => documentText(doc), [doc]);
  const missing = doc.parts.reduce((sum, part) => sum + part.missing_ids.length, 0);
  const running = isDocRunning(doc.status);

  const chips: ReactNode[] = [];
  if (doc.kind === "framework") {
    const summary = summarizeFramework(text);
    if (summary.baseFound > 0 || summary.added > 0) {
      chips.push(
        summary.baseFound >= BASE_ITEM_COUNT ? (
          <Chip key="base" className="border-emerald-200 bg-emerald-50 text-emerald-800">
            <CheckCircle2 className="size-3.5" aria-hidden />
            All {BASE_ITEM_COUNT} base items present
          </Chip>
        ) : (
          <Chip
            key="base"
            className={
              running
                ? "border-border bg-muted/50 text-foreground/80"
                : "border-amber-200 bg-amber-50 text-amber-800"
            }
          >
            {summary.baseFound} of {BASE_ITEM_COUNT} base items
          </Chip>
        ),
      );
      if (summary.added > 0)
        chips.push(
          <Chip key="added" className="border-emerald-200 bg-card text-emerald-800">
            {summary.added} added
          </Chip>,
        );
      if (summary.modified > 0)
        chips.push(
          <Chip key="modified" className="border-amber-200 bg-card text-amber-800">
            {summary.modified} modified
          </Chip>,
        );
      if (summary.removed > 0)
        chips.push(
          <Chip key="removed" className="border-rose-200 bg-card text-rose-700">
            {summary.removed} removed
          </Chip>,
        );
      if (summary.unchanged > 0)
        chips.push(
          <Chip key="unchanged" className="border-border bg-card text-muted-foreground">
            {summary.unchanged} unchanged
          </Chip>,
        );
    }
  } else {
    const covered = countRegisterItems(text);
    if (covered > 0)
      chips.push(
        <Chip key="covered" className="border-border bg-card text-foreground/80">
          {covered} items in the coverage register
        </Chip>,
      );
  }
  if (missing > 0 && !running) {
    chips.push(
      <Chip key="missing" className="border-amber-300 bg-amber-50 text-amber-800">
        <TriangleAlert className="size-3.5" aria-hidden />
        {missing} {missing === 1 ? "item" : "items"} missing
      </Chip>,
    );
  }
  if (chips.length === 0) return null;
  return <div className="flex flex-wrap gap-1.5">{chips}</div>;
}

function MetaLine({ doc, isExample }: { doc: ProtocolDocument; isExample: boolean }) {
  const { modelById } = useModels();
  const pieces = [
    doc.prompt_version != null
      ? `Prompt ${promptNumber(doc.kind)}, version ${doc.prompt_version}`
      : null,
    doc.model_id ? modelById(doc.model_id).name : null,
    doc.cost_usd > 0 ? `cost ${formatCost(doc.cost_usd)}` : null,
    !isExample ? `started ${formatShortDate(doc.created_at)}` : null,
  ].filter(Boolean);

  return (
    <div className="space-y-1 text-xs leading-relaxed text-muted-foreground">
      {pieces.length > 0 && <p>{pieces.join(", ")}</p>}
      {doc.status === "approved" && (
        <p className="text-emerald-700">
          Approved
          {doc.approved_by_name ? ` by ${doc.approved_by_name}` : ""}
          {doc.approved_at ? ` on ${formatShortDate(doc.approved_at)}` : ""}
          {isExample ? (
            "."
          ) : (
            <>
              {", saved to your "}
              <Link to="/library" className="font-medium underline underline-offset-2">
                Library
              </Link>
              .
            </>
          )}
        </p>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Kind panel                                                          */
/* ------------------------------------------------------------------ */

function runningLabel(doc: ProtocolDocument): string {
  if (doc.status === "queued") return "Queued, starting soon";
  if (doc.status === "revising") return "Applying your correction";
  if (doc.progress_total > 0) {
    return `Writing part ${Math.min(doc.progress_done + 1, doc.progress_total)} of ${doc.progress_total}`;
  }
  return "Writing";
}

function runningPercent(doc: ProtocolDocument): number | null {
  if (doc.status === "queued" || doc.progress_total <= 0) return null;
  return Math.round((doc.progress_done / doc.progress_total) * 100);
}

function KindPanel({
  detail,
  kind,
  latestDoc,
  locked,
  onSwitchKind,
}: {
  detail: ProtocolAddictionDetail;
  kind: ProtocolDocKind;
  latestDoc: ProtocolDocument | null;
  locked: boolean;
  onSwitchKind: (kind: ProtocolDocKind) => void;
}) {
  // A resource plan is superseded when a newer framework is approved: start it again.
  const replaced = latestDoc?.status === "superseded";
  const latest = replaced ? null : latestDoc;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { scope, requireAuth } = useProtocolSession();
  const versions = useDocumentVersions(detail.id, kind, latest !== null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [generateOpen, setGenerateOpen] = useState(false);
  const [modelId, setModelId] = useState(latest?.model_id || DEFAULT_PROTOCOL_MODEL_ID);

  const viewingOld = latest !== null && selectedId !== null && selectedId !== latest.id;
  const older = useProtocolDocument(viewingOld ? selectedId : null);
  const doc = viewingOld ? (older.data ?? null) : latest;
  const busy = addictionIsBusy(detail);
  const isExample = detail.is_example;
  const label = kindLabel(kind);

  const versionList = useMemo(() => versions.data ?? [], [versions.data]);
  const versionByDocId = useMemo(() => {
    const map = new Map(versionList.map((version) => [version.document_id, version.version]));
    if (latest) map.set(latest.id, latest.version);
    return map;
  }, [versionList, latest]);

  const corrections = useMemo(() => {
    const ids = new Set(versionByDocId.keys());
    return detail.corrections
      .filter(
        (correction) =>
          ids.has(correction.document_id) ||
          (correction.result_document_id !== null && ids.has(correction.result_document_id)),
      )
      .sort((a, b) => a.created_at.localeCompare(b.created_at));
  }, [detail.corrections, versionByDocId]);

  async function refresh() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: protocolKeys.addiction(scope, detail.id) }),
      queryClient.invalidateQueries({ queryKey: protocolKeys.addictions(scope) }),
      queryClient.invalidateQueries({ queryKey: ["protocol", "versions", scope, detail.id] }),
    ]);
  }

  const generate = useMutation({
    mutationFn: () => generateDocument(requireAuth(), detail.id, kind, modelId),
    onSuccess: async () => {
      setGenerateOpen(false);
      setSelectedId(null);
      await refresh();
    },
    onError: (err) =>
      toast.error(protocolErrorMessage(err, `The ${label.toLowerCase()} didn't start.`)),
  });

  const retry = useMutation({
    mutationFn: (documentId: string) => retryDocument(requireAuth(), documentId),
    onSuccess: refresh,
    onError: (err) => toast.error(protocolErrorMessage(err, "The retry didn't start.")),
  });

  const approve = useMutation({
    mutationFn: (documentId: string) => approveDocument(requireAuth(), documentId),
    onSuccess: async (approved) => {
      toast.success("Saved to your Library", {
        description: `${detail.name}: ${label}, Draft ${approved.version}`,
        action: { label: "Open Library", onClick: () => void navigate({ to: "/library" }) },
      });
      await refresh();
    },
    onError: (err) =>
      toast.error(protocolErrorMessage(err, `The ${label.toLowerCase()} wasn't approved.`)),
  });

  if (!latest) {
    if (locked) return <LockedState onGoToFramework={() => onSwitchKind("framework")} />;
    if (isExample) {
      return (
        <GlassCard className="p-8 text-center text-sm text-muted-foreground">
          This example has no {label.toLowerCase()}.
        </GlassCard>
      );
    }
    return (
      <GlassCard className="p-6 sm:p-8">
        <div className="max-w-2xl">
          <h2 className="text-2xl font-semibold tracking-tight text-foreground">
            {kind === "framework"
              ? `No framework for ${detail.name} yet`
              : `${detail.name}'s resource plan is ready to start`}
          </h2>
          {replaced && (
            <p className="mt-3 rounded-lg bg-muted/60 px-3 py-2 text-sm text-foreground/85">
              The earlier {label.toLowerCase()} (Draft {latestDoc?.version}) was replaced when a
              newer framework was approved, so it needs to be written again.
            </p>
          )}
          <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
            {kind === "framework"
              ? `The AI adapts the ${BASE_ITEM_COUNT} conditions to ${detail.name} part by part: introduction, the 13 categories, then the closing sections. Each part is checked so no item is dropped.`
              : `The AI lists what the center needs for every item in the approved framework, part by part, and checks that none is left out.`}{" "}
            It takes a while, and you can leave this page while it runs.
          </p>
          <h3 className="mt-6 font-sans text-sm font-semibold text-foreground">
            What the AI receives
          </h3>
          <InputsList detail={detail} kind={kind} />
          <div className="mt-6 flex flex-col gap-2 sm:flex-row sm:items-center">
            <ModelSelect value={modelId} onChange={setModelId} disabled={generate.isPending} />
            <Button
              onClick={() => generate.mutate()}
              disabled={busy || generate.isPending}
              className="sm:px-5"
            >
              {generate.isPending && <Loader2 className="animate-spin" />}
              Generate {label.toLowerCase()}
            </Button>
          </div>
          {busy && (
            <p className="mt-2 text-xs text-muted-foreground">
              Another run for {detail.name} is going. You can start this one when it finishes.
            </p>
          )}
        </div>
      </GlassCard>
    );
  }

  const running = isDocRunning(latest.status);
  const shownDoc = doc ?? latest;
  // The draft on screen, once written: not while an older one loads or this one is being written.
  const wordDoc =
    (!viewingOld || older.data) && !isDocRunning(shownDoc.status) && documentText(shownDoc).trim()
      ? shownDoc
      : null;
  const missingTotal = latest.parts.reduce((sum, part) => sum + part.missing_ids.length, 0);
  const retryable = latest.status === "incomplete" || latest.status === "failed";
  const fromCorrection = latest.parent_document_id !== null;
  const approvalNote =
    latest.status === "incomplete" && missingTotal > 0
      ? "Approval opens once every item is present."
      : null;
  const reviewNote = fromCorrection
    ? retryable
      ? [approvalNote, CORRECTION_DRAFT_RETRY].filter(Boolean).join(" ")
      : null
    : approvalNote &&
      `${approvalNote} Retry missing parts, or name the missing items in a correction.`;
  const blockedReason = viewingOld
    ? "You're reading an older draft. Corrections go to the latest one."
    : busy
      ? "You can send it when the current run finishes."
      : latest.status === "failed"
        ? "This draft stopped before it finished. Retry it first."
        : null;
  // The approved framework unlocks the plan, even while a newer draft of it is reviewed.
  const calloutFramework =
    kind === "framework" && !isExample && !viewingOld && detail.resource_plan === null
      ? detail.approved_framework
      : null;

  return (
    <div className="space-y-4">
      <GlassCard className="p-4 sm:p-5">
        <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
          <div className="min-w-0 space-y-2.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-xl font-semibold tracking-tight text-foreground">
                {label}, Draft {shownDoc.version}
              </h2>
              <StatusPill tone={docStatusTone(shownDoc.status)}>
                {docStatusLabel(shownDoc.status)}
              </StatusPill>
            </div>
            <CompletenessChips doc={shownDoc} />
            <MetaLine doc={shownDoc} isExample={isExample} />
          </div>

          <div className="flex flex-wrap items-center gap-2 xl:justify-end">
            {versionList.length > 1 && (
              <Select
                value={viewingOld && selectedId ? selectedId : latest.id}
                onValueChange={(id) => setSelectedId(id === latest.id ? null : id)}
              >
                <SelectTrigger
                  aria-label="Draft to read"
                  className="h-8 w-auto gap-2 rounded-lg bg-card text-xs"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {versionList.map((version) => (
                    <SelectItem key={version.document_id} value={version.document_id}>
                      Draft {version.version}
                      {version.document_id === latest.id ? " (latest)" : ""}
                      <span className="ml-1.5 text-muted-foreground">
                        {docStatusLabel(version.status).toLowerCase()}
                      </span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
            {wordDoc && (
              <WordDownloadButton key={wordDoc.id} doc={wordDoc} addictionName={detail.name} />
            )}
            {viewingOld ? (
              <Button size="sm" variant="outline" onClick={() => setSelectedId(null)}>
                Back to the latest draft
              </Button>
            ) : (
              !isExample && (
                <>
                  <Button
                    size="sm"
                    variant="outline"
                    className="lg:hidden"
                    onClick={() =>
                      window.document
                        .getElementById("corrections")
                        ?.scrollIntoView({ behavior: "smooth", block: "start" })
                    }
                  >
                    <MessageSquareText />
                    Correct
                  </Button>
                  {retryable && !fromCorrection && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy || retry.isPending}
                      onClick={() => retry.mutate(latest.id)}
                    >
                      {retry.isPending ? <Loader2 className="animate-spin" /> : <RotateCcw />}
                      {latest.status === "incomplete" ? "Retry missing parts" : "Retry"}
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy || generate.isPending}
                    onClick={() => setGenerateOpen(true)}
                  >
                    <RefreshCw />
                    New draft
                  </Button>
                  {latest.status === "ready" && (
                    <Button
                      size="sm"
                      disabled={approve.isPending}
                      onClick={() => approve.mutate(latest.id)}
                    >
                      {approve.isPending ? <Loader2 className="animate-spin" /> : <Check />}
                      Approve {label.toLowerCase()}
                    </Button>
                  )}
                </>
              )
            )}
          </div>
        </div>
        {!viewingOld && reviewNote && (
          <p className="mt-3 text-xs leading-relaxed text-amber-800">{reviewNote}</p>
        )}
      </GlassCard>

      {viewingOld && (
        <p className="rounded-xl border border-border bg-muted/50 px-4 py-2.5 text-sm text-foreground/85">
          You're reading Draft {shownDoc.version}. It is kept for reference; corrections and
          approval apply to Draft {latest.version}.
        </p>
      )}

      {running && !viewingOld && (
        <div
          className="rounded-2xl border border-primary/25 bg-primary/[0.06] px-4 py-3.5"
          aria-live="polite"
        >
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-sm">
            <span className="flex items-center gap-2 font-medium text-primary">
              <Loader2 className="size-4 animate-spin" aria-hidden />
              {runningLabel(latest)}…
            </span>
            <span className="text-xs text-muted-foreground">
              You can leave this page; it keeps going.
            </span>
          </div>
          <ProgressBar
            value={runningPercent(latest)}
            label={runningLabel(latest)}
            className="mt-2.5"
          />
        </div>
      )}

      {latest.status === "failed" && !viewingOld && (
        <div className="rounded-2xl border border-rose-200 bg-rose-50/80 px-4 py-3.5 text-sm text-rose-900">
          <p className="font-semibold">This run stopped before it finished.</p>
          {latest.error && <p className="mt-1 text-rose-800">{latest.error}</p>}
          <p className="mt-1 text-rose-800/90">
            Parts already written are kept. Retry continues from where it stopped.
          </p>
        </div>
      )}

      {calloutFramework && (
        <div className="flex flex-col gap-3 rounded-2xl border border-emerald-200 bg-emerald-50/80 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-emerald-900">
            {calloutFramework.document_id === latest.id ? (
              <>
                <span className="font-semibold">Framework approved.</span> The resource plan is
                unlocked.
              </>
            ) : (
              <>
                <span className="font-semibold">Draft {calloutFramework.version} is approved,</span>{" "}
                so the resource plan is unlocked. It stays approved until you approve a newer draft.
              </>
            )}
          </p>
          <Button size="sm" onClick={() => onSwitchKind("resource_plan")}>
            Go to the resource plan
          </Button>
        </div>
      )}

      {isExample ? (
        <>
          <p className="flex items-start gap-2.5 rounded-xl border border-primary/20 bg-primary/[0.05] px-4 py-3 text-sm leading-relaxed text-foreground/85">
            <FlaskConical className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
            This is the fixed example. Every new run follows its structure, labels and level of
            detail. It is never regenerated or corrected.
          </p>
          <GlassCard className="px-4 py-6 sm:px-8 sm:py-8">
            <DocumentBody doc={shownDoc} />
          </GlassCard>
        </>
      ) : (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_20rem] xl:grid-cols-[minmax(0,1fr)_23rem]">
          <div className="min-w-0 space-y-4">
            {!viewingOld && <PartStatusList doc={latest} variant="compact" className="lg:hidden" />}
            <GlassCard className="px-4 py-6 sm:px-8 sm:py-8">
              {viewingOld && older.isPending ? (
                <div className="flex items-center gap-2 py-10 text-sm text-muted-foreground">
                  <Loader2 className="size-4 animate-spin" aria-hidden />
                  Loading the draft…
                </div>
              ) : viewingOld && older.isError ? (
                <div className="py-10 text-center">
                  <p className="text-sm text-rose-700">
                    {protocolErrorMessage(older.error, "This draft could not be loaded.")}
                  </p>
                  <Button className="mt-4" variant="outline" onClick={() => void older.refetch()}>
                    Try again
                  </Button>
                </div>
              ) : (
                <DocumentBody doc={shownDoc} />
              )}
            </GlassCard>
          </div>
          <aside className="min-w-0 space-y-4 lg:sticky lg:top-6 lg:max-h-[calc(100vh-3rem)] lg:self-start lg:overflow-y-auto lg:pb-1">
            {!viewingOld && <PartStatusList doc={latest} className="hidden lg:block" />}
            <CorrectionsPanel
              addictionId={detail.id}
              addictionName={detail.name}
              document={latest}
              corrections={corrections}
              versionByDocId={versionByDocId}
              blockedReason={blockedReason}
            />
          </aside>
        </div>
      )}

      <Modal
        open={generateOpen}
        onClose={() => !generate.isPending && setGenerateOpen(false)}
        title={`Write a new ${label.toLowerCase()} draft`}
        tone="dream"
        size="md"
      >
        <div className="space-y-4 text-sm leading-relaxed">
          <p className="text-foreground/90">
            The AI writes Draft {latest.version + 1} from scratch with the current Prompt{" "}
            {promptNumber(kind)}, the fixed documents, the alcohol example and your saved rules.
            Draft {latest.version} stays in the history.
          </p>
          {latest.status === "approved" && (
            <p className="text-muted-foreground">
              Draft {latest.version} stays approved until you approve the new one.
            </p>
          )}
          {kind === "framework" && detail.resource_plan && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-amber-900">
              Approving a new framework replaces the current resource plan, which then has to be
              written again.
            </p>
          )}
          <div className="space-y-1.5">
            <p className="font-medium text-foreground">Model</p>
            <ModelSelect
              value={modelId}
              onChange={setModelId}
              disabled={generate.isPending}
              className="w-full sm:w-full"
            />
          </div>
          <div className="flex flex-col-reverse gap-2 border-t border-border pt-4 sm:flex-row sm:justify-end">
            <Button
              variant="outline"
              onClick={() => setGenerateOpen(false)}
              disabled={generate.isPending}
            >
              Cancel
            </Button>
            <Button onClick={() => generate.mutate()} disabled={busy || generate.isPending}>
              {generate.isPending && <Loader2 className="animate-spin" />}
              Write Draft {latest.version + 1}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Workspace                                                           */
/* ------------------------------------------------------------------ */

function initialKind(detail: ProtocolAddictionDetail): ProtocolDocKind {
  if (detail.is_example) return "framework";
  // The plan is next once the latest framework is the approved one; a newer framework draft
  // (e.g. a correction of the approved one) is reviewed first.
  const frameworkSettled =
    detail.approved_framework !== null &&
    detail.framework?.document_id === detail.approved_framework.document_id;
  return frameworkSettled && detail.resource_plan?.status !== "approved"
    ? "resource_plan"
    : "framework";
}

export function DocumentWorkspace({ detail }: { detail: ProtocolAddictionDetail }) {
  const [kind, setKind] = useState<ProtocolDocKind>(() => initialKind(detail));
  const locked = planIsLocked(detail);
  const latest = detail.documents.find((doc) => doc.kind === kind) ?? null;

  return (
    <div className="space-y-5">
      <StageTabs detail={detail} kind={kind} locked={locked} onChange={setKind} />
      <div role="tabpanel">
        <KindPanel
          key={kind}
          detail={detail}
          kind={kind}
          latestDoc={latest}
          locked={kind === "resource_plan" && locked}
          onSwitchKind={setKind}
        />
      </div>
    </div>
  );
}
