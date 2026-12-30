"""discovery_runs

Revision ID: aed7a981feb9
Revises: 9eb46fc03693
Create Date: 2026-12-30 00:42:08.980536

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "aed7a981feb9"
down_revision: str | Sequence[str] | None = "9eb46fc03693"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "discovery_runs",
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("destination", sa.String(), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("calculated", sa.Integer(), nullable=False),
        sa.Column("eligible", sa.Integer(), nullable=False),
        sa.Column("rejected", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("synthetic", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "latest_run",
        "discovery_runs",
        ["synthetic", "source", "destination", "completed_at", "id"],
        unique=False,
    )
    op.add_column("opportunities", sa.Column("run_id", sa.Uuid(), nullable=True))
    op.create_unique_constraint(
        "one_result_per_source", "opportunities", ["run_id", "source_id"]
    )
    op.create_foreign_key(
        "fk_discovery_run", "opportunities", "discovery_runs", ["run_id"], ["id"]
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("fk_discovery_run", "opportunities", type_="foreignkey")
    op.drop_constraint("one_result_per_source", "opportunities", type_="unique")
    op.drop_column("opportunities", "run_id")
    op.drop_index("latest_run", table_name="discovery_runs")
    op.drop_table("discovery_runs")
