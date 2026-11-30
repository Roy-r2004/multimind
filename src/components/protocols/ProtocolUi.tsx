import type { ReactNode } from "react";
import { Loader2 } from "lucide-react";
import { VendorLogo } from "@/components/chat/VendorLogo";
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
import { buttonVariants } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useModels } from "@/lib/models";
import { DEFAULT_PROTOCOL_MODEL_ID, TONE_STYLES, type StageTone } from "@/lib/protocols/status";
import { cn } from "@/lib/utils";

export function StatusPill({
  tone,
  children,
  className,
}: {
  tone: StageTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium",
        TONE_STYLES[tone].pill,
        className,
      )}
    >
      {tone === "running" && <Loader2 className="size-3 animate-spin" aria-hidden />}
      {children}
    </span>
  );
}

export function ProgressBar({
  value,
  tone = "running",
  label,
  className,
}: {
  /** 0–100, or null for an indeterminate bar. */
  value: number | null;
  tone?: StageTone;
  label: string;
  className?: string;
}) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={value ?? undefined}
      className={cn("relative h-1.5 w-full overflow-hidden rounded-full bg-primary/12", className)}
    >
      <div
        className={cn(
          "h-full rounded-full transition-[width] duration-700 ease-out",
          TONE_STYLES[tone].bar,
          value === null && "w-1/3 animate-pulse",
        )}
        style={value === null ? undefined : { width: `${Math.max(value, 4)}%` }}
      />
    </div>
  );
}

export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  destructive = false,
  onConfirm,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: ReactNode;
  confirmLabel: string;
  destructive?: boolean;
  onConfirm: () => void;
  children?: ReactNode;
}) {
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent className="rounded-2xl">
        <AlertDialogHeader>
          <AlertDialogTitle className="font-display tracking-tight">{title}</AlertDialogTitle>
          <AlertDialogDescription className="leading-relaxed">{description}</AlertDialogDescription>
        </AlertDialogHeader>
        {children}
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            className={destructive ? buttonVariants({ variant: "destructive" }) : undefined}
            onClick={onConfirm}
          >
            {confirmLabel}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/** One model per run (no councils). Lists the workspace's models plus the default. */
export function ModelSelect({
  value,
  onChange,
  disabled,
  className,
}: {
  value: string;
  onChange: (modelId: string) => void;
  disabled?: boolean;
  className?: string;
}) {
  const { models, modelById } = useModels();
  const ids = Array.from(
    new Set([DEFAULT_PROTOCOL_MODEL_ID, value, ...models.map((model) => model.id)]),
  ).filter(Boolean);
  const options = ids
    .map((id) => modelById(id))
    .filter((model) => model.id !== "unknown")
    .sort((a, b) => {
      if (a.id === DEFAULT_PROTOCOL_MODEL_ID) return -1;
      if (b.id === DEFAULT_PROTOCOL_MODEL_ID) return 1;
      return a.name.localeCompare(b.name);
    });

  return (
    <Select value={value} onValueChange={onChange} disabled={disabled}>
      <SelectTrigger
        aria-label="Model for this run"
        className={cn("h-9 min-w-0 rounded-lg bg-card sm:w-60", className)}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent className="z-[120] max-h-80">
        {options.map((model) => (
          <SelectItem key={model.id} value={model.id}>
            <span className="flex min-w-0 items-center gap-2">
              <VendorLogo vendor={model.vendor} className="size-4 shrink-0 rounded" />
              <span className="truncate">{model.name}</span>
              {model.id === DEFAULT_PROTOCOL_MODEL_ID && (
                <span className="shrink-0 text-xs text-muted-foreground">default</span>
              )}
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
