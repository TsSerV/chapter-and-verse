"""add token counts to answers

Revision ID: fbcf20874543
Revises: 4888ff8fc451
Create Date: 2026-12-09 08:26:40.700194

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "fbcf20874543"
down_revision: str | Sequence[str] | None = "4888ff8fc451"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Answers stored before this were not counted, so they stay null.
    op.add_column("answers", sa.Column("input_tokens", sa.Integer(), nullable=True))
    op.add_column("answers", sa.Column("output_tokens", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("answers", "output_tokens")
    op.drop_column("answers", "input_tokens")
