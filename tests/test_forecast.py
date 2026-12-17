"""Checks the forecast on made-up sales with known answers."""
from datetime import date, timedelta

import pytest

from app.forecast import HORIZON, NotEnoughHistory, forecast, growth_rate, years_of_history
from evaluate import evaluate

START = date(2017, 1, 1)


def make_sales(per_day, days=1300):
    """per_day(years_ago) gives the units sold each day, where years_ago is 0, 1, 2 or 3."""
    return {START - timedelta(days=n): per_day((n - 1) // 364) for n in range(1, days)}


def test_growth_rate():
    shop = make_sales(lambda years_ago: 12 if years_ago == 0 else 10)
    assert growth_rate(shop, START, 1) == pytest.approx(1.2)


def test_falling_sales_give_growth_below_one():
    shop = make_sales(lambda years_ago: 5 if years_ago == 0 else 10)
    assert growth_rate(shop, START, 1) == pytest.approx(0.5)


def test_steady_sales_are_forecast_exactly():
    sales = make_sales(lambda years_ago: 10)
    assert forecast(sales, sales, START) == pytest.approx([10] * HORIZON)


def test_forecast_averages_the_three_years():
    # The shop never grows, but this product sold 9, 12 and 18 in those weeks. Average: 13.
    shop = make_sales(lambda years_ago: 100)
    sales = make_sales(lambda years_ago: 10)
    sales.update({START + timedelta(days=n - 364 * back): units
                  for back, units in ((1, 9), (2, 12), (3, 18)) for n in range(HORIZON)})
    assert forecast(sales, shop, START) == pytest.approx([13] * HORIZON)


def test_forecast_never_uses_the_future():
    sales = make_sales(lambda years_ago: 10 + years_ago)
    expected = forecast(sales, sales, START)
    sales.update({START + timedelta(days=n): 9999 for n in range(HORIZON)})
    assert forecast(sales, sales, START) == expected


def test_very_short_history_is_refused():
    sales = make_sales(lambda years_ago: 10, days=30)
    with pytest.raises(NotEnoughHistory):
        forecast(sales, sales, START)


def test_short_history_uses_the_last_8_weeks():
    sales = {START - timedelta(days=n): 20 if (START - timedelta(days=n)).weekday() == 5 else 10 for n in range(1, 90)}
    expected = [20 if (START + timedelta(days=n)).weekday() == 5 else 10 for n in range(HORIZON)]
    assert years_of_history(sales, START) == 0
    assert forecast(sales, sales, START) == pytest.approx(expected)  # Saturdays stay busier


def test_two_years_of_history_are_used():
    sales = make_sales(lambda years_ago: 10, days=900)
    assert years_of_history(sales, START) == 2
    assert forecast(sales, sales, START) == pytest.approx([10] * HORIZON)


def test_evaluate_gives_zero_error_for_a_perfect_forecast():
    steady = {date(2012, 1, 1) + timedelta(days=n): 10 for n in range(1826)}
    assert evaluate([steady])["forecast"] == pytest.approx([0, 0])
