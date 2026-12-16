"""Reorder suggestions: what to order, how much, and why."""
from dataclasses import dataclass
from datetime import timedelta
from math import ceil

from sqlalchemy import select
from sqlalchemy.orm import Session

from .forecast import NotEnoughHistory, forecast, product_sales, shop_sales
from .models import Product

SAFETY = 0.10        # keep 10% extra, because no forecast is perfect
DELIVERY_DAYS = 7    # assume a new order takes a week to arrive


@dataclass
class Suggestion:
    product_id: int
    name: str
    on_hand: int
    expected_sales: int   # next 28 days
    days_left: int        # 28 means the stock lasts the whole period
    order: int
    urgent: bool
    reason: str


def order_quantity(on_hand: int, expected_sales: float) -> int:
    """Units to order so stock covers the expected sales plus the safety extra."""
    target = round(expected_sales * (1 + SAFETY), 6)  # round() removes tiny decimal errors like 110.00000000000001
    return max(0, ceil(target - on_hand))


def days_of_stock(on_hand: int, daily: list[float]) -> int:
    """How many full days the stock lasts if sales follow the forecast."""
    left = on_hand
    for day, units in enumerate(daily):  # day is 0, 1, 2, ...
        if units > left:
            return day
        left -= units
    return len(daily)


def suggest(product_id: int, name: str, on_hand: int, daily: list[float]) -> Suggestion:
    """Put the two rules together and explain the result."""
    expected = sum(daily)
    order = order_quantity(on_hand, expected)
    days = days_of_stock(on_hand, daily)
    urgent = order > 0 and days < DELIVERY_DAYS
    if order == 0:
        reason = f"Enough stock: {on_hand} on hand, about {round(expected)} expected to sell in {len(daily)} days."
    elif days == len(daily):
        reason = f"Stock just covers the {round(expected)} expected sales. Ordering {order} restores the {SAFETY:.0%} safety extra."
    else:
        reason = (f"Stock lasts about {days} days. {on_hand} on hand, about {round(expected)} "
                  f"expected to sell in {len(daily)} days, plus {SAFETY:.0%} extra.")
        if urgent:
            reason += f" It may run out before a new order arrives ({DELIVERY_DAYS} days)."
    return Suggestion(product_id, name, on_hand, round(expected), days, order, urgent, reason)


def reorder_list(db: Session) -> tuple[list[Suggestion], list[str]]:
    """Suggestions for every product, soonest to run out first, plus the names we could not forecast."""
    shop = shop_sales(db)
    suggestions, skipped = [], []
    for product in db.scalars(select(Product).order_by(Product.id)):
        sales = product_sales(db, product.id)
        try:
            if not sales:
                raise NotEnoughHistory("No sales recorded")
            daily = forecast(sales, shop, max(sales) + timedelta(days=1))
        except NotEnoughHistory:
            skipped.append(product.name)
            continue
        suggestions.append(suggest(product.id, product.name, product.on_hand, daily))
    suggestions.sort(key=lambda s: (s.days_left, -s.order))
    return suggestions, skipped
