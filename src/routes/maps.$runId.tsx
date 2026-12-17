import { createFileRoute, Link, useNavigate, useParams } from "@tanstack/react-router";
import {
  ArrowLeft,
  BedDouble,
  Building2,
  Check,
  ChevronLeft,
  ChevronRight,
  DollarSign,
  Download,
  ExternalLink,
  Grid2x2,
  Loader2,
  Pencil,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { AppShell } from "@/components/AppShell";
import { DreamPageShell, DreamPanel } from "@/components/scraping/DreamPageShell";
import { CountryOutline } from "@/components/maps/CountryOutline";
import { MapsRunStatusBadge } from "@/components/maps/MapsRunStatusBadge";
import { MapsAdminRecoveryCard } from "@/components/maps/admin/MapsAdminRecoveryCard";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { formatCost } from "@/lib/cost";
import { countryFlagEmoji, getFlagColors } from "@/lib/maps/countryVisuals";
import { EXPORT_COLUMNS, placeToExportRow, sortPlacesForExport } from "@/lib/maps/exportDisplay";
import { cn } from "@/lib/utils";
import { useAuth } from "@/lib/auth";
import {
  downloadMapsCensusExport,
  deleteMapsCensusPlace,
  enrichMapsCensusRun,
  excludeMapsCensusPlace,
  getMapsCensusRun,
  getMapsCensusRunLiveStats,
  listMapsCensusCells,
  listMapsCensusPlaces,
  refreshMapsCensusWebsites,
  updateMapsCensusPlace,
} from "@/lib/maps/api";
import { draftFromPlace, payloadFromDraft, type PlaceEditDraft } from "@/lib/maps/placeEdit";
import type {
  MapsCensusCellItem,
  MapsCensusRunDetail,
  MapsPaginatedMeta,
  MapsPlaceItem,
  MapsRunLiveStats,
} from "@/lib/maps/types";

const ACTIVE_STATUSES = new Set(["queued", "running"]);
/** Terminal success — includes campaigns finished with optional-stage warnings. */
const SUCCESS_STATUSES = new Set(["completed", "completed_with_warnings"]);
const POLL_INTERVAL_MS = 5000;
const ENRICHMENT_BUSY = new Set(["pending", "running"]);
const PHASE_PAGE_SIZE = 50;
const EMPTY_META: MapsPaginatedMeta = { total: 0, limit: PHASE_PAGE_SIZE, offset: 0 };

function enrichmentStillRunning(
  run: {
    status: string;
    completed_at?: string | null;
    enrichment_refresh_completed_at?: string | null;
  },
  places: { enrichment_status: string }[],
  enrichmentPollUntil: number | null,
): boolean {
  if (!SUCCESS_STATUSES.has(run.status)) return false;
  // Enrichment job finished — stop even if some rows stayed empty.
  if (run.enrichment_refresh_completed_at) return false;
  if (!places.some((place) => ENRICHMENT_BUSY.has(place.enrichment_status))) return false;
  if (enrichmentPollUntil != null && Date.now() < enrichmentPollUntil) return true;
  // Don't poll forever on old runs that never started enrichment.
  if (!run.completed_at) return false;
  const ageMs = Date.now() - new Date(run.completed_at).getTime();
  return Number.isFinite(ageMs) && ageMs >= 0 && ageMs < 15 * 60 * 1000;
}

export const Route = createFileRoute("/maps/$runId")({
  head: () => ({ meta: [{ title: "Maps Census Run - MultiAI" }] }),
  component: MapsRunDetailPage,
});

function MapsRunDetailPage() {
  const { runId } = useParams({ from: "/maps/$runId" });
  const { authHeaders } = useAuth();
  const navigate = useNavigate();
  const [run, setRun] = useState<MapsCensusRunDetail | null>(null);
  const [searchCells, setSearchCells] = useState<MapsCensusCellItem[]>([]);
  const [liveStats, setLiveStats] = useState<MapsRunLiveStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [enriching, setEnriching] = useState(false);
  const [pollTick, setPollTick] = useState(0);
  const [enrichmentPollUntil, setEnrichmentPollUntil] = useState<number | null>(null);

  const [activeTab, setActiveTab] = useState<"phase1" | "phase2">("phase1");
  const [phase1Places, setPhase1Places] = useState<MapsPlaceItem[]>([]);
  const [phase1Meta, setPhase1Meta] = useState<MapsPaginatedMeta>(EMPTY_META);
  const [phase1Offset, setPhase1Offset] = useState(0);
  const [phase2Places, setPhase2Places] = useState<MapsPlaceItem[]>([]);
  const [phase2Meta, setPhase2Meta] = useState<MapsPaginatedMeta>(EMPTY_META);
  const [phase2Offset, setPhase2Offset] = useState(0);
  const [removingPlaceId, setRemovingPlaceId] = useState<string | null>(null);
  const [exportingPhase, setExportingPhase] = useState<"phase1" | "phase2" | null>(null);
  const [editingPlaceId, setEditingPlaceId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<PlaceEditDraft | null>(null);
  const [savingPlaceId, setSavingPlaceId] = useState<string | null>(null);
  const [deleteCandidate, setDeleteCandidate] = useState<MapsPlaceItem | null>(null);
  const [deletingPlaceId, setDeletingPlaceId] = useState<string | null>(null);
  const deleteInFlightRef = useRef(false);

  useEffect(() => {
    const auth = authHeaders();
    if (!auth) {
      void navigate({ to: "/login" });
      return;
    }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function load() {
      try {
        const [runDetail, cellItems, phase1Resp, phase2Resp] = await Promise.all([
          getMapsCensusRun(auth!, runId),
          listMapsCensusCells(auth!, runId),
          listMapsCensusPlaces(auth!, runId, { limit: PHASE_PAGE_SIZE, offset: phase1Offset }),
          listMapsCensusPlaces(auth!, runId, {
            acceptedOnly: true,
            limit: PHASE_PAGE_SIZE,
            offset: phase2Offset,
          }),
        ]);
        if (cancelled) return;
        setRun(runDetail);
        setSearchCells(cellItems);
        setPhase1Places(phase1Resp.items);
        setPhase1Meta(phase1Resp.meta);
        setPhase2Places(phase2Resp.items);
        setPhase2Meta(phase2Resp.meta);
        setError(null);

        // Fetch live stats if run is active (for real-time stat tile updates)
        if (ACTIVE_STATUSES.has(runDetail.status)) {
          try {
            const stats = await getMapsCensusRunLiveStats(auth!, runId);
            if (!cancelled) setLiveStats(stats);
          } catch {
            // Live stats fetch failed, but don't block the main load
          }
        }

        if (
          ACTIVE_STATUSES.has(runDetail.status) ||
          runDetail.phase2_status === "running" ||
          enrichmentStillRunning(runDetail, phase2Resp.items, enrichmentPollUntil)
        ) {
          timer = setTimeout(load, POLL_INTERVAL_MS);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load Maps census run");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    setLoading(true);
    void load();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [authHeaders, navigate, runId, pollTick, enrichmentPollUntil, phase1Offset, phase2Offset]);

  async function handleFindMissingWebsites() {
    const auth = authHeaders();
    if (!auth) return;
    setRefreshing(true);
    setError(null);
    try {
      const updated = await refreshMapsCensusWebsites(auth, runId);
      setRun(updated);
      setPollTick((tick) => tick + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start website search");
    } finally {
      setRefreshing(false);
    }
  }

  async function handleDownloadExport(scope: "phase1" | "phase2") {
    const auth = authHeaders();
    if (!auth || !run) return;
    setExportingPhase(scope);
    setError(null);
    try {
      await downloadMapsCensusExport(auth, runId, scope);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to download Excel export");
    } finally {
      setExportingPhase(null);
    }
  }

  async function handleRemovePlace(placeId: string) {
    const auth = authHeaders();
    if (!auth) return;
    setRemovingPlaceId(placeId);
    setError(null);
    try {
      await excludeMapsCensusPlace(auth, runId, placeId);
      setPhase1Places((prev) => prev.filter((place) => place.id !== placeId));
      setPhase2Places((prev) => prev.filter((place) => place.id !== placeId));
      setPollTick((tick) => tick + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove facility");
    } finally {
      setRemovingPlaceId(null);
    }
  }

  function handleStartEdit(place: MapsPlaceItem) {
    setEditingPlaceId(place.id);
    setEditDraft(draftFromPlace(place));
  }

  function handleCancelEdit() {
    setEditingPlaceId(null);
    setEditDraft(null);
  }

  async function handleSaveEdit(place: MapsPlaceItem) {
    const auth = authHeaders();
    if (!auth || !editDraft) return;
    setSavingPlaceId(place.id);
    setError(null);
    try {
      const payload = payloadFromDraft(place, editDraft);
      if (Object.keys(payload).length === 0) {
        handleCancelEdit();
        return;
      }
      const updated = await updateMapsCensusPlace(auth, runId, place.id, payload);
      setPhase2Places((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      setPhase1Places((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      handleCancelEdit();
      setPollTick((tick) => tick + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save facility");
    } finally {
      setSavingPlaceId(null);
    }
  }

  async function handleDeletePlace() {
    const auth = authHeaders();
    if (!auth || !deleteCandidate || deleteInFlightRef.current) return;
    const place = deleteCandidate;
    deleteInFlightRef.current = true;
    setDeletingPlaceId(place.id);
    setError(null);
    try {
      await deleteMapsCensusPlace(auth, runId, place.id);
      handleCancelEdit();
      setDeleteCandidate(null);
      if (phase1Places.length === 1) {
        setPhase1Offset((offset) => Math.max(0, offset - PHASE_PAGE_SIZE));
      }
      if (phase2Places.length === 1) {
        setPhase2Offset((offset) => Math.max(0, offset - PHASE_PAGE_SIZE));
      }
      setPollTick((tick) => tick + 1);
      toast.success(`${place.canonical_name} was permanently deleted`);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to delete facility";
      setError(message);
      toast.error(message);
    } finally {
      deleteInFlightRef.current = false;
      setDeletingPlaceId(null);
    }
  }

  async function handleEnrichWebsites() {
    const auth = authHeaders();
    if (!auth) return;
    setEnriching(true);
    setError(null);
    setEnrichmentPollUntil(Date.now() + 15 * 60 * 1000);
    try {
      const updated = await enrichMapsCensusRun(auth, runId);
      setRun(updated);
      setPollTick((tick) => tick + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start AI enrichment");
    } finally {
      setEnriching(false);
    }
  }

  const locationScope = run?.state_name
    ? `${run.state_name}, ${run.country_name}`
    : run?.country_name;

  const phase1Rows = useMemo(() => {
    if (!run) return [];
    return sortPlacesForExport(phase1Places).map((place) => placeToExportRow(place, locationScope));
  }, [phase1Places, run, locationScope]);

  // phase2Places is already server-filtered to the single authoritative
  // "accepted rehab center" predicate (acceptedOnly — see the fetch below),
  // the same one the Excel export uses. No client-side re-filter here: a
  // stale duplicate of the export's old phone+website rule used to hide
  // rows the server already counted, making the tab label and the visible
  // table disagree.
  const phase2Rows = useMemo(() => {
    if (!run) return [];
    return sortPlacesForExport(phase2Places).map((place) => placeToExportRow(place, locationScope));
  }, [phase2Places, run, locationScope]);

  return (
    <AppShell>
      <DreamPageShell maxWidth="max-w-[96rem]">
        {!run && (
          <Link
            to="/maps"
            className="mb-8 inline-flex w-fit items-center gap-2 text-sm text-muted-foreground transition hover:text-primary"
          >
            <ArrowLeft className="size-3.5" />
            All Maps census runs
          </Link>
        )}

        {loading && !run && (
          <DreamPanel className="text-sm text-muted-foreground">Loading run…</DreamPanel>
        )}
        {error && <DreamPanel className="mb-6 text-sm text-rose-600">{error}</DreamPanel>}

        {run && (
          <>
            <MapsRunHero
              run={run}
              refreshing={refreshing}
              enriching={enriching}
              onFindMissingWebsites={() => void handleFindMissingWebsites()}
              onEnrichWebsites={() => void handleEnrichWebsites()}
            />
            {run.error_message && (
              <DreamPanel className="mt-6 text-sm text-rose-600">{run.error_message}</DreamPanel>
            )}

            <div className="mt-8 grid grid-cols-1 gap-4 min-[360px]:grid-cols-2 sm:grid-cols-3 xl:grid-cols-5">
              <MapsStatCard
                icon={<Building2 className="size-4" />}
                label="Relevant facilities"
                value={
                  liveStats && ACTIVE_STATUSES.has(run.status)
                    ? liveStats.places_relevant_live
                    : run.places_classified_relevant
                }
                tone="teal"
                emphasize
                isLive={liveStats !== null && ACTIVE_STATUSES.has(run.status)}
              />
              <MapsStatCard
                icon={<BedDouble className="size-4" />}
                label="Total beds"
                value={(run.total_beds ?? 0).toLocaleString()}
                tone="teal"
              />
              <MapsStatCard
                icon={<Search className="size-4" />}
                label="Places scanned"
                value={
                  liveStats && ACTIVE_STATUSES.has(run.status)
                    ? liveStats.places_found_live
                    : run.places_found
                }
                tone="amber"
                isLive={liveStats !== null && ACTIVE_STATUSES.has(run.status)}
              />
              <MapsStatCard
                icon={<Grid2x2 className="size-4" />}
                label="Search queries"
                value={searchCells.length}
                tone="violet"
              />
              <MapsStatCard
                icon={<DollarSign className="size-4" />}
                label="Cost so far"
                value={formatCost(run.total_cost_usd)}
                tone="sky"
              />
            </div>

            <MapsAdminRecoveryCard
              runId={runId}
              onRecoveryStarted={() => {
                setEnrichmentPollUntil(Date.now() + 15 * 60 * 1000);
                setPollTick((tick) => tick + 1);
              }}
            />

            <Tabs
              value={activeTab}
              onValueChange={(value) => setActiveTab(value as "phase1" | "phase2")}
              className="mt-8"
            >
              <TabsList>
                <TabsTrigger value="phase1">
                  Phase 1 · Discovery (
                  {liveStats && ACTIVE_STATUSES.has(run.status)
                    ? liveStats.places_relevant_live
                    : phase1Meta.total}
                  )
                </TabsTrigger>
                <TabsTrigger value="phase2">Phase 2 · Eligible ({phase2Meta.total})</TabsTrigger>
              </TabsList>

              <TabsContent value="phase1" className="mt-4">
                <FacilitiesExportTable
                  rows={phase1Rows}
                  isRunning={ACTIVE_STATUSES.has(run.status)}
                  emptyMessage={
                    ACTIVE_STATUSES.has(run.status)
                      ? "Census still running — facility rows will appear here as they are found."
                      : "No facilities were discovered for this country."
                  }
                  title="Phase 1 · Discovery results"
                  description={`${
                    liveStats && ACTIVE_STATUSES.has(run.status)
                      ? liveStats.places_relevant_live
                      : phase1Meta.total
                  } facilities returned from Google Maps. Remove anything that doesn't belong — Phase 2 runs automatically once discovery completes.`}
                  onRemove={(placeId) => void handleRemovePlace(placeId)}
                  removingPlaceId={removingPlaceId}
                  headerExtra={
                    <button
                      type="button"
                      onClick={() => void handleDownloadExport("phase1")}
                      disabled={exportingPhase === "phase1" || phase1Meta.total === 0}
                      className="inline-flex items-center gap-2 rounded-xl border border-border px-3 py-1.5 text-xs font-semibold text-foreground transition hover:bg-muted/50 disabled:opacity-50"
                    >
                      {exportingPhase === "phase1" ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Download className="size-3.5" />
                      )}
                      Export Excel
                    </button>
                  }
                />
                <PaginationControls
                  meta={phase1Meta}
                  onPrev={() => setPhase1Offset((offset) => Math.max(0, offset - PHASE_PAGE_SIZE))}
                  onNext={() => setPhase1Offset((offset) => offset + PHASE_PAGE_SIZE)}
                />
              </TabsContent>

              <TabsContent value="phase2" className="mt-4">
                {run.phase2_status === "pending" ? (
                  <DreamPanel className="p-6 text-sm text-muted-foreground">
                    Phase 2 hasn't run yet. It starts automatically once Phase 1 discovery completes
                    — eligible facilities will appear here after the strict eligibility gate runs.
                  </DreamPanel>
                ) : run.phase2_status === "failed" ? (
                  <DreamPanel className="p-6 text-sm text-rose-600">
                    Phase 2 failed to complete. Check the run's error details, then retry from the
                    admin dashboard.
                  </DreamPanel>
                ) : run.phase2_status === "stalled" ? (
                  <DreamPanel className="p-6 text-sm text-amber-600">
                    Phase 2 hasn't reported progress in a while and may be stuck. It could still be
                    processing a slow batch — check back shortly, or ask an admin to verify the
                    worker before retrying.
                  </DreamPanel>
                ) : run.phase2_status === "awaiting_enrichment" ? (
                  <DreamPanel className="p-6 text-sm text-amber-600">
                    The eligibility gate kept candidates for this country, but they haven't been
                    enriched yet — click "Enrich with AI" above to classify them. This is not the
                    same as zero eligible facilities; nothing has been evaluated yet.
                  </DreamPanel>
                ) : run.phase2_status === "completed" && phase2Meta.total === 0 ? (
                  <DreamPanel className="p-6 text-sm text-muted-foreground">
                    Phase 2 completed — no facilities passed the eligibility gate for this country.
                  </DreamPanel>
                ) : (
                  <>
                    <FacilitiesExportTable
                      rows={phase2Rows}
                      isRunning={run.phase2_status === "running"}
                      emptyMessage={
                        run.phase2_status === "running"
                          ? "Running the eligibility gate — this can take a few minutes."
                          : "No facilities passed the eligibility gate for this country."
                      }
                      title="Phase 2 · Eligible facilities"
                      description="The final client-ready list, after the strict keep/drop gate and AI enrichment."
                      onEdit={handleStartEdit}
                      onSave={(place) => void handleSaveEdit(place)}
                      onCancel={handleCancelEdit}
                      editingPlaceId={editingPlaceId}
                      editDraft={editDraft}
                      onDraftChange={setEditDraft}
                      savingPlaceId={savingPlaceId}
                      onDelete={setDeleteCandidate}
                      headerExtra={
                        <button
                          type="button"
                          onClick={() => void handleDownloadExport("phase2")}
                          disabled={exportingPhase === "phase2" || phase2Meta.total === 0}
                          className="inline-flex items-center gap-2 rounded-xl border border-border px-3 py-1.5 text-xs font-semibold text-foreground transition hover:bg-muted/50 disabled:opacity-50"
                        >
                          {exportingPhase === "phase2" ? (
                            <Loader2 className="size-3.5 animate-spin" />
                          ) : (
                            <Download className="size-3.5" />
                          )}
                          Export Excel
                        </button>
                      }
                    />
                    <PaginationControls
                      meta={phase2Meta}
                      onPrev={() =>
                        setPhase2Offset((offset) => Math.max(0, offset - PHASE_PAGE_SIZE))
                      }
                      onNext={() => setPhase2Offset((offset) => offset + PHASE_PAGE_SIZE)}
                    />
                  </>
                )}
              </TabsContent>
            </Tabs>
            <AlertDialog
              open={deleteCandidate !== null}
              onOpenChange={(open) => {
                if (!open && !deleteInFlightRef.current) setDeleteCandidate(null);
              }}
            >
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>Delete {deleteCandidate?.canonical_name}?</AlertDialogTitle>
                  <AlertDialogDescription>
                    Are you sure you want to permanently delete this facility?
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel disabled={Boolean(deletingPlaceId)}>Cancel</AlertDialogCancel>
                  <AlertDialogAction
                    disabled={Boolean(deletingPlaceId)}
                    onClick={(event) => {
                      event.preventDefault();
                      void handleDeletePlace();
                    }}
                    className="bg-rose-600 text-white hover:bg-rose-700"
                  >
                    {deletingPlaceId ? <Loader2 className="size-3.5 animate-spin" /> : null}
                    Delete Row
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </>
        )}
      </DreamPageShell>
    </AppShell>
  );
}

function PaginationControls({
  meta,
  onPrev,
  onNext,
}: {
  meta: MapsPaginatedMeta;
  onPrev: () => void;
  onNext: () => void;
}) {
  if (meta.total <= meta.limit) return null;
  const from = meta.total === 0 ? 0 : meta.offset + 1;
  const to = Math.min(meta.total, meta.offset + meta.limit);
  return (
    <div className="mt-3 flex items-center justify-between text-sm text-muted-foreground">
      <span>
        Showing {from}–{to} of {meta.total}
      </span>
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onPrev}
          disabled={meta.offset === 0}
          className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium transition hover:bg-muted/50 disabled:opacity-40"
        >
          <ChevronLeft className="size-3.5" />
          Prev
        </button>
        <button
          type="button"
          onClick={onNext}
          disabled={meta.offset + meta.limit >= meta.total}
          className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium transition hover:bg-muted/50 disabled:opacity-40"
        >
          Next
          <ChevronRight className="size-3.5" />
        </button>
      </div>
    </div>
  );
}

function FacilitiesExportTable({
  rows,
  isRunning,
  emptyMessage,
  title,
  description,
  headerExtra,
  onRemove,
  removingPlaceId,
  onEdit,
  onSave,
  onCancel,
  editingPlaceId,
  editDraft,
  onDraftChange,
  savingPlaceId,
  onDelete,
}: {
  rows: ReturnType<typeof placeToExportRow>[];
  isRunning: boolean;
  emptyMessage: string;
  title: string;
  description: string;
  headerExtra?: React.ReactNode;
  onRemove?: (placeId: string) => void;
  removingPlaceId?: string | null;
  onEdit?: (place: MapsPlaceItem) => void;
  onSave?: (place: MapsPlaceItem) => void;
  onCancel?: () => void;
  editingPlaceId?: string | null;
  editDraft?: PlaceEditDraft | null;
  onDraftChange?: (draft: PlaceEditDraft) => void;
  savingPlaceId?: string | null;
  onDelete?: (place: MapsPlaceItem) => void;
}) {
  const hasRows = rows.length > 0;
  const showActions = Boolean(onRemove || onEdit);
  const columnCount = EXPORT_COLUMNS.length + (showActions ? 1 : 0);
  const actionLabel = onRemove && !onEdit ? "Remove" : onEdit && !onRemove ? "Edit" : "Actions";

  return (
    <DreamPanel className="p-0 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/80 px-5 py-4">
        <div>
          <h2 className="font-display text-base font-semibold text-foreground">{title}</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">{description}</p>
        </div>
        {headerExtra}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[1100px] border-collapse text-sm">
          <thead className="sticky top-0 z-10 bg-emerald-50/95 text-left text-[11px] uppercase tracking-[0.06em] text-emerald-900 dark:bg-emerald-950/90 dark:text-emerald-100">
            <tr className="border-b border-emerald-200/80 dark:border-emerald-900">
              {EXPORT_COLUMNS.map((column) => (
                <th key={column} className="px-3 py-2.5 font-semibold whitespace-nowrap">
                  {column}
                </th>
              ))}
              {showActions && (
                <th className="px-3 py-2.5 font-semibold whitespace-nowrap">{actionLabel}</th>
              )}
            </tr>
          </thead>
          <tbody>
            {!hasRows ? (
              <tr>
                <td colSpan={columnCount} className="px-5 py-8 text-sm text-muted-foreground">
                  {isRunning ? (
                    <span className="inline-flex items-center gap-2">
                      <Loader2 className="size-3.5 animate-spin" />
                      {emptyMessage}
                    </span>
                  ) : (
                    emptyMessage
                  )}
                </td>
              </tr>
            ) : (
              rows.map(({ place, cells }) => {
                const isEditing = Boolean(onEdit) && editingPlaceId === place.id;
                const isSaving = savingPlaceId === place.id;
                return (
                  <tr
                    key={place.id}
                    className={cn(
                      "border-b border-border/60 align-top",
                      "odd:bg-background even:bg-muted/15",
                      !place.export_eligible && "opacity-75",
                    )}
                  >
                    {EXPORT_COLUMNS.map((column) => (
                      <ExportTableCell
                        key={`${place.id}-${column}`}
                        column={column}
                        value={cells[column]}
                        draft={isEditing ? editDraft : null}
                        disabled={isSaving}
                        onDraftChange={isEditing ? onDraftChange : undefined}
                      />
                    ))}
                    {showActions && (
                      <td className="px-3 py-2.5 align-top">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {onEdit && isEditing ? (
                            <>
                              <button
                                type="button"
                                onClick={() => onSave?.(place)}
                                disabled={isSaving}
                                aria-label={`Save ${place.canonical_name}`}
                                className="inline-flex items-center gap-1 rounded-lg border border-border px-2 py-1 text-xs font-medium text-foreground transition hover:bg-muted/50 disabled:opacity-50"
                              >
                                {isSaving ? (
                                  <Loader2 className="size-3.5 animate-spin" />
                                ) : (
                                  <Check className="size-3.5" />
                                )}
                                Save
                              </button>
                              <button
                                type="button"
                                onClick={() => onDelete?.(place)}
                                disabled={isSaving}
                                aria-label={`Delete ${place.canonical_name}`}
                                className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2 py-1 text-xs font-medium text-white transition hover:bg-rose-700 disabled:opacity-50"
                              >
                                <Trash2 className="size-3.5" />
                                Delete Row
                              </button>
                              <button
                                type="button"
                                onClick={() => onCancel?.()}
                                disabled={isSaving}
                                aria-label="Cancel editing"
                                className="inline-flex items-center gap-1 rounded-lg border border-border px-2 py-1 text-xs font-medium text-muted-foreground transition hover:bg-muted/50 disabled:opacity-50"
                              >
                                <X className="size-3.5" />
                                Cancel
                              </button>
                            </>
                          ) : onEdit ? (
                            <button
                              type="button"
                              onClick={() => onEdit(place)}
                              disabled={Boolean(editingPlaceId) || isSaving}
                              aria-label={`Edit ${place.canonical_name}`}
                              className="inline-flex items-center gap-1 rounded-lg border border-border px-2 py-1 text-xs font-medium text-muted-foreground transition hover:text-foreground hover:bg-muted/50 disabled:opacity-50"
                            >
                              <Pencil className="size-3.5" />
                              Edit
                            </button>
                          ) : null}
                          {onRemove && (
                            <button
                              type="button"
                              onClick={() => onRemove(place.id)}
                              disabled={removingPlaceId === place.id}
                              aria-label={`Remove ${place.canonical_name}`}
                              className="inline-flex items-center gap-1 rounded-lg border border-border px-2 py-1 text-xs font-medium text-muted-foreground transition hover:border-rose-300 hover:text-rose-600 disabled:opacity-50"
                            >
                              {removingPlaceId === place.id ? (
                                <Loader2 className="size-3.5 animate-spin" />
                              ) : (
                                <Trash2 className="size-3.5" />
                              )}
                            </button>
                          )}
                        </div>
                      </td>
                    )}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </DreamPanel>
  );
}

function draftKeyForColumn(column: string): keyof PlaceEditDraft | null {
  switch (column) {
    case "Facility Name":
      return "canonical_name";
    case "Addictions Treated":
      return "addictions_treated";
    case "Location":
      return "formatted_address";
    case "Languages Spoken":
      return "languages_spoken";
    case "Website":
      return "official_website";
    case "Email":
      return "contact_email";
    case "Phone Number":
      return "international_phone_number";
    case "Treatment Price":
      return "treatment_price";
    case "Bed Count":
      return "bed_count";
    case "max_beds":
      return "max_beds";
    default:
      return null;
  }
}

const NUMERIC_COLUMNS = new Set(["Bed Count", "max_beds"]);

function ExportTableCell({
  column,
  value,
  draft,
  disabled,
  onDraftChange,
}: {
  column: string;
  value: string;
  draft?: PlaceEditDraft | null;
  disabled?: boolean;
  onDraftChange?: (draft: PlaceEditDraft) => void;
}) {
  const draftKey = draftKeyForColumn(column);
  const isEditing = Boolean(draft && onDraftChange && draftKey);

  if (isEditing && draft && onDraftChange && draftKey) {
    const fieldValue = draft[draftKey];
    const isMultiline = column === "Addictions Treated" || column === "Languages Spoken";
    const inputClass =
      "w-full min-w-[7rem] rounded-md border border-input bg-background px-2 py-1 text-sm text-foreground shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:opacity-50";
    return (
      <td className="min-w-[8rem] max-w-[18rem] px-3 py-2.5 align-top text-foreground">
        {isMultiline ? (
          <textarea
            rows={2}
            value={fieldValue}
            disabled={disabled}
            onChange={(event) => onDraftChange({ ...draft, [draftKey]: event.target.value })}
            className={cn(inputClass, "min-h-[2.5rem] resize-y")}
          />
        ) : (
          <input
            type={NUMERIC_COLUMNS.has(column) ? "number" : "text"}
            min={NUMERIC_COLUMNS.has(column) ? 0 : undefined}
            step={NUMERIC_COLUMNS.has(column) ? 1 : undefined}
            inputMode={NUMERIC_COLUMNS.has(column) ? "numeric" : undefined}
            value={fieldValue}
            disabled={disabled}
            onChange={(event) => onDraftChange({ ...draft, [draftKey]: event.target.value })}
            className={inputClass}
          />
        )}
      </td>
    );
  }

  const isPlaceholder = value === "Not Specified" || value === "Contact for pricing";
  const isWebsiteLink = column === "Website" && !isPlaceholder;
  const isEmailLink = column === "Email" && !isPlaceholder;

  return (
    <td className="min-w-[8rem] max-w-[18rem] px-3 py-2.5 align-top text-foreground">
      {isWebsiteLink ? (
        <a
          href={value}
          target="_blank"
          rel="noreferrer"
          className="inline-flex max-w-full items-start gap-1 text-primary hover:underline"
        >
          <span className="break-all">{value}</span>
          <ExternalLink className="mt-0.5 size-3 shrink-0" />
        </a>
      ) : isEmailLink ? (
        <a href={`mailto:${value}`} className="break-all text-primary hover:underline">
          {value}
        </a>
      ) : (
        <span
          className={cn(
            "block whitespace-pre-wrap break-words",
            isPlaceholder && "italic text-muted-foreground",
          )}
        >
          {value}
        </span>
      )}
    </td>
  );
}

function MapsRunHero({
  run,
  refreshing,
  enriching,
  onFindMissingWebsites,
  onEnrichWebsites,
}: {
  run: MapsCensusRunDetail;
  refreshing: boolean;
  enriching: boolean;
  onFindMissingWebsites: () => void;
  onEnrichWebsites: () => void;
}) {
  const [primary, secondary] = getFlagColors(run.country_code);
  const isSuccess = SUCCESS_STATUSES.has(run.status);
  const showFindMissingWebsites =
    isSuccess && run.places_classified_relevant > run.places_with_website;
  const showEnrichWebsites =
    isSuccess &&
    run.places_classified_relevant > 0 &&
    run.places_enriched < run.places_classified_relevant;

  return (
    <div className="dream-rise relative isolate overflow-hidden rounded-[1.75rem] border border-white/10 bg-slate-950 shadow-[0_16px_44px_oklch(0.2_0.06_240/0.35)]">
      {run.hero_image_url ? (
        <>
          <img
            src={run.hero_image_url}
            alt=""
            aria-hidden="true"
            className="absolute inset-0 size-full object-cover"
          />
          <div className="absolute inset-0 bg-gradient-to-t from-slate-950/92 via-slate-950/65 to-slate-950/25" />
        </>
      ) : (
        <>
          <div className="absolute inset-0 bg-gradient-to-br from-slate-950 via-slate-900 to-slate-950" />
          <div
            aria-hidden="true"
            className="absolute inset-0 opacity-90"
            style={{
              backgroundImage: `radial-gradient(120% 120% at 90% 8%, ${primary}66 0%, transparent 44%), radial-gradient(120% 120% at 4% 118%, ${secondary}55 0%, transparent 48%)`,
            }}
          />
        </>
      )}
      <CountryOutline
        countryCode={run.country_code}
        className="absolute -right-6 -top-10 h-[22rem] w-[22rem] opacity-90 sm:h-[26rem] sm:w-[26rem]"
      />

      <div className="relative flex flex-col gap-6 p-6 sm:p-8">
        <Link
          to="/maps"
          className="inline-flex w-fit items-center gap-2 text-sm text-white/70 transition hover:text-white"
        >
          <ArrowLeft className="size-3.5" />
          All Maps census runs
        </Link>

        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.32em] text-white/70">
              Maps Census
            </p>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <span aria-hidden="true" className="text-2xl leading-none">
                {countryFlagEmoji(run.country_code)}
              </span>
              <h1 className="font-display text-3xl font-semibold tracking-tight text-white sm:text-4xl">
                {run.state_name ? `${run.state_name}, ${run.country_name}` : run.country_name}
              </h1>
              {run.state_code && (
                <span className="rounded-md border border-white/20 bg-white/10 px-2.5 py-1 text-sm font-semibold text-white/90 backdrop-blur-sm">
                  {run.state_code}
                </span>
              )}
            </div>
            <p className="mt-2 max-w-2xl text-sm leading-relaxed text-white/75">
              Non-government inpatient addiction rehab census — private/NGO centers and private
              addictologues. Search keywords and export columns in spreadsheet view.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {showEnrichWebsites && (
              <button
                type="button"
                onClick={onEnrichWebsites}
                disabled={enriching}
                className="inline-flex items-center gap-2 rounded-xl bg-white/90 px-3.5 py-2 text-xs font-semibold text-slate-900 shadow-sm transition hover:bg-white disabled:opacity-50"
              >
                {enriching ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Sparkles className="size-3.5" />
                )}
                Enrich with AI
              </button>
            )}
            {showFindMissingWebsites && (
              <button
                type="button"
                onClick={onFindMissingWebsites}
                disabled={refreshing}
                className="inline-flex items-center gap-2 rounded-xl bg-white px-3.5 py-2 text-xs font-semibold text-slate-900 shadow-sm transition hover:bg-white/90 disabled:opacity-50"
              >
                {refreshing ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Sparkles className="size-3.5" />
                )}
                Find missing websites
              </button>
            )}
            <MapsRunStatusBadge status={run.status} />
          </div>
        </div>
      </div>
    </div>
  );
}

function MapsStatCard({
  icon,
  label,
  value,
  tone,
  emphasize,
  isLive,
}: {
  icon: React.ReactNode;
  label: string;
  value: string | number;
  tone: "teal" | "sky" | "amber" | "violet";
  emphasize?: boolean;
  isLive?: boolean;
}) {
  const tones: Record<typeof tone, string> = {
    teal: "bg-teal-100 text-teal-700",
    sky: "bg-sky-100 text-sky-700",
    amber: "bg-amber-100 text-amber-800",
    violet: "bg-indigo-100 text-indigo-700",
  };
  return (
    <div
      className={cn(
        "dream-rise relative overflow-hidden rounded-2xl border p-4 backdrop-blur-[2px]",
        emphasize
          ? "border-primary/25 bg-gradient-to-br from-teal-50/90 via-card to-sky-50 shadow-[0_12px_32px_oklch(0.55_0.1_240/0.1)]"
          : "border-border/90 bg-card/95 shadow-[0_8px_24px_oklch(0.45_0.04_240/0.06)]",
        isLive && "animate-pulse",
      )}
    >
      <div className="flex items-start justify-between">
        <span className={cn("grid size-9 place-items-center rounded-full", tones[tone])}>
          {icon}
        </span>
        {isLive && (
          <span className="text-[10px] font-semibold text-green-600 uppercase tracking-wider">
            LIVE
          </span>
        )}
      </div>
      <div className="mt-3 font-display text-2xl font-semibold tracking-tight text-foreground">
        {value}
      </div>
      <div className="mt-0.5 text-[11px] uppercase tracking-[0.1em] text-muted-foreground">
        {label}
      </div>
    </div>
  );
}
