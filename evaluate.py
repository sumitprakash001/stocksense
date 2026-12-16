"""Test the forecast on a full year it has not seen: python evaluate.py

Makes 13 separate 4-week forecasts. Each one only uses sales from before its start date.
Error = total miss / total sold, so lower is better.
"""
from datetime import timedelta

from sqlalchemy import select

from app.database import SessionLocal
from app.forecast import HORIZON, add_up, forecast, product_sales, simple_guess
from app.models import Product

ROUNDS = 13


def evaluate(all_sales):
    """all_sales is a list of {day: units}, one per product. Returns errors in percent."""
    miss = {"simple": [0, 0], "forecast": [0, 0]}  # [4-week total, daily]
    sold = 0
    shop = add_up(all_sales)
    for sales in all_sales:
        last_day = max(sales)
        for r in range(ROUNDS):
            start = last_day + timedelta(days=1) - timedelta(days=HORIZON * (r + 1))
            actual = [sales[start + timedelta(days=n)] for n in range(HORIZON)]
            sold += sum(actual)
            guesses = {"simple": simple_guess(sales, start), "forecast": forecast(sales, shop, start)}
            for name, guess in guesses.items():
                miss[name][0] += abs(sum(guess) - sum(actual))
                miss[name][1] += sum(abs(g - a) for g, a in zip(guess, actual))
    return {name: [100 * m / sold for m in values] for name, values in miss.items()}


if __name__ == "__main__":
    with SessionLocal() as db:
        ids = db.scalars(select(Product.id).order_by(Product.id)).all()
        all_sales = [s for s in (product_sales(db, i) for i in ids) if s]
    if not all_sales:
        raise SystemExit("No sales found. Run python load_sales.py first.")
    errors = evaluate(all_sales)
    print(f"{len(all_sales)} products, {ROUNDS} forecasts each\n")
    print("method        4-week total error   daily error")
    for name, (total, daily) in errors.items():
        print(f"{name:<12}  {total:>17.1f}%  {daily:>11.1f}%")
    before, after = errors["simple"][0], errors["forecast"][0]
    change = 100 * (before - after) / before if before else 0
    word = "lower" if change >= 0 else "HIGHER"
    print(f"\nForecast error is {abs(change):.0f}% {word} than the simple guess (4-week totals).")
