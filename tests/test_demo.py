"""Checks the public demo: it has data, gives suggestions, and cannot be changed."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import demo
from app.database import Base, get_db
from app.main import app


@pytest.fixture
def client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        demo.fill_demo(db)
        demo.fill_demo(db)  # a second start must not add anything twice
    monkeypatch.setattr(demo, "DEMO", True)
    app.dependency_overrides[get_db] = lambda: Session(engine)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_demo_has_products_and_suggestions(client):
    body = client.get("/reorder").json()
    assert len(body["suggestions"]) == len(demo.PRODUCTS) and body["skipped"] == []
    assert {s["urgent"] for s in body["suggestions"]} == {True, False}


def test_demo_cannot_be_changed(client):
    before = client.get("/products").json()
    assert client.post("/products/1/movements", json={"kind": "inward", "quantity": 5}).status_code == 403
    assert client.post("/products", json={"sku": "X", "name": "X"}).status_code == 403
    assert client.get("/products").json() == before
