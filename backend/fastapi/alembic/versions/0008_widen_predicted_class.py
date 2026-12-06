"""Widen `ml_predictions.predicted_class` to hold a unified finding code.

`0007_repair_ml_columns` checked the inspector row as an object instead of a
mapping, so it added the new columns but skipped this ALTER on databases that
upgraded before the fix. The unified pipeline stores codes such as
``afib_and_abnormality`` (20 characters), which do not fit varchar(8).

Idempotent: only alters a column that is still narrower than 20 characters.

Revision ID: 0008_widen_predicted_class
Revises: 0007_repair_ml_columns
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_widen_predicted_class"
down_revision: Union[str, None] = "0007_repair_ml_columns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    schema = op.get_context().version_table_schema
    if not schema:
        # SQLite does not enforce varchar lengths; nothing to do.
        return
    bind = op.get_bind()
    columns = {
        column["name"]: column
        for column in sa.inspect(bind).get_columns("ml_predictions", schema=schema)
    }
    predicted = columns.get("predicted_class") or {}
    length = getattr(predicted.get("type"), "length", None)
    if length is not None and length < 20:
        op.execute(
            f'ALTER TABLE "{schema}".ml_predictions '
            "ALTER COLUMN predicted_class TYPE VARCHAR(20)"
        )


def downgrade() -> None:
    # Leaving the wider column is safe; narrowing could truncate stored codes.
    pass
