"""add the prompt version to answers

Revision ID: 2410fbf27cf3
Revises: fbcf20874543
Create Date: 2026-12-10 10:46:46.235018

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2410fbf27cf3"
down_revision: str | Sequence[str] | None = "fbcf20874543"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Answers stored before this have no prompt version, so they stay null.
    op.add_column("answers", sa.Column("prompt_version", sa.String(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("answers", "prompt_version")
