import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import {
  EditorContent,
  NodeViewContent,
  NodeViewWrapper,
  ReactNodeViewRenderer,
  useEditor,
  type Editor,
  type ReactNodeViewProps,
} from "@tiptap/react";
import { Placeholder } from "@tiptap/extensions";
import { Table, TableKit } from "@tiptap/extension-table";
import { Markdown } from "@tiptap/markdown";
import StarterKit from "@tiptap/starter-kit";
import { Pencil, Trash2 } from "lucide-react";
import {
  decideComposerPaste,
  gfmTableBlockEndingAt,
  normalizeComposerMarkdown,
} from "@/lib/composerMarkdown";
import { cn } from "@/lib/utils";

export type ComposerMarkdownEditorHandle = {
  getMarkdown: () => string;
  setMarkdown: (markdown: string) => void;
  insertTranscript: (transcript: string) => boolean;
  focus: () => void;
};

type ComposerMarkdownEditorProps = {
  initialMarkdown: string;
  contentKey: string;
  disabled: boolean;
  placeholder: string;
  submitBlocked: boolean;
  onMarkdownChange: (markdown: string) => void;
  onSend: () => void;
};

const TABLE_CLASS =
  "w-full min-w-[36rem] table-auto border-separate border-spacing-0 text-left [&_tbody_tr:nth-child(even)]:bg-muted/30 [&_tbody_tr:last-child>td]:border-b-0 text-[0.8125rem]";
const TABLE_HEADER_CLASS =
  "sticky top-0 z-10 break-words border-b border-border bg-muted px-3 py-2 font-semibold whitespace-normal text-foreground [overflow-wrap:break-word] [&_a]:break-all [&_code]:break-all";
const TABLE_CELL_CLASS =
  "break-words border-b border-border/60 px-3 py-2 align-top whitespace-normal [overflow-wrap:break-word] [&_a]:break-all [&_code]:break-all";
const COMPOSER_MAX_HEIGHT_CLASS = "max-h-[360px]";

function firstTextPosInTable(editor: Editor, tablePos: number): number | null {
  const table = editor.state.doc.nodeAt(tablePos);
  if (!table) return null;
  let found: number | null = null;
  editor.state.doc.nodesBetween(tablePos, tablePos + table.nodeSize, (node, pos) => {
    if (found !== null) return false;
    if (node.isTextblock) {
      found = pos + 1;
      return false;
    }
    return true;
  });
  return found;
}

function focusComposerTable(editor: Editor, getPos: ReactNodeViewProps["getPos"]) {
  const tablePos = getPos();
  if (typeof tablePos !== "number") return;
  const textPos = firstTextPosInTable(editor, tablePos);
  if (textPos === null) return;
  editor.chain().focus().setTextSelection(textPos).run();
}

function ComposerTableNodeView({ editor, getPos, deleteNode, selected }: ReactNodeViewProps) {
  const [editing, setEditing] = useState(false);
  const editable = editor.isEditable;

  function startEditing() {
    if (!editable) return;
    setEditing(true);
    focusComposerTable(editor, getPos);
  }

  function runTableCommand(command: () => void) {
    if (!editable) return;
    const tablePos = getPos();
    const table = typeof tablePos === "number" ? editor.state.doc.nodeAt(tablePos) : null;
    const { from } = editor.state.selection;
    const selectionInsideTable =
      typeof tablePos === "number" &&
      Boolean(table) &&
      from >= tablePos &&
      from <= tablePos + (table?.nodeSize ?? 0);
    if (!selectionInsideTable) focusComposerTable(editor, getPos);
    else editor.commands.focus();
    command();
  }

  return (
    <NodeViewWrapper className="composer-table-block" data-composer-table="">
      <div
        className="mb-1 flex flex-wrap items-center justify-end gap-1"
        contentEditable={false}
        data-composer-table-controls=""
      >
        <button
          type="button"
          title="Edit table"
          aria-label="Edit table"
          disabled={!editable}
          onMouseDown={(event) => event.preventDefault()}
          onClick={startEditing}
          className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[0.6875rem] font-medium text-muted-foreground transition hover:bg-accent hover:text-foreground disabled:opacity-40"
        >
          <Pencil className="size-3" aria-hidden />
          Edit
        </button>
        <button
          type="button"
          title="Delete table"
          aria-label="Delete table"
          disabled={!editable}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => {
            if (!editable) return;
            deleteNode();
          }}
          className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[0.6875rem] font-medium text-muted-foreground transition hover:bg-accent hover:text-foreground disabled:opacity-40"
        >
          <Trash2 className="size-3" aria-hidden />
          Delete table
        </button>
      </div>
      {editing || selected ? (
        <div
          className="mb-2 flex flex-wrap items-center gap-1 rounded-lg border border-border bg-muted/30 p-1"
          contentEditable={false}
        >
          <TableToolbarButton
            label="Add row"
            onClick={() => runTableCommand(() => editor.chain().focus().addRowAfter().run())}
          />
          <TableToolbarButton
            label="Add column"
            onClick={() => runTableCommand(() => editor.chain().focus().addColumnAfter().run())}
          />
          <TableToolbarButton
            label="Delete row"
            onClick={() => runTableCommand(() => editor.chain().focus().deleteRow().run())}
          />
          <TableToolbarButton
            label="Delete column"
            onClick={() => runTableCommand(() => editor.chain().focus().deleteColumn().run())}
          />
        </div>
      ) : null}
      <div className="tableWrapper">
        <table className={TABLE_CLASS}>
          <NodeViewContent<"tbody"> as="tbody" />
        </table>
      </div>
    </NodeViewWrapper>
  );
}

const ComposerTable = Table.extend({
  addNodeView() {
    return ReactNodeViewRenderer(ComposerTableNodeView);
  },
});

function readEditorMarkdown(editor: Editor | null, fallback: string): string {
  if (!editor) return fallback;
  return normalizeComposerMarkdown(editor.getMarkdown());
}

function setEditorMarkdown(editor: Editor, markdown: string) {
  editor.commands.setContent(markdown, { contentType: "markdown", emitUpdate: false });
}

function transcriptContent(text: string) {
  const lines = text.split("\n");
  const content: Array<{ type: "text"; text: string } | { type: "hardBreak" }> = [];
  lines.forEach((line, index) => {
    if (line) content.push({ type: "text", text: line });
    if (index < lines.length - 1) content.push({ type: "hardBreak" });
  });
  return content;
}

function insertPlainTranscript(editor: Editor, transcript: string): boolean {
  const text = transcript.trim();
  if (!text) return false;

  const current = readEditorMarkdown(editor, "");
  if (!current.trim()) {
    setEditorMarkdown(editor, text);
    editor.commands.focus("end");
    return true;
  }

  const { from, to } = editor.state.selection;
  const beforeChar =
    from > 0 ? editor.state.doc.textBetween(Math.max(0, from - 1), from, "", "") : "";
  const afterChar =
    to < editor.state.doc.content.size
      ? editor.state.doc.textBetween(to, Math.min(editor.state.doc.content.size, to + 1), "", "")
      : "";
  const replacing = to > from;
  const prefix = replacing || !beforeChar || /\s$/.test(beforeChar) ? "" : " ";
  const suffix = replacing || !afterChar || /^[\s.,!?;:)\]}]/.test(afterChar) ? "" : " ";

  editor
    .chain()
    .focus()
    .insertContentAt({ from, to }, transcriptContent(`${prefix}${text}${suffix}`))
    .run();
  return true;
}

function convertTypedTable(editor: Editor): boolean {
  const { $from } = editor.state.selection;
  if ($from.parent.type.name !== "paragraph") return false;
  if (editor.isActive("table") || editor.isActive("codeBlock") || editor.isActive("listItem")) {
    return false;
  }

  const parentDepth = $from.depth - 1;
  if (parentDepth < 0) return false;
  const parent = $from.node(parentDepth);
  const index = $from.index(parentDepth);
  const lines: string[] = [];

  for (let i = 0; i <= index; i += 1) {
    const node = parent.child(i);
    lines.push(node.type.name === "paragraph" ? node.textContent : "");
  }

  const block = gfmTableBlockEndingAt(lines, index);
  if (!block) return false;

  let from = $from.start(parentDepth);
  for (let i = 0; i < block.start; i += 1) {
    from += parent.child(i).nodeSize;
  }
  let to = from;
  for (let i = block.start; i <= block.end; i += 1) {
    to += parent.child(i).nodeSize;
  }

  editor
    .chain()
    .focus()
    .insertContentAt({ from, to }, block.markdown, { contentType: "markdown" })
    .run();
  return true;
}

function handleComposerPaste(editor: Editor, event: ClipboardEvent): boolean {
  const clipboard = event.clipboardData;
  if (!clipboard || editor.isActive("codeBlock")) return false;

  const html = clipboard.getData("text/html");
  const plain = clipboard.getData("text/plain");
  const decision = decideComposerPaste(html, plain);
  if (decision.action !== "markdown") return false;

  event.preventDefault();
  editor.commands.insertContent(decision.markdown, { contentType: "markdown" });
  return true;
}

export const ComposerMarkdownEditor = forwardRef<
  ComposerMarkdownEditorHandle,
  ComposerMarkdownEditorProps
>(function ComposerMarkdownEditor(
  { initialMarkdown, contentKey, disabled, placeholder, submitBlocked, onMarkdownChange, onSend },
  ref,
) {
  const markdownRef = useRef(initialMarkdown);
  const initialMarkdownRef = useRef(initialMarkdown);
  const placeholderRef = useRef(placeholder);
  const submitBlockedRef = useRef(submitBlocked);
  const onMarkdownChangeRef = useRef(onMarkdownChange);
  const onSendRef = useRef(onSend);
  const editorRef = useRef<Editor | null>(null);

  initialMarkdownRef.current = initialMarkdown;
  placeholderRef.current = placeholder;
  submitBlockedRef.current = submitBlocked;
  onMarkdownChangeRef.current = onMarkdownChange;
  onSendRef.current = onSend;

  const editor = useEditor({
    immediatelyRender: false,
    shouldRerenderOnTransaction: true,
    editable: !disabled,
    content: initialMarkdown,
    contentType: "markdown",
    extensions: [
      StarterKit.configure({
        heading: { levels: [1, 2, 3, 4] },
        link: {
          openOnClick: false,
          autolink: true,
          defaultProtocol: "https",
        },
      }),
      TableKit.configure({
        table: false,
        tableHeader: { HTMLAttributes: { class: TABLE_HEADER_CLASS } },
        tableCell: { HTMLAttributes: { class: TABLE_CELL_CLASS } },
      }),
      ComposerTable.configure({
        resizable: false,
        HTMLAttributes: { class: TABLE_CLASS },
      }),
      Markdown.configure({
        markedOptions: { gfm: true, breaks: true },
      }),
      Placeholder.configure({
        placeholder: () => placeholderRef.current,
        showOnlyWhenEditable: false,
      }),
    ],
    editorProps: {
      attributes: {
        class: "composer-markdown-editor outline-none",
        spellcheck: "true",
        autocorrect: "on",
        autocapitalize: "sentences",
        "aria-label": "Message",
        "data-testid": "chat-composer-editor",
      },
      handlePaste: (_view, event) => {
        const current = editorRef.current;
        if (!current) return false;
        return handleComposerPaste(current, event);
      },
      handleKeyDown: (_view, event) => {
        const current = editorRef.current;
        if (!current) return false;

        if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
          event.preventDefault();
          const value = readEditorMarkdown(current, markdownRef.current);
          if (!value.trim() || submitBlockedRef.current) return true;
          onSendRef.current();
          return true;
        }

        if (
          event.key === "Enter" &&
          !event.shiftKey &&
          !event.altKey &&
          !event.ctrlKey &&
          !event.metaKey
        ) {
          if (convertTypedTable(current)) {
            event.preventDefault();
            return true;
          }
          if (
            current.isActive("paragraph") &&
            !current.isActive("listItem") &&
            !current.isActive("table") &&
            !current.isActive("codeBlock") &&
            !current.isActive("blockquote") &&
            !current.isActive("heading")
          ) {
            event.preventDefault();
            current.commands.setHardBreak();
            return true;
          }
        }

        return false;
      },
    },
    onUpdate: ({ editor: current }) => {
      const markdown = readEditorMarkdown(current, "");
      markdownRef.current = markdown;
      onMarkdownChangeRef.current(markdown);
    },
  });

  editorRef.current = editor;

  useEffect(() => {
    if (!editor) return;
    editor.setEditable(!disabled);
  }, [disabled, editor]);

  useEffect(() => {
    if (!editor) return;
    const next = initialMarkdownRef.current;
    markdownRef.current = next;
    if (readEditorMarkdown(editor, "") === next) return;
    setEditorMarkdown(editor, next);
  }, [editor, contentKey]);

  useImperativeHandle(
    ref,
    () => ({
      getMarkdown: () => readEditorMarkdown(editorRef.current, markdownRef.current),
      setMarkdown: (markdown: string) => {
        markdownRef.current = markdown;
        const current = editorRef.current;
        if (!current) return;
        setEditorMarkdown(current, markdown);
      },
      insertTranscript: (transcript: string) => {
        const current = editorRef.current;
        if (!current) return false;
        const inserted = insertPlainTranscript(current, transcript);
        if (!inserted) return false;
        const markdown = readEditorMarkdown(current, "");
        markdownRef.current = markdown;
        onMarkdownChangeRef.current(markdown);
        return true;
      },
      focus: () => {
        editorRef.current?.commands.focus("end");
      },
    }),
    [],
  );

  return (
    <div
      className={cn(
        `composer-markdown ${COMPOSER_MAX_HEIGHT_CLASS} min-h-[3.5rem] overflow-y-auto px-4 pt-3 pb-2`,
        disabled && "opacity-50",
      )}
    >
      <EditorContent editor={editor} />
      {!editor ? <p className="text-lg text-muted-foreground">{placeholder}</p> : null}
    </div>
  );
});

function TableToolbarButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      className="rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-accent hover:text-foreground"
      onMouseDown={(event) => event.preventDefault()}
      onClick={onClick}
    >
      {label}
    </button>
  );
}
