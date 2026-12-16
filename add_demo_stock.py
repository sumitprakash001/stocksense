"""Give the 10 Kaggle products some MADE-UP stock, so /reorder has something to show.

The Kaggle data only has sales. Run once: python add_demo_stock.py
Products that already have stock are left alone.
"""
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Product
from app.stock import record_movement

DEMO_STOCK = {"ITEM-1": 90, "ITEM-2": 1800, "ITEM-3": 420, "ITEM-4": 600, "ITEM-5": 60,
              "ITEM-6": 900, "ITEM-7": 1300, "ITEM-8": 350, "ITEM-9": 1600, "ITEM-10": 2500}

if __name__ == "__main__":
    with SessionLocal() as db:
        products = db.scalars(select(Product).where(Product.sku.in_(DEMO_STOCK))).all()
        if not products:
            raise SystemExit("No products found. Run python load_sales.py first.")
        todo = [(p.id, p.name, DEMO_STOCK[p.sku]) for p in products if p.on_hand == 0]
        for product_id, name, quantity in todo:
            record_movement(db, product_id, "inward", quantity)
            print(f"{name}: added {quantity}")
        print(f"Done. {len(products) - len(todo)} products already had stock.")
