"""Run with: python -m pytest"""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.stock import NotEnoughStock, record_movement

# Tests use a temporary in-memory database, so they never touch your real data.
# To run the locking test, set TEST_DATABASE_URL to a separate, empty PostgreSQL database.
# The tests DELETE everything in that database, so never use your real one.
TEST_URL = os.getenv("TEST_DATABASE_URL")


@pytest.fixture
def client():
    if TEST_URL:
        engine = create_engine(TEST_URL)
    else:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    make_session = sessionmaker(bind=engine)

    def test_db():
        db = make_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = test_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def product_id(client):
    return client.post("/products", json={"sku": "SOAP-1", "name": "Soap"}).json()["id"]


def move(client, product_id, kind, quantity):
    return client.post(f"/products/{product_id}/movements", json={"kind": kind, "quantity": quantity})


def test_inward_adds_stock(client, product_id):
    response = move(client, product_id, "inward", 10)
    assert response.status_code == 200
    assert response.json()["on_hand"] == 10


def test_outward_removes_stock(client, product_id):
    move(client, product_id, "inward", 10)
    assert move(client, product_id, "outward", 4).json()["on_hand"] == 6


def test_can_remove_exactly_all_stock(client, product_id):
    move(client, product_id, "inward", 5)
    assert move(client, product_id, "outward", 5).json()["on_hand"] == 0


def test_cannot_go_below_zero(client, product_id):
    move(client, product_id, "inward", 3)
    assert move(client, product_id, "outward", 4).status_code == 409
    assert client.get("/products").json()[0]["on_hand"] == 3


def test_unknown_product(client):
    assert move(client, 999, "inward", 1).status_code == 404


def test_history_is_saved(client, product_id):
    move(client, product_id, "inward", 10)
    move(client, product_id, "outward", 2)
    history = client.get(f"/products/{product_id}/movements").json()
    assert [(m["kind"], m["quantity"]) for m in history] == [("inward", 10), ("outward", 2)]


@pytest.mark.skipif(not TEST_URL, reason="needs PostgreSQL")
def test_two_buyers_cannot_take_the_last_item(client, product_id):
    """10 buyers want 1 item at the same moment, 20 rounds. One must win each time."""
    buyers = 10
    engine = create_engine(TEST_URL, pool_size=buyers)
    start_together = Barrier(buyers)

    def buy(_):
        with Session(engine) as db:
            db.connection()         # connect first, so only the stock change is timed
            start_together.wait()
            try:
                record_movement(db, product_id, "outward", 1)
                return "sold"
            except NotEnoughStock:
                return "refused"

    for _ in range(20):
        move(client, product_id, "inward", 1)
        with ThreadPoolExecutor(buyers) as pool:
            results = list(pool.map(buy, range(buyers)))
        assert results.count("sold") == 1
    engine.dispose()
