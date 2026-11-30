import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, FileText, Loader2, Paperclip, Pencil, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import { GlassCard } from "@/components/cinematic/PageChrome";
import { DocumentWorkspace } from "@/components/protocols/DocumentWorkspace";
import { FileReaderModal } from "@/components/protocols/FixedDocumentsPanel";
import { ConfirmDialog } from "@/components/protocols/ProtocolUi";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import {
  deleteAddiction,
  deleteProtocolFile,
  updateAddiction,
  uploadAddictionFile,
} from "@/lib/protocols/api";
import { ADDICTION_FILE_ACCEPT, isAllowedAddictionFile } from "@/lib/protocols/files";
import {
  isNotFound,
  protocolErrorMessage,
  protocolKeys,
  useAddiction,
  useProtocolSession,
} from "@/lib/protocols/queries";
import { addictionIsBusy, formatChars } from "@/lib/protocols/status";
import type { ProtocolAddictionDetail, ProtocolFileMeta } from "@/lib/protocols/types";

export const Route = createFileRoute("/protocol-builder/$addictionId")({
  head: () => ({ meta: [{ title: "Protocol Builder — MultiAI" }] }),
  component: AddictionWorkspacePage,
});

function NotesSection({ detail }: { detail: ProtocolAddictionDetail }) {
  const queryClient = useQueryClient();
  const { scope, requireAuth } = useProtocolSession();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(detail.notes ?? "");

  const save = useMutation({
    mutationFn: (notes: string | null) => updateAddiction(requireAuth(), detail.id, { notes }),
    onSuccess: async () => {
      setEditing(false);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: protocolKeys.addiction(scope, detail.id) }),
        queryClient.invalidateQueries({ queryKey: protocolKeys.addictions(scope) }),
      ]);
    },
    onError: (err) => toast.error(protocolErrorMessage(err, "The notes could not be saved.")),
  });

  return (
    <section className="min-w-0">
      <div className="flex min-h-8 items-center justify-between gap-2">
        <h2 className="font-sans text-sm font-semibold text-foreground">Notes for the AI</h2>
        {!detail.is_example && !editing && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setDraft(detail.notes ?? "");
              setEditing(true);
            }}
          >
            <Pencil />
            {detail.notes ? "Edit" : "Add notes"}
          </Button>
        )}
      </div>
      {editing ? (
        <div className="mt-1.5 space-y-2">
          <Textarea
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            rows={3}
            autoFocus
            placeholder="e.g. include fentanyl and nitazenes"
            aria-label="Notes for the AI"
            className="rounded-lg bg-card"
          />
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={save.isPending}
              onClick={() => save.mutate(draft.trim() || null)}
            >
              {save.isPending && <Loader2 className="animate-spin" />}
              Save notes
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">Used from the next run on.</p>
        </div>
      ) : detail.notes ? (
        <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-foreground/90">
          {detail.notes}
        </p>
      ) : (
        <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
          None yet. Add anything the AI should keep in mind for {detail.name}.
        </p>
      )}
    </section>
  );
}

function FilesSection({ detail }: { detail: ProtocolAddictionDetail }) {
  const queryClient = useQueryClient();
  const { scope, requireAuth } = useProtocolSession();
  const inputRef = useRef<HTMLInputElement>(null);
  const [reading, setReading] = useState<ProtocolFileMeta | null>(null);
  const [removing, setRemoving] = useState<ProtocolFileMeta | null>(null);

  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: protocolKeys.addiction(scope, detail.id) });

  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      const auth = requireAuth();
      const failed: string[] = [];
      for (const file of files) {
        try {
          await uploadAddictionFile(auth, detail.id, file);
        } catch {
          failed.push(file.name);
        }
      }
      return failed;
    },
    onSuccess: async (failed, files) => {
      if (failed.length > 0) toast.error(`Couldn't attach ${failed.join(", ")}.`);
      const added = files.length - failed.length;
      if (added > 0) toast.success(added === 1 ? "File attached" : `${added} files attached`);
      await refresh();
    },
  });

  const remove = useMutation({
    mutationFn: (fileId: string) => deleteProtocolFile(requireAuth(), fileId),
    onSuccess: async () => {
      toast.success("File removed");
      await refresh();
    },
    onError: (err) => toast.error(protocolErrorMessage(err, "The file could not be removed.")),
  });

  function onPick(list: FileList | null) {
    const picked = Array.from(list ?? []);
    if (inputRef.current) inputRef.current.value = "";
    const allowed = picked.filter(isAllowedAddictionFile);
    if (allowed.length < picked.length) {
      toast.error("Only .txt, .md and .docx files can be attached.");
    }
    if (allowed.length > 0) upload.mutate(allowed);
  }

  return (
    <section className="min-w-0">
      <div className="flex min-h-8 items-center justify-between gap-2">
        <h2 className="font-sans text-sm font-semibold text-foreground">
          {detail.is_example ? "Source files" : "Your files"}
        </h2>
        {!detail.is_example && (
          <>
            <Button
              variant="ghost"
              size="sm"
              disabled={upload.isPending}
              onClick={() => inputRef.current?.click()}
            >
              {upload.isPending ? <Loader2 className="animate-spin" /> : <Paperclip />}
              Attach
            </Button>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept={ADDICTION_FILE_ACCEPT}
              className="hidden"
              onChange={(event) => onPick(event.target.files)}
            />
          </>
        )}
      </div>
      {detail.extra_files.length === 0 ? (
        <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
          None. Attach .txt, .md or .docx files the AI should use as references.
        </p>
      ) : (
        <ul className="mt-1.5 flex flex-wrap gap-2">
          {detail.extra_files.map((file) => (
            <li
              key={file.id}
              className="flex max-w-full items-center rounded-lg border border-border bg-card text-sm"
            >
              <button
                type="button"
                onClick={() => setReading(file)}
                className="flex min-w-0 items-center gap-2 rounded-l-lg py-1.5 pl-2.5 pr-2 text-left hover:bg-accent"
                title={`Read ${file.title}`}
              >
                <FileText className="size-4 shrink-0 text-primary" aria-hidden />
                <span className="truncate">{file.title}</span>
                <span className="shrink-0 text-xs text-muted-foreground">
                  {formatChars(file.size_chars)}
                </span>
              </button>
              {!detail.is_example && (
                <button
                  type="button"
                  onClick={() => setRemoving(file)}
                  className="self-stretch rounded-r-lg border-l border-border px-2 text-muted-foreground hover:bg-rose-50 hover:text-rose-700"
                  aria-label={`Remove ${file.title}`}
                >
                  <X className="size-3.5" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <FileReaderModal
        fileId={reading?.id ?? null}
        title={reading?.title ?? ""}
        onClose={() => setReading(null)}
      />
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(open) => !open && setRemoving(null)}
        title={`Remove ${removing?.title ?? "this file"}?`}
        description="Later runs won't receive it. Drafts already written keep what they said."
        confirmLabel="Remove file"
        destructive
        onConfirm={() => removing && remove.mutate(removing.id)}
      />
    </section>
  );
}

function AddictionHeader({ detail }: { detail: ProtocolAddictionDetail }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { scope, requireAuth } = useProtocolSession();
  const [confirmDelete, setConfirmDelete] = useState(false);

  const remove = useMutation({
    mutationFn: () => deleteAddiction(requireAuth(), detail.id),
    onSuccess: async () => {
      toast.success(`${detail.name} deleted`);
      queryClient.removeQueries({ queryKey: protocolKeys.addiction(scope, detail.id) });
      await queryClient.invalidateQueries({ queryKey: protocolKeys.addictions(scope) });
      void navigate({ to: "/protocol-builder" });
    },
    onError: (err) => toast.error(protocolErrorMessage(err, `${detail.name} wasn't deleted.`)),
  });

  const showInputs = !detail.is_example || Boolean(detail.notes) || detail.extra_files.length > 0;

  return (
    <header>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <h1 className="font-display text-3xl font-semibold tracking-tight text-foreground sm:text-4xl">
            {detail.name}
          </h1>
          {detail.is_example && (
            <span className="rounded-full border border-primary/25 bg-primary/8 px-2.5 py-0.5 text-xs font-medium text-primary">
              Example for all others
            </span>
          )}
        </div>
        {!detail.is_example && (
          <Button
            variant="ghost"
            size="sm"
            className="text-muted-foreground hover:bg-rose-50 hover:text-rose-700"
            disabled={remove.isPending}
            onClick={() => setConfirmDelete(true)}
          >
            {remove.isPending ? <Loader2 className="animate-spin" /> : <Trash2 />}
            Delete
          </Button>
        )}
      </div>

      {showInputs && (
        <GlassCard className="mt-5 grid gap-5 p-4 sm:p-5 md:grid-cols-2 md:gap-8">
          <NotesSection detail={detail} />
          <FilesSection detail={detail} />
        </GlassCard>
      )}

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${detail.name}?`}
        description={
          addictionIsBusy(detail)
            ? "A run is going for it. Its drafts, corrections and files are deleted. Saved rules and copies in your Library stay."
            : "Its drafts, corrections and files are deleted. Saved rules and copies in your Library stay."
        }
        confirmLabel={`Delete ${detail.name}`}
        destructive
        onConfirm={() => remove.mutate()}
      />
    </header>
  );
}

function WorkspaceSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading">
      <div className="skeleton-shimmer h-9 w-48 rounded-lg" />
      <div className="skeleton-shimmer mt-5 h-24 w-full rounded-2xl" />
      <div className="skeleton-shimmer mt-6 h-16 w-full max-w-xl rounded-2xl" />
      <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="skeleton-shimmer h-[28rem] rounded-2xl" />
        <div className="skeleton-shimmer hidden h-[28rem] rounded-2xl lg:block" />
      </div>
    </div>
  );
}

function AddictionWorkspacePage() {
  const { addictionId } = Route.useParams();
  const queryClient = useQueryClient();
  const { scope } = useProtocolSession();
  const detail = useAddiction(addictionId);

  // When a draft changes (new version, finished, failed), refresh the version
  // lists and the cards so they agree with what the workspace shows.
  const signature = detail.data?.documents.map((doc) => `${doc.id}:${doc.status}`).join("|");
  const previousSignature = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (signature === undefined) return;
    if (previousSignature.current !== undefined && previousSignature.current !== signature) {
      void queryClient.invalidateQueries({
        queryKey: ["protocol", "versions", scope, addictionId],
      });
      void queryClient.invalidateQueries({ queryKey: protocolKeys.addictions(scope) });
    }
    previousSignature.current = signature;
  }, [signature, scope, addictionId, queryClient]);

  return (
    <div className="mx-auto w-full max-w-[96rem] px-4 py-6 md:px-8 md:py-8">
      <Link
        to="/protocol-builder"
        className="mb-5 inline-flex w-fit items-center gap-2 text-sm text-muted-foreground transition hover:text-primary"
      >
        <ArrowLeft className="size-3.5" aria-hidden />
        All addictions
      </Link>

      {detail.data ? (
        <div className="space-y-6">
          <AddictionHeader detail={detail.data} />
          <DocumentWorkspace key={detail.data.id} detail={detail.data} />
        </div>
      ) : detail.isError ? (
        <GlassCard className="mx-auto mt-6 max-w-lg p-8 text-center">
          {isNotFound(detail.error) ? (
            <>
              <p className="text-lg font-semibold text-foreground">This addiction isn't here</p>
              <p className="mt-2 text-sm text-muted-foreground">
                It may have been deleted. Pick another one from the list.
              </p>
              <Button asChild variant="outline" className="mt-5">
                <Link to="/protocol-builder">All addictions</Link>
              </Button>
            </>
          ) : (
            <>
              <p className="text-lg font-semibold text-foreground">This addiction didn't load</p>
              <p className="mt-2 text-sm text-muted-foreground">
                {protocolErrorMessage(detail.error, "The server didn't answer.")}
              </p>
              <Button className="mt-5" onClick={() => void detail.refetch()}>
                Try again
              </Button>
            </>
          )}
        </GlassCard>
      ) : (
        <WorkspaceSkeleton />
      )}
    </div>
  );
}
