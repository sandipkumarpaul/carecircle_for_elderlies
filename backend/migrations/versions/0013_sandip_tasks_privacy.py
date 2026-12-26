"""Sandip CC-19 family tasks and CC-20 privacy exports and erasure receipts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME, LONGTEXT

revision = '0013_sandip'
down_revision = '0012_tasin'
branch_labels = None
depends_on = None


def entity_columns():
    return [sa.Column('id', sa.CHAR(36), primary_key=True),
            sa.Column('created_at', DATETIME(fsp=6), nullable=False),
            sa.Column('updated_at', DATETIME(fsp=6), nullable=False)]


def upgrade():
    op.create_table(
        'family_tasks',
        *entity_columns(),
        sa.Column('patient_id', sa.CHAR(36), sa.ForeignKey('patients.id'), nullable=False),
        sa.Column('title', sa.String(200), nullable=False),
        sa.Column('notes', sa.String(1000), nullable=True),
        sa.Column('due_at', DATETIME(fsp=6), nullable=True),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('created_by', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('assignee_id', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('claimed_at', DATETIME(fsp=6), nullable=True),
        sa.Column('completed_at', DATETIME(fsp=6), nullable=True),
        sa.Column('cancelled_at', DATETIME(fsp=6), nullable=True),
        sa.CheckConstraint("status IN ('open','claimed','done','cancelled')", name='ck_task_status'),
        sa.CheckConstraint("(status IN ('claimed','done') AND assignee_id IS NOT NULL) OR "
                           "(status IN ('open','cancelled') AND assignee_id IS NULL)", name='ck_task_assignee'))
    op.create_index('ix_family_tasks_patient_id', 'family_tasks', ['patient_id'])
    op.create_index('ix_family_tasks_status_due', 'family_tasks', ['status', 'due_at'])
    op.create_table(
        'privacy_exports',
        *entity_columns(),
        sa.Column('patient_id', sa.CHAR(36), sa.ForeignKey('patients.id'), nullable=False),
        sa.Column('requested_by', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('scopes', sa.JSON(), nullable=False),
        sa.Column('expires_at', DATETIME(fsp=6), nullable=False),
        sa.Column('content', LONGTEXT(), nullable=True),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('withdrawn_at', DATETIME(fsp=6), nullable=True))
    op.create_index('ix_privacy_exports_patient_id', 'privacy_exports', ['patient_id'])
    op.create_index('ix_privacy_exports_expires_at', 'privacy_exports', ['expires_at'])
    op.create_table(
        'erasure_receipts',
        *entity_columns(),
        # Deliberately no foreign key: the patient row no longer exists when this is written.
        sa.Column('patient_ref', sa.CHAR(36), nullable=False, unique=True),
        sa.Column('requested_by', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('completed_at', DATETIME(fsp=6), nullable=False),
        sa.Column('removed_counts', sa.JSON(), nullable=False))
    op.create_index('ix_erasure_receipts_requested_by', 'erasure_receipts', ['requested_by'])


def downgrade():
    op.drop_table('erasure_receipts')
    op.drop_table('privacy_exports')
    op.drop_table('family_tasks')
