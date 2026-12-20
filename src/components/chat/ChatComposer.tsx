import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Loader2, Send, Square } from "lucide-react";
import {
  ComposerMarkdownEditor,
  type ComposerMarkdownEditorHandle,
} from "@/components/chat/ComposerMarkdownEditor";
import { composerValueAfterStop } from "@/lib/chatStop";
import { readComposerDraft, writeComposerDraft } from "@/lib/composerInput";

export type ChatComposerHandle = {
  getValue: () => string;
  setValue: (value: string) => void;
  replaceValue: (value: string) => void;
  insertTranscript: (transcript: string) => boolean;
  restoreAfterStop: (stoppedPrompt: string) => void;
  focus: () => void;
};

type ChatComposerProps = {
  draftStorageKey: string;
  disabled: boolean;
  placeholder: string;
  /** All send blockers except empty composer text (checked locally). */
  submitBlocked: boolean;
  showStop: boolean;
  stopBusy: boolean;
  onSend: () => void;
  onStop: () => void;
  startActions: ReactNode;
  endActions: ReactNode;
};

export const ChatComposer = forwardRef<ChatComposerHandle, ChatComposerProps>(function ChatComposer(
  {
    draftStorageKey,
    disabled,
    placeholder,
    submitBlocked,
    showStop,
    stopBusy,
    onSend,
    onStop,
    startActions,
    endActions,
  },
  ref,
) {
  const [input, setInput] = useState("");
  const inputRef = useRef(input);
  const draftStorageKeyRef = useRef(draftStorageKey);
  const editorRef = useRef<ComposerMarkdownEditorHandle | null>(null);

  inputRef.current = input;
  draftStorageKeyRef.current = draftStorageKey;

  const persistValue = useCallback((value: string) => {
    setInput(value);
    writeComposerDraft(draftStorageKeyRef.current, value);
  }, []);

  useEffect(() => {
    const draft = readComposerDraft(draftStorageKey);
    setInput(draft);
    let cancelled = false;
    const applyDraft = () => {
      if (cancelled) return;
      if (editorRef.current) {
        editorRef.current.setMarkdown(draft);
        return;
      }
      window.requestAnimationFrame(applyDraft);
    };
    applyDraft();
    return () => {
      cancelled = true;
    };
  }, [draftStorageKey]);

  useImperativeHandle(
    ref,
    () => ({
      getValue: () => editorRef.current?.getMarkdown() ?? inputRef.current,
      setValue: (value: string) => {
        persistValue(value);
        editorRef.current?.setMarkdown(value);
      },
      replaceValue: (value: string) => {
        setInput(value);
        editorRef.current?.setMarkdown(value);
      },
      insertTranscript: (transcriptValue: string) => {
        const inserted = editorRef.current?.insertTranscript(transcriptValue) ?? false;
        if (!inserted) return false;
        const next = editorRef.current?.getMarkdown() ?? inputRef.current;
        persistValue(next);
        window.requestAnimationFrame(() => {
          editorRef.current?.focus();
        });
        return true;
      },
      restoreAfterStop: (stoppedPrompt: string) => {
        const restored = composerValueAfterStop(inputRef.current, stoppedPrompt);
        if (restored !== inputRef.current) {
          persistValue(restored);
          editorRef.current?.setMarkdown(restored);
        }
      },
      focus: () => {
        editorRef.current?.focus();
      },
    }),
    [persistValue],
  );

  return (
    <div className="rounded-[1.35rem] border border-border/90 bg-card/95 shadow-[0_8px_28px_oklch(0.45_0.04_240/0.08)] ring-1 ring-primary/5">
      <ComposerMarkdownEditor
        ref={editorRef}
        initialMarkdown={input}
        contentKey={draftStorageKey}
        disabled={disabled}
        placeholder={placeholder}
        submitBlocked={submitBlocked}
        onMarkdownChange={persistValue}
        onSend={onSend}
      />
      <div className="flex flex-wrap items-center gap-1 px-2 pb-2">
        {startActions}
        <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1">
          {endActions}
          {showStop ? (
            <button
              type="button"
              onClick={onStop}
              disabled={stopBusy}
              aria-label="Stop generating"
              className="inline-flex items-center gap-2 rounded-xl bg-destructive px-3.5 py-2 text-sm font-medium text-destructive-foreground shadow-sm hover:bg-destructive/90 disabled:opacity-40"
            >
              {stopBusy ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Square className="size-3.5 fill-current" />
              )}
              {stopBusy ? "Stopping..." : "Stop generating"}
            </button>
          ) : (
            <button
              type="button"
              onClick={onSend}
              disabled={!input.trim() || submitBlocked}
              className="inline-flex items-center gap-2 rounded-xl bg-primary px-3.5 py-2 text-sm font-medium text-primary-foreground shadow-sm hover:bg-primary/90 disabled:opacity-40"
            >
              <Send className="size-3.5" />
              Send
            </button>
          )}
        </div>
      </div>
    </div>
  );
});
