"""Word export: A3 landscape layout, Markdown tables as Word tables, the export endpoint,
and the Word copy saved to the Library when a document is approved."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document
from docx.enum.section import WD_ORIENT
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.dependencies import AuthContext
from app.db.models import LibraryItem, LibraryItemLabel, LibraryLabel, ProtocolDocument
from app.protocols import service
from app.protocols.docx_export import markdown_to_docx
from app.services.attachment_types import DOCX_CONTENT_TYPE
from tests.test_protocol_api import BASE, _client_for, _member
from tests.test_protocol_generation import done_parts, make_addiction, make_document, seed_protocol_basics

SEED = Path(__file__).resolve().parents[1] / "app" / "protocols" / "seed"
ITEM_ROW = re.compile(r"^(\d+|A\d+) —")


@pytest.fixture(autouse=True)
def _protocol_access_and_library_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    settings = get_settings()
    monkeypatch.setattr(settings, "protocol_builder_org_slugs", "org-one")
    monkeypatch.setattr(settings, "protocol_builder_member_emails", "chafic@gmail.com")
    library_dir = tmp_path / "library"
    monkeypatch.setattr(settings, "library_file_dir", str(library_dir))
    return library_dir


def _open(data: bytes):
    return Document(BytesIO(data))


async def _approved_example_document(db: AsyncSession, auth: AuthContext, example, kind: str) -> ProtocolDocument:
    """As the seeder leaves the Alcohol example: approved v1, full text, no parts."""
    seed_file = "alcohol_framework.md" if kind == "framework" else "alcohol_resource_plan.md"
    doc = ProtocolDocument(
        org_id=auth.org_id,
        addiction_id=example.id,
        kind=kind,
        version=1,
        status="approved",
        prompt_version=None,
        model_id="",
        content_markdown=(SEED / seed_file).read_text(encoding="utf-8"),
        parts_json=[],
        progress_done=0,
        progress_total=0,
        created_by=auth.user.id,
        approved_by=auth.user.id,
        approved_at=datetime.now(UTC),
    )
    db.add(doc)
    await db.commit()
    return doc


# --------------------------------------------------------------------------- markdown → Word


def test_export_is_a3_landscape():
    word = _open(markdown_to_docx("# A title\n\nSome text.", title="Opioids — Framework v1"))

    section = word.sections[0]
    assert section.orientation == WD_ORIENT.LANDSCAPE
    assert section.page_width.mm == pytest.approx(420, abs=0.5)
    assert section.page_height.mm == pytest.approx(297, abs=0.5)
    footer = section.footer._element.xml
    assert " PAGE " in footer and " NUMPAGES " in footer
    assert word.core_properties.title == "Opioids — Framework v1"


def test_export_can_be_a3_portrait_like_the_framework_original():
    word = _open(markdown_to_docx("# T\n\n| a | b |\n|---|---|\n| 1 | 2 |", title="F", landscape=False))

    section = word.sections[0]
    assert section.orientation == WD_ORIENT.PORTRAIT
    assert section.page_width.mm == pytest.approx(297, abs=0.5)
    assert section.page_height.mm == pytest.approx(420, abs=0.5)
    usable = section.page_width.twips - section.left_margin.twips - section.right_margin.twips
    table_width = sum(int(w) for w in word.tables[0]._tbl.xpath("./w:tblGrid/w:gridCol/@w:w"))
    assert table_width <= usable


def test_tables_become_word_tables_with_all_rows():
    markdown = (SEED / "alcohol_framework.md").read_text(encoding="utf-8")

    word = _open(markdown_to_docx(markdown, title="Alcohol — Framework v1"))

    first_cells = [row.cells[0].text for table in word.tables for row in table.rows]
    items = [text for text in first_cells if ITEM_ROW.match(text)]
    assert any(text.startswith("1 —") for text in items)
    assert any(text.startswith("A10 —") for text in items)
    assert len(items) == 135
    header = word.tables[0].rows[0]
    assert header.cells[0].text == "ID / status and rationale"
    assert 'w:fill="263D52"' in header.cells[0]._tc.xml  # shaded like the original
    assert "<w:tblHeader/>" in header._tr.xml  # repeated on every page
    # The leading "#" heading is the document title.
    assert word.paragraphs[1].style.name == "Title"
    assert word.paragraphs[1].text.startswith("An actionable rehabilitation framework")


def test_cells_keep_breaks_escapes_and_inline_formatting():
    markdown = (
        "| Item | Detail |\n"
        "|---|:---:|\n"
        "| A\\* and a \\| pipe | **Bold** then *italic*<br>second line |\n"
    )

    word = _open(markdown_to_docx(markdown, title="Opioids — Resource plan v1"))

    table = word.tables[0]
    cell = table.rows[1].cells[1]
    assert table.rows[1].cells[0].text == "A* and a | pipe"
    assert cell.text == "Bold then italic\nsecond line"
    runs = cell.paragraphs[0].runs
    assert [run.text for run in runs if run.bold] == ["Bold"]
    assert [run.text for run in runs if run.italic] == ["italic"]
    assert cell.paragraphs[0].alignment == 1  # centred, from ":---:"


# --------------------------------------------------------------------------- API


async def test_endpoint_returns_docx_content_type(db: AsyncSession, auth: AuthContext):
    example = await seed_protocol_basics(db, auth)
    framework = await _approved_example_document(db, auth, example, "framework")
    plan = await _approved_example_document(db, auth, example, "resource_plan")
    fred = await _member(db, auth, "fred2@gmail.com")

    async with await _client_for(db, auth) as client:
        response = await client.get(f"{BASE}/documents/{framework.id}/export.docx")
        plan_response = await client.get(f"{BASE}/documents/{plan.id}/export.docx")
        missing = await client.get(f"{BASE}/documents/no-such-id/export.docx")
    async with await _client_for(db, fred) as client:
        denied = await client.get(f"{BASE}/documents/{framework.id}/export.docx")

    assert response.status_code == 200
    assert response.headers["content-type"] == DOCX_CONTENT_TYPE
    assert response.headers["content-disposition"] == 'attachment; filename="Alcohol - Framework v1.docx"'
    assert len(_open(response.content).tables) > 13
    assert plan_response.status_code == 200
    assert 'filename="Alcohol - Resource plan v1.docx"' in plan_response.headers["content-disposition"]
    assert missing.status_code == 404
    assert denied.status_code == 404


async def test_export_filename_of_a_non_ascii_name_is_encoded(db: AsyncSession, auth: AuthContext):
    await seed_protocol_basics(db, auth)
    cafe = await make_addiction(db, auth, "Café: \"night\" shifts")
    doc = await make_document(db, auth, cafe, status="ready", parts=done_parts("framework"), content="# Café\n\nText")

    async with await _client_for(db, auth) as client:
        response = await client.get(f"{BASE}/documents/{doc.id}/export.docx")

    assert response.status_code == 200
    disposition = response.headers["content-disposition"]
    assert 'filename="Cafe night shifts - Framework v1.docx"' in disposition
    assert "filename*=UTF-8''Caf%C3%A9%20night%20shifts%20-%20Framework%20v1.docx" in disposition


async def test_approve_saves_word_copy_to_library(
    db: AsyncSession, auth: AuthContext, _protocol_access_and_library_dir: Path
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    content = "# Opioids framework\n\n| ID / status | Condition |\n|---|---|\n| 1 — Unchanged | Craving |\n"
    doc = await make_document(db, auth, opioids, status="ready", parts=done_parts("framework"), content=content)
    user_id = auth.user.id

    async with await _client_for(db, auth) as client:
        approved = await client.post(f"{BASE}/documents/{doc.id}/approve")

    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    items = {
        item.title: item
        for item in (await db.scalars(select(LibraryItem).where(LibraryItem.user_id == user_id))).all()
    }
    assert set(items) == {"Opioids — Framework v1", "Opioids — Framework v1 (Word)"}
    markdown_item, word_item = items["Opioids — Framework v1"], items["Opioids — Framework v1 (Word)"]
    assert markdown_item.item_type == "document" and markdown_item.content_text == content
    assert word_item.item_type == "file"
    assert word_item.original_filename == "Opioids - Framework v1.docx"
    assert word_item.content_type == DOCX_CONTENT_TYPE
    assert "Craving" in (word_item.text_excerpt or "")
    stored = _protocol_access_and_library_dir / word_item.relative_path
    assert _open(stored.read_bytes()).tables[0].rows[1].cells[1].text == "Craving"
    labels = (
        await db.scalars(
            select(LibraryLabel.name)
            .join(LibraryItemLabel, LibraryItemLabel.label_id == LibraryLabel.id)
            .where(LibraryItemLabel.item_id == word_item.id)
        )
    ).all()
    assert sorted(labels) == ["Opioids", "Protocol Builder"]


async def test_approve_succeeds_when_word_upload_fails(
    db: AsyncSession, auth: AuthContext, monkeypatch: pytest.MonkeyPatch
):
    await seed_protocol_basics(db, auth)
    opioids = await make_addiction(db, auth)
    doc = await make_document(db, auth, opioids, status="ready", parts=done_parts("framework"), content="BODY")

    async def broken_upload(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(service.library_service, "upload_file", broken_upload)
    user_id = auth.user.id  # the failed upload's rollback expires the shared session's rows

    async with await _client_for(db, auth) as client:
        approved = await client.post(f"{BASE}/documents/{doc.id}/approve")

    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    await db.refresh(doc)
    assert doc.status == "approved"
    titles = (await db.scalars(select(LibraryItem.title).where(LibraryItem.user_id == user_id))).all()
    assert titles == ["Opioids — Framework v1"]
