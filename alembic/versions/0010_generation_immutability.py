"""Protect persisted staged generation evidence from updates and deletes.

Revision ID: 0010_generation_immutability
Revises: 0009_allocation_generations
"""
from alembic import op

revision = '0010_generation_immutability'
down_revision = '0009_allocation_generations'
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name != 'postgresql':
        return
    op.execute('''
        CREATE FUNCTION nvtracker_reject_generation_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'allocation generation evidence is immutable'
                USING ERRCODE = '55000';
        END;
        $$
    ''')
    for table in ('allocation_generations', 'generation_allocations'):
        op.execute(f'''
            CREATE TRIGGER immutable_{table}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION nvtracker_reject_generation_mutation()
        ''')


def downgrade():
    if op.get_bind().dialect.name != 'postgresql':
        return
    for table in ('generation_allocations', 'allocation_generations'):
        op.execute(f'DROP TRIGGER immutable_{table} ON {table}')
    op.execute('DROP FUNCTION nvtracker_reject_generation_mutation()')

