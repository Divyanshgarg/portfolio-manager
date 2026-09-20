from sqlalchemy import Numeric
from sqlalchemy.orm import DeclarativeBase

# Shared column types. Every monetary value in the schema uses one of these.
Money = Numeric(18, 2)
Quantity = Numeric(20, 4)
Price = Numeric(18, 4)


class Base(DeclarativeBase):
    pass
