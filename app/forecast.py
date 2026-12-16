"""Demand forecast for the next 4 weeks.

Idea: look at the same 4 weeks in each of the last 3 years, scale each year up or
down to today's sales level, then take the average.
"""
from collections import Counter
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Sale

HORIZON = 28                   # forecast 4 weeks ahead
RECENT = 56                    # measure growth over the last 8 weeks
YEARS = (1, 2, 3)              # how many years back to look
YEAR = timedelta(days=364)     # exactly 52 weeks, so Monday is compared with Monday

Sales = dict[date, int]        # {day: units sold}


class NotEnoughHistory(Exception):
    pass


def product_sales(db: Session, product_id: int) -> Sales:
    """Units sold per day for one product."""
    rows = db.execute(select(Sale.sold_on, Sale.quantity).where(Sale.product_id == product_id))
    return {day: quantity for day, quantity in rows}


def shop_sales(db: Session) -> Sales:
    """Units sold per day for all products together."""
    rows = db.execute(select(Sale.sold_on, func.sum(Sale.quantity)).group_by(Sale.sold_on))
    return {day: quantity for day, quantity in rows}


def add_up(products: list[Sales]) -> Sales:
    """Same as shop_sales, but from sales that are already loaded."""
    total = Counter()
    for sales in products:
        total.update(sales)
    return dict(total)


def simple_guess(sales: Sales, start: date, years_back: int = 1) -> list[float]:
    """The same 28 days from an earlier year, unchanged."""
    return [sales[start + timedelta(days=n) - YEAR * years_back] for n in range(HORIZON)]


def growth_rate(shop: Sales, start: date, years_back: int) -> float:
    """How much the whole shop grew since that year. 1.10 means 10% growth.

    Uses the whole shop, because one product's sales jump around too much.
    Only uses days BEFORE start, because a real forecast cannot see the future.
    """
    recent_days = [start - timedelta(days=n) for n in range(1, RECENT + 1)]
    now = sum(shop[day] for day in recent_days)
    then = sum(shop[day - YEAR * years_back] for day in recent_days)
    if then == 0:
        return 1.0
    return now / then


def forecast(sales: Sales, shop: Sales, start: date) -> list[float]:
    """Expected units per day for the 28 days from start."""
    try:
        scaled = []  # one list of 28 numbers for each year we look back
        for years_back in YEARS:
            growth = growth_rate(shop, start, years_back)
            scaled.append([units * growth for units in simple_guess(sales, start, years_back)])
    except KeyError:
        raise NotEnoughHistory("Needs a little over 3 years of daily sales")
    result = []
    for day_values in zip(*scaled):  # day_values holds the 3 numbers for one day
        result.append(sum(day_values) / len(day_values))
    return result
