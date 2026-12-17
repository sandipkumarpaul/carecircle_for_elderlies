"""Sandip CC-16 SOS, health card, emergency contacts and contact email escalation."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME

revision = '0009_sandip'
down_revision = '0008_tanjila'
branch_labels = None
depends_on = None


def stamps():
    return [sa.Column('created_at', DATETIME(fsp=6), nullable=False),
            sa.Column('updated_at', DATETIME(fsp=6), nullable=False)]


def upgrade():
    op.create_table('emergency_profiles',
        sa.Column('id', sa.CHAR(36), primary_key=True),
        sa.Column('patient_id', sa.CHAR(36), sa.ForeignKey('patients.id'), nullable=False, unique=True),
        sa.Column('blood_group', sa.String(3), nullable=True),
        sa.Column('conditions', sa.String(500), nullable=True),
        sa.Column('share_card_with_contacts', sa.Boolean(), nullable=False),
        sa.Column('escalation_minutes', sa.Integer(), nullable=False),
        sa.Column('updated_by', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=False),
        *stamps())
    op.create_table('emergency_contacts',
        sa.Column('id', sa.CHAR(36), primary_key=True),
        sa.Column('patient_id', sa.CHAR(36), sa.ForeignKey('patients.id'), nullable=False),
        sa.Column('name', sa.String(100), nullable=False),
        sa.Column('email', sa.String(254), nullable=False),
        sa.Column('relationship', sa.String(60), nullable=False),
        sa.Column('consent_confirmed_at', DATETIME(fsp=6), nullable=False),
        sa.Column('added_by', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('removed_at', DATETIME(fsp=6), nullable=True),
        *stamps())
    op.create_index('ix_emergency_contacts_patient_id', 'emergency_contacts', ['patient_id'])
    op.create_table('sos_events',
        sa.Column('id', sa.CHAR(36), primary_key=True),
        sa.Column('patient_id', sa.CHAR(36), sa.ForeignKey('patients.id'), nullable=False),
        sa.Column('triggered_by', sa.CHAR(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('triggered_at', DATETIME(fsp=6), nullable=False),
        sa.Column('client_key', sa.CHAR(36), nullable=False),
        sa.Column('health_snapshot', sa.JSON(), nullable=False),
        sa.Column('location_consent', sa.Boolean(), nullable=False),
        sa.Column('latitude', sa.Numeric(9, 6), nullable=True),
        sa.Column('longitude', sa.Numeric(9, 6), nullable=True),
        sa.Column('accuracy_m', sa.Integer(), nullable=True),
        sa.Column('alert_id', sa.CHAR(36), sa.ForeignKey('alerts.id'), nullable=True),
        *stamps(),
        sa.UniqueConstraint('patient_id', 'client_key', name='uq_sos_client_key'))
    op.create_index('ix_sos_events_patient_id', 'sos_events', ['patient_id'])
    op.create_table('sos_contact_emails',
        sa.Column('id', sa.CHAR(36), primary_key=True),
        sa.Column('patient_id', sa.CHAR(36), sa.ForeignKey('patients.id'), nullable=False),
        sa.Column('sos_event_id', sa.CHAR(36), sa.ForeignKey('sos_events.id'), nullable=False),
        sa.Column('contact_id', sa.CHAR(36), sa.ForeignKey('emergency_contacts.id'), nullable=False),
        sa.Column('email', sa.String(254), nullable=False),
        sa.Column('due_at', DATETIME(fsp=6), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('sent_at', DATETIME(fsp=6), nullable=True),
        sa.Column('last_error', sa.String(200), nullable=True),
        *stamps(),
        sa.UniqueConstraint('sos_event_id', 'contact_id', name='uq_sos_contact'))
    op.create_index('ix_sos_contact_emails_patient_id', 'sos_contact_emails', ['patient_id'])


def downgrade():
    op.drop_table('sos_contact_emails')
    op.drop_table('sos_events')
    op.drop_table('emergency_contacts')
    op.drop_table('emergency_profiles')
