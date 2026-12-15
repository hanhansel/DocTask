"""SVC follow-up link (doc_svc.continues_svc_id + continuation_note) and users.username

Revision ID: i9d0e1f2a3b4
Revises: h8c9d0e1f2a3
Create Date: 2026-11-30

Installations that move data with snapshots get these columns from the import (it
rebuilds the schema from the models); this revision is for databases kept up to date
with `flask db upgrade`.  Accounts without a username get one at startup
(run.backfill_usernames).
"""
from alembic import op
import sqlalchemy as sa


revision = 'i9d0e1f2a3b4'
down_revision = 'h8c9d0e1f2a3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('doc_svc') as batch_op:
        batch_op.add_column(sa.Column('continues_svc_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('continuation_note', sa.String(length=100), nullable=True))
        batch_op.create_foreign_key(
            'fk_doc_svc_continues_svc_id', 'doc_svc', ['continues_svc_id'], ['id'],
            deferrable=True, initially='DEFERRED',
        )
        batch_op.create_index('ix_doc_svc_continues_svc_id', ['continues_svc_id'])
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('username', sa.String(length=30), nullable=True))
        batch_op.create_unique_constraint('uq_users_username', ['username'])


def downgrade():
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_constraint('uq_users_username', type_='unique')
        batch_op.drop_column('username')
    with op.batch_alter_table('doc_svc') as batch_op:
        batch_op.drop_index('ix_doc_svc_continues_svc_id')
        batch_op.drop_constraint('fk_doc_svc_continues_svc_id', type_='foreignkey')
        batch_op.drop_column('continuation_note')
        batch_op.drop_column('continues_svc_id')
