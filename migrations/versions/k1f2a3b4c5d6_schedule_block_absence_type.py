"""Scheduler blocks without a document can be Leave or Other (schedule_blocks.absence_type)

Revision ID: k1f2a3b4c5d6
Revises: j0e1f2a3b4c5
Create Date: 2026-12-08

NULL means Leave.  Installations that move data with snapshots get the column from the
import (it rebuilds the schema from the models); this revision is for databases kept up
to date with `flask db upgrade`.
"""
from alembic import op
import sqlalchemy as sa


revision = 'k1f2a3b4c5d6'
down_revision = 'j0e1f2a3b4c5'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('schedule_blocks') as batch_op:
        batch_op.add_column(sa.Column('absence_type', sa.String(length=20), nullable=True))


def downgrade():
    with op.batch_alter_table('schedule_blocks') as batch_op:
        batch_op.drop_column('absence_type')
