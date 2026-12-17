"""Tanjila CC-13 symptom diary and association window settings."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME

revision = '0008_tanjila'
down_revision = '0007_saif_appointments'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('symptoms',
        sa.Column('id', sa.CHAR(36), primary_key=True),
        sa.Column('patient_id', sa.CHAR(36), sa.ForeignKey('patients.id'), nullable=False),
        sa.Column('recorded_by', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('occurred_at', DATETIME(fsp=6), nullable=False),
        sa.Column('description', sa.String(500), nullable=False),
        sa.Column('severity', sa.String(10), nullable=False),
        sa.Column('notes', sa.String(1000), nullable=True),
        sa.Column('related_item_id', sa.CHAR(36), sa.ForeignKey('prescription_items.id'), nullable=True),
        sa.Column('possible_side_effect', sa.Boolean(), nullable=False),
        sa.Column('association_flagged_by', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('association_flagged_at', DATETIME(fsp=6), nullable=True),
        sa.Column('created_at', DATETIME(fsp=6), nullable=False),
        sa.Column('updated_at', DATETIME(fsp=6), nullable=False))
    op.create_index('ix_symptoms_patient_id', 'symptoms', ['patient_id'])
    op.create_table('symptom_settings',
        sa.Column('id', sa.CHAR(36), primary_key=True),
        sa.Column('patient_id', sa.CHAR(36), sa.ForeignKey('patients.id'), nullable=False, unique=True),
        sa.Column('association_window_days', sa.Integer(), nullable=False),
        sa.Column('updated_by', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', DATETIME(fsp=6), nullable=False),
        sa.Column('updated_at', DATETIME(fsp=6), nullable=False))


def downgrade():
    op.drop_table('symptom_settings')
    op.drop_table('symptoms')
