"""archived events, user settings, reviews, geo placeholders

Revision ID: 003_tz
Revises: 002_help
Create Date: 2026-05-08

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "003_tz"
down_revision: Union[str, None] = "002_help"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "events",
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("events", sa.Column("location_lat", sa.Float(), nullable=True))
    op.add_column("events", sa.Column("location_lon", sa.Float(), nullable=True))
    op.alter_column("events", "archived", server_default=None)

    op.add_column(
        "users",
        sa.Column(
            "notification_settings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "users",
        sa.Column("level_notified_up_to", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "users",
        sa.Column("tutorial_seen", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.alter_column("users", "notification_settings", server_default=None)
    op.alter_column("users", "level_notified_up_to", server_default=None)
    op.alter_column("users", "tutorial_seen", server_default=None)

    op.create_table(
        "help_request_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("help_request_id", sa.Integer(), nullable=False),
        sa.Column("reviewer_user_id", sa.Integer(), nullable=False),
        sa.Column("reviewed_user_id", sa.Integer(), nullable=False),
        sa.Column("is_positive", sa.Boolean(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["help_request_id"], ["help_requests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewer_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewed_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("help_request_id", name="uq_help_request_review_request"),
    )
    op.create_index("ix_help_request_reviews_reviewed_user_id", "help_request_reviews", ["reviewed_user_id"])

    op.create_table(
        "shift_reviews",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("slot_id", sa.Integer(), nullable=False),
        sa.Column("stars", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["slot_id"], ["event_slots.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "slot_id", name="uq_shift_review_user_slot"),
    )


def downgrade() -> None:
    op.drop_table("shift_reviews")
    op.drop_table("help_request_reviews")
    op.drop_column("users", "tutorial_seen")
    op.drop_column("users", "level_notified_up_to")
    op.drop_column("users", "notification_settings")
    op.drop_column("events", "location_lon")
    op.drop_column("events", "location_lat")
    op.drop_column("events", "archived")
