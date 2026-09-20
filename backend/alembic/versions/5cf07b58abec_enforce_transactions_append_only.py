"""enforce transactions append-only

Revision ID: 5cf07b58abec
Revises: a92283f47fee
Create Date: 2026-09-20 22:32:22.140345

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5cf07b58abec'
down_revision: Union[str, Sequence[str], None] = 'a92283f47fee'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("""
        CREATE OR REPLACE FUNCTION reject_transaction_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION
                'transactions is append-only: book a reversing entry instead of %', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER transactions_append_only
        BEFORE UPDATE OR DELETE ON transactions
        FOR EACH ROW EXECUTE FUNCTION reject_transaction_mutation();
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP TRIGGER IF EXISTS transactions_append_only ON transactions;")
    op.execute("DROP FUNCTION IF EXISTS reject_transaction_mutation();")
