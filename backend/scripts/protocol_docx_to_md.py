"""Convert the Protocol Builder source Word files into seed Markdown.

One-off converter, kept so the seed files can be regenerated when Chafic
sends a new version of a document. Standard library only (zipfile +
ElementTree), so it runs with ``python -I``.

Usage (from the repository root)::

    python -I backend/scripts/protocol_docx_to_md.py
    python -I backend/scripts/protocol_docx_to_md.py --filings Filings --out backend/app/protocols/seed
    python -I backend/scripts/protocol_docx_to_md.py --file some.docx --to some.md

Rules:

* ``Title`` and ``Heading N`` paragraphs become ``#`` / ``#`` x N headings.
* Paragraphs with Word list numbering become ``N. `` (numbered, using the
  document's own counters) or ``- `` (bulleted); a paragraph that starts with
  a typed bullet glyph also becomes ``- ``.
* Tables become GitHub tables: the first row is the header, followed by a
  ``|---|`` separator; paragraphs inside a cell are joined with ``<br>`` and
  ``|`` is escaped.
* Line breaks inside a body paragraph become Markdown hard breaks.
* Headers, footers, footnotes and drawings are dropped.

Inputs are our own Word files; ElementTree does not fetch external entities and
Python 3.12's expat guards against entity expansion.
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# Source file -> seed file name (paths relative to --filings / --out).
DEFAULT_MAPPING: dict[str, str] = {
    "Pathways_into_Addiction_A3.docx": "causes.md",
    "Actionable_Rehabilitation_Framework_A3.docx": "conditions.md",
    "AUD_Rehabilitation_Framework_A3-filtered.docx": "alcohol_framework.md",
    "AUD_Resource_Plan_A3.docx": "alcohol_resource_plan.md",
}

_HEADING_NAME = re.compile(r"^heading\s*(\d)$", re.IGNORECASE)
_TYPED_BULLET = re.compile(r"^[\u2022\u25e6\u25aa\u25cf\u2023\u2043]\s*")
_MD_ESCAPE = re.compile(r"([\\`*_])")


def _attr(el: ET.Element | None, name: str) -> str | None:
    if el is None:
        return None
    return el.get(W + name)


def _child_val(el: ET.Element | None, *path: str) -> str | None:
    node = el
    for tag in path:
        if node is None:
            return None
        node = node.find(W + tag)
    return _attr(node, "val")


class _Styles:
    """Maps paragraph style ids to a heading level (0 = not a heading)."""

    def __init__(self, xml: bytes | None) -> None:
        self._levels: dict[str, int] = {}
        if not xml:
            return
        root = ET.fromstring(xml)
        names: dict[str, str] = {}
        based_on: dict[str, str] = {}
        for style in root.findall(W + "style"):
            style_id = _attr(style, "styleId")
            if not style_id:
                continue
            names[style_id] = (_child_val(style, "name") or "").strip()
            parent = _child_val(style, "basedOn")
            if parent:
                based_on[style_id] = parent
        for style_id in names:
            self._levels[style_id] = self._resolve(style_id, names, based_on, set())

    @staticmethod
    def _own_level(style_id: str, name: str) -> int:
        if name.lower() == "title" or style_id.lower() == "title":
            return 1
        for candidate in (name, style_id):
            match = _HEADING_NAME.match(candidate.replace("Heading", "heading "))
            if match:
                return int(match.group(1))
        return 0

    def _resolve(self, style_id: str, names, based_on, seen: set[str]) -> int:
        level = self._own_level(style_id, names.get(style_id, ""))
        if level or style_id in seen or style_id not in based_on:
            return level
        seen.add(style_id)
        return self._resolve(based_on[style_id], names, based_on, seen)

    def heading_level(self, style_id: str | None) -> int:
        if not style_id:
            return 0
        return self._levels.get(style_id, self._own_level(style_id, ""))


class _Numbering:
    """Tracks Word list counters so numbered paragraphs keep their numbers."""

    def __init__(self, xml: bytes | None) -> None:
        # numId -> {ilvl: (numFmt, lvlText, start)}
        self._levels: dict[str, dict[int, tuple[str, str, int]]] = {}
        self._counters: dict[str, dict[int, int]] = {}
        if not xml:
            return
        root = ET.fromstring(xml)
        abstract: dict[str, dict[int, tuple[str, str, int]]] = {}
        for node in root.findall(W + "abstractNum"):
            abstract[_attr(node, "abstractNumId") or ""] = {
                int(_attr(lvl, "ilvl") or 0): self._level_def(lvl)
                for lvl in node.findall(W + "lvl")
            }
        for num in root.findall(W + "num"):
            num_id = _attr(num, "numId") or ""
            levels = dict(abstract.get(_child_val(num, "abstractNumId") or "", {}))
            for override in num.findall(W + "lvlOverride"):
                ilvl = int(_attr(override, "ilvl") or 0)
                lvl = override.find(W + "lvl")
                if lvl is not None:
                    levels[ilvl] = self._level_def(lvl)
                start = _child_val(override, "startOverride")
                if start is not None and ilvl in levels:
                    fmt, text, _ = levels[ilvl]
                    levels[ilvl] = (fmt, text, int(start))
            self._levels[num_id] = levels

    @staticmethod
    def _level_def(lvl: ET.Element) -> tuple[str, str, int]:
        return (
            _child_val(lvl, "numFmt") or "decimal",
            _child_val(lvl, "lvlText") or "",
            int(_child_val(lvl, "start") or 1),
        )

    def marker(self, num_id: str, ilvl: int) -> str | None:
        """Return the list marker for the next paragraph of this list."""
        levels = self._levels.get(num_id)
        if not levels or num_id == "0":
            return None
        fmt, text, start = levels.get(ilvl, ("bullet", "", 1))
        counters = self._counters.setdefault(num_id, {})
        counters[ilvl] = counters.get(ilvl, start - 1) + 1
        for deeper in [k for k in counters if k > ilvl]:
            del counters[deeper]
        if fmt in ("bullet", "none"):
            return "-"

        def render(match: re.Match[str]) -> str:
            level = int(match.group(1)) - 1
            return str(counters.get(level, levels.get(level, ("decimal", "", 1))[2]))

        label = re.sub(r"%(\d)", render, text).strip()
        if not label:
            return "-"
        # Markdown only understands "N." / "N)" as ordered markers; keep other
        # labels as literal text after a bullet.
        if re.fullmatch(r"\d+[.)]", label):
            return label
        return f"- {label}"


def _run_text(paragraph: ET.Element) -> str:
    """Visible text of a paragraph; line breaks become ``\\n``."""
    parts: list[str] = []
    for node in paragraph.iter():
        tag = node.tag
        if tag == W + "t":
            parts.append(node.text or "")
        elif tag == W + "tab":
            parts.append("\t")
        elif tag in (W + "br", W + "cr"):
            if _attr(node, "type") not in ("page", "column"):
                parts.append("\n")
        elif tag == W + "noBreakHyphen":
            parts.append("-")
    return "".join(parts)


def _escape(text: str) -> str:
    return _MD_ESCAPE.sub(r"\\\1", text)


def _clean(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\t", " ")
    lines = [re.sub(r"[ ]{2,}", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


class _Converter:
    def __init__(self, styles: _Styles, numbering: _Numbering) -> None:
        self.styles = styles
        self.numbering = numbering

    def paragraph(self, p: ET.Element) -> str:
        ppr = p.find(W + "pPr")
        text = _clean(_run_text(p))
        if not text:
            return ""
        level = self.styles.heading_level(_child_val(ppr, "pStyle"))
        if level:
            return "#" * min(level, 6) + " " + _escape(text.replace("\n", " "))

        marker = None
        num_pr = ppr.find(W + "numPr") if ppr is not None else None
        ilvl = 0
        if num_pr is not None:
            ilvl = int(_child_val(num_pr, "ilvl") or 0)
            marker = self.numbering.marker(_child_val(num_pr, "numId") or "0", ilvl)
        if marker is None and _TYPED_BULLET.match(text):
            marker = "-"
            text = _TYPED_BULLET.sub("", text, count=1)

        body = _escape(text)
        if body.startswith("#"):
            body = "\\" + body
        body = body.replace("\n", "\\\n")
        if marker is None:
            return body
        indent = "   " * ilvl
        return f"{indent}{marker} {body}"

    def cell(self, tc: ET.Element) -> str:
        pieces: list[str] = []
        for node in tc:
            if node.tag == W + "p":
                text = _clean(_run_text(node))
            elif node.tag == W + "tbl":
                # Nested tables are rare; keep their text, row by row.
                text = "\n".join(
                    " / ".join(self.cell(c) for c in row.findall(W + "tc"))
                    for row in node.findall(W + "tr")
                )
            elif node.tag == W + "sdt":
                content = node.find(W + "sdtContent")
                text = self.cell(content) if content is not None else ""
            else:
                continue
            if text:
                pieces.append(text)
        joined = "\n".join(pieces)
        return _escape(joined).replace("|", "\\|").replace("\n", "<br>")

    def table(self, tbl: ET.Element) -> str:
        rows: list[list[str]] = []
        for tr in tbl.findall(W + "tr"):
            cells: list[str] = []
            for tc in tr.findall(W + "tc"):
                text = self.cell(tc)
                span = int(_child_val(tc.find(W + "tcPr"), "gridSpan") or 1)
                cells.append(text)
                cells.extend([""] * (span - 1))
            rows.append(cells)
        if not rows:
            return ""
        width = max(len(r) for r in rows) or 1
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join(lines)

    def blocks(self, container: ET.Element) -> list[str]:
        out: list[str] = []
        for node in container:
            if node.tag == W + "p":
                block = self.paragraph(node)
            elif node.tag == W + "tbl":
                block = self.table(node)
            elif node.tag == W + "sdt":
                content = node.find(W + "sdtContent")
                out.extend(self.blocks(content) if content is not None else [])
                continue
            else:
                continue
            if block:
                out.append(block)
        return out


def docx_to_markdown(path: Path) -> str:
    """Convert one ``.docx`` file into Markdown text (ends with one newline)."""
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        document = ET.fromstring(archive.read("word/document.xml"))
        styles = _Styles(archive.read("word/styles.xml") if "word/styles.xml" in names else None)
        numbering = _Numbering(
            archive.read("word/numbering.xml") if "word/numbering.xml" in names else None
        )
    body = document.find(W + "body")
    if body is None:
        return ""
    blocks = _Converter(styles, numbering).blocks(body)
    return "\n\n".join(blocks).strip() + "\n"


def _write(text: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve()
    backend = here.parent.parent
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--filings", type=Path, default=backend.parent / "Filings")
    parser.add_argument("--out", type=Path, default=backend / "app" / "protocols" / "seed")
    parser.add_argument(
        "--file", type=Path, help="convert a single .docx instead of the default set"
    )
    parser.add_argument("--to", type=Path, help="output path for --file (default: stdout)")
    args = parser.parse_args(argv)

    if args.file:
        markdown = docx_to_markdown(args.file)
        if args.to:
            _write(markdown, args.to)
            print(f"{args.file} -> {args.to} ({len(markdown)} chars)")
        else:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stdout.write(markdown)
        return 0

    for source, target in DEFAULT_MAPPING.items():
        src = args.filings / source
        if not src.exists():
            print(f"missing: {src}", file=sys.stderr)
            return 1
        markdown = docx_to_markdown(src)
        _write(markdown, args.out / target)
        print(f"{src.name} -> {args.out / target} ({len(markdown)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
