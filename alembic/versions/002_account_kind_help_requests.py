"""account_kind, registration_complete, help_requests

Revision ID: 002_help
Revises: 001_initial
Create Date: 2026-05-03

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002_help"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("account_kind", sa.String(length=32), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "registration_complete",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.create_table(
        "help_requests",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("beneficiary_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
        sa.Column("helper_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["beneficiary_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["helper_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_help_requests_beneficiary_id", "help_requests", ["beneficiary_id"])
    op.create_index("ix_help_requests_helper_user_id", "help_requests", ["helper_user_id"])
    op.create_index("ix_help_requests_status", "help_requests", ["status"])


def downgrade() -> None:
    op.drop_index("ix_help_requests_status", table_name="help_requests")
    op.drop_index("ix_help_requests_helper_user_id", table_name="help_requests")
    op.drop_index("ix_help_requests_beneficiary_id", table_name="help_requests")
    op.drop_table("help_requests")
    op.drop_column("users", "registration_complete")
    op.drop_column("users", "account_kind")
