"""Demand forecast for the next 4 weeks.

Idea: look at the same 4 weeks in each of the last 3 years, scale each year up or
down to today's sales level, then take the average.
With less history it uses the years it has. With under about 14 months it uses the
last 8 weeks instead, which cannot see seasons such as a summer peak.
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


def years_of_history(sales: Sales, start: date) -> int:
    """How many past years (0 to 3) have enough data to use."""
    years = 0
    for years_back in YEARS:
        oldest_day_needed = start - YEAR * years_back - timedelta(days=RECENT)
        if oldest_day_needed not in sales:
            break
        years = years_back
    return years


def recent_average(sales: Sales, start: date) -> list[float]:
    """For short histories: average the last 8 weeks, separately for each day of the week."""
    recent_days = [start - timedelta(days=n) for n in range(1, RECENT + 1)]
    if any(day not in sales for day in recent_days):
        raise NotEnoughHistory(f"Needs at least {RECENT} days of sales")
    result = []
    for n in range(HORIZON):
        weekday = (start + timedelta(days=n)).weekday()
        same_days = [sales[day] for day in recent_days if day.weekday() == weekday]
        result.append(sum(same_days) / len(same_days))
    return result


def forecast(sales: Sales, shop: Sales, start: date) -> list[float]:
    """Expected units per day for the 28 days from start."""
    years = years_of_history(sales, start)
    if years == 0:
        return recent_average(sales, start)
    scaled = []  # one list of 28 numbers for each year we look back
    for years_back in YEARS[:years]:
        growth = growth_rate(shop, start, years_back)
        scaled.append([units * growth for units in simple_guess(sales, start, years_back)])
    result = []
    for day_values in zip(*scaled):  # day_values holds one number per year for this day
        result.append(sum(day_values) / len(day_values))
    return result
