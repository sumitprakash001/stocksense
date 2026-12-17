"""Public demo mode: view-only, with MADE-UP sales and stock. Turned on by DEMO=1.

The Kaggle sales are not shared online, so the demo creates its own.
"""
import math
import os
import random
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from .models import Product, Sale
from .stock import record_movement

DEMO = os.getenv("DEMO") == "1"
DAYS = 1300  # the forecast needs a little over 3 years

# name: (average units sold per day, days of stock to start with)
PRODUCTS = {"Rice 5 kg": (24, 3), "Cooking oil 1 L": (40, 5), "Tea 500 g": (30, 12), "Sugar 1 kg": (45, 21),
            "Biscuits": (60, 33), "Bath soap": (35, 45), "Shampoo": (16, 26), "Toothpaste": (22, 6)}


def view_only():
    """Added to every endpoint that changes data."""
    if DEMO:
        raise HTTPException(403, "This public demo is view-only")


def make_sales(average: int, end: date, rng: random.Random) -> list[tuple[date, int]]:
    """Daily sales with slow growth, a summer peak, busier weekends and some randomness."""
    result = []
    for n in range(DAYS):
        day = end - timedelta(days=DAYS - 1 - n)
        growth = 1 + 0.06 * (n - DAYS) / 365
        season = 1 + 0.25 * math.sin(2 * math.pi * (day.timetuple().tm_yday - 100) / 365)
        weekend = 1.25 if day.weekday() >= 5 else 0.92
        result.append((day, max(0, round(average * growth * season * weekend * rng.gauss(1, 0.12)))))
    return result


def fill_demo(db: Session) -> None:
    """Create the demo data, unless there are already products."""
    if db.scalar(select(Product.id).limit(1)) is not None:
        return
    rng = random.Random(7)  # same numbers every time
    end = date.today() - timedelta(days=1)
    for number, (name, (average, stock_days)) in enumerate(PRODUCTS.items(), 1):
        product = Product(sku=f"DEMO-{number}", name=name, on_hand=0)
        db.add(product)
        db.flush()
        rows = [{"product_id": product.id, "sold_on": day, "quantity": units}
                for day, units in make_sales(average, end, rng)]
        recent = sum(r["quantity"] for r in rows[-28:]) / 28
        db.execute(insert(Sale), rows)
        record_movement(db, product.id, "inward", round(recent * stock_days))


def make_sample_csv() -> str:
    """A small made-up file, so people can see the format and try the upload."""
    rng = random.Random(3)
    lines = ["date,product,units"]
    for name, average in (("Notebook", 18), ("Blue pen", 45), ("Eraser", 12)):
        sales = make_sales(average, date.today() - timedelta(days=1), rng)[-500:]
        lines += [f"{day},{name},{units}" for day, units in sales if units]
    return "\n".join(lines) + "\n"
