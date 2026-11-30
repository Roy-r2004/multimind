import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BookMarked, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { decideRule } from "@/lib/protocols/api";
import { protocolErrorMessage, protocolKeys, useProtocolSession } from "@/lib/protocols/queries";
import type { ProtocolCorrection } from "@/lib/protocols/types";

type Decision = "global" | "addiction" | "dismissed";

/** Shown under an applied correction until Chafic decides whether it becomes a rule. */
export function RuleDecisionCard({
  correction,
  addictionId,
  addictionName,
}: {
  correction: ProtocolCorrection;
  addictionId: string;
  addictionName: string;
}) {
  const queryClient = useQueryClient();
  const { scope, requireAuth } = useProtocolSession();
  const [text, setText] = useState(correction.rule_suggestion ?? "");
  const trimmed = text.trim();

  const decide = useMutation({
    mutationFn: (decision: Decision) =>
      decideRule(requireAuth(), correction.id, {
        decision,
        ...(decision === "dismissed" ? {} : { text: trimmed }),
      }),
    onSuccess: async (_rule, decision) => {
      toast.success(
        decision === "global"
          ? "Rule saved for all addictions"
          : decision === "addiction"
            ? `Rule saved for ${addictionName} only`
            : "Not saved as a rule",
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: protocolKeys.addiction(scope, addictionId) }),
        queryClient.invalidateQueries({ queryKey: protocolKeys.rules(scope) }),
      ]);
    },
    onError: (err) => toast.error(protocolErrorMessage(err, "The rule could not be saved.")),
  });

  const pending = decide.isPending ? decide.variables : null;

  return (
    <div className="mt-3 rounded-xl border border-primary/20 bg-primary/[0.045] p-3.5">
      <p className="flex items-center gap-2 text-sm font-semibold text-foreground">
        <BookMarked className="size-4 text-primary" aria-hidden />
        Save this as a rule?
      </p>
      <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
        A saved rule is added to every later run. Edit the wording first if you like.
      </p>
      <Textarea
        value={text}
        onChange={(event) => setText(event.target.value)}
        rows={3}
        placeholder="Write the rule in your own words"
        aria-label="Rule text"
        className="mt-2.5 rounded-lg bg-card text-sm leading-relaxed"
      />
      <div className="mt-2.5 flex flex-wrap gap-2">
        <Button
          size="sm"
          disabled={!trimmed || decide.isPending}
          onClick={() => decide.mutate("global")}
        >
          {pending === "global" && <Loader2 className="animate-spin" />}
          For all addictions
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={!trimmed || decide.isPending}
          onClick={() => decide.mutate("addiction")}
        >
          {pending === "addiction" && <Loader2 className="animate-spin" />}
          Only {addictionName}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={decide.isPending}
          onClick={() => decide.mutate("dismissed")}
        >
          {pending === "dismissed" && <Loader2 className="animate-spin" />}
          Don't save
        </Button>
      </div>
    </div>
  );
}
