import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { BookMarked, FileText, LayoutGrid, PenLine, Plus } from "lucide-react";
import { PageHeader, GlassCard } from "@/components/cinematic/PageChrome";
import {
  AddAddictionTile,
  AddictionCard,
  AddictionCardSkeleton,
} from "@/components/protocols/AddictionCard";
import { AddAddictionDialog } from "@/components/protocols/AddAddictionDialog";
import { FixedDocumentsPanel } from "@/components/protocols/FixedDocumentsPanel";
import { PromptsPanel } from "@/components/protocols/PromptsPanel";
import { RulesPanel } from "@/components/protocols/RulesPanel";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { protocolErrorMessage, useAddictions, useRules } from "@/lib/protocols/queries";
import { addictionOverall } from "@/lib/protocols/status";
import type { ProtocolAddictionSummary } from "@/lib/protocols/types";

const SECTIONS = ["addictions", "documents", "prompts", "rules"] as const;
type Section = (typeof SECTIONS)[number];

function isSection(value: unknown): value is Section {
  return typeof value === "string" && (SECTIONS as readonly string[]).includes(value);
}

export const Route = createFileRoute("/protocol-builder/")({
  head: () => ({ meta: [{ title: "Protocol Builder — MultiAI" }] }),
  validateSearch: (search: Record<string, unknown>): { section?: Section } =>
    isSection(search.section) && search.section !== "addictions" ? { section: search.section } : {},
  component: ProtocolBuilderPage,
});

function progressSentence(addictions: ProtocolAddictionSummary[]): string {
  let done = 0;
  let writing = 0;
  let review = 0;
  let failed = 0;
  for (const addiction of addictions) {
    const tone = addictionOverall(addiction).tone;
    if (tone === "done") done += 1;
    else if (tone === "running") writing += 1;
    else if (tone === "review") review += 1;
    else if (tone === "failed") failed += 1;
  }
  const parts = [
    done > 0 ? `${done} done` : null,
    writing > 0 ? `${writing} being written` : null,
    review > 0 ? `${review} waiting for your review` : null,
    failed > 0 ? `${failed} failed` : null,
  ].filter(Boolean);
  return parts.length > 0 ? `${parts.join(", ")}.` : "Nothing started yet.";
}

function AddictionsSection({ onAdd }: { onAdd: () => void }) {
  const addictions = useAddictions();

  if (!addictions.data && !addictions.isError) {
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" aria-busy="true">
        <AddictionCardSkeleton />
        <AddictionCardSkeleton />
        <AddictionCardSkeleton />
      </div>
    );
  }

  if (!addictions.data) {
    return (
      <GlassCard className="p-6">
        <p className="font-semibold text-foreground">The addictions didn't load</p>
        <p className="mt-1 text-sm text-rose-700">
          {protocolErrorMessage(addictions.error, "The server didn't answer.")}
        </p>
        <Button className="mt-4" variant="outline" onClick={() => void addictions.refetch()}>
          Try again
        </Button>
      </GlassCard>
    );
  }

  const list = addictions.data;
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground" aria-live="polite">
        {progressSentence(list)}
      </p>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {list.map((addiction) => (
          <AddictionCard key={addiction.id} addiction={addiction} />
        ))}
        <AddAddictionTile onClick={onAdd} />
      </div>
    </div>
  );
}

const TRIGGER_CLASS =
  "gap-2 rounded-lg px-3.5 py-2 text-sm text-muted-foreground data-[state=active]:bg-accent data-[state=active]:text-foreground data-[state=active]:shadow-none";

function ProtocolBuilderPage() {
  const { section = "addictions" } = Route.useSearch();
  const navigate = useNavigate({ from: Route.fullPath });
  const [adding, setAdding] = useState(false);
  const rules = useRules();
  const addictions = useAddictions();

  function selectSection(value: string) {
    if (!isSection(value)) return;
    void navigate({
      search: value === "addictions" ? {} : { section: value },
      replace: true,
    });
  }

  return (
    <div className="mx-auto w-full max-w-7xl px-4 py-8 md:px-8">
      <PageHeader
        title="Protocol Builder"
        description="Write a treatment framework, then a resource plan, for each addiction you study. Alcohol is the worked example every run follows."
        action={
          <Button size="lg" className="rounded-xl px-5" onClick={() => setAdding(true)}>
            <Plus />
            Add addiction
          </Button>
        }
      />

      <Tabs value={section} onValueChange={selectSection} className="mt-8">
        <div className="-mx-4 overflow-x-auto px-4 pb-1 md:mx-0 md:px-0">
          <TabsList className="h-auto gap-1 rounded-xl border border-border/80 bg-card/85 p-1 shadow-sm">
            <TabsTrigger value="addictions" className={TRIGGER_CLASS}>
              <LayoutGrid className="size-4" aria-hidden />
              Addictions
              {addictions.data && (
                <span className="text-xs tabular-nums text-muted-foreground">
                  {addictions.data.length}
                </span>
              )}
            </TabsTrigger>
            <TabsTrigger value="documents" className={TRIGGER_CLASS}>
              <FileText className="size-4" aria-hidden />
              Fixed documents
            </TabsTrigger>
            <TabsTrigger value="prompts" className={TRIGGER_CLASS}>
              <PenLine className="size-4" aria-hidden />
              Prompts
            </TabsTrigger>
            <TabsTrigger value="rules" className={TRIGGER_CLASS}>
              <BookMarked className="size-4" aria-hidden />
              Rules learned
              {rules.data && (
                <span className="text-xs tabular-nums text-muted-foreground">
                  {rules.data.length}
                </span>
              )}
            </TabsTrigger>
          </TabsList>
        </div>

        <TabsContent value="addictions" className="mt-6">
          <AddictionsSection onAdd={() => setAdding(true)} />
        </TabsContent>
        <TabsContent value="documents" className="mt-6">
          <FixedDocumentsPanel />
        </TabsContent>
        <TabsContent value="prompts" className="mt-6">
          <PromptsPanel />
        </TabsContent>
        <TabsContent value="rules" className="mt-6">
          <RulesPanel />
        </TabsContent>
      </Tabs>

      <AddAddictionDialog open={adding} onClose={() => setAdding(false)} />
    </div>
  );
}
