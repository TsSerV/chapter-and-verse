"""add index version to sections

Revision ID: 372c2b0ca9ce
Revises: 2410fbf27cf3
Create Date: 2026-12-12 06:27:54.347943

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "372c2b0ca9ce"
down_revision: str | Sequence[str] | None = "2410fbf27cf3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Sections loaded before this say so. Loading the Act again gives them a version.
    op.add_column(
        "sections",
        sa.Column(
            "index_version", sa.String(), server_default="unknown", nullable=False
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("sections", "index_version")
