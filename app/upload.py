"""Load a shop's own sales from a CSV file with the columns: date, product, units."""
import csv
import io
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from .forecast import RECENT, years_of_history
from .models import Product, Sale, StockMovement

MAX_BYTES = 5_000_000
MAX_PRODUCTS = 100
OLDEST = date(2000, 1, 1)
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y")  # 2026-12-31, 31-12-2026, 31/12/2026
COLUMNS = {"date": ("date", "day"),
           "product": ("product", "product name", "item", "name"),
           "units": ("units", "quantity", "qty", "units sold")}


class UploadError(Exception):
    """Something in the file needs fixing. The message is shown to the user."""


def read_date(value: str) -> date:
    for pattern in DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    raise ValueError(f'"{value[:20]}" is not a date like 2026-12-31 or 31-12-2026')


def read_units(value: str) -> int:
    try:
        number = float(value.replace(",", "").strip())
        if number >= 0 and number == int(number) and number <= 1_000_000:
            return int(number)
    except (ValueError, OverflowError):
        pass
    raise ValueError(f'"{value[:20]}" is not a whole number of units')


def find_columns(header: list[str]) -> dict[str, int]:
    """Find which position holds the date, the product and the units."""
    names = [name.strip().lower() for name in header]
    found = {}
    for column, choices in COLUMNS.items():
        position = next((names.index(choice) for choice in choices if choice in names), None)
        if position is None:
            raise UploadError(f'The file has no "{column}" column. The first line must be: date,product,units')
        found[column] = position
    return found


def read_csv(content: bytes) -> dict[str, dict[date, int]]:
    """Return {product: {day: units}}. Several rows for one product and day are added up."""
    if len(content) > MAX_BYTES:
        raise UploadError("The file is larger than 5 MB")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")  # files saved by older Excel versions
    first_line = text.split("\n", 1)[0]
    separator = max(",;\t", key=first_line.count)
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
    try:
        columns = find_columns(next(rows, []))
        sales, names, problems = defaultdict(lambda: defaultdict(int)), {}, []
        for row in rows:
            if not any(cell.strip() for cell in row):
                continue  # skip empty lines
            try:
                day = read_date(row[columns["date"]])
                product = " ".join(row[columns["product"]].split())
                units = read_units(row[columns["units"]])
                if not product or len(product) > 120:
                    raise ValueError("the product name is empty or too long")
                if not OLDEST <= day <= date.today() + timedelta(days=1):
                    raise ValueError(f"the date {day} is in the future or too old")
            except (ValueError, IndexError) as error:
                problems.append(f"Line {rows.line_num}: {error if isinstance(error, ValueError) else 'a column is missing'}")
                if len(problems) == 5:
                    break
                continue
            name = names.setdefault(product.lower(), product)  # "Soap" and "soap" are the same product
            sales[name][day] += units
    except csv.Error as error:
        raise UploadError("This does not look like a CSV file") from error
    if problems:
        raise UploadError("Please fix these lines and try again. " + ". ".join(problems))
    if not sales:
        raise UploadError("The file has no sales in it")
    if len(sales) > MAX_PRODUCTS:
        raise UploadError(f"The file has {len(sales)} products. The limit is {MAX_PRODUCTS}")
    return {name: dict(days) for name, days in sales.items()}


def fill_missing_days(sales: dict[date, int], last_day: date) -> dict[date, int]:
    """Shops usually leave out days when nothing was sold. Add those days with 0 units."""
    first_day = min(sales)
    all_days = [first_day + timedelta(days=n) for n in range((last_day - first_day).days + 1)]
    return {day: sales.get(day, 0) for day in all_days}


def save_upload(db: Session, content: bytes, replace: bool) -> dict:
    """Save the file's sales. If anything goes wrong, nothing is changed."""
    uploaded = read_csv(content)
    last_day = max(max(days) for days in uploaded.values())
    current_end = db.scalar(select(func.max(Sale.sold_on)))
    if not replace and current_end and abs((last_day - current_end).days) > 31:
        raise UploadError(f"The current sales end on {current_end}, but this file ends on {last_day}. "
                          'These do not fit together. Tick "Replace everything" to use only your file.')
    if replace:
        for table in (StockMovement, Sale, Product):  # this order, because the first two point to Product
            db.execute(delete(table))
    existing = {name.lower(): product_id for product_id, name in db.execute(select(Product.id, Product.name))}
    report = []
    for name, days in uploaded.items():
        sales = fill_missing_days(days, last_day)
        product_id = existing.get(name.lower())
        is_new = product_id is None
        if is_new:
            product = Product(sku=f"CSV-{uuid.uuid4().hex[:12]}", name=name, on_hand=0)
            db.add(product)
            db.flush()
            product_id = product.id
        db.execute(delete(Sale).where(Sale.product_id == product_id))
        db.execute(insert(Sale), [{"product_id": product_id, "sold_on": day, "quantity": units} for day, units in sales.items()])
        report.append({"name": name, "new": is_new, "days": len(sales), "forecast": describe(sales, last_day)})
    db.commit()
    return {"products": report, "last_day": last_day}


def describe(sales: dict[date, int], last_day: date) -> str:
    """Tell the user how good a forecast this much history allows."""
    years = years_of_history(sales, last_day + timedelta(days=1))
    if years:
        return f"uses {years} past {'year' if years == 1 else 'years'}"
    if len(sales) >= RECENT:
        return "uses the last 8 weeks only, so it cannot see seasons yet"
    return f"not possible yet, needs at least {RECENT} days of sales"
