"""Add staged allocation generation tables without changing legacy rows.

Revision ID: 0009_allocation_generations
Revises: 0008_phase3c1h_cached_tokens_known
"""
import sqlalchemy as sa

from alembic import op

revision = '0009_allocation_generations'
down_revision = '0008_phase3c1h_cached_tokens_known'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('allocation_generations',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('infrastructure_cost_window_id', sa.Uuid(), sa.ForeignKey('infrastructure_cost_windows.id'), nullable=False),
        sa.Column('generation_number', sa.Integer(), nullable=False),
        sa.Column('previous_generation_id', sa.Uuid(), sa.ForeignKey('allocation_generations.id')),
        sa.Column('evidence_fingerprint', sa.String(64), nullable=False),
        sa.Column('evidence_json', sa.JSON(), nullable=False),
        sa.Column('allocation_method', sa.String(64), nullable=False),
        sa.Column('calculation_version', sa.String(32), nullable=False),
        sa.Column('total_cost', sa.Numeric(18, 6), nullable=False),
        sa.Column('allocated_total', sa.Numeric(18, 6), nullable=False),
        sa.Column('unresolved_cost', sa.Numeric(18, 6), nullable=False),
        sa.Column('currency', sa.String(8), nullable=False),
        sa.Column('status', sa.String(64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('infrastructure_cost_window_id', 'generation_number', name='uq_alloc_gen_window_number'),
        sa.UniqueConstraint('infrastructure_cost_window_id', 'evidence_fingerprint', name='uq_alloc_gen_window_fingerprint'),
        sa.CheckConstraint('generation_number > 0', name='ck_alloc_gen_number'),
        sa.CheckConstraint('allocated_total >= 0 AND unresolved_cost >= 0', name='ck_alloc_gen_amounts'),
        sa.CheckConstraint('allocated_total + unresolved_cost = total_cost', name='ck_alloc_gen_conservation'))
    op.create_index('ix_allocation_generations_infrastructure_cost_window_id', 'allocation_generations', ['infrastructure_cost_window_id'])
    op.create_table('generation_allocations',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('generation_id', sa.Uuid(), sa.ForeignKey('allocation_generations.id'), nullable=False),
        sa.Column('customer_id', sa.Uuid(), sa.ForeignKey('customers.id'), nullable=False),
        sa.Column('workload_weight', sa.Numeric(12, 8), nullable=False),
        sa.Column('allocated_cost', sa.Numeric(18, 6), nullable=False),
        sa.UniqueConstraint('generation_id', 'customer_id', name='uq_gen_alloc_customer'),
        sa.CheckConstraint('allocated_cost >= 0', name='ck_gen_alloc_cost'))
    op.create_index('ix_generation_allocations_generation_id', 'generation_allocations', ['generation_id'])


def downgrade():
    # Refuse loss of staged financial evidence; explicit archival/removal is a separate operation.
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT COUNT(*) FROM allocation_generations')).scalar_one():
        raise RuntimeError('Cannot downgrade while allocation generations exist')
    op.drop_index('ix_generation_allocations_generation_id', table_name='generation_allocations')
    op.drop_table('generation_allocations')
    op.drop_index('ix_allocation_generations_infrastructure_cost_window_id', table_name='allocation_generations')
    op.drop_table('allocation_generations')
