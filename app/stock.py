"""Stock rules. THIS IS THE FILE YOU WRITE."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Product, StockMovement


class ProductNotFound(Exception):
    pass


class NotEnoughStock(Exception):
    pass


def record_movement(db: Session, product_id: int, kind: str, quantity: int) -> Product:
    """Add stock ("inward") or remove stock ("outward"), and save the history.

    Step 1 is done for you. Write steps 2 to 5.
    """
    # Step 1: get the product and LOCK its row, so two requests cannot
    # change the same product at the same moment (PostgreSQL only).
    product = db.scalar(select(Product).where(Product.id == product_id).with_for_update())

    # Step 2: product must exist
    if product is None:
        raise ProductNotFound()

    # Step 3: cannot remove more than we have
    if kind == "outward" and quantity > product.on_hand:
        raise NotEnoughStock()

    # Step 4: change the stock
    if kind == "inward":
        product.on_hand += quantity
    else:
        product.on_hand -= quantity

    # Step 5: save the history
    db.add(StockMovement(product_id=product_id, kind=kind, quantity=quantity))
    db.commit()
    return product

