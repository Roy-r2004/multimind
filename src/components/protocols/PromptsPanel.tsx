import { Fragment, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { History, Loader2, Pencil, Sparkles, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { PromptBuilderModal } from "@/components/chat/PromptBuilderModal";
import { GlassCard } from "@/components/cinematic/PageChrome";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { updatePrompt } from "@/lib/protocols/api";
import {
  protocolErrorMessage,
  protocolKeys,
  usePromptVersions,
  usePrompts,
  useProtocolSession,
} from "@/lib/protocols/queries";
import {
  ADDICTION_PLACEHOLDER,
  formatShortDate,
  kindLabel,
  promptNumber,
} from "@/lib/protocols/status";
import type { ProtocolDocKind, ProtocolPrompt } from "@/lib/protocols/types";
import { useChatStore } from "@/lib/store";
import { cn } from "@/lib/utils";

const PLACEHOLDER_PATTERN = /(\{\{\s*addiction\s*\}\})/gi;
const HAS_PLACEHOLDER = /\{\{\s*addiction\s*\}\}/i;

export function PlaceholderChip({ children = ADDICTION_PLACEHOLDER }: { children?: string }) {
  return (
    <mark className="rounded-md bg-primary/12 px-1 py-px font-mono text-[0.92em] font-medium text-primary">
      {children}
    </mark>
  );
}

function HighlightedPrompt({ text }: { text: string }) {
  const pieces = text.split(PLACEHOLDER_PATTERN);
  return (
    <>
      {pieces.map((piece, index) =>
        index % 2 === 1 ? (
          <PlaceholderChip key={index}>{piece}</PlaceholderChip>
        ) : (
          <Fragment key={index}>{piece}</Fragment>
        ),
      )}
    </>
  );
}

function promptTitle(kind: ProtocolDocKind) {
  return `Prompt ${promptNumber(kind)}: ${kindLabel(kind)}`;
}

function versionLine(prompt: ProtocolPrompt) {
  const when = formatShortDate(prompt.created_at);
  const who = prompt.created_by_name ? ` by ${prompt.created_by_name}` : "";
  return prompt.version > 1
    ? `Version ${prompt.version}, edited ${when}${who}`
    : `Version 1, added ${when}`;
}

function PromptText({ text }: { text: string }) {
  const [expanded, setExpanded] = useState(false);
  const long = text.length > 1400 || text.split("\n").length > 18;
  return (
    <div>
      <div
        className={cn(
          "relative rounded-xl border border-border/80 bg-muted/35 px-4 py-3.5",
          long && !expanded && "max-h-[22rem] overflow-hidden",
        )}
      >
        <p className="whitespace-pre-wrap text-[13.5px] leading-[1.7] text-foreground/90">
          <HighlightedPrompt text={text} />
        </p>
        {long && !expanded && (
          <div
            aria-hidden
            className="pointer-events-none absolute inset-x-0 bottom-0 h-24 rounded-b-xl bg-gradient-to-t from-[oklch(0.975_0.01_235)] to-transparent"
          />
        )}
      </div>
      {long && (
        <button
          type="button"
          onClick={() => setExpanded((value) => !value)}
          className="mt-2 text-sm font-medium text-primary hover:underline"
          aria-expanded={expanded}
        >
          {expanded ? "Show less" : "Show the full prompt"}
        </button>
      )}
    </div>
  );
}

function PromptHistoryModal({
  kind,
  current,
  open,
  onClose,
  onRestore,
  restoring,
}: {
  kind: ProtocolDocKind;
  current: ProtocolPrompt;
  open: boolean;
  onClose: () => void;
  onRestore: (text: string) => void;
  restoring: boolean;
}) {
  const versions = usePromptVersions(kind, open);
  const [selected, setSelected] = useState<number | null>(null);
  const list = versions.data ?? [];
  const shown = list.find((v) => v.version === selected) ?? list[0];

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`${promptTitle(kind)}: history`}
      size="xl"
      tone="dream"
      className="max-h-[92vh]"
      bodyClassName="max-h-[calc(92vh-3.5rem)]"
    >
      {versions.isPending ? (
        <div className="flex items-center gap-2 py-10 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" /> Loading versions…
        </div>
      ) : versions.isError ? (
        <p className="py-6 text-sm text-rose-700">
          {protocolErrorMessage(versions.error, "The history could not be loaded.")}
        </p>
      ) : (
        <div className="grid gap-5 md:grid-cols-[12rem_minmax(0,1fr)]">
          <ul className="flex gap-2 overflow-x-auto pb-1 md:flex-col md:overflow-visible md:pb-0">
            {list.map((version) => {
              const active = shown?.version === version.version;
              return (
                <li key={version.version} className="shrink-0">
                  <button
                    type="button"
                    onClick={() => setSelected(version.version)}
                    className={cn(
                      "w-full rounded-lg border px-3 py-2 text-left text-sm transition",
                      active
                        ? "border-primary/30 bg-primary/8 text-foreground"
                        : "border-transparent text-muted-foreground hover:bg-accent",
                    )}
                  >
                    <span className="font-medium text-foreground">Version {version.version}</span>
                    {version.version === current.version && (
                      <span className="ml-1.5 text-xs text-primary">in use</span>
                    )}
                    <span className="block text-xs text-muted-foreground">
                      {formatShortDate(version.created_at)}
                      {version.created_by_name ? `, ${version.created_by_name}` : ""}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          {shown && (
            <div className="min-w-0">
              <PromptText key={shown.version} text={shown.text} />
              {shown.version !== current.version && (
                <div className="mt-4 flex flex-wrap items-center gap-3">
                  <Button onClick={() => onRestore(shown.text)} disabled={restoring}>
                    {restoring && <Loader2 className="animate-spin" />}
                    Use version {shown.version} again
                  </Button>
                  <p className="text-xs text-muted-foreground">
                    Saves it as a new version. Earlier versions stay here.
                  </p>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}

function PromptCard({ prompt }: { prompt: ProtocolPrompt }) {
  const kind = prompt.kind;
  const queryClient = useQueryClient();
  const { scope, requireAuth } = useProtocolSession();
  const { modelSets, activeModelSetId } = useChatStore();
  const modelSetId = activeModelSetId || modelSets[0]?.id || "";
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(prompt.text);
  const [builderOpen, setBuilderOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);

  const save = useMutation({
    mutationFn: (text: string) => updatePrompt(requireAuth(), kind, text),
    onSuccess: async (saved) => {
      setEditing(false);
      setHistoryOpen(false);
      toast.success(`${promptTitle(kind)} saved as version ${saved.version}`);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: protocolKeys.prompts(scope) }),
        queryClient.invalidateQueries({ queryKey: protocolKeys.promptVersions(scope, kind) }),
      ]);
    },
    onError: (err) => toast.error(protocolErrorMessage(err, "The prompt could not be saved.")),
  });

  function saveText(text: string) {
    const next = text.trim();
    if (!next) {
      toast.error("A prompt can't be empty.");
      return;
    }
    if (next === prompt.text.trim()) {
      setEditing(false);
      return;
    }
    save.mutate(next);
  }

  const draftMissingPlaceholder = editing && draft.trim() !== "" && !HAS_PLACEHOLDER.test(draft);

  return (
    <GlassCard className="p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold tracking-tight text-foreground">
            {promptTitle(kind)}
          </h3>
          <p className="mt-0.5 text-xs text-muted-foreground">{versionLine(prompt)}</p>
        </div>
        {!editing && (
          <div className="flex flex-wrap gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setDraft(prompt.text);
                setEditing(true);
              }}
            >
              <Pencil />
              Edit
            </Button>
            <Button
              size="sm"
              onClick={() => setBuilderOpen(true)}
              disabled={!modelSetId || save.isPending}
              title={modelSetId ? undefined : "Create a model set first to use Prompt Builder."}
            >
              <Sparkles />
              Prompt Builder
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setHistoryOpen(true)}>
              <History />
              History
            </Button>
          </div>
        )}
      </div>

      <div className="mt-4">
        {editing ? (
          <div className="space-y-3">
            <Textarea
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              rows={18}
              className="min-h-[18rem] rounded-xl bg-card text-[13.5px] leading-[1.7]"
              aria-label={`${promptTitle(kind)} text`}
            />
            {draftMissingPlaceholder && (
              <p className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">
                <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>
                  This prompt no longer contains <PlaceholderChip />, so runs won't name the
                  addiction they are writing about.
                </span>
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Button onClick={() => saveText(draft)} disabled={save.isPending || !draft.trim()}>
                {save.isPending && <Loader2 className="animate-spin" />}
                Save as version {prompt.version + 1}
              </Button>
              <Button variant="ghost" onClick={() => setEditing(false)} disabled={save.isPending}>
                Cancel
              </Button>
              <p className="text-xs text-muted-foreground">
                Runs already going keep the version they started with.
              </p>
            </div>
          </div>
        ) : (
          <PromptText key={prompt.version} text={prompt.text} />
        )}
      </div>

      {modelSetId && (
        <PromptBuilderModal
          open={builderOpen}
          onClose={() => setBuilderOpen(false)}
          onUse={(text) => saveText(text)}
          modelSetId={modelSetId}
          sessionIdentity={`protocol-prompt-${kind}`}
          initialComposerText={editing ? draft : prompt.text}
          getComposerText={() => (editing ? draft : prompt.text)}
        />
      )}
      <PromptHistoryModal
        kind={kind}
        current={prompt}
        open={historyOpen}
        onClose={() => setHistoryOpen(false)}
        onRestore={(text) => saveText(text)}
        restoring={save.isPending}
      />
    </GlassCard>
  );
}

export function PromptsPanel() {
  const prompts = usePrompts();

  return (
    <div className="space-y-5">
      <p className="max-w-3xl text-sm leading-relaxed text-muted-foreground">
        Both prompts are shared by every addiction. <PlaceholderChip /> is replaced by the
        addiction's name when a run starts.
      </p>
      {prompts.data ? (
        <>
          <PromptCard key="framework" prompt={prompts.data.framework} />
          <PromptCard key="resource_plan" prompt={prompts.data.resource_plan} />
        </>
      ) : !prompts.isError ? (
        [0, 1].map((i) => (
          <GlassCard key={i} className="space-y-3 p-6">
            <div className="skeleton-shimmer h-5 w-48 rounded" />
            <div className="skeleton-shimmer h-3 w-32 rounded" />
            <div className="skeleton-shimmer h-40 w-full rounded-xl" />
          </GlassCard>
        ))
      ) : (
        <GlassCard className="p-6">
          <p className="text-sm text-rose-700">
            {protocolErrorMessage(prompts.error, "The prompts could not be loaded.")}
          </p>
          <Button className="mt-4" variant="outline" onClick={() => void prompts.refetch()}>
            Try again
          </Button>
        </GlassCard>
      )}
    </div>
  );
}
