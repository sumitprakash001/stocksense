"""Checks each query in sql/analysis.sql on a tiny dataset with known answers."""
from datetime import date

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Product, Sale
from load_sales import load
from run_sql import load_queries

SALES = {
    "Pen": [("2016-05-01", 10), ("2017-01-10", 5), ("2017-01-20", 7), ("2017-11-05", 20)],
    "Soap": [("2016-12-31", 4), ("2017-01-15", 30), ("2017-10-01", 1), ("2017-12-31", 2)],
}
EXPECTED = {
    "q1": [("Pen", 42), ("Soap", 37)],
    "q2": [("2016-05", 10), ("2016-12", 4), ("2017-01", 42), ("2017-10", 1), ("2017-11", 20), ("2017-12", 2)],
    "q3": [("Soap", 3), ("Pen", 20)],
    "q4": [("Pen", 10, 32), ("Soap", 4, 33)],
    "q5": [("Pen", "2017-11", 20), ("Soap", "2017-01", 30)],
}


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.mark.parametrize("name", EXPECTED)
def test_query(db, name):
    query = load_queries()[name]
    if not query:
        pytest.skip(f"{name} is not written yet")
    for product, days in SALES.items():
        row = Product(sku=product, name=product)
        db.add(row)
        db.flush()
        db.add_all(Sale(product_id=row.id, sold_on=date.fromisoformat(d), quantity=q) for d, q in days)
    db.flush()
    assert [tuple(r) for r in db.execute(text(query))] == EXPECTED[name]


def test_loader_keeps_store_1_and_can_run_twice(db, tmp_path):
    path = tmp_path / "train.csv"
    path.write_text("date,store,item,sales\n2017-01-01,1,1,13\n2017-01-02,1,1,11\n"
                    "2017-01-01,2,1,99\n2017-01-01,1,50,99\n")
    load(db, path)
    load(db, path)
    assert [q for (q,) in db.execute(text("SELECT quantity FROM sales ORDER BY sold_on"))] == [13, 11]
