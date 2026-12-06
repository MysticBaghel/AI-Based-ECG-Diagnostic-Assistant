"""Repair `ml_predictions` for databases migrated before the schema fix.

Revision 0006 added the unified-pipeline columns, but an earlier Alembic setup
ran unqualified DDL against `public` while the application (and 0006's version
row) live in the `telemetry` schema. A database upgraded before
`alembic/env.py` set the search_path therefore reports 0006 without the columns
the application needs.

This migration is idempotent: it adds only the columns that are missing and
widens `predicted_class` only when it is still varchar(8). On a correct database
(and on SQLite test databases) it is a no-op.

Revision ID: 0007_repair_ml_columns
Revises: 0006_unified_ml
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_repair_ml_columns"
down_revision: Union[str, None] = "0006_unified_ml"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = {
    "pipeline_version": sa.String(length=50),
    "quality_status": sa.String(length=20),
    "usable_percentage": sa.Float(),
    "afib_detected": sa.Boolean(),
    "afib_probability": sa.Float(),
    "pvc_count": sa.Integer(),
    "pac_count": sa.Integer(),
    "ambiguous_beat_count": sa.Integer(),
}


def _schema() -> str | None:
    return op.get_context().version_table_schema


def upgrade() -> None:
    schema = _schema()
    bind = op.get_bind()
    table = "ml_predictions"
    columns = {column["name"]: column for column in sa.inspect(bind).get_columns(table, schema=schema)}

    for name, column_type in _COLUMNS.items():
        if name not in columns:
            op.add_column(table, sa.Column(name, column_type, nullable=True), schema=schema)

    predicted = columns.get("predicted_class") or {}
    length = getattr(predicted.get("type"), "length", None)
    if length is not None and length < 20 and schema:
        op.execute(
            f'ALTER TABLE "{schema}".{table} '
            f"ALTER COLUMN predicted_class TYPE VARCHAR(20)"
        )


def downgrade() -> None:
    # A repair migration has no safe inverse: dropping a column that 0006 owns
    # would undo a real schema. Downgrading to 0006 leaves the data intact.
    pass
