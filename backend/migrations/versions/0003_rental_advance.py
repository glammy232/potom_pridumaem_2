"""Allow isolated, refundable rental advance reserves."""
from alembic import op
import sqlalchemy as sa
revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('reserves') as batch:
        batch.drop_constraint('reserve_kind', type_='check')
        batch.create_check_constraint('reserve_kind', "kind IN ('payment', 'deposit', 'advance')")


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT count(*) FROM reserves WHERE kind = 'advance'")).scalar():
        raise ValueError('Return rental advances before downgrading')
    with op.batch_alter_table('reserves') as batch:
        batch.drop_constraint('reserve_kind', type_='check')
        batch.create_check_constraint('reserve_kind', "kind IN ('payment', 'deposit')")
