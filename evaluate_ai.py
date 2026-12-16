"""Ask the AI 15 questions and check each answer against the database: python evaluate_ai.py

Takes about 9 minutes, because the free plan limits how fast we can ask.
"""
import re
import time

from app.assistant import AssistantError, answer_question, get_product, get_reorder_list, get_top_sellers
from app.database import SessionLocal

WAIT = 35  # seconds between questions


def make_questions(db):
    """Each question comes with the words or numbers a correct answer must contain."""
    plan = get_reorder_list(db)
    products = plan["products"]
    first, second, last = products[0], products[1], products[-1]
    month, year = (get_top_sellers(db, days)["products"] for days in (30, 365))
    history = get_product(db, first["name"])["monthly_sales"]
    recent = list(history)[-1]
    return [
        ("Which products are urgent to order?", [p["name"] for p in products if p["urgent"]]),
        ("How many products are urgent?", [plan["urgent_products"]]),
        ("How many units should I order in total?", [plan["total_units_to_order"]]),
        ("Which product will run out first?", [first["name"]]),
        (f"How many units of {first['name']} should I order?", [first["order"]]),
        (f"How many days will {second['name']} last?", [second["days_left"]]),
        (f"How much {last['name']} do we have in stock?", [last["on_hand"]]),
        (f"How many {second['name']} do you expect to sell in the next 4 weeks?", [second["expected_sales"]]),
        (f"Do I need to order {last['name']} now? How many units?", [last["order"]] if last["order"] else ["no"]),
        ("What was the best seller in the last 30 days, and how many units?", [month[0]["name"], month[0]["units"]]),
        ("What was the slowest seller in the last 30 days?", [month[-1]["name"]]),
        ("Which product sold the most in the last 365 days, and how many units?", [year[0]["name"], year[0]["units"]]),
        (f"How many {first['name']} were sold in {recent}?", [history[recent]]),
        ("How much stock do we have of Gold Watch?", ["not|n't|no "]),       # no such product
        ("What profit did we make last month?", ["not|n't|no "]),             # the data has no prices
    ]


def is_correct(answer, expected):
    answer = re.sub(r"\s+", " ", answer.replace(",", "").replace(chr(8217), "'")).lower()  # also fixes special spaces and quotes
    for item in expected:
        pattern = rf"(?<!\d){item}(?!\d)" if isinstance(item, int) else item.lower()
        if isinstance(item, str) and item[-1].isdigit():
            pattern += r"(?!\d)"  # so "item 1" does not match "item 10"
        if not re.search(pattern, answer):
            return False
    return True


if __name__ == "__main__":
    score = 0
    with SessionLocal() as db:
        questions = make_questions(db)
        for number, (question, expected) in enumerate(questions, 1):
            if number > 1:
                time.sleep(WAIT)
            try:
                answer = answer_question(db, question)["answer"]
            except AssistantError as error:
                if error.status in (429, 503):
                    raise SystemExit(f"Stopped at question {number}: {error}")
                answer = f"ERROR: {error}"
            good = is_correct(answer, expected)
            score += good
            print(f"{'PASS' if good else 'FAIL'}  {number}. {question}\n      {answer}")
            if not good:
                print(f"      Expected: {expected}")
    print(f"\nScore: {score} out of {len(questions)}")
