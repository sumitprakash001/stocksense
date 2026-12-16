"""Database tables."""
from datetime import date, datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class Product(Base):
    __tablename__ = "products"
    # Last line of defence: the database itself refuses negative stock.
    __table_args__ = (CheckConstraint("on_hand >= 0", name="stock_not_negative"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    on_hand: Mapped[int] = mapped_column(default=0)


class StockMovement(Base):
    """History of every change. Rows are added, never edited."""
    __tablename__ = "stock_movements"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # "inward" or "outward"
    quantity: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Sale(Base):
    """Units sold per product per day, loaded from the Kaggle dataset."""
    __tablename__ = "sales"
    __table_args__ = (UniqueConstraint("product_id", "sold_on", name="one_row_per_day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    sold_on: Mapped[date]
    quantity: Mapped[int]
