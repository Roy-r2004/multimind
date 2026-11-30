import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Keyboard, Loader2, Mic, Send, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { VoiceRecorderButton } from "@/components/chat/VoiceRecorderButton";
import { RuleDecisionCard } from "@/components/protocols/RuleDecisionCard";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { ApiTranscriptionResponse } from "@/lib/api/types";
import { useAuth } from "@/lib/auth";
import { createCorrection } from "@/lib/protocols/api";
import {
  isConflict,
  protocolErrorMessage,
  protocolKeys,
  useProtocolSession,
} from "@/lib/protocols/queries";
import { formatDateTime } from "@/lib/protocols/status";
import type { ProtocolCorrection, ProtocolDocument } from "@/lib/protocols/types";
import { cn } from "@/lib/utils";

function CorrectionStatus({
  correction,
  versionByDocId,
}: {
  correction: ProtocolCorrection;
  versionByDocId: Map<string, number>;
}) {
  switch (correction.status) {
    case "queued":
      return (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
          Waiting to start
        </p>
      );
    case "applying":
      return (
        <p className="flex items-center gap-1.5 text-xs text-primary">
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
          Revising the parts it affects…
        </p>
      );
    case "applied": {
      const version = correction.result_document_id
        ? versionByDocId.get(correction.result_document_id)
        : undefined;
      return (
        <p className="flex items-center gap-1.5 text-xs text-emerald-700">
          <CheckCircle2 className="size-3.5" aria-hidden />
          {version ? `Applied in Draft ${version}` : "Applied"}
        </p>
      );
    }
    case "failed":
      return (
        <p className="flex items-start gap-1.5 text-xs leading-snug text-rose-700">
          <TriangleAlert className="mt-px size-3.5 shrink-0" aria-hidden />
          <span>
            Not applied{correction.error ? `: ${correction.error}` : "."} The draft is unchanged;
            send the correction again to retry.
          </span>
        </p>
      );
  }
}

function decisionNote(correction: ProtocolCorrection, addictionName: string): string | null {
  switch (correction.rule_decision) {
    case "global":
      return "Saved as a rule for all addictions";
    case "addiction":
      return `Saved as a rule for ${addictionName} only`;
    case "dismissed":
      return "Not saved as a rule";
    default:
      return null;
  }
}

function CorrectionItem({
  correction,
  addictionId,
  addictionName,
  versionByDocId,
}: {
  correction: ProtocolCorrection;
  addictionId: string;
  addictionName: string;
  versionByDocId: Map<string, number>;
}) {
  const SourceIcon = correction.source === "voice" ? Mic : Keyboard;
  const note = correction.status === "applied" ? decisionNote(correction, addictionName) : null;
  const askRule = correction.status === "applied" && correction.rule_decision === "pending";

  return (
    <li className="rounded-xl border border-border/80 bg-card p-3.5">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <span
          className={cn(
            "grid size-6 place-items-center rounded-full",
            correction.source === "voice" ? "bg-primary/10 text-primary" : "bg-muted",
          )}
          title={correction.source === "voice" ? "Voice note" : "Typed"}
        >
          <SourceIcon className="size-3.5" aria-hidden />
        </span>
        <span className="truncate">
          {correction.created_by_name ?? "You"}, {formatDateTime(correction.created_at)}
        </span>
      </div>
      <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-foreground">
        {correction.text}
      </p>
      <div className="mt-2">
        <CorrectionStatus correction={correction} versionByDocId={versionByDocId} />
      </div>
      {note && <p className="mt-1.5 text-xs text-muted-foreground">{note}</p>}
      {askRule && (
        <RuleDecisionCard
          correction={correction}
          addictionId={addictionId}
          addictionName={addictionName}
        />
      )}
    </li>
  );
}

export function CorrectionsPanel({
  addictionId,
  addictionName,
  document,
  corrections,
  versionByDocId,
  blockedReason,
  className,
}: {
  addictionId: string;
  addictionName: string;
  /** The latest draft — the only one a correction can be sent to. */
  document: ProtocolDocument;
  corrections: ProtocolCorrection[];
  versionByDocId: Map<string, number>;
  /** Why sending is not possible right now, or null when it is. */
  blockedReason: string | null;
  className?: string;
}) {
  const queryClient = useQueryClient();
  const { authHeaders } = useAuth();
  const { scope, requireAuth } = useProtocolSession();
  const [text, setText] = useState("");
  const [usedVoice, setUsedVoice] = useState(false);
  const [recording, setRecording] = useState(false);
  const trimmed = text.trim();

  const send = useMutation({
    mutationFn: () =>
      createCorrection(requireAuth(), document.id, {
        text: trimmed,
        source: usedVoice ? "voice" : "text",
      }),
    onSuccess: async () => {
      setText("");
      setUsedVoice(false);
      await queryClient.invalidateQueries({
        queryKey: protocolKeys.addiction(scope, addictionId),
      });
    },
    onError: (err) => {
      if (isConflict(err)) {
        toast.error(
          "This draft is busy or has a newer version. Wait for the current run, then try again.",
        );
        return;
      }
      toast.error(protocolErrorMessage(err, "The correction could not be sent."));
    },
  });

  function onTranscript(result: ApiTranscriptionResponse) {
    const spoken = result.text.trim();
    if (!spoken) {
      toast.message("No speech was recognised in that recording.");
      return;
    }
    setText((current) => (current.trim() ? `${current.trimEnd()}\n${spoken}` : spoken));
    setUsedVoice(true);
  }

  const canSend = Boolean(trimmed) && !blockedReason && !send.isPending && !recording;

  function submit() {
    if (canSend) send.mutate();
  }

  return (
    <section
      id="corrections"
      aria-label="Corrections"
      className={cn(
        "scroll-mt-6 rounded-2xl border border-border/90 bg-card/95 p-4 shadow-[0_8px_28px_oklch(0.45_0.04_240/0.06)]",
        className,
      )}
    >
      <h3 className="font-sans text-sm font-semibold text-foreground">Corrections</h3>
      <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
        Say what to change. The AI revises only the parts it affects and makes a new draft.
      </p>

      {corrections.length > 0 && (
        <ol className="mt-3 space-y-2.5">
          {corrections.map((correction) => (
            <CorrectionItem
              key={correction.id}
              correction={correction}
              addictionId={addictionId}
              addictionName={addictionName}
              versionByDocId={versionByDocId}
            />
          ))}
        </ol>
      )}

      <div className="mt-3 rounded-xl border border-border bg-background/70 p-2 focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-primary/15">
        <Textarea
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            if (!event.target.value.trim()) setUsedVoice(false);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
              event.preventDefault();
              submit();
            }
          }}
          rows={3}
          placeholder="Type a correction, or record a voice note…"
          aria-label="Correction"
          className="min-h-[4.5rem] resize-y border-0 bg-transparent px-2 py-1.5 shadow-none focus-visible:ring-0"
        />
        <div className="flex items-center justify-between gap-2">
          <VoiceRecorderButton
            auth={authHeaders()}
            disabled={send.isPending}
            onTranscript={onTranscript}
            onRecordingStateChange={setRecording}
          />
          <Button size="sm" onClick={submit} disabled={!canSend} className="shrink-0">
            {send.isPending ? <Loader2 className="animate-spin" /> : <Send />}
            Send
          </Button>
        </div>
      </div>
      {blockedReason ? (
        <p className="mt-2 text-xs leading-relaxed text-muted-foreground">{blockedReason}</p>
      ) : document.status === "approved" ? (
        <p className="mt-2 text-xs leading-relaxed text-muted-foreground">
          This draft is approved. A correction makes a new draft that needs your approval again.
        </p>
      ) : usedVoice ? (
        <p className="mt-2 text-xs text-muted-foreground">
          Check the transcript before sending; edit it if a word is wrong.
        </p>
      ) : null}
    </section>
  );
}
