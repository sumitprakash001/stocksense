"""Load Kaggle sales (store 1, items 1 to 10) into the database.

Put train.csv in this folder, then run: python load_sales.py
Running it again replaces the old sales, so it is safe to repeat.
"""
import csv
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import delete, insert, select

from app.database import Base, SessionLocal, engine
from app.models import Product, Sale

STORE = "1"
ITEMS = [str(n) for n in range(1, 11)]


def load(db, path):
    products = {}
    for item in ITEMS:
        sku = f"ITEM-{item}"
        product = db.scalar(select(Product).where(Product.sku == sku))
        if product is None:
            product = Product(sku=sku, name=f"Item {item}", on_hand=0)
            db.add(product)
            db.flush()  # gives the new product its id
        products[item] = product.id

    with open(path, newline="") as f:
        rows = [{"product_id": products[r["item"]], "sold_on": date.fromisoformat(r["date"]),
                 "quantity": int(r["sales"])}
                for r in csv.DictReader(f) if r["store"] == STORE and r["item"] in products]
    if not rows:
        raise ValueError("No matching rows. Is this the right train.csv?")

    db.execute(delete(Sale).where(Sale.product_id.in_(products.values())))
    db.execute(insert(Sale), rows)
    db.commit()
    return rows


if __name__ == "__main__":
    path = Path("train.csv")
    if not path.exists():
        sys.exit("train.csv not found. Download it from Kaggle and put it in this folder.")
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        rows = load(db, path)
    days = [r["sold_on"] for r in rows]
    print(f"Loaded {len(rows):,} rows for {len(ITEMS)} products, {min(days)} to {max(days)}")
