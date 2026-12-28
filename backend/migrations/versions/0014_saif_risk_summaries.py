"""Saif CC-09 risk predictions and CC-15 doctor summaries, share links and access logs"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME, LONGBLOB

revision = '0014_saif'
down_revision = '0013_sandip'
branch_labels = None
depends_on = None


def entity_columns():
    return [sa.Column('id', sa.CHAR(36), nullable=False),
            sa.Column('created_at', DATETIME(fsp=6), nullable=False),
            sa.Column('updated_at', DATETIME(fsp=6), nullable=False)]


def upgrade():
    op.create_table(
        'risk_predictions',
        sa.Column('patient_id', sa.CHAR(36), nullable=False),
        sa.Column('dose_event_id', sa.CHAR(36), nullable=False),
        sa.Column('model_version', sa.String(40), nullable=False),
        sa.Column('score', sa.Numeric(5, 4), nullable=False),
        sa.Column('predicted_at', DATETIME(fsp=6), nullable=False),
        sa.Column('inputs_cutoff_at', DATETIME(fsp=6), nullable=False),
        sa.Column('inputs', sa.JSON(), nullable=False),
        sa.Column('flagged_at', DATETIME(fsp=6), nullable=True),
        *entity_columns(),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id']),
        sa.ForeignKeyConstraint(['dose_event_id'], ['dose_events.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('dose_event_id', 'model_version', name='uq_risk_dose_model'),
        sa.CheckConstraint('score >= 0 AND score <= 1', name='ck_risk_score_range'),
    )
    op.create_index('ix_risk_predictions_patient_id', 'risk_predictions', ['patient_id'])
    op.create_index('ix_risk_predictions_dose_event_id', 'risk_predictions', ['dose_event_id'])
    op.create_table(
        'summary_snapshots',
        sa.Column('patient_id', sa.CHAR(36), nullable=False),
        sa.Column('created_by', sa.CHAR(36), nullable=False),
        sa.Column('period_start', DATETIME(fsp=6), nullable=False),
        sa.Column('period_end', DATETIME(fsp=6), nullable=False),
        sa.Column('timezone', sa.String(64), nullable=False),
        sa.Column('sections', sa.JSON(), nullable=False),
        sa.Column('storage_key', sa.String(80), nullable=False),
        sa.Column('content', LONGBLOB(), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('sha256', sa.CHAR(64), nullable=False),
        sa.Column('generated_at', DATETIME(fsp=6), nullable=False),
        *entity_columns(),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_summary_snapshots_patient_id', 'summary_snapshots', ['patient_id'])
    op.create_table(
        'share_links',
        sa.Column('snapshot_id', sa.CHAR(36), nullable=False),
        sa.Column('token_hash', sa.CHAR(64), nullable=False),
        sa.Column('expires_at', DATETIME(fsp=6), nullable=False),
        sa.Column('revoked_at', DATETIME(fsp=6), nullable=True),
        sa.Column('created_by', sa.CHAR(36), nullable=False),
        *entity_columns(),
        sa.ForeignKeyConstraint(['snapshot_id'], ['summary_snapshots.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash'),
    )
    op.create_index('ix_share_links_snapshot_id', 'share_links', ['snapshot_id'])
    op.create_table(
        'share_access_logs',
        sa.Column('share_link_id', sa.CHAR(36), nullable=False),
        sa.Column('accessed_at', DATETIME(fsp=6), nullable=False),
        sa.Column('outcome', sa.String(10), nullable=False),
        *entity_columns(),
        sa.ForeignKeyConstraint(['share_link_id'], ['share_links.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint("outcome IN ('served','expired','revoked','denied')", name='ck_share_outcome'),
    )
    op.create_index('ix_share_access_logs_share_link_id', 'share_access_logs', ['share_link_id'])


def downgrade():
    op.drop_table('share_access_logs')
    op.drop_table('share_links')
    op.drop_table('summary_snapshots')
    op.drop_table('risk_predictions')
