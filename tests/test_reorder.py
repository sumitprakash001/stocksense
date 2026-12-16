"""Checks the reorder rules with numbers you can work out by hand."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Product, Sale
from app.reorder import days_of_stock, order_quantity, suggest


def test_orders_what_is_missing():
    assert order_quantity(on_hand=30, expected_sales=100) == 80  # 110 needed, 30 here


def test_orders_nothing_when_there_is_enough():
    assert order_quantity(on_hand=500, expected_sales=100) == 0


def test_order_is_rounded_up():
    assert order_quantity(on_hand=0, expected_sales=5) == 6  # 5.5 needed


def test_days_of_stock():
    assert days_of_stock(25, [10] * 28) == 2    # 2 full days, the 3rd needs 10 but 5 are left
    assert days_of_stock(0, [10] * 28) == 0
    assert days_of_stock(280, [10] * 28) == 28  # exactly enough for every day


def test_urgent_only_when_stock_ends_before_delivery():
    assert suggest(1, "Soap", 60, [10] * 28).urgent is True    # 6 days left
    assert suggest(1, "Soap", 70, [10] * 28).urgent is False   # 7 days left


def test_reorder_endpoint():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Product(sku="A", name="Plenty", on_hand=900), Product(sku="B", name="Low", on_hand=15),
                    Product(sku="C", name="New", on_hand=5)])
        db.flush()
        db.add_all(Sale(product_id=i, sold_on=date(2017, 12, 31) - timedelta(days=n), quantity=10)
                   for i in (1, 2) for n in range(1300))
        db.commit()
    app.dependency_overrides[get_db] = lambda: Session(engine)
    try:
        body = TestClient(app).get("/reorder").json()
    finally:
        app.dependency_overrides.clear()
    assert [(s["name"], s["order"], s["urgent"]) for s in body["suggestions"]] == [("Low", 293, True), ("Plenty", 0, False)]
    assert body["skipped"] == ["New"]


def test_dashboard_page_opens():
    response = TestClient(app).get("/")
    assert response.status_code == 200 and "StockSense" in response.text
