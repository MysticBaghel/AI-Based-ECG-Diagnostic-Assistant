"""Store optional ground-truth annotations for recording-specific evaluation.

Annotations are optional; a recording without a row simply has no
recording-specific evaluation. The content is the original CSV text so an
annotation can be re-parsed when the analysis runs and audited later.

Revision ID: 0009_session_annotations
Revises: 0008_widen_predicted_class
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_session_annotations"
down_revision: Union[str, None] = "0008_widen_predicted_class"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _schema() -> str | None:
    return op.get_context().version_table_schema


def upgrade() -> None:
    op.create_table(
        "session_annotations",
        sa.Column("session_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("filename", sa.String(length=120), nullable=True),
        sa.Column("annotation_kind", sa.String(length=12), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["known_sessions.session_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("session_id"),
        schema=_schema(),
    )


def downgrade() -> None:
    op.drop_table("session_annotations", schema=_schema())
