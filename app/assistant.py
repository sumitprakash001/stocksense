"""AI assistant: answers questions about stock and sales in plain English.

The AI never touches the database. It can only ask for the three read-only functions
in TOOLS. We run them, send back the results, and show the user the data that was used.
"""
import json
import logging
import os
import re
import time
from collections import deque
from datetime import date, timedelta

import httpx
from dotenv import load_dotenv
from sqlalchemy import Date, bindparam, func, select, text
from sqlalchemy.orm import Session

from .demo import DEMO
from .models import Product, Sale
from .reorder import reorder_list

load_dotenv()  # reads GROQ_API_KEY from the .env file

URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
MAX_ROUNDS = 4
MAX_TRIES = 3  # the service sometimes fails for a moment, so try again before giving up
DEMO_DAILY_LIMIT = 30  # questions per day on the public demo, to protect the free quota
recent_questions = deque()
log = logging.getLogger("stocksense")


class AssistantError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


# ---------- The three functions the AI can use ----------

# Only count sales where s.sold_on is AFTER :start (the code below fills in :start).
TOP_SELLERS_SQL = """
SELECT p.name, SUM(s.quantity) AS units
FROM sales s
JOIN products p ON p.id = s.product_id
WHERE s.sold_on > :start
GROUP BY p.name
ORDER BY units DESC
"""


def last_day(db: Session) -> date | None:
    return db.scalar(select(func.max(Sale.sold_on)))


def get_top_sellers(db: Session, days: int = 30) -> dict:
    """Units sold per product in the last `days` days of the data."""
    if not TOP_SELLERS_SQL.strip():
        raise NotImplementedError("Write TOP_SELLERS_SQL in app/assistant.py")
    days = min(max(int(days), 1), 365)
    end = last_day(db)
    if end is None:
        return {"error": "No sales recorded"}
    query = text(TOP_SELLERS_SQL).bindparams(bindparam("start", type_=Date))
    rows = db.execute(query, {"start": end - timedelta(days=days)}).mappings()
    return {"days": days, "until": str(end), "products": [dict(row) for row in rows]}


def get_reorder_list(db: Session) -> dict:
    """What to order, with totals already added up so the AI does no maths."""
    suggestions, skipped = reorder_list(db)
    keys = ("name", "on_hand", "expected_sales", "days_left", "order", "urgent")
    return {"urgent_products": sum(s.urgent for s in suggestions),
            "total_units_to_order": sum(s.order for s in suggestions),
            "urgent_units_to_order": sum(s.order for s in suggestions if s.urgent),
            "products": [{key: getattr(s, key) for key in keys} for s in suggestions],
            "not_enough_history": skipped}


def get_product(db: Session, name: str) -> dict:
    """Stock, forecast and the last 12 months of sales for one product."""
    product = db.scalar(select(Product).where(func.lower(Product.name) == str(name).strip().lower()))
    if product is None:
        return {"error": "Product not found", "products": list(db.scalars(select(Product.name).order_by(Product.id)))}
    monthly = {}
    end = last_day(db)
    if end is not None:
        rows = db.execute(select(Sale.sold_on, Sale.quantity)
                          .where(Sale.product_id == product.id, Sale.sold_on > end - timedelta(days=365)))
        for day, units in rows:
            monthly[f"{day:%Y-%m}"] = monthly.get(f"{day:%Y-%m}", 0) + units
    plan = next((s for s in reorder_list(db)[0] if s.product_id == product.id), None)
    return {"name": product.name, "on_hand": product.on_hand,
            "reorder_advice": plan.reason if plan else "Not enough sales history",
            "units_to_order": plan.order if plan else None, "monthly_sales": dict(sorted(monthly.items()))}


FUNCTIONS = {"get_reorder_list": get_reorder_list, "get_top_sellers": get_top_sellers, "get_product": get_product}


def describe(name: str, description: str, properties: dict | None = None) -> dict:
    properties = properties or {}
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": list(properties)}}}


TOOLS = [
    describe("get_reorder_list", "Every product's stock, expected sales for the next 28 days, days of stock left, "
             "units to order and whether it is urgent, with totals. Use for what to order or what will run out."),
    describe("get_top_sellers", "Units sold per product in recent days, best seller first.",
             {"days": {"type": "integer", "description": "How many recent days to count, 1 to 365"}}),
        describe("get_product", "Stock, reorder advice and units sold in each of the last 12 months (like 2017-12), for one product.",
             {"name": {"type": "string", "description": "Product name"}}),
]

RULES = """You answer questions from a shop manager about stock and sales.
The data ends on {end}. Treat that as today.
- Always get facts from the functions. Never guess, and never do your own calculations.
- Use only numbers that the functions returned.
- If the functions cannot answer the question, say so.
- You can only read data. You cannot place orders or change stock.
- Answer in 1 to 4 short plain sentences, with no tables or markdown."""


# ---------- Talking to the AI ----------

def call_ai(client: httpx.Client, messages: list[dict]) -> dict:
    """Send the conversation to Groq and return its reply. Tries again after a temporary failure."""
    body = {"model": MODEL, "messages": messages, "tools": TOOLS, "temperature": 0.1, "max_completion_tokens": 1000}
    if "gpt-oss" in MODEL:
        body["reasoning_effort"] = "low"
    for attempt in range(1, MAX_TRIES + 1):
        try:
            response = client.post(URL, json=body)
            if response.status_code == 429:
                raise AssistantError("The free AI limit is used up for now. Please try again later.", 429)
            if response.status_code == 401:
                raise AssistantError("The AI key is not valid. Check GROQ_API_KEY.", 503)
            if response.is_success:
                return response.json()["choices"][0]["message"]
            problem = f"{response.status_code} {response.text[:300]}"
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as error:
            problem = repr(error)
        log.warning("AI request failed (try %s of %s): %s", attempt, MAX_TRIES, problem)
        if attempt < MAX_TRIES:
            time.sleep(2 * attempt)
    raise AssistantError("The AI service did not answer. Please try again.")


def run_function(db: Session, name: str, arguments: str) -> tuple[dict, dict]:
    """Run one function the AI asked for. Returns its arguments and result."""
    try:
        values = json.loads(arguments or "{}") or {}
        if name not in FUNCTIONS:
            return values, {"error": "Unknown function"}
        return values, FUNCTIONS[name](db, **values)
    except (TypeError, ValueError):
        return {}, {"error": "Wrong arguments"}


def numbers_in(value: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", value)}


def unsupported_numbers(answer: str, question: str, used: list[dict]) -> list[str]:
    """Numbers in the answer that are not in the data we sent, so the user can be warned."""
    known = numbers_in(question) | numbers_in(json.dumps(used, default=str)) | {"28"}
    return sorted(n for n in numbers_in(answer) - known if float(n) >= 10)


def answer_question(db: Session, question: str, client: httpx.Client | None = None) -> dict:
    """Returns the answer, the data it used, and any numbers that could not be checked."""
    key = os.getenv("GROQ_API_KEY")
    if client is None and not key:
        raise AssistantError("The AI assistant is not set up. Add GROQ_API_KEY to the .env file.", 503)
    if DEMO:
        now = time.time()
        while recent_questions and recent_questions[0] < now - 86400:
            recent_questions.popleft()
        if len(recent_questions) >= DEMO_DAILY_LIMIT:
            raise AssistantError("The demo has reached its daily question limit. Please try again tomorrow.", 429)
        recent_questions.append(now)

    messages = [{"role": "system", "content": RULES.format(end=last_day(db))}, {"role": "user", "content": question}]
    used = []
    with client or httpx.Client(headers={"Authorization": f"Bearer {key}"}, timeout=30) as ai:
        for _ in range(MAX_ROUNDS):
            reply = call_ai(ai, messages)
            calls = reply.get("tool_calls") or []
            if not calls:
                answer = (reply.get("content") or "").strip()
                if not answer:
                    break
                return {"answer": answer, "used": used, "unchecked": unsupported_numbers(answer, question, used)}
            messages.append({"role": "assistant", "content": reply.get("content") or "", "tool_calls": calls})
            for call in calls:
                name = call["function"]["name"]
                arguments, result = run_function(db, name, call["function"]["arguments"])
                used.append({"function": name, "arguments": arguments, "result": result})
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, default=str)})
    raise AssistantError("The AI could not finish an answer. Try asking in a simpler way.")
