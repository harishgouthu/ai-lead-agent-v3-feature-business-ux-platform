"""initial

Revision ID: 0001_initial
Revises:
Create Date: 2026-01-01
"""

from alembic import op
import sqlalchemy as sa

revision = '0001_initial'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('clients',
        sa.Column('id', sa.String(length=36), primary_key=True),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('slug', sa.String(length=255), nullable=False, unique=True),
        sa.Column('api_key_hash', sa.String(length=255), nullable=False),
        sa.Column('system_prompt', sa.Text(), nullable=False),
        sa.Column('bot_tone', sa.String(length=50), nullable=False),
        sa.Column('lead_capture_mode', sa.Enum('always','intent','disabled', name='leadcapturemode'), nullable=False),
        sa.Column('required_lead_fields', sa.JSON(), nullable=False),
        sa.Column('working_hours', sa.JSON(), nullable=False),
        sa.Column('allowed_origins', sa.JSON(), nullable=False),
        sa.Column('language', sa.String(length=16), nullable=False),
        sa.Column('fallback_message', sa.Text(), nullable=False),
        sa.Column('notification_config', sa.JSON(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False)
    )
    op.create_table('users',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('email', sa.String(length=255), nullable=False, unique=True),
        sa.Column('hashed_password', sa.String(length=255), nullable=False),
        sa.Column('role', sa.Enum('admin','owner','viewer', name='roleenum'), nullable=False),
        sa.Column('client_id', sa.String(length=36), sa.ForeignKey('clients.id')),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False)
    )
    op.create_table('chat_sessions',
        sa.Column('id', sa.String(length=36), primary_key=True),
        sa.Column('client_id', sa.String(length=36), sa.ForeignKey('clients.id'), nullable=False),
        sa.Column('channel', sa.Enum('web','whatsapp', name='channelenum'), nullable=False),
        sa.Column('external_id', sa.String(length=255), nullable=False),
        sa.Column('lead_fsm_state', sa.String(length=50), nullable=False),
        sa.Column('context_data', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('last_active_at', sa.DateTime(), nullable=False)
    )
    op.create_table('chat_messages',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('session_id', sa.String(length=36), sa.ForeignKey('chat_sessions.id'), nullable=False),
        sa.Column('role', sa.Enum('user','assistant','system', name='messagerole'), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('tokens_used', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False)
    )
    op.create_table('documents',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('client_id', sa.String(length=36), sa.ForeignKey('clients.id'), nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('file_type', sa.String(length=20), nullable=False),
        sa.Column('status', sa.Enum('pending','processing','ready','failed', name='documentstatus'), nullable=False),
        sa.Column('chunk_count', sa.Integer(), nullable=False),
        sa.Column('error_message', sa.Text()),
        sa.Column('uploaded_at', sa.DateTime(), nullable=False),
        sa.Column('processed_at', sa.DateTime())
    )
    op.create_table('leads',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('client_id', sa.String(length=36), sa.ForeignKey('clients.id'), nullable=False),
        sa.Column('session_id', sa.String(length=36), sa.ForeignKey('chat_sessions.id')),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('phone', sa.String(length=64), nullable=False),
        sa.Column('email', sa.String(length=255)),
        sa.Column('requirement', sa.Text(), nullable=False),
        sa.Column('source', sa.Enum('web','whatsapp', name='channelenum'), nullable=False),
        sa.Column('status', sa.Enum('new','contacted','converted','rejected', name='leadstatus'), nullable=False),
        sa.Column('captured_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('notes', sa.Text())
    )
    op.create_table('analytics',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('client_id', sa.String(length=36), sa.ForeignKey('clients.id'), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('total_chats', sa.Integer(), nullable=False),
        sa.Column('leads_captured', sa.Integer(), nullable=False),
        sa.Column('total_tokens', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False)
    )


def downgrade() -> None:
    for table in ['analytics','leads','documents','chat_messages','chat_sessions','users','clients']:
        op.drop_table(table)
