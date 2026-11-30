"""Add Protocol Builder tables: addictions, prompts, files, documents, corrections, rules.

Revision ID: 069_protocol_builder
Revises: 068

NOTE: keep revision ids <= 32 chars (alembic_version.version_num VARCHAR(32)).
"""

import sqlalchemy as sa
from alembic import op

revision = "069_protocol_builder"
down_revision = "068"
branch_labels = None
depends_on = None


def _id_and_timestamps() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "protocol_addictions",
        *_id_and_timestamps(),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_example", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
    )
    op.create_index("ix_protocol_addictions_org_id", "protocol_addictions", ["org_id"])

    op.create_table(
        "protocol_prompts",
        *_id_and_timestamps(),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.UniqueConstraint("org_id", "kind", "version", name="uq_protocol_prompt_org_kind_version"),
    )

    op.create_table(
        "protocol_files",
        *_id_and_timestamps(),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column(
            "addiction_id",
            sa.String(length=36),
            sa.ForeignKey("protocol_addictions.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("content_text", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_protocol_files_org_role", "protocol_files", ["org_id", "role"])
    op.create_index("ix_protocol_files_addiction_id", "protocol_files", ["addiction_id"])

    op.create_table(
        "protocol_documents",
        *_id_and_timestamps(),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column(
            "addiction_id",
            sa.String(length=36),
            sa.ForeignKey("protocol_addictions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("prompt_version", sa.Integer(), nullable=True),
        sa.Column("model_id", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("content_markdown", sa.Text(), nullable=False),
        sa.Column("parts_json", sa.JSON(), nullable=False),
        sa.Column("progress_done", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("progress_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0"),
        sa.Column("parent_document_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "addiction_id", "kind", "version", name="uq_protocol_document_addiction_kind_version"
        ),
    )
    op.create_index("ix_protocol_documents_org_status", "protocol_documents", ["org_id", "status"])

    op.create_table(
        "protocol_corrections",
        *_id_and_timestamps(),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column(
            "document_id",
            sa.String(length=36),
            sa.ForeignKey("protocol_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="text"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("result_document_id", sa.String(length=36), nullable=True),
        sa.Column("rule_suggestion", sa.Text(), nullable=True),
        sa.Column("rule_decision", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
    )
    op.create_index("ix_protocol_corrections_document_id", "protocol_corrections", ["document_id"])
    op.create_index("ix_protocol_corrections_org_status", "protocol_corrections", ["org_id", "status"])

    op.create_table(
        "protocol_rules",
        *_id_and_timestamps(),
        sa.Column("org_id", sa.String(length=36), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("addiction_id", sa.String(length=36), nullable=True),
        sa.Column("source_correction_id", sa.String(length=36), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
    )
    op.create_index("ix_protocol_rules_org_active", "protocol_rules", ["org_id", "is_active"])


def downgrade() -> None:
    op.drop_index("ix_protocol_rules_org_active", table_name="protocol_rules")
    op.drop_table("protocol_rules")
    op.drop_index("ix_protocol_corrections_org_status", table_name="protocol_corrections")
    op.drop_index("ix_protocol_corrections_document_id", table_name="protocol_corrections")
    op.drop_table("protocol_corrections")
    op.drop_index("ix_protocol_documents_org_status", table_name="protocol_documents")
    op.drop_table("protocol_documents")
    op.drop_index("ix_protocol_files_addiction_id", table_name="protocol_files")
    op.drop_index("ix_protocol_files_org_role", table_name="protocol_files")
    op.drop_table("protocol_files")
    op.drop_table("protocol_prompts")
    op.drop_index("ix_protocol_addictions_org_id", table_name="protocol_addictions")
    op.drop_table("protocol_addictions")
