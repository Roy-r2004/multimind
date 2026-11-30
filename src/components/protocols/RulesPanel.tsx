import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BookMarked, Loader2, Pencil, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { GlassCard } from "@/components/cinematic/PageChrome";
import { ConfirmDialog } from "@/components/protocols/ProtocolUi";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { deleteRule, updateRule } from "@/lib/protocols/api";
import {
  protocolErrorMessage,
  protocolKeys,
  useProtocolSession,
  useRules,
} from "@/lib/protocols/queries";
import { formatShortDate } from "@/lib/protocols/status";
import type { ProtocolRule } from "@/lib/protocols/types";
import { cn } from "@/lib/utils";

function scopeLabel(rule: ProtocolRule) {
  if (rule.scope === "global") return "All addictions";
  return rule.addiction_name ? `Only ${rule.addiction_name}` : "One addiction";
}

function RuleItem({ rule, index }: { rule: ProtocolRule; index: number }) {
  const queryClient = useQueryClient();
  const { scope, requireAuth } = useProtocolSession();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(rule.text);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const invalidate = () => queryClient.invalidateQueries({ queryKey: protocolKeys.rules(scope) });

  const update = useMutation({
    mutationFn: (data: { text?: string; is_active?: boolean }) =>
      updateRule(requireAuth(), rule.id, data),
    onSuccess: async (_saved, variables) => {
      if (variables.text !== undefined) {
        setEditing(false);
        toast.success("Rule updated");
      }
      await invalidate();
    },
    onError: (err) => toast.error(protocolErrorMessage(err, "The rule could not be updated.")),
  });

  const remove = useMutation({
    mutationFn: () => deleteRule(requireAuth(), rule.id),
    onSuccess: async () => {
      toast.success("Rule deleted");
      await invalidate();
    },
    onError: (err) => toast.error(protocolErrorMessage(err, "The rule could not be deleted.")),
  });

  const source = [
    rule.created_by_name,
    formatShortDate(rule.created_at),
    rule.scope === "global" && rule.addiction_name ? `from ${rule.addiction_name}` : null,
  ]
    .filter(Boolean)
    .join(", ");

  return (
    <li className={cn("px-5 py-4 sm:px-6", !rule.is_active && "bg-muted/30")}>
      <div className="flex gap-4">
        <span className="mt-0.5 w-6 shrink-0 text-sm font-semibold text-muted-foreground tabular-nums">
          {index + 1}
        </span>
        <div className="min-w-0 flex-1">
          {editing ? (
            <div className="space-y-2.5">
              <Textarea
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                rows={3}
                className="rounded-lg bg-card"
                aria-label="Rule text"
                autoFocus
              />
              <div className="flex gap-2">
                <Button
                  size="sm"
                  disabled={!draft.trim() || update.isPending}
                  onClick={() => update.mutate({ text: draft.trim() })}
                >
                  {update.isPending && <Loader2 className="animate-spin" />}
                  Save rule
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setDraft(rule.text);
                    setEditing(false);
                  }}
                >
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            <p
              className={cn(
                "text-[0.9375rem] leading-relaxed text-foreground",
                !rule.is_active && "text-muted-foreground",
              )}
            >
              {rule.text}
            </p>
          )}
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <span
              className={cn(
                "rounded-full border px-2 py-0.5 text-xs font-medium",
                rule.scope === "global"
                  ? "border-primary/25 bg-primary/8 text-primary"
                  : "border-border bg-muted/60 text-foreground/80",
              )}
            >
              {scopeLabel(rule)}
            </span>
            {source && <span className="text-xs text-muted-foreground">{source}</span>}
          </div>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-2 sm:flex-row sm:items-start sm:gap-1">
          <label className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs text-muted-foreground">
            <Switch
              checked={rule.is_active}
              disabled={update.isPending}
              onCheckedChange={(checked) => update.mutate({ is_active: checked })}
              aria-label={rule.is_active ? "Stop applying this rule" : "Apply this rule again"}
            />
            <span className="hidden sm:inline">{rule.is_active ? "In use" : "Paused"}</span>
          </label>
          <div className="flex">
            <Button
              variant="ghost"
              size="icon"
              className="size-8"
              aria-label="Edit rule"
              onClick={() => {
                setDraft(rule.text);
                setEditing(true);
              }}
            >
              <Pencil />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="size-8 hover:text-rose-700"
              aria-label="Delete rule"
              disabled={remove.isPending}
              onClick={() => setConfirmDelete(true)}
            >
              <Trash2 />
            </Button>
          </div>
        </div>
      </div>
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title="Delete this rule?"
        description="Later runs stop using it. Documents already written are not changed."
        confirmLabel="Delete rule"
        destructive
        onConfirm={() => remove.mutate()}
      />
    </li>
  );
}

export function RulesPanel() {
  const rules = useRules();

  if (!rules.data && !rules.isError) {
    return (
      <GlassCard className="divide-y divide-border/80">
        {[0, 1].map((i) => (
          <div key={i} className="space-y-2 px-6 py-5">
            <div className="skeleton-shimmer h-4 w-3/4 rounded" />
            <div className="skeleton-shimmer h-3 w-40 rounded" />
          </div>
        ))}
      </GlassCard>
    );
  }

  if (!rules.data) {
    return (
      <GlassCard className="p-6">
        <p className="text-sm text-rose-700">
          {protocolErrorMessage(rules.error, "The rules could not be loaded.")}
        </p>
        <Button className="mt-4" variant="outline" onClick={() => void rules.refetch()}>
          Try again
        </Button>
      </GlassCard>
    );
  }

  const list = rules.data;

  return (
    <div className="space-y-5">
      <p className="max-w-3xl text-sm leading-relaxed text-muted-foreground">
        Rules come from your corrections. Each one is added to every later run it applies to; pause
        a rule to stop using it without losing it.
      </p>
      {list.length === 0 ? (
        <GlassCard className="flex flex-col items-center px-6 py-12 text-center">
          <span className="grid size-12 place-items-center rounded-full bg-primary/10 text-primary">
            <BookMarked className="size-5" aria-hidden />
          </span>
          <p className="mt-4 text-lg font-semibold text-foreground">No rules yet</p>
          <p className="mt-1.5 max-w-md text-sm leading-relaxed text-muted-foreground">
            When you correct a draft, the AI suggests a rule in plain words. The ones you save
            appear here, with where they came from.
          </p>
        </GlassCard>
      ) : (
        <GlassCard>
          <ol className="divide-y divide-border/80">
            {list.map((rule, index) => (
              <RuleItem key={rule.id} rule={rule} index={index} />
            ))}
          </ol>
        </GlassCard>
      )}
    </div>
  );
}
