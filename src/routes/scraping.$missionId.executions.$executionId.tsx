import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Modal } from "@/components/Modal";
import {
  DreamHeader,
  DreamPageShell,
  DreamPanel,
  dreamMutedClass,
} from "@/components/scraping/DreamPageShell";
import { FacilityDossier } from "@/components/scraping/FacilityDossier";
import { FacilityRoster } from "@/components/scraping/FacilityRoster";
import { LiveSiteActivity } from "@/components/scraping/LiveSiteActivity";
import { StageFlight, buildFlightStages } from "@/components/scraping/StageFlight";
import { ResultsExplosion, type ExplosionMode } from "@/components/scraping/ResultsExplosion";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import {
  cancelScrapingExecution,
  deleteScrapingExecution,
  downloadScrapingExecutionWorkbook,
  getScrapingExecution,
  getScrapingExecutionFacility,
  listScrapingExecutionFacilities,
  listScrapingExecutionCoverage,
  listScrapingExecutionEvents,
  listScrapingSourceCandidates,
  listScrapingSourceDiscoveryQueries,
  listScrapingSourceDocuments,
  listScrapingSourceRetrievalAttempts,
  listScrapingExecutionTasks,
  scrapingExecutionStreamUrl,
} from "@/lib/scraping/api";
import type {
  ScrapingCoverageCell,
  ScrapingEvent,
  ScrapingExecutionDetail,
  ScrapingFacilityDetail,
  ScrapingFacilitySummary,
  ScrapingTask,
  SourceCandidate,
  SourceDiscoveryQuery,
  SourceDocument,
  SourceRetrievalAttempt,
} from "@/lib/scraping/types";

export const Route = createFileRoute("/scraping/$missionId/executions/$executionId")({
  head: () => ({ meta: [{ title: "Real Source Discovery Campaign - MultiAI" }] }),
  component: ScrapingExecutionPage,
});

const TERMINAL_EXECUTION_STATUSES = ["completed", "failed", "cancelled"];
const TERMINAL_EVENT_TYPES = ["execution_completed", "execution_failed", "execution_cancelled"];
/** A refresh refetches nine endpoints, so keep bursts of events from stacking them up. */
const REFRESH_DEBOUNCE_MS = 3000;
/** Long censuses emit thousands of events; rendering them all is what stalls the page. */
const MAX_RETAINED_EVENTS = 1000;

function ScrapingExecutionPage() {
  const { missionId, executionId } = Route.useParams();
  const { authHeaders } = useAuth();
  const navigate = useNavigate();
  const [detail, setDetail] = useState<ScrapingExecutionDetail | null>(null);
  const [tasks, setTasks] = useState<ScrapingTask[]>([]);
  const [coverage, setCoverage] = useState<ScrapingCoverageCell[]>([]);
  const [events, setEvents] = useState<ScrapingEvent[]>([]);
  const [facilities, setFacilities] = useState<ScrapingFacilitySummary[]>([]);
  const [selectedFacilityId, setSelectedFacilityId] = useState<string | null>(null);
  const [facilityDetail, setFacilityDetail] = useState<ScrapingFacilityDetail | null>(null);
  const [facilityDetailLoading, setFacilityDetailLoading] = useState(false);
  const [facilityDetailError, setFacilityDetailError] = useState<string | null>(null);
  const [sourceCandidates, setSourceCandidates] = useState<SourceCandidate[]>([]);
  const [discoveryQueries, setDiscoveryQueries] = useState<SourceDiscoveryQuery[]>([]);
  const [retrievalAttempts, setRetrievalAttempts] = useState<SourceRetrievalAttempt[]>([]);
  const [sourceDocuments, setSourceDocuments] = useState<SourceDocument[]>([]);
  const [facilityFilter, setFacilityFilter] = useState<"all" | "review">("all");
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [connectionState, setConnectionState] = useState<
    "Live" | "Reconnecting" | "Disconnected" | "Finished"
  >("Disconnected");
  const [loading, setLoading] = useState(true);
  const [acting, setActing] = useState(false);
  const [downloadingExcel, setDownloadingExcel] = useState(false);
  const [showDelete, setShowDelete] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [explosionMode, setExplosionMode] = useState<ExplosionMode>(null);
  const lastSequenceRef = useRef(0);
  const refreshTimerRef = useRef<number | null>(null);
  const previousStatusRef = useRef<string | null>(null);
  const replayPlayedRef = useRef(false);

  const loadAll = useCallback(async () => {
    const auth = authHeaders();
    if (!auth) {
      void navigate({ to: "/login" });
      return;
    }
    const [
      loadedDetail,
      loadedTasks,
      loadedCoverage,
      loadedEvents,
      loadedFacilities,
      loadedCandidates,
      loadedQueries,
      loadedRetrievalAttempts,
      loadedSourceDocuments,
    ] = await Promise.all([
      getScrapingExecution(auth, executionId),
      listScrapingExecutionTasks(auth, executionId),
      listScrapingExecutionCoverage(auth, executionId),
      listScrapingExecutionEvents(auth, executionId),
      listScrapingExecutionFacilities(auth, executionId),
      listScrapingSourceCandidates(auth, executionId),
      listScrapingSourceDiscoveryQueries(auth, executionId),
      listScrapingSourceRetrievalAttempts(auth, executionId),
      listScrapingSourceDocuments(auth, executionId),
    ]);
    setDetail(loadedDetail);
    setTasks(loadedTasks);
    setCoverage(loadedCoverage);
    setEvents(loadedEvents);
    setFacilities(loadedFacilities);
    setSourceCandidates(loadedCandidates);
    setDiscoveryQueries(loadedQueries);
    setRetrievalAttempts(loadedRetrievalAttempts);
    setSourceDocuments(loadedSourceDocuments);
    // Only ever advance: rewinding the cursor makes the server replay events the stream
    // already delivered, which refreshes on every replayed event and never settles.
    lastSequenceRef.current = Math.max(
      lastSequenceRef.current,
      ...loadedEvents.map((event) => event.sequence_number),
    );
  }, [authHeaders, executionId, navigate]);

  useEffect(() => {
    setLoading(true);
    setError(null);
    void loadAll()
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load execution"))
      .finally(() => setLoading(false));
  }, [loadAll]);

  // Facilities AI cleanup excluded are never surfaced: the roster shows the kept census.
  const keptFacilities = useMemo(
    () => facilities.filter((facility) => facility.publication_class !== "excluded"),
    [facilities],
  );

  const visibleFacilities = useMemo(() => {
    if (facilityFilter === "all") return keptFacilities;
    return keptFacilities.filter((facility) => facility.publication_class === "review_required");
  }, [keptFacilities, facilityFilter]);

  const facilityCounts = useMemo(() => {
    const review = keptFacilities.filter((f) => f.publication_class === "review_required").length;
    return { all: keptFacilities.length, review };
  }, [keptFacilities]);

  useEffect(() => {
    if (visibleFacilities.length === 0) {
      setSelectedFacilityId(null);
      setFacilityDetail(null);
      return;
    }
    if (!selectedFacilityId || !visibleFacilities.some((f) => f.id === selectedFacilityId)) {
      setSelectedFacilityId(visibleFacilities[0].id);
    }
  }, [selectedFacilityId, visibleFacilities]);

  useEffect(() => {
    if (!selectedFacilityId) {
      setFacilityDetail(null);
      return;
    }
    const auth = authHeaders();
    if (!auth) return;
    let cancelled = false;
    setFacilityDetailLoading(true);
    setFacilityDetailError(null);
    void getScrapingExecutionFacility(auth, executionId, selectedFacilityId)
      .then((detail) => {
        if (!cancelled) setFacilityDetail(detail);
      })
      .catch((err) => {
        if (!cancelled) {
          setFacilityDetail(null);
          setFacilityDetailError(err instanceof Error ? err.message : "Failed to load facility");
        }
      })
      .finally(() => {
        if (!cancelled) setFacilityDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [authHeaders, executionId, selectedFacilityId]);

  const executionStatus = detail?.execution.status;
  const isTerminal = executionStatus
    ? TERMINAL_EXECUTION_STATUSES.includes(executionStatus)
    : false;

  useEffect(() => {
    if (!executionStatus) return;
    const previous = previousStatusRef.current;
    previousStatusRef.current = executionStatus;

    const nowTerminal = TERMINAL_EXECUTION_STATUSES.includes(executionStatus);
    if (!nowTerminal) return;

    // Live landing: status crossed into terminal while this page was open.
    if (previous && !TERMINAL_EXECUTION_STATUSES.includes(previous)) {
      setExplosionMode("full");
      return;
    }

    // Reopening completed results: shorter burst once per visit.
    if (previous === null && !replayPlayedRef.current) {
      replayPlayedRef.current = true;
      const fromMission = sessionStorage.getItem("scrape-enter-results") === executionId;
      if (fromMission) sessionStorage.removeItem("scrape-enter-results");
      setExplosionMode("replay");
    }
  }, [executionId, executionStatus]);

  useEffect(() => {
    const auth = authHeaders();
    if (!auth) {
      return;
    }
    // A finished run emits nothing more, so holding the stream open only burns a server
    // connection and keeps the page re-rendering.
    if (isTerminal) {
      setConnectionState("Finished");
      return;
    }
    let cancelled = false;
    let retryMs = 1000;
    let controller: AbortController | null = null;

    async function connect() {
      while (!cancelled) {
        controller = new AbortController();
        try {
          setConnectionState(retryMs === 1000 ? "Live" : "Reconnecting");
          const response = await fetch(
            scrapingExecutionStreamUrl(executionId, lastSequenceRef.current),
            {
              headers: {
                Accept: "text/event-stream",
                Authorization: `Bearer ${auth!.token}`,
                "X-Org-Id": auth!.orgId,
              },
              credentials: "include",
              signal: controller.signal,
            },
          );
          if (!response.ok || !response.body) {
            throw new Error("Event stream unavailable");
          }
          retryMs = 1000;
          setConnectionState("Live");
          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";
          while (!cancelled) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const frames = buffer.split("\n\n");
            buffer = frames.pop() ?? "";
            for (const frame of frames) {
              const dataLine = frame.split("\n").find((line) => line.startsWith("data: "));
              if (!dataLine) continue;
              const event = JSON.parse(dataLine.slice(6)) as ScrapingEvent;
              if (event.sequence_number <= lastSequenceRef.current) continue;
              lastSequenceRef.current = event.sequence_number;
              setEvents((current) => {
                const next = [...current, event];
                return next.length > MAX_RETAINED_EVENTS
                  ? next.slice(next.length - MAX_RETAINED_EVENTS)
                  : next;
              });
              scheduleRefresh();
              if (TERMINAL_EVENT_TYPES.includes(event.event_type)) {
                cancelled = true;
                controller?.abort();
                setExplosionMode("full");
                void loadAll();
                return;
              }
            }
          }
        } catch {
          if (cancelled) return;
          setConnectionState("Reconnecting");
          await new Promise((resolve) => setTimeout(resolve, retryMs));
          retryMs = Math.min(retryMs * 2, 10000);
        }
      }
    }

    function scheduleRefresh() {
      if (refreshTimerRef.current !== null) return;
      refreshTimerRef.current = window.setTimeout(() => {
        refreshTimerRef.current = null;
        void loadAll().catch(() => undefined);
      }, REFRESH_DEBOUNCE_MS);
    }

    void connect();
    return () => {
      cancelled = true;
      controller?.abort();
      setConnectionState("Disconnected");
      if (refreshTimerRef.current !== null) {
        window.clearTimeout(refreshTimerRef.current);
        refreshTimerRef.current = null;
      }
    };
  }, [authHeaders, executionId, isTerminal, loadAll]);

  const execution = detail?.execution;
  const filteredEvents = selectedAgentId
    ? events.filter((event) => event.execution_agent_id === selectedAgentId)
    : events;
  const filteredTasks = selectedAgentId
    ? tasks.filter((task) => task.execution_agent_id === selectedAgentId)
    : tasks;
  const filteredCoverage = selectedAgentId
    ? coverage.filter((cell) => cell.assigned_execution_agent_id === selectedAgentId)
    : coverage;
  const completedCoverage = coverage.filter((cell) =>
    ["covered", "covered_no_results", "partially_covered"].includes(cell.status),
  ).length;
  const activeAgents = detail?.agents.filter((agent) => agent.status === "running").length ?? 0;
  const uniqueDomainCount = useMemo(
    () => new Set(sourceCandidates.map((candidate) => candidate.domain)).size,
    [sourceCandidates],
  );
  const failedQueryCount = discoveryQueries.filter((query) => query.status === "failed").length;
  const selectedRetrievalCount = tasks.filter(
    (task) => task.task_type === "retrieve_source",
  ).length;
  const successfulRetrievalCount = retrievalAttempts.filter(
    (attempt) => attempt.status === "succeeded",
  ).length;
  const blockedRetrievalCount = retrievalAttempts.filter(
    (attempt) => attempt.status === "blocked_by_robots",
  ).length;
  const unsupportedRetrievalCount = retrievalAttempts.filter(
    (attempt) => attempt.status === "unsupported_content_type",
  ).length;
  const failedRetrievalCount = retrievalAttempts.filter(
    (attempt) =>
      !["succeeded", "blocked_by_robots", "unsupported_content_type"].includes(attempt.status),
  ).length;
  const downloadedBytes = sourceDocuments.reduce(
    (total, document) => total + document.byte_size,
    0,
  );
  const candidatesById = useMemo(
    () => new Map(sourceCandidates.map((candidate) => [candidate.id, candidate])),
    [sourceCandidates],
  );
  const summaryCounts = useMemo(() => {
    const count = (status: string) => tasks.filter((task) => task.status === status).length;
    return {
      queued: count("queued"),
      running: count("running"),
      completed: count("completed"),
      failed: count("failed"),
    };
  }, [tasks]);

  async function handleCancel() {
    const auth = authHeaders();
    if (!auth) return;
    setActing(true);
    setError(null);
    try {
      await cancelScrapingExecution(auth, executionId);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to cancel execution");
    } finally {
      setActing(false);
    }
  }

  async function handleDelete() {
    const auth = authHeaders();
    if (!auth) return;
    setActing(true);
    setError(null);
    try {
      await deleteScrapingExecution(auth, executionId);
      void navigate({ to: "/scraping/$missionId/runs", params: { missionId } });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete execution");
    } finally {
      setActing(false);
      setShowDelete(false);
    }
  }

  async function handleDownloadExcel() {
    const auth = authHeaders();
    if (!auth || downloadingExcel) return;
    setDownloadingExcel(true);
    setError(null);
    try {
      const { blob, filename } = await downloadScrapingExecutionWorkbook(auth, executionId);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to download Excel report");
    } finally {
      setDownloadingExcel(false);
    }
  }

  const flightStages = useMemo(() => {
    if (!execution) return [];
    const stageStates = deriveStageStates(events);
    return buildFlightStages({
      sources: Math.max(sourceCandidates.length, execution.sources_discovered),
      pages: Math.max(sourceDocuments.length, execution.documents_found),
      facilities: keptFacilities.length,
      duplicates: execution.duplicates_detected,
      status: execution.status,
      stageStates,
    });
  }, [events, execution, keptFacilities.length, sourceCandidates.length, sourceDocuments.length]);

  return (
    <AppShell>
      <ResultsExplosion
        mode={explosionMode}
        label={
          explosionMode === "full"
            ? `${keptFacilities.length || "Census"} facilities crystallized`
            : `${keptFacilities.length || "Flight"} results ready`
        }
        onDone={() => setExplosionMode(null)}
      />
      <DreamPageShell maxWidth="max-w-7xl" intensity={isTerminal ? "calm" : "live"}>
        <DreamHeader
          eyebrow="Scraping Council · Live flight"
          title={
            keptFacilities.length > 0
              ? `${keptFacilities.length} facilities found`
              : isTerminal
                ? "Flight complete"
                : "Dreamflight in progress"
          }
          description={`${execution?.country_name ?? "Country"} · ${Math.max(sourceDocuments.length, execution?.documents_found ?? 0)} pages · ${Math.max(sourceCandidates.length, execution?.sources_discovered ?? 0)} sources`}
          action={
            <Link
              to="/scraping/$missionId"
              params={{ missionId }}
              className="rounded-xl border border-border bg-muted/40 px-4 py-2.5 text-sm font-medium text-foreground backdrop-blur-sm hover:bg-accent"
            >
              Back to mission
            </Link>
          }
        />
        {loading && (
          <DreamPanel className="mt-8 text-sm text-muted-foreground">Loading results…</DreamPanel>
        )}
        {error && <DreamPanel className="mt-8 text-sm text-rose-600">{error}</DreamPanel>}
        {detail && execution && (
          <div className="mt-8 space-y-5">
            <StageFlight
              stages={flightStages}
              statusLabel={execution.status_label}
              connectionState={connectionState}
              countryName={execution.country_name}
            />

            <DreamPanel>
              <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
                <p className="text-sm text-muted-foreground">
                  Export when the vessel lands — or abort mid-flight.
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    disabled={!isTerminal || downloadingExcel || keptFacilities.length === 0}
                    className="bg-primary text-primary-foreground hover:bg-primary/90"
                    onClick={() => void handleDownloadExcel()}
                  >
                    {downloadingExcel ? "Preparing Excel…" : "Download Excel"}
                  </Button>
                  {detail.can_cancel && (
                    <Button
                      type="button"
                      variant="outline"
                      disabled={acting}
                      className="border-border bg-muted/40 text-foreground hover:bg-accent"
                      onClick={() => void handleCancel()}
                    >
                      {acting ? "Cancelling..." : "Cancel"}
                    </Button>
                  )}
                </div>
              </div>
            </DreamPanel>

            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <Metric label="Review" value={execution.result_counts.review ?? 0} />
              <Metric
                label="Completeness"
                value={`${execution.completeness_percent.toFixed(0)}%`}
              />
              <Metric
                label="Mission profile"
                value={execution.mission_profile?.replaceAll("_", " ") ?? "default"}
              />
            </div>

            <LiveSiteActivity
              candidates={sourceCandidates}
              tasks={tasks}
              attempts={retrievalAttempts}
              documents={sourceDocuments}
              events={events}
              isTerminal={isTerminal}
            />

            {keptFacilities.length === 0 ? (
              <DreamPanel>
                <h2 className="font-display text-lg text-foreground">Facilities</h2>
                <p className="mt-2 text-sm text-muted-foreground">
                  {isTerminal
                    ? "No facilities were published from the pages we retrieved."
                    : "Still running… facilities crystallize here when extraction finishes."}
                </p>
              </DreamPanel>
            ) : (
              <div className="space-y-3">
                <DreamPanel className="p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    {(
                      [
                        ["all", "All", facilityCounts.all],
                        ["review", "Review", facilityCounts.review],
                      ] as const
                    ).map(([value, label, count]) => (
                      <Button
                        key={value}
                        type="button"
                        size="sm"
                        variant={facilityFilter === value ? "secondary" : "outline"}
                        className={
                          facilityFilter === value
                            ? ""
                            : "border-border bg-muted/40 text-foreground hover:bg-accent"
                        }
                        onClick={() => setFacilityFilter(value)}
                      >
                        {label} ({count})
                      </Button>
                    ))}
                  </div>
                </DreamPanel>
                <div className="grid h-[min(70vh,42rem)] min-h-[28rem] gap-4 lg:grid-cols-[minmax(0,18rem)_minmax(0,1fr)] xl:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
                  <div className="min-h-0 min-w-0">
                    <FacilityRoster
                      facilities={visibleFacilities}
                      selectedId={selectedFacilityId}
                      onSelect={setSelectedFacilityId}
                    />
                  </div>
                  <div className="min-h-0 min-w-0">
                    <FacilityDossier
                      detail={facilityDetail}
                      loading={facilityDetailLoading}
                      error={facilityDetailError}
                      onBack={() => setSelectedFacilityId(null)}
                    />
                  </div>
                </div>
              </div>
            )}

            <details className="rounded-2xl border border-border bg-card/60 p-4 backdrop-blur-md">
              <summary className="cursor-pointer text-sm font-medium text-foreground">
                Sources & pages ({Math.max(sourceCandidates.length, execution.sources_discovered)}{" "}
                sources · {Math.max(sourceDocuments.length, execution.documents_found)} pages)
              </summary>
              <div className="mt-4 space-y-4">
                <div className="max-h-[28rem] overflow-auto rounded-xl border border-border">
                  <table className="w-full min-w-[720px] text-left text-sm text-foreground">
                    <thead className="sticky top-0 bg-[#102229]">
                      <tr>
                        <th className="px-3 py-2 font-medium">Source</th>
                        <th className="px-3 py-2 font-medium">Domain</th>
                        <th className="px-3 py-2 font-medium">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sourceCandidates.map((candidate) => (
                        <tr key={candidate.id} className="border-t border-border">
                          <td className="px-3 py-2 align-top">
                            <a
                              href={candidate.canonical_url}
                              target="_blank"
                              rel="noreferrer"
                              className="font-medium text-primary underline-offset-4 hover:underline"
                            >
                              {candidate.title || candidate.canonical_url}
                            </a>
                          </td>
                          <td className="px-3 py-2 align-top">{candidate.domain}</td>
                          <td className="px-3 py-2 align-top">{candidate.status}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="text-xs text-muted-foreground">
                  Loaded {sourceCandidates.length} sources
                  {execution.sources_discovered > sourceCandidates.length
                    ? ` (execution reports ${execution.sources_discovered})`
                    : ""}
                  .
                </p>
              </div>
            </details>

            <details className="rounded-2xl border border-border bg-card/60 p-4 backdrop-blur-md">
              <summary className="cursor-pointer text-sm font-medium text-foreground">
                Technical details (agents, tasks, logs)
              </summary>
              <div className="mt-4 space-y-4">
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <Metric label="Active agents" value={activeAgents} />
                  <Metric
                    label="Tasks done"
                    value={`${summaryCounts.completed}/${summaryCounts.queued + summaryCounts.running + summaryCounts.completed + summaryCounts.failed}`}
                  />
                  <Metric label="Coverage" value={`${completedCoverage}/${coverage.length}`} />
                  <Metric label="Blocked" value={blockedRetrievalCount} />
                </div>
                <DreamPanel className="p-4">
                  <div className="mb-3 flex items-center justify-between">
                    <h3 className="font-medium text-foreground">Agents</h3>
                    {selectedAgentId && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="border-border bg-muted/40 text-foreground"
                        onClick={() => setSelectedAgentId(null)}
                      >
                        Clear filter
                      </Button>
                    )}
                  </div>
                  <div className="grid gap-3 lg:grid-cols-2">
                    {detail.agents.map((agent) => (
                      <button
                        key={agent.id}
                        type="button"
                        onClick={() => setSelectedAgentId(agent.id)}
                        className="rounded-xl border border-border bg-white/[0.03] p-3 text-left text-sm hover:border-primary/35"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant="secondary">{agent.status}</Badge>
                          <span className="font-medium text-foreground">
                            {agent.planned_agent_name}
                          </span>
                        </div>
                        <p className="mt-1 text-white/45">{agent.current_action ?? "Idle"}</p>
                      </button>
                    ))}
                  </div>
                </DreamPanel>
                <GridSection title="Tasks" rows={filteredTasks.map(formatTaskRow)} />
                <GridSection title="Coverage" rows={filteredCoverage.map(formatCoverageRow)} />
                <GridSection
                  title="Discovery Queries"
                  rows={discoveryQueries.map(formatQueryRow)}
                />
                <GridSection
                  title="Retrieval Attempts"
                  rows={retrievalAttempts.map((attempt) =>
                    formatAttemptRow(attempt, candidatesById),
                  )}
                />
                <GridSection
                  title="Source Documents"
                  rows={sourceDocuments.map((document) => formatDocumentRow(document))}
                />
                <DreamPanel className="p-4">
                  <h3 className="font-medium text-foreground">Live activity</h3>
                  <div className="mt-3 max-h-[360px] space-y-2 overflow-auto">
                    {filteredEvents.map((event) => (
                      <div
                        key={event.id}
                        className="rounded-lg border border-border bg-white/[0.03] p-2 text-sm"
                      >
                        <span className="text-muted-foreground">
                          {new Date(event.created_at).toLocaleTimeString()}
                        </span>{" "}
                        <span className="font-medium text-foreground">{event.event_type}</span>
                        <p className="text-muted-foreground">{event.message}</p>
                      </div>
                    ))}
                  </div>
                </DreamPanel>
                {detail.can_delete && (
                  <Button
                    type="button"
                    variant="destructive"
                    disabled={acting}
                    onClick={() => setShowDelete(true)}
                  >
                    Delete scrape
                  </Button>
                )}
              </div>
            </details>
          </div>
        )}
      </DreamPageShell>
      <Modal
        open={showDelete}
        onClose={acting ? () => undefined : () => setShowDelete(false)}
        title="Delete Execution"
        size="md"
        tone="dream"
      >
        <div className="space-y-4">
          <p className={dreamMutedClass}>
            Delete this terminal source discovery execution campaign? This permanently deletes
            tasks, coverage history, and event history. This action cannot be undone.
          </p>
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={acting}
              className="border-border bg-muted/40 text-foreground hover:bg-accent"
              onClick={() => setShowDelete(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={acting}
              onClick={() => void handleDelete()}
            >
              {acting ? "Deleting..." : "Delete Execution"}
            </Button>
          </div>
        </div>
      </Modal>
    </AppShell>
  );
}

function Metric({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="min-w-0 rounded-xl border border-border bg-muted/40 p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1 truncate text-lg font-semibold capitalize text-foreground">{value}</p>
    </div>
  );
}

function GridSection({ title, rows }: { title: string; rows: string[][] }) {
  return (
    <DreamPanel className="p-5">
      <h2 className="font-display text-lg text-foreground">{title}</h2>
      <div className="mt-4 overflow-auto rounded-xl border border-border">
        <table className="w-full min-w-[760px] text-left text-sm text-white/75">
          <tbody>
            {rows.map((row, index) => (
              <tr key={`${title}-${index}`} className="border-b border-border last:border-0">
                {row.map((cell, cellIndex) => (
                  <td key={cellIndex} className="px-3 py-2 align-top">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </DreamPanel>
  );
}

function formatCoverageRow(cell: ScrapingCoverageCell) {
  return [
    cell.region_name,
    cell.language_name,
    cell.source_category,
    cell.status,
    `${cell.result_count} results`,
    cell.assigned_agent_name ?? "Unassigned",
    cell.reason ?? "",
  ];
}

function formatTaskRow(task: ScrapingTask) {
  return [
    task.title,
    task.task_type,
    task.agent_name ?? "Unassigned",
    task.coverage_label ?? "",
    task.status,
    task.current_action ?? "",
    `${task.attempt_count}/${task.max_attempts}`,
  ];
}

function formatQueryRow(query: SourceDiscoveryQuery) {
  return [
    query.query_text,
    query.provider,
    query.status,
    `${query.result_count} candidates`,
    query.region_name ?? "",
    query.language_name,
    query.source_category,
    query.error_code ?? "",
  ];
}

function formatAttemptRow(
  attempt: SourceRetrievalAttempt,
  candidatesById: Map<string, SourceCandidate>,
) {
  const candidate = candidatesById.get(attempt.source_candidate_id);
  return [
    candidate?.title || candidate?.canonical_url || attempt.source_candidate_id,
    safeHostname(attempt.final_url ?? attempt.requested_url),
    attempt.status,
    attempt.http_status == null ? "" : String(attempt.http_status),
    attempt.content_type ?? "",
    attempt.bytes_received == null ? "" : attempt.bytes_received.toLocaleString(),
    String(attempt.redirect_count),
    attempt.robots_status ?? "",
    attempt.failure_classification ?? "",
  ];
}

function formatDocumentRow(document: SourceDocument) {
  return [
    safeHostname(document.final_url),
    document.final_url,
    document.content_type,
    document.byte_size.toLocaleString(),
    new Date(document.retrieval_timestamp).toLocaleString(),
    document.content_sha256.slice(0, 12),
  ];
}

function safeHostname(value?: string | null) {
  if (!value) return "";
  try {
    return new URL(value).hostname;
  } catch {
    return "";
  }
}

function deriveStageStates(events: ScrapingEvent[]) {
  const latest = [...events].reverse().find((event) => event.event_type === "stage_progress");
  const stageStates = latest?.metadata_json?.stage_states;
  if (!stageStates || typeof stageStates !== "object") {
    return undefined;
  }
  return {
    discover: readStageState("discover" in stageStates ? stageStates.discover : undefined),
    verify: readStageState("verify" in stageStates ? stageStates.verify : undefined),
    cite: readStageState("cite" in stageStates ? stageStates.cite : undefined),
    clean: readStageState("clean" in stageStates ? stageStates.clean : undefined),
  };
}

function readStageState(value: unknown): "pending" | "active" | "done" | "failed" | undefined {
  if (value === "pending" || value === "active" || value === "done" || value === "failed") {
    return value;
  }
  return undefined;
}
