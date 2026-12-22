"""Saif CC-10: weekly adherence digest runs and per-recipient deliveries."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME

revision = '0011_saif'
down_revision = '0010_tasin'
branch_labels = None
depends_on = None


def entity_columns():
    return [sa.Column('id', sa.CHAR(36), nullable=False),
            sa.Column('created_at', DATETIME(fsp=6), nullable=False),
            sa.Column('updated_at', DATETIME(fsp=6), nullable=False)]


def upgrade():
    op.create_table(
        'digest_runs',
        sa.Column('patient_id', sa.CHAR(36), nullable=False),
        sa.Column('week_start', sa.Date(), nullable=False),
        sa.Column('timezone', sa.String(64), nullable=False),
        sa.Column('period_start', DATETIME(fsp=6), nullable=False),
        sa.Column('period_end', DATETIME(fsp=6), nullable=False),
        sa.Column('as_of', DATETIME(fsp=6), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('eligible', sa.Integer(), nullable=False),
        sa.Column('taken', sa.Integer(), nullable=False),
        sa.Column('on_time', sa.Integer(), nullable=False),
        sa.Column('skipped', sa.Integer(), nullable=False),
        sa.Column('missed', sa.Integer(), nullable=False),
        sa.Column('unconfirmed', sa.Integer(), nullable=False),
        sa.Column('previous_eligible', sa.Integer(), nullable=False),
        sa.Column('previous_taken', sa.Integer(), nullable=False),
        sa.Column('requested_by', sa.CHAR(36), nullable=True),
        sa.Column('generated_at', DATETIME(fsp=6), nullable=False),
        *entity_columns(),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id']),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('patient_id', 'week_start', name='uq_digest_patient_week'),
        sa.CheckConstraint("status IN ('generated','no_doses')", name='ck_digest_status'),
    )
    op.create_index('ix_digest_runs_patient_id', 'digest_runs', ['patient_id'])
    op.create_table(
        'digest_deliveries',
        sa.Column('digest_run_id', sa.CHAR(36), nullable=False),
        sa.Column('patient_id', sa.CHAR(36), nullable=False),
        sa.Column('recipient_user_id', sa.CHAR(36), nullable=False),
        sa.Column('due_at', DATETIME(fsp=6), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('sent_at', DATETIME(fsp=6), nullable=True),
        sa.Column('last_error', sa.String(200), nullable=True),
        *entity_columns(),
        sa.ForeignKeyConstraint(['digest_run_id'], ['digest_runs.id']),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id']),
        sa.ForeignKeyConstraint(['recipient_user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('digest_run_id', 'recipient_user_id', name='uq_digest_recipient'),
        sa.CheckConstraint("status IN ('pending','sent','failed','cancelled')", name='ck_digest_delivery_status'),
    )
    op.create_index('ix_digest_deliveries_digest_run_id', 'digest_deliveries', ['digest_run_id'])
    op.create_index('ix_digest_deliveries_patient_id', 'digest_deliveries', ['patient_id'])


def downgrade():
    op.drop_table('digest_deliveries')
    op.drop_table('digest_runs')
