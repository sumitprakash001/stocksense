"""Checks uploading a shop's own sales file."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import demo
from app.database import Base, get_db
from app.main import app
from app.models import Product, Sale, StockMovement
from app.upload import UploadError, fill_missing_days, read_csv


@pytest.fixture
def engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def client(engine):
    def test_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = test_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_file(name="Soap", days=100, end=date(2026, 6, 30), units=10):
    lines = [f"{end - timedelta(days=n)},{name},{units}" for n in range(days)]
    return "date,product,units\n" + "\n".join(lines)


def send(client, text, replace=False):
    return client.post("/upload", params={"replace": replace}, content=text, headers={"Content-Type": "text/csv"})


def test_missing_days_become_zero():
    sales = {date(2026, 1, 1): 5, date(2026, 1, 4): 7}
    assert fill_missing_days(sales, date(2026, 1, 5)) == {
        date(2026, 1, 1): 5, date(2026, 1, 2): 0, date(2026, 1, 3): 0, date(2026, 1, 4): 7, date(2026, 1, 5): 0}


def test_reads_common_formats_and_adds_up_repeats():
    text = 'Date;Item;Qty\n31-12-2025;Soap;"1,200"\n31/12/2025; soap ;5\n\n2025-12-30;Rice  5 kg;2.0\n'
    assert read_csv(text.encode("utf-8-sig")) == {"Soap": {date(2025, 12, 31): 1205}, "Rice 5 kg": {date(2025, 12, 30): 2}}


@pytest.mark.parametrize("text, message", [
    ("day,thing\n2026-01-01,Soap", 'no "product" column'),
    ("date,product,units\n", "no sales"),
    ("date,product,units\n2026-01-01,Soap,5\n2026-13-45,Soap,5", "Line 3"),
    ("date,product,units\n2026-01-01,Soap,-5", "whole number"),
    ("date,product,units\n2026-01-01,Soap", "column is missing"),
    ("date,product,units\n2999-01-01,Soap,5", "in the future"),
    ("", 'no "date" column'),
])
def test_mistakes_are_explained(text, message):
    with pytest.raises(UploadError, match=message):
        read_csv(text.encode())


def test_upload_gives_a_reorder_list(client):
    assert send(client, make_file()).status_code == 200
    plan = client.get("/reorder").json()["suggestions"]
    assert [(p["name"], p["expected_sales"], p["order"]) for p in plan] == [("Soap", 280, 308)]


def test_same_file_twice_changes_nothing(client, engine):
    for _ in range(2):
        assert send(client, make_file()).status_code == 200
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Sale)) == 100
        assert db.scalar(select(func.count()).select_from(Product)) == 1


def test_stock_is_kept_when_sales_are_updated(client):
    send(client, make_file())
    client.post("/products/1/movements", json={"kind": "inward", "quantity": 40})
    send(client, make_file(name="SOAP", days=110, end=date(2026, 7, 10)))
    assert [(p["name"], p["on_hand"]) for p in client.get("/products").json()] == [("Soap", 40)]


def test_bad_file_changes_nothing_even_with_replace(client):
    send(client, make_file())
    assert send(client, make_file() + "\nbad,Soap,1", replace=True).status_code == 400
    assert len(client.get("/reorder").json()["suggestions"]) == 1


def test_old_and_new_data_do_not_mix_unless_replaced(client, engine):
    send(client, make_file(end=date(2017, 12, 31)))
    client.post("/products/1/movements", json={"kind": "inward", "quantity": 40})
    assert "Replace everything" in send(client, make_file(name="Pen")).json()["detail"]
    assert send(client, make_file(name="Pen"), replace=True).status_code == 200
    assert [p["name"] for p in client.get("/products").json()] == ["Pen"]
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(StockMovement)) == 0


def test_sample_file_can_be_uploaded(client):
    assert send(client, client.get("/sample.csv").text).status_code == 200
    assert len(client.get("/reorder").json()["suggestions"]) == 3


def test_public_demo_refuses_uploads(client, monkeypatch):
    monkeypatch.setattr(demo, "DEMO", True)
    assert send(client, make_file()).status_code == 403
