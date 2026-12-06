"""Project the unified five-model analysis into `ml_predictions`.

The full payload still lives in `analysis_results.analysis`; these nullable
columns are the queryable summary (quality status, usable percentage, AFib and
beat counts, pipeline version). Every new column is nullable because rows
written by the old single-model pipeline have no value for it and must not be
back-filled with a misleading zero.

Revision ID: 0006_unified_ml
Revises: 0005_ml_predictions
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_unified_ml"
down_revision: Union[str, None] = "0005_ml_predictions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _schema() -> str | None:
    """The schema the application uses, or None on SQLite."""

    return op.get_context().version_table_schema


def upgrade() -> None:
    schema = _schema()
    op.add_column(
        "ml_predictions",
        sa.Column("pipeline_version", sa.String(length=50), nullable=True),
        schema=schema,
    )
    op.add_column(
        "ml_predictions",
        sa.Column("quality_status", sa.String(length=20), nullable=True),
        schema=schema,
    )
    op.add_column(
        "ml_predictions",
        sa.Column("usable_percentage", sa.Float(), nullable=True),
        schema=schema,
    )
    op.add_column(
        "ml_predictions",
        sa.Column("afib_detected", sa.Boolean(), nullable=True),
        schema=schema,
    )
    op.add_column(
        "ml_predictions",
        sa.Column("afib_probability", sa.Float(), nullable=True),
        schema=schema,
    )
    op.add_column(
        "ml_predictions",
        sa.Column("pvc_count", sa.Integer(), nullable=True),
        schema=schema,
    )
    op.add_column(
        "ml_predictions",
        sa.Column("pac_count", sa.Integer(), nullable=True),
        schema=schema,
    )
    op.add_column(
        "ml_predictions",
        sa.Column("ambiguous_beat_count", sa.Integer(), nullable=True),
        schema=schema,
    )
    # `predicted_class` used to hold a one-letter rhythm code (max 8 chars); the
    # unified pipeline stores a short finding code such as "afib_and_abnormality".
    # Batch mode keeps this valid on SQLite, which has no ALTER COLUMN.
    with op.batch_alter_table("ml_predictions", schema=schema) as batch:
        batch.alter_column(
            "predicted_class",
            existing_type=sa.String(length=8),
            type_=sa.String(length=20),
            existing_nullable=True,
        )


def downgrade() -> None:
    schema = _schema()
    with op.batch_alter_table("ml_predictions", schema=schema) as batch:
        batch.alter_column(
            "predicted_class",
            existing_type=sa.String(length=20),
            type_=sa.String(length=8),
            existing_nullable=True,
        )
    op.drop_column("ml_predictions", "ambiguous_beat_count", schema=schema)
    op.drop_column("ml_predictions", "pac_count", schema=schema)
    op.drop_column("ml_predictions", "pvc_count", schema=schema)
    op.drop_column("ml_predictions", "afib_probability", schema=schema)
    op.drop_column("ml_predictions", "afib_detected", schema=schema)
    op.drop_column("ml_predictions", "usable_percentage", schema=schema)
    op.drop_column("ml_predictions", "quality_status", schema=schema)
    op.drop_column("ml_predictions", "pipeline_version", schema=schema)
