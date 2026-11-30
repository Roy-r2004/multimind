import { useState } from "react";
import { BookOpenText, FileText, FlaskConical, Layers } from "lucide-react";
import { GlassCard } from "@/components/cinematic/PageChrome";
import { Modal } from "@/components/Modal";
import { DocumentReader } from "@/components/protocols/DocumentReader";
import { Button } from "@/components/ui/button";
import { protocolErrorMessage, useProtocolFile, useProtocolFiles } from "@/lib/protocols/queries";
import { formatChars } from "@/lib/protocols/status";
import type { ProtocolFileMeta, ProtocolFileRole } from "@/lib/protocols/types";

const ROLE_INFO: Record<
  ProtocolFileRole,
  { name: string; description: string; usedBy: string; order: number }
> = {
  causes: {
    name: "Causes",
    description:
      "Pathways into addiction: the domains that lead people into it, and how they combine.",
    usedBy: "Sent with every run",
    order: 1,
  },
  conditions: {
    name: "Conditions",
    description:
      "The actionable rehabilitation framework: 125 treatable conditions in 13 categories.",
    usedBy: "Sent with every run",
    order: 2,
  },
  example_framework: {
    name: "Alcohol framework",
    description:
      "The finished framework for alcohol. Every item is labelled Unchanged, Modified, Added or Removed.",
    usedBy: "The model for every framework",
    order: 3,
  },
  example_resource_plan: {
    name: "Alcohol resource plan",
    description:
      "The finished resource plan for alcohol: resource inventory and item-by-item coverage.",
    usedBy: "The model for every resource plan",
    order: 4,
  },
  extra: {
    name: "Reference file",
    description: "Extra reading attached to the example.",
    usedBy: "Reference only",
    order: 5,
  },
};

function ReaderSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Loading document">
      <div className="skeleton-shimmer h-7 w-2/5 rounded-md" />
      <div className="skeleton-shimmer h-4 w-4/5 rounded" />
      <div className="skeleton-shimmer h-4 w-3/5 rounded" />
      <div className="skeleton-shimmer mt-6 h-64 w-full rounded-xl" />
    </div>
  );
}

/** Full-screen-ish reader for one stored file (fixed documents, the example, extra files). */
export function FileReaderModal({
  fileId,
  title,
  onClose,
}: {
  fileId: string | null;
  title: string;
  onClose: () => void;
}) {
  const file = useProtocolFile(fileId);
  return (
    <Modal
      open={fileId !== null}
      onClose={onClose}
      title={title}
      size="xl"
      tone="dream"
      className="max-h-[94vh] max-w-6xl"
      bodyClassName="max-h-[calc(94vh-3.5rem)] px-4 py-6 sm:px-8"
    >
      {file.isPending ? (
        <ReaderSkeleton />
      ) : file.isError ? (
        <div className="py-10 text-center">
          <p className="text-sm text-rose-700">
            {protocolErrorMessage(file.error, "This document could not be loaded.")}
          </p>
          <Button className="mt-4" variant="outline" onClick={() => void file.refetch()}>
            Try again
          </Button>
        </div>
      ) : file.data.content_text.trim() ? (
        <DocumentReader markdown={file.data.content_text} />
      ) : (
        <p className="py-10 text-center text-sm text-muted-foreground">This file has no text.</p>
      )}
    </Modal>
  );
}

function roleIcon(role: ProtocolFileRole) {
  if (role === "causes") return Layers;
  if (role === "conditions") return BookOpenText;
  if (role === "extra") return FileText;
  return FlaskConical;
}

function FileRow({ file, onRead }: { file: ProtocolFileMeta; onRead: () => void }) {
  const info = ROLE_INFO[file.role];
  const Icon = roleIcon(file.role);
  const name = file.role === "extra" ? file.title : info.name;
  return (
    <li className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:gap-4">
      <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-primary/8 text-primary">
        <Icon className="size-5" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <p className="font-semibold text-foreground">{name}</p>
          {file.role !== "extra" && file.title && (
            <p className="truncate text-sm text-muted-foreground">{file.title}</p>
          )}
        </div>
        <p className="mt-0.5 text-[13px] leading-snug text-muted-foreground">{info.description}</p>
        <p className="mt-1.5 text-xs text-muted-foreground/90">
          {info.usedBy}, {formatChars(file.size_chars)}
        </p>
      </div>
      <Button variant="outline" size="sm" className="self-start sm:self-center" onClick={onRead}>
        Read
      </Button>
    </li>
  );
}

function FileGroup({
  title,
  files,
  onRead,
}: {
  title: string;
  files: ProtocolFileMeta[];
  onRead: (file: ProtocolFileMeta) => void;
}) {
  if (files.length === 0) return null;
  return (
    <section>
      <h3 className="mb-2.5 font-sans text-sm font-semibold text-foreground">{title}</h3>
      <GlassCard>
        <ul className="divide-y divide-border/80">
          {files.map((file) => (
            <FileRow key={file.id} file={file} onRead={() => onRead(file)} />
          ))}
        </ul>
      </GlassCard>
    </section>
  );
}

export function FixedDocumentsPanel() {
  const files = useProtocolFiles();
  const [reading, setReading] = useState<ProtocolFileMeta | null>(null);

  if (!files.data && !files.isError) {
    return (
      <GlassCard className="divide-y divide-border/80">
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex items-center gap-4 px-5 py-5">
            <div className="skeleton-shimmer size-10 rounded-xl" />
            <div className="flex-1 space-y-2">
              <div className="skeleton-shimmer h-4 w-32 rounded" />
              <div className="skeleton-shimmer h-3 w-3/4 rounded" />
            </div>
          </div>
        ))}
      </GlassCard>
    );
  }

  if (!files.data) {
    return (
      <GlassCard className="p-6">
        <p className="text-sm text-rose-700">
          {protocolErrorMessage(files.error, "The fixed documents could not be loaded.")}
        </p>
        <Button className="mt-4" variant="outline" onClick={() => void files.refetch()}>
          Try again
        </Button>
      </GlassCard>
    );
  }

  const sorted = [...files.data].sort(
    (a, b) => ROLE_INFO[a.role].order - ROLE_INFO[b.role].order || a.title.localeCompare(b.title),
  );
  const shared = sorted.filter((f) => f.role === "causes" || f.role === "conditions");
  const example = sorted.filter(
    (f) => f.role === "example_framework" || f.role === "example_resource_plan",
  );
  const extra = sorted.filter((f) => f.role === "extra");

  return (
    <div className="space-y-7">
      <p className="max-w-2xl text-sm leading-relaxed text-muted-foreground">
        These documents go with every run, in full. They can't be edited here.
      </p>
      {sorted.length === 0 ? (
        <GlassCard className="p-8 text-center text-sm text-muted-foreground">
          No documents have been loaded yet. They are added when Protocol Builder is set up for your
          organization.
        </GlassCard>
      ) : (
        <>
          <FileGroup title="Shared by every addiction" files={shared} onRead={setReading} />
          <FileGroup title="The alcohol example" files={example} onRead={setReading} />
          <FileGroup title="Alcohol's source files" files={extra} onRead={setReading} />
        </>
      )}
      <FileReaderModal
        fileId={reading?.id ?? null}
        title={
          reading ? (reading.role === "extra" ? reading.title : ROLE_INFO[reading.role].name) : ""
        }
        onClose={() => setReading(null)}
      />
    </div>
  );
}
