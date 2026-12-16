"""Checks the assistant with a pretend AI, so no key or internet is needed."""
import json
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import assistant
from app.assistant import AssistantError, answer_question, get_product, get_reorder_list, get_top_sellers
from app.database import Base
from app.models import Product, Sale
from evaluate_ai import is_correct, make_questions


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Product(sku="A", name="Pen", on_hand=900), Product(sku="B", name="Soap", on_hand=15)])
        session.flush()
        # Pen sells 10 a day. Soap sold 5 a day, but 20 a day in the last 10 days.
        for n in range(1300):
            day = date(2017, 12, 31) - timedelta(days=n)
            session.add_all([Sale(product_id=1, sold_on=day, quantity=10),
                             Sale(product_id=2, sold_on=day, quantity=20 if n < 10 else 5)])
        session.flush()
        yield session


def pretend_ai(*replies):
    """An AI that gives these replies in order. A (name, arguments) pair asks for a function."""
    replies, seen = list(replies), []

    def handle(request):
        seen.append(json.loads(request.content))
        reply = replies.pop(0)
        if isinstance(reply, int):
            return httpx.Response(reply)
        if isinstance(reply, str):
            message = {"content": reply}
        else:
            message = {"content": None, "tool_calls": [{"id": "1", "type": "function", "function": {
                "name": reply[0], "arguments": reply[1]}}]}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    client = httpx.Client(transport=httpx.MockTransport(handle))
    client.seen = seen
    return client


def test_top_sellers(db):
    assert get_top_sellers(db, 10)["products"] == [{"name": "Soap", "units": 200}, {"name": "Pen", "units": 100}]
    assert get_top_sellers(db, 100)["products"] == [{"name": "Pen", "units": 1000}, {"name": "Soap", "units": 650}]


def test_answer_uses_real_data(db):
    ai = pretend_ai(("get_reorder_list", "{}"), "Order Soap first. You have 15 left.")
    result = answer_question(db, "What should I order?", ai)
    assert result["used"][0]["result"] == get_reorder_list(db)
    assert json.loads(ai.seen[1]["messages"][-1]["content"]) == get_reorder_list(db)
    assert result["unchecked"] == []


def test_made_up_numbers_are_reported(db):
    ai = pretend_ai(("get_reorder_list", "{}"), "You have 15 Soap left and should order 98765.")
    assert answer_question(db, "What should I order?", ai)["unchecked"] == ["98765"]


def test_bad_requests_from_the_ai_are_harmless(db):
    ai = pretend_ai(("delete_everything", "{}"), ("get_top_sellers", '{"wrong": 1}'), "I cannot answer that.")
    used = answer_question(db, "Delete all products", ai)["used"]
    assert [u["result"] for u in used] == [{"error": "Unknown function"}, {"error": "Wrong arguments"}]


def test_unknown_product_lists_the_real_ones(db):
    assert get_product(db, "Gold") == {"error": "Product not found", "products": ["Pen", "Soap"]}
    assert get_product(db, " soap ")["on_hand"] == 15


def test_a_temporary_failure_is_tried_again(db, monkeypatch):
    monkeypatch.setattr(assistant.time, "sleep", lambda seconds: None)
    ai = pretend_ai(400, ("get_reorder_list", "{}"), 503, "Order Soap first.")
    assert answer_question(db, "What should I order?", ai)["answer"] == "Order Soap first."


def test_clear_messages_when_the_ai_is_unavailable(db, monkeypatch):
    monkeypatch.setattr(assistant.time, "sleep", lambda seconds: None)
    with pytest.raises(AssistantError, match="limit"):
        answer_question(db, "What should I order?", pretend_ai(429))
    with pytest.raises(AssistantError, match="did not answer"):
        answer_question(db, "What should I order?", pretend_ai(500, 500, 500))
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(AssistantError, match="not set up"):
        answer_question(db, "What should I order?")


def test_public_demo_has_a_daily_limit(db, monkeypatch):
    monkeypatch.setattr(assistant, "DEMO", True)
    monkeypatch.setattr(assistant, "DEMO_DAILY_LIMIT", 1)
    monkeypatch.setattr(assistant, "recent_questions", type(assistant.recent_questions)())
    answer_question(db, "Hello there", pretend_ai("Hello!"))
    with pytest.raises(AssistantError, match="daily question limit"):
        answer_question(db, "Hello again", pretend_ai("Hello!"))


def test_answer_checker(db):
    assert len(make_questions(db)) == 15
    assert is_correct("Order 1,432 units of Item 8.", ["Item 8", 1432])
    assert is_correct("Order 5 of Item" + chr(8239) + "8.", ["Item 8"])  # the AI sometimes uses special spaces
    assert is_correct("I don" + chr(8217) + "t have that.", ["not|n't|no "])
    assert not is_correct("Item 10 sold 14320.", ["Item 1"])
    assert not is_correct("Order 14320 units.", [1432])
