"""Markdown → Word (.docx) in the A3 layout of Chafic's original protocol files.

The styling follows ``Filings/AUD_Rehabilitation_Framework_A3-filtered.docx``: Aptos
10 pt body text in slate, bold navy headings, a title ruled underneath, and tables with
a dark navy header row (white bold text, repeated on every page), light banded rows
separated by hairlines, and rows that never split across pages. Pages are A3 landscape
with the original's margins, the title as a running header and "Page X of Y" in the
footer.

Supported Markdown: ``#`` to ``######`` headings, paragraphs with **bold**, *italic*
and ``code``, ``-``/``*``/``+`` and numbered lists (nested by indentation), GitHub
tables (``<br>`` becomes a line break; backslash escapes such as ``\\|`` are honoured),
blockquotes, horizontal rules, hard line breaks and fenced code blocks. A leading ``#``
heading is the document's title; as in the originals, a later ``#`` section that holds a
table starts on a new page, so its table starts at the top.
"""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO

from docx import Document
from docx.document import Document as DocumentObject
from docx.enum.section import WD_ORIENT
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Mm, Pt, RGBColor, Twips
from docx.text.paragraph import Paragraph

# --------------------------------------------------------------------------- layout

PAGE_WIDTH = Mm(420)
PAGE_HEIGHT = Mm(297)
# Margins of the original framework file, in twips (1/20 pt).
MARGIN_TOP = 964
MARGIN_BOTTOM = 907
MARGIN_SIDE = 1020
HEADER_FOOTER_DISTANCE = 454
CONTENT_WIDTH = int(PAGE_WIDTH.twips) - 2 * MARGIN_SIDE

BODY_FONT = "Aptos"
# The originals' font-table entry for Aptos (a sans family).
_APTOS_FONT_XML = (
    b'<w:font w:name="Aptos"><w:charset w:val="00"/><w:family w:val="swiss"/><w:pitch w:val="variable"/>'
    b'<w:sig w:usb0="20000287" w:usb1="00000003" w:usb2="00000000" w:usb3="00000000" w:csb0="0000019F"'
    b' w:csb1="00000000"/></w:font>'
)
CODE_FONT = "Consolas"
TEXT_COLOR = RGBColor(0x1F, 0x29, 0x37)
HEADING_COLOR = RGBColor(0x1B, 0x2B, 0x40)
TABLE_TEXT_COLOR = RGBColor(0x23, 0x2B, 0x35)
MUTED_COLOR = RGBColor(0x62, 0x77, 0x85)
ACCENT_COLOR = RGBColor(0x00, 0x7E, 0x87)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
HEADER_FILL = "263D52"
BAND_FILL = "F4F7F9"
ROW_RULE = "D9E1E7"
SECTION_RULE = "D5DEE6"
QUOTE_BAR = "60809A"

TABLE_TEXT_STYLE = "Table Text"
# (style, size pt, space before pt, space after pt)
HEADING_STYLES = (
    ("Title", 22, 0, 13),
    ("Heading 1", 19, 15, 8),
    ("Heading 2", 14.5, 15, 6),
    ("Heading 3", 12.5, 12, 5),
)

BULLET_INDENT, BULLET_HANGING = 340, 227
NUMBER_INDENT, NUMBER_HANGING = 493, 317
NESTED_STEP = 340

# Table column widths: a column gets a share of the page width in proportion to the
# square root of its average text length (long prose columns get more room, without
# crushing short ones), never less than its longest word needs.
CHAR_TWIPS = 95  # one character of 8.5 pt table text, generously
CELL_PADDING_TWIPS = 200
MAX_WORD_SHARE = 0.3

# Cell properties, copied into each cell (tcPr child order: tcBorders, shd, tcMar).
_W = nsdecls("w")
_ROW_RULE_XML = parse_xml(
    f'<w:tcBorders {_W}><w:bottom w:val="single" w:sz="4" w:space="0" w:color="{ROW_RULE}"/>'
    "</w:tcBorders>"
)
_HEADER_SHADING_XML = parse_xml(f'<w:shd {_W} w:val="clear" w:color="auto" w:fill="{HEADER_FILL}"/>')
_BAND_SHADING_XML = parse_xml(f'<w:shd {_W} w:val="clear" w:color="auto" w:fill="{BAND_FILL}"/>')


def _cell_margins(top: int, side: int, bottom: int) -> object:
    return parse_xml(
        f'<w:tcMar {_W}><w:top w:w="{top}" w:type="dxa"/><w:left w:w="{side}" w:type="dxa"/>'
        f'<w:bottom w:w="{bottom}" w:type="dxa"/><w:right w:w="{side}" w:type="dxa"/></w:tcMar>'
    )


_HEADER_MARGINS_XML = _cell_margins(100, 90, 100)
_BODY_MARGINS_XML = _cell_margins(65, 82, 65)

# --------------------------------------------------------------------------- inline markdown

# Backslash escapes are swapped for private-use characters before any parsing, so an
# escaped ``|`` never splits a table cell and an escaped ``*`` never starts emphasis.
_ESCAPABLE = "\\`*_{}[]()#+-.!|<>~"
_PRIVATE_BASE = 0xF000
_ESCAPE_RE = re.compile(r"\\([" + re.escape(_ESCAPABLE) + r"])")
_RESTORE = {_PRIVATE_BASE + ord(char): char for char in _ESCAPABLE}
_BREAK_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)

_INLINE_RE = re.compile(
    r"(?P<tick>`+)(?P<code>.+?)(?P=tick)"
    r"|\*\*\*(?P<bold_italic>\S(?:.*?\S)?)\*\*\*"
    r"|\*\*(?P<bold>\S(?:.*?\S)?)\*\*"
    r"|(?<!\w)__(?P<bold_us>\S(?:.*?\S)?)__(?!\w)"
    r"|\*(?P<italic>[^\s*](?:.*?[^\s*])?)\*"
    r"|(?<!\w)_(?P<italic_us>[^\s_](?:.*?[^\s_])?)_(?!\w)"
    r"|\[(?P<link>[^\]]+)\]\([^)\s]*(?:\s+\"[^\"]*\")?\)"
)


def _protect(text: str) -> str:
    return _ESCAPE_RE.sub(lambda m: chr(_PRIVATE_BASE + ord(m.group(1))), text)


def _restore(text: str) -> str:
    return text.translate(_RESTORE)


def _literal(text: str) -> str:
    """Plain text (e.g. the title) protected so no character in it reads as Markdown."""
    return "".join(chr(_PRIVATE_BASE + ord(c)) if c in _ESCAPABLE else c for c in text)


@dataclass(frozen=True, slots=True)
class _Span:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False


def _spans(text: str, *, bold: bool = False, italic: bool = False) -> Iterator[_Span]:
    """Inline spans of protected text; ``<br>`` becomes ``\\n`` (a line break in Word)."""
    position = 0
    for match in _INLINE_RE.finditer(text):
        if match.start() > position:
            yield _Span(_BREAK_RE.sub("\n", text[position : match.start()]), bold, italic)
        groups = match.groupdict()
        if groups["code"] is not None:
            yield _Span(groups["code"], bold, italic, code=True)
        elif groups["bold_italic"] is not None:
            yield from _spans(groups["bold_italic"], bold=True, italic=True)
        elif groups["bold"] is not None or groups["bold_us"] is not None:
            yield from _spans(groups["bold"] or groups["bold_us"], bold=True, italic=italic)
        elif groups["italic"] is not None or groups["italic_us"] is not None:
            yield from _spans(groups["italic"] or groups["italic_us"], bold=bold, italic=True)
        else:
            yield from _spans(groups["link"], bold=bold, italic=italic)
        position = match.end()
    if position < len(text):
        yield _Span(_BREAK_RE.sub("\n", text[position:]), bold, italic)


def _add_inline(
    paragraph: Paragraph,
    text: str,
    *,
    bold: bool = False,
    color: RGBColor | None = None,
) -> None:
    """Append protected inline Markdown to ``paragraph`` as formatted runs."""
    for span in _spans(text):
        if not span.text:
            continue
        run = paragraph.add_run(_restore(span.text))  # "\n" → <w:br/>, "\t" → <w:tab/>
        if bold or span.bold:
            run.bold = True
        if span.italic:
            run.italic = True
        if span.code:
            run.font.name = CODE_FONT
        if color is not None:
            run.font.color.rgb = color


# --------------------------------------------------------------------------- block markdown

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_BULLET_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_NUMBERED_RE = re.compile(r"^(\s*)(\d{1,9})[.)]\s+(.*)$")
_QUOTE_RE = re.compile(r"^\s{0,3}>\s?(.*)$")
_FENCE_RE = re.compile(r"^\s{0,3}(```|~~~)")
_RULE_RE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")


def _is_table_start(line: str, next_line: str | None) -> bool:
    return (
        next_line is not None
        and "|" in line
        and "|" in next_line
        and _TABLE_SEPARATOR_RE.match(next_line) is not None
    )


def _starts_block(line: str, next_line: str | None) -> bool:
    return bool(
        _HEADING_RE.match(line)
        or _BULLET_RE.match(line)
        or _NUMBERED_RE.match(line)
        or _QUOTE_RE.match(line)
        or _FENCE_RE.match(line)
        or _RULE_RE.match(line)
        or _is_table_start(line, next_line)
    )


def _next(lines: list[str], index: int) -> str | None:
    return lines[index + 1] if index + 1 < len(lines) else None


def _sections_with_tables(lines: list[str]) -> set[int]:
    """Line indexes of the ``#`` headings whose section contains a table."""
    found: set[int] = set()
    heading: int | None = None
    in_fence = False
    for index, line in enumerate(lines):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
        elif in_fence:
            continue
        elif (match := _HEADING_RE.match(line)) and len(match.group(1)) == 1:
            heading = index
        elif heading is not None and _is_table_start(line, _next(lines, index)):
            found.add(heading)
    return found


def _split_row(line: str) -> list[str]:
    cells = line.strip()
    if cells.startswith("|"):
        cells = cells[1:]
    if cells.endswith("|"):
        cells = cells[:-1]
    return [cell.strip() for cell in cells.split("|")]


def _alignment(separator_cell: str) -> WD_ALIGN_PARAGRAPH | None:
    cell = separator_cell.strip()
    if cell.startswith(":") and cell.endswith(":"):
        return WD_ALIGN_PARAGRAPH.CENTER
    if cell.endswith(":"):
        return WD_ALIGN_PARAGRAPH.RIGHT
    return None


def _column_widths(rows: list[list[str]], width: int = CONTENT_WIDTH) -> list[int]:
    """Twips per column, summing to ``width``."""
    columns = list(zip(*rows, strict=True))
    weights = [math.sqrt(max(sum(len(c) for c in col) / len(col), 1.0)) for col in columns]
    minimums = [
        min(
            max((len(word) for cell in col for word in cell.split()), default=1) * CHAR_TWIPS
            + CELL_PADDING_TWIPS,
            int(width * MAX_WORD_SHARE),
        )
        for col in columns
    ]
    if sum(minimums) >= width:
        # Too many columns for their longest words: share the width by that need alone.
        weights, minimums = [float(m) for m in minimums], [0] * len(columns)
    # Pin the columns whose share falls under their minimum, then share the rest by weight.
    fixed: dict[int, int] = {}
    while True:
        free = [i for i in range(len(columns)) if i not in fixed]
        remaining = width - sum(fixed.values())
        total = sum(weights[i] for i in free)
        shares = {i: remaining * weights[i] / total for i in free}
        short = {i: minimums[i] for i in free if shares[i] < minimums[i]}
        if not short:
            break
        fixed.update(short)
    widths = [fixed[i] if i in fixed else int(shares[i]) for i in range(len(columns))]
    widths[-1] += width - sum(widths)  # rounding
    return widths


_PBDR_SUCCESSORS = frozenset(
    qn(f"w:{tag}")
    for tag in (
        "shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct",
        "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd", "snapToGrid",
        "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc",
        "textDirection", "textAlignment", "textboxTightWrap", "outlineLvl", "divId",
        "cnfStyle", "rPr", "sectPr", "pPrChange",
    )
)


def _set_paragraph_border(
    paragraph: Paragraph, edge: str, *, size: int, space: int, color: str
) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    border = parse_xml(
        f'<w:pBdr {_W}><w:{edge} w:val="single" w:sz="{size}" w:space="{space}"'
        f' w:color="{color}"/></w:pBdr>'
    )
    # Schema order: pBdr comes before these pPr children.
    successor = next((child for child in p_pr if child.tag in _PBDR_SUCCESSORS), None)
    if successor is None:
        p_pr.append(border)
    else:
        successor.addprevious(border)


def _add_field(paragraph: Paragraph, instruction: str, *, size: Pt, color: RGBColor) -> None:
    """A field (PAGE, NUMPAGES) that Word recalculates whenever it lays out the pages."""
    pieces = (
        f'<w:fldChar {_W} w:fldCharType="begin"/>',
        f'<w:instrText {_W} xml:space="preserve"> {instruction} </w:instrText>',
        f'<w:fldChar {_W} w:fldCharType="separate"/>',
        None,  # the cached result shown until Word updates the field
        f'<w:fldChar {_W} w:fldCharType="end"/>',
    )
    for xml in pieces:
        run = paragraph.add_run("1" if xml is None else None)
        run.font.size = size
        run.font.color.rgb = color
        if xml is not None:
            run._r.append(parse_xml(xml))


class _Renderer:
    def __init__(self, document: DocumentObject, title: str, content_width: int) -> None:
        self.document = document
        self.title = title
        self.content_width = content_width
        self.has_content = False

    # ----------------------------------------------------------------- blocks

    def render(self, markdown: str) -> None:
        self.raw_lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        lines = [_protect(line) for line in self.raw_lines]
        first = next((index for index, line in enumerate(lines) if line.strip()), None)
        heading = _HEADING_RE.match(lines[first]) if first is not None else None
        if heading and len(heading.group(1)) == 1:
            self._eyebrow(self.title)
            self._paragraph(heading.group(2), style="Title")
            lines[first] = ""
        else:
            self._paragraph(_literal(self.title), style="Title")

        table_sections = _sections_with_tables(lines)
        i = 0
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                i += 1
            elif match := _HEADING_RE.match(line):
                # As in the originals, a "#" section built around a table starts a new page.
                new_page = i in table_sections and self.has_content
                style = f"Heading {min(len(match.group(1)), 3)}"
                paragraph = self._paragraph(match.group(2), style=style)
                paragraph.paragraph_format.page_break_before = new_page or None
                i += 1
            elif _FENCE_RE.match(line):
                i = self._code_block(lines, i)
            elif _is_table_start(line, _next(lines, i)):
                i = self._table(lines, i)
            elif _RULE_RE.match(line):
                self._rule()
                i += 1
            elif _QUOTE_RE.match(line):
                i = self._quote(lines, i)
            elif _BULLET_RE.match(line) or _NUMBERED_RE.match(line):
                i = self._list_item(lines, i)
            else:
                i = self._prose(lines, i)

    def _collect(self, lines: list[str], start: int, first_text: str) -> tuple[str, int]:
        """``first_text`` plus following lines until a blank line or a new block. A line
        ending in a backslash or two spaces is a hard line break, as in Markdown."""
        text = first_text.lstrip()
        i = start + 1
        while i < len(lines) and lines[i].strip():
            if _starts_block(lines[i], _next(lines, i)):
                break
            hard_break = text.endswith(("\\", "  "))
            text = text.rstrip().removesuffix("\\").rstrip() if hard_break else text.rstrip()
            text += ("\n" if hard_break else " ") + lines[i].strip()
            i += 1
        return text.strip(), i

    def _prose(self, lines: list[str], i: int) -> int:
        text, i = self._collect(lines, i, lines[i])
        self._paragraph(text)
        return i

    def _list_item(self, lines: list[str], i: int) -> int:
        bullet = _BULLET_RE.match(lines[i])
        if bullet:
            indent, marker, first = bullet.group(1), "•", bullet.group(2)
            left, hanging = BULLET_INDENT, BULLET_HANGING
        else:
            numbered = _NUMBERED_RE.match(lines[i])
            indent, marker, first = numbered.group(1), f"{numbered.group(2)}.", numbered.group(3)
            left, hanging = NUMBER_INDENT, NUMBER_HANGING
        text, i = self._collect(lines, i, first)
        left += NESTED_STEP * (len(indent.expandtabs(4)) // 2)
        paragraph = self.document.add_paragraph()
        paragraph_format = paragraph.paragraph_format
        paragraph_format.left_indent = Twips(left)
        paragraph_format.first_line_indent = Twips(-hanging)
        paragraph_format.space_after = Pt(4)
        paragraph_format.tab_stops.add_tab_stop(Twips(left))
        marker_run = paragraph.add_run(f"{marker}\t")
        if not bullet:
            marker_run.bold = True
            marker_run.font.color.rgb = HEADING_COLOR
        _add_inline(paragraph, text)
        self.has_content = True
        return i

    def _quote(self, lines: list[str], i: int) -> int:
        parts: list[str] = []
        while i < len(lines) and (match := _QUOTE_RE.match(lines[i])):
            parts.append(match.group(1).strip())
            i += 1
        # A blank "> " line separates paragraphs inside the quote.
        for text in " ".join(p if p else "\n\n" for p in parts).split("\n\n"):
            if not text.strip():
                continue
            paragraph = self._paragraph(text.strip())
            paragraph_format = paragraph.paragraph_format
            paragraph_format.left_indent = Twips(454)
            paragraph_format.right_indent = Twips(283)
            paragraph_format.space_before = Twips(40)
            paragraph_format.space_after = Twips(140)
            _set_paragraph_border(paragraph, "left", size=18, space=8, color=QUOTE_BAR)
        return i

    def _rule(self) -> None:
        paragraph = self.document.add_paragraph()
        paragraph.paragraph_format.space_before = Twips(60)
        paragraph.paragraph_format.space_after = Twips(180)
        _set_paragraph_border(paragraph, "bottom", size=6, space=1, color=SECTION_RULE)

    def _code_block(self, lines: list[str], i: int) -> int:
        fence = _FENCE_RE.match(lines[i]).group(1)
        body: list[str] = []
        i += 1
        while i < len(lines) and not lines[i].lstrip().startswith(fence):
            body.append(self.raw_lines[i])  # code is literal: no escapes, no emphasis
            i += 1
        paragraph = self.document.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(6)
        run = paragraph.add_run("\n".join(body))
        run.font.name = CODE_FONT
        run.font.size = Pt(9)
        self.has_content = True
        return i + 1

    def _table(self, lines: list[str], i: int) -> int:
        header = _split_row(lines[i])
        alignments = [_alignment(cell) for cell in _split_row(lines[i + 1])]
        body: list[list[str]] = []
        i += 2
        while i < len(lines) and lines[i].strip() and "|" in lines[i]:
            body.append(_split_row(lines[i]))
            i += 1
        columns = len(header)
        rows = [header]
        for row in body:
            if len(row) > columns:
                # Extra cells (an unescaped "|" in the text) stay in the last cell, not dropped.
                row = row[: columns - 1] + [" | ".join(row[columns - 1 :])]
            rows.append(row + [""] * (columns - len(row)))
        self._word_table(rows, (alignments + [None] * columns)[:columns])
        # A paragraph after every table, as in the originals: two adjacent Word tables merge.
        spacer = self.document.add_paragraph()
        spacer.paragraph_format.space_after = Twips(40)
        spacer.paragraph_format.line_spacing = 1.0
        return i

    def _word_table(
        self, rows: list[list[str]], alignments: list[WD_ALIGN_PARAGRAPH | None]
    ) -> None:
        widths = _column_widths(rows, self.content_width)
        table = self.document.add_table(rows=len(rows), cols=len(widths))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        for grid_col, width in zip(table._tbl.tblGrid.gridCol_lst, widths, strict=True):
            grid_col.w = Twips(width)
        # Set by id: ``paragraph.style = ...`` rescans every style per call (most of the time).
        style_id = self.document.styles[TABLE_TEXT_STYLE].style_id
        for index, (row, texts) in enumerate(zip(table.rows, rows, strict=True)):
            is_header = index == 0
            tr_pr = row._tr.get_or_add_trPr()
            tr_pr.append(parse_xml(f"<w:cantSplit {_W}/>"))  # rows never split across pages
            if is_header:
                tr_pr.append(parse_xml(f"<w:tblHeader {_W}/>"))  # repeated on every page
            # Banded from the second body row, as in the originals.
            banded = index % 2 == 0
            shading = _HEADER_SHADING_XML if is_header else _BAND_SHADING_XML if banded else None
            margins = _HEADER_MARGINS_XML if is_header else _BODY_MARGINS_XML
            cells = zip(row.cells, texts, widths, alignments, strict=True)
            for cell, text, width, alignment in cells:
                cell.width = Twips(width)
                tc_pr = cell._tc.get_or_add_tcPr()
                tc_pr.append(copy.deepcopy(_ROW_RULE_XML))
                if shading is not None:
                    tc_pr.append(copy.deepcopy(shading))
                tc_pr.append(copy.deepcopy(margins))
                paragraph = cell.paragraphs[0]
                paragraph._p.style = style_id
                if alignment is not None:
                    paragraph.alignment = alignment
                if is_header:
                    _add_inline(paragraph, text, bold=True, color=WHITE)
                else:
                    _add_inline(paragraph, text)
        self.has_content = True

    # ----------------------------------------------------------------- pieces

    def _paragraph(self, text: str, *, style: str | None = None) -> Paragraph:
        paragraph = self.document.add_paragraph(style=style)
        _add_inline(paragraph, text.strip())
        if style != "Title":
            self.has_content = True
        return paragraph

    def _eyebrow(self, text: str) -> None:
        paragraph = self.document.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(4)
        run = paragraph.add_run(text)
        run.bold = True
        run.font.all_caps = True
        run.font.size = Pt(8)
        run.font.color.rgb = ACCENT_COLOR


# --------------------------------------------------------------------------- document


def _setup_styles(document: DocumentObject) -> None:
    styles = document.styles
    normal = styles["Normal"]
    normal.font.name = BODY_FONT
    normal.font.size = Pt(10)
    normal.font.color.rgb = TEXT_COLOR
    normal.paragraph_format.space_after = Pt(6)
    for name, size, before, after in HEADING_STYLES:
        style = styles[name]
        style.font.bold = True
        style.font.italic = False
        style.font.size = Pt(size)
        style.font.color.rgb = HEADING_COLOR
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True
    table_text = styles.add_style(TABLE_TEXT_STYLE, WD_STYLE_TYPE.PARAGRAPH)
    table_text.base_style = normal
    table_text.font.size = Pt(8.5)
    table_text.font.color.rgb = TABLE_TEXT_COLOR
    table_text.paragraph_format.space_after = Pt(0)
    table_text.paragraph_format.line_spacing = 1.1


def _declare_body_font(document: DocumentObject) -> None:
    """List Aptos in the font table as a sans family, as the originals do, so Word or
    LibreOffice without Aptos substitutes a sans font instead of a serif one."""
    for rel in document.part.rels.values():
        if rel.reltype == RT.FONT_TABLE:
            part = rel.target_part
            part._blob = part.blob.replace(b"</w:fonts>", _APTOS_FONT_XML + b"</w:fonts>", 1)


def _setup_page(document: DocumentObject, title: str, *, landscape: bool) -> int:
    """Lay out an A3 page and return the usable content width in twips."""
    section = document.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE if landscape else WD_ORIENT.PORTRAIT
    section.page_width = PAGE_WIDTH if landscape else PAGE_HEIGHT
    section.page_height = PAGE_HEIGHT if landscape else PAGE_WIDTH
    section.top_margin = Twips(MARGIN_TOP)
    section.bottom_margin = Twips(MARGIN_BOTTOM)
    section.left_margin = section.right_margin = Twips(MARGIN_SIDE)
    section.header_distance = section.footer_distance = Twips(HEADER_FOOTER_DISTANCE)

    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    header.paragraph_format.space_after = Pt(0)
    run = header.add_run(title)
    run.bold = True
    run.font.all_caps = True
    run.font.size = Pt(7.5)
    run.font.color.rgb = MUTED_COLOR
    _set_paragraph_border(header, "bottom", size=4, space=4, color=ROW_RULE)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.paragraph_format.space_after = Pt(0)
    size = Pt(8.5)
    for piece in ("Page ", "PAGE", " of ", "NUMPAGES"):
        if piece.isupper():
            _add_field(footer, piece, size=size, color=MUTED_COLOR)
        else:
            run = footer.add_run(piece)
            run.font.size = size
            run.font.color.rgb = MUTED_COLOR
    return int(section.page_width.twips) - 2 * MARGIN_SIDE


def markdown_to_docx(markdown: str, *, title: str, landscape: bool = True) -> bytes:
    """Render a protocol document's Markdown as an A3 Word file (landscape by default;
    Chafic's framework original is A3 portrait, his resource plan A3 landscape)."""
    title = " ".join((title or "").split()) or "Document"
    document = Document()
    _declare_body_font(document)
    _setup_styles(document)
    content_width = _setup_page(document, title, landscape=landscape)
    # The template starts with no body paragraphs; remove any so the title is first.
    for paragraph in list(document.paragraphs):
        paragraph._p.getparent().remove(paragraph._p)
    _Renderer(document, title, content_width).render(markdown or "")

    properties = document.core_properties
    properties.title = title
    properties.author = properties.last_modified_by = "Protocol Builder"
    properties.created = properties.modified = datetime.now(UTC).replace(tzinfo=None)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
