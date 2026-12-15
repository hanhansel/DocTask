"""A document's own PIC and phone (documents) and an SVC's own client type (doc_svc)

Revision ID: j0e1f2a3b4c5
Revises: i9d0e1f2a3b4
Create Date: 2026-12-03

Installations that move data with snapshots get these columns from the import (it
rebuilds the schema from the models); this revision is for databases kept up to date
with `flask db upgrade`.  Documents without their own values get their client's values
at startup (services.document_values.fill_existing_documents).
"""
from alembic import op
import sqlalchemy as sa


revision = 'j0e1f2a3b4c5'
down_revision = 'i9d0e1f2a3b4'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('documents') as batch_op:
        batch_op.add_column(sa.Column('pic_name', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('pic_phone', sa.String(length=50), nullable=True))
    with op.batch_alter_table('doc_svc') as batch_op:
        batch_op.add_column(sa.Column('client_type', sa.String(length=50), nullable=True))


def downgrade():
    with op.batch_alter_table('doc_svc') as batch_op:
        batch_op.drop_column('client_type')
    with op.batch_alter_table('documents') as batch_op:
        batch_op.drop_column('pic_phone')
        batch_op.drop_column('pic_name')
