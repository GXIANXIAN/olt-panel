"""phase3 onu operations

Revision ID: a1b2c3d4e5f6
Revises: 2051240230f4
Create Date: 2026-12-25 06:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "2051240230f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("onus", schema=None) as batch_op:
        batch_op.add_column(sa.Column("if_index", sa.Integer(), nullable=True))

    op.create_table(
        "onu_operations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("onu_id", sa.Integer(), nullable=True),
        sa.Column("onu_sn", sa.String(length=32), nullable=False),
        sa.Column("onu_description", sa.String(length=255), nullable=True),
        sa.Column("operation", sa.String(length=32), nullable=False),
        sa.Column("params_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("readback_json", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        sa.Column("source_ip", sa.String(length=64), nullable=True),
        sa.Column("idempotency_key", sa.String(length=80), nullable=False),
        sa.Column("requested_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_onu_operations_device_id", "onu_operations", ["device_id"])
    op.create_index("ix_onu_operations_idempotency_key", "onu_operations", ["idempotency_key"], unique=True)
    op.create_index("ix_onu_operations_onu", "onu_operations", ["onu_id"])
    op.create_index("ix_onu_operations_requested", "onu_operations", ["requested_at"])
    op.create_index("ix_onu_operations_status", "onu_operations", ["status"])


def downgrade() -> None:
    op.drop_index("ix_onu_operations_status", table_name="onu_operations")
    op.drop_index("ix_onu_operations_requested", table_name="onu_operations")
    op.drop_index("ix_onu_operations_onu", table_name="onu_operations")
    op.drop_index("ix_onu_operations_idempotency_key", table_name="onu_operations")
    op.drop_index("ix_onu_operations_device_id", table_name="onu_operations")
    op.drop_table("onu_operations")
    with op.batch_alter_table("onus", schema=None) as batch_op:
        batch_op.drop_column("if_index")
