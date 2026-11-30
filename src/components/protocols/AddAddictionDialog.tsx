import { useRef, useState, type FormEvent } from "react";
import { useNavigate } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { FileText, Loader2, Paperclip, X } from "lucide-react";
import { toast } from "sonner";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { createAddiction, generateFramework, uploadAddictionFile } from "@/lib/protocols/api";
import { ADDICTION_FILE_ACCEPT, isAllowedAddictionFile } from "@/lib/protocols/files";
import {
  isConflict,
  protocolErrorMessage,
  protocolKeys,
  useProtocolSession,
} from "@/lib/protocols/queries";

type SubmitMode = "create" | "generate";

export function AddAddictionDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { requireAuth } = useProtocolSession();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [name, setName] = useState("");
  const [notes, setNotes] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<SubmitMode | null>(null);

  const trimmed = name.trim();

  function reset() {
    setName("");
    setNotes("");
    setFiles([]);
    setError(null);
  }

  function close() {
    if (busy) return;
    reset();
    onClose();
  }

  function addFiles(list: FileList | null) {
    if (!list) return;
    const picked = Array.from(list);
    const rejected = picked.filter((file) => !isAllowedAddictionFile(file));
    if (rejected.length > 0) {
      toast.error(`Only .txt, .md and .docx files can be attached (${rejected[0].name}).`);
    }
    setFiles((current) => {
      const names = new Set(current.map((file) => file.name));
      return [
        ...current,
        ...picked.filter((file) => isAllowedAddictionFile(file) && !names.has(file.name)),
      ];
    });
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  async function submit(mode: SubmitMode) {
    if (!trimmed || busy) return;
    setBusy(mode);
    setError(null);
    try {
      const auth = requireAuth();
      const created = await createAddiction(auth, {
        name: trimmed,
        notes: notes.trim() || null,
      });

      const failed: string[] = [];
      for (const file of files) {
        try {
          await uploadAddictionFile(auth, created.id, file);
        } catch {
          failed.push(file.name);
        }
      }
      if (failed.length > 0) {
        toast.error(
          `Couldn't attach ${failed.join(", ")}. Attach it again from ${trimmed}'s page.`,
        );
      }

      if (mode === "generate") {
        try {
          await generateFramework(auth, created.id);
        } catch (err) {
          toast.error(
            protocolErrorMessage(err, "The framework didn't start. Start it from the next page."),
          );
        }
      }

      await queryClient.invalidateQueries({ queryKey: protocolKeys.all });
      reset();
      onClose();
      void navigate({
        to: "/protocol-builder/$addictionId",
        params: { addictionId: created.id },
      });
    } catch (err) {
      setError(
        isConflict(err)
          ? `"${trimmed}" is already in your list. Open it from the cards instead.`
          : protocolErrorMessage(err, "The addiction could not be added. Try again."),
      );
    } finally {
      setBusy(null);
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void submit("generate");
  }

  return (
    <Modal open={open} onClose={close} title="Add an addiction" size="md" tone="dream">
      <form onSubmit={onSubmit} className="space-y-5">
        <div className="space-y-1.5">
          <Label htmlFor="protocol-addiction-name">Name</Label>
          <Input
            id="protocol-addiction-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. Opioids"
            maxLength={255}
            autoFocus
            autoComplete="off"
            className="h-10 rounded-lg bg-card"
          />
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="protocol-addiction-notes">
            Notes for the AI <span className="font-normal text-muted-foreground">(optional)</span>
          </Label>
          <Textarea
            id="protocol-addiction-notes"
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
            placeholder="e.g. include fentanyl and nitazenes"
            rows={3}
            className="rounded-lg bg-card"
          />
          <p className="text-xs text-muted-foreground">Sent with every run for this addiction.</p>
        </div>

        <div className="space-y-2">
          <p className="text-sm font-medium leading-none">
            Your own files <span className="font-normal text-muted-foreground">(optional)</span>
          </p>
          {files.length > 0 && (
            <ul className="space-y-1.5">
              {files.map((file) => (
                <li
                  key={file.name}
                  className="flex items-center gap-2 rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm"
                >
                  <FileText className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                  <span className="min-w-0 flex-1 truncate">{file.name}</span>
                  <button
                    type="button"
                    onClick={() => setFiles((current) => current.filter((f) => f !== file))}
                    className="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground"
                    aria-label={`Remove ${file.name}`}
                  >
                    <X className="size-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => fileInputRef.current?.click()}
          >
            <Paperclip />
            Attach files
          </Button>
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept={ADDICTION_FILE_ACCEPT}
            className="hidden"
            onChange={(event) => addFiles(event.target.files)}
          />
          <p className="text-xs text-muted-foreground">
            .txt, .md or .docx. Used as references, not as clinical authority.
          </p>
        </div>

        {error && (
          <p role="alert" className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">
            {error}
          </p>
        )}

        <div className="flex flex-col-reverse gap-2 border-t border-border pt-4 sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="outline"
            disabled={!trimmed || busy !== null}
            onClick={() => void submit("create")}
          >
            {busy === "create" && <Loader2 className="animate-spin" />}
            Create only
          </Button>
          <Button type="submit" disabled={!trimmed || busy !== null}>
            {busy === "generate" && <Loader2 className="animate-spin" />}
            Create and generate framework
          </Button>
        </div>
      </form>
    </Modal>
  );
}
