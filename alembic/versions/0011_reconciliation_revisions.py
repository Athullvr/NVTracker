"""Add disconnected append-only reconciliation revision persistence.

Revision ID: 0011_reconciliation_revisions
Revises: 0010_generation_immutability
"""
import sqlalchemy as sa

from alembic import op

revision = '0011_reconciliation_revisions'
down_revision = '0010_generation_immutability'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('reconciliation_groups',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('customer_id', sa.Uuid(), sa.ForeignKey('customers.id'), nullable=False),
        sa.Column('period_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('period_end', sa.DateTime(timezone=True), nullable=False),
        sa.Column('currency', sa.String(8), nullable=False),
        sa.Column('allocation_calculation_version', sa.String(32), nullable=False),
        sa.Column('pricing_policy_version', sa.String(32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('customer_id', 'period_start', 'period_end', 'currency',
            'allocation_calculation_version', 'pricing_policy_version', name='uq_reconciliation_group_scope'),
        sa.CheckConstraint('period_end > period_start', name='ck_reconciliation_group_period'))
    op.create_table('reconciliation_revisions',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('group_id', sa.Uuid(), sa.ForeignKey('reconciliation_groups.id'), nullable=False),
        sa.Column('revision_number', sa.Integer(), nullable=False),
        sa.Column('previous_revision_id', sa.Uuid()),
        sa.Column('evidence_fingerprint', sa.String(64), nullable=False),
        sa.Column('financial_evidence', sa.JSON(), nullable=False),
        sa.Column('financial_snapshot', sa.JSON(), nullable=False),
        sa.Column('allocation_generation_ids', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('group_id', 'revision_number', name='uq_reconciliation_revision_number'),
        sa.UniqueConstraint('group_id', 'id', name='uq_reconciliation_revision_group_id'),
        sa.ForeignKeyConstraint(['group_id', 'previous_revision_id'],
            ['reconciliation_revisions.group_id', 'reconciliation_revisions.id'],
            name='fk_reconciliation_revision_previous_group'),
        sa.CheckConstraint('revision_number > 0', name='ck_reconciliation_revision_number'),
        sa.CheckConstraint('(revision_number = 1 AND previous_revision_id IS NULL) OR '
            '(revision_number > 1 AND previous_revision_id IS NOT NULL)',
            name='ck_reconciliation_revision_previous'))
    if op.get_bind().dialect.name == 'postgresql':
        op.execute('''CREATE FUNCTION nvtracker_reject_revision_mutation() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN
                RAISE EXCEPTION 'reconciliation revision evidence is immutable' USING ERRCODE = '55000';
            END; $$''')
        for table in ('reconciliation_groups', 'reconciliation_revisions'):
            op.execute(f'''CREATE TRIGGER immutable_{table} BEFORE UPDATE OR DELETE ON {table}
                FOR EACH ROW EXECUTE FUNCTION nvtracker_reject_revision_mutation()''')


def downgrade():
    bind = op.get_bind()
    if (bind.execute(sa.text('SELECT COUNT(*) FROM reconciliation_revisions')).scalar_one()
            or bind.execute(sa.text('SELECT COUNT(*) FROM reconciliation_groups')).scalar_one()):
        raise RuntimeError('Cannot downgrade while reconciliation revision records exist')
    if bind.dialect.name == 'postgresql':
        for table in ('reconciliation_revisions', 'reconciliation_groups'):
            op.execute(f'DROP TRIGGER immutable_{table} ON {table}')
        op.execute('DROP FUNCTION nvtracker_reject_revision_mutation()')
    op.drop_table('reconciliation_revisions')
    op.drop_table('reconciliation_groups')
