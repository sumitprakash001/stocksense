# StockSense

[![tests](https://github.com/sumitprakash001/stocksense/actions/workflows/tests.yml/badge.svg)](https://github.com/sumitprakash001/stocksense/actions/workflows/tests.yml)

Inventory API that records every stock movement and never lets stock go below zero.

**Status: in progress.** Planned next: a live demo.

![StockSense dashboard, showing demo data](dashboard.png)

## Run it
```
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000 for the dashboard, or http://127.0.0.1:8000/docs to try the API. Run the tests with `python -m pytest`.

It uses SQLite by default. To use PostgreSQL, run `docker compose up -d` and set:
```
DATABASE_URL=postgresql+psycopg://stock:stock@localhost:5432/stocksense
```

## Sales analysis
Download `train.csv` from Kaggle's [Store Item Demand Forecasting](https://www.kaggle.com/competitions/demand-forecasting-kernels-only/data)
into this folder, then run:
```
python load_sales.py
python run_sql.py
```
It loads store 1, items 1 to 10. The questions and queries are in `sql/analysis.sql`.

## Use your own sales
Click **Upload your sales** on the dashboard and choose a CSV file with the columns `date,product,units`.
- Days with no sales can be left out. They are filled in as 0.
- A file with mistakes changes nothing, and the message says which lines to fix.
- The forecast adapts to the history: up to 3 past years, or only the last 8 weeks for a new shop.

## Forecast
The forecast takes the same 4 weeks from each of the last 3 years, scales each one to today's sales level

using shop-wide growth over the last 8 weeks, and averages them.

`python evaluate.py` tests it on 13 separate 4-week periods against a simple guess (last year, unchanged).
Each test forecast only uses sales from before its start date.

**Result:** across 130 test forecasts (10 products, 13 periods), the 4-week total error was 3.1%,
compared with 4.3% for the simple guess. That is 28% lower.

## Reorder suggestions
`GET /reorder` compares the stock on hand with the 4-week forecast plus 10% extra, and says what to order and why.
Products that will run out soonest come first. It assumes a new order takes 7 days to arrive.

The Kaggle data has sales but no stock levels, so `python add_demo_stock.py` adds **made-up** stock to try it with.

## AI assistant
Ask a question like "What should I order today?" on the dashboard. It uses a model on [Groq](https://console.groq.com).
- The AI cannot reach the database. It can only request three read-only functions.
- Every answer shows the data it used, and warns about numbers that are not in that data.
- `python evaluate_ai.py` asks 15 questions and checks the answers against the database.

**Result:** 15 out of 15 test questions answered correctly. An earlier run found that the AI missed
monthly sales because one function was poorly described. That was fixed before this run.

To turn it on, create a file named `.env` containing `GROQ_API_KEY=your_key`. Git ignores this file.

## Public demo
Setting `DEMO=1` starts a view-only copy with **made-up** sales and stock, so nobody can change the data and the
Kaggle file is not shared. `render.yaml` holds the settings for hosting it on Render.

## Endpoints
| Method | Path | Purpose |
|---|---|---|
| POST | `/products` | Add a product |
| GET | `/products` | List products with current stock |
| POST | `/products/{id}/movements` | Record inward or outward stock |
| GET | `/products/{id}/movements` | Full movement history |
| GET | `/products/{id}/forecast` | Expected sales for the next 4 weeks |
| GET | `/reorder` | What to order, how much and why |
| POST | `/ask` | Ask a question in plain English |
| POST | `/upload` | Load your own sales from a CSV file |

## Design choices
- **Movement history is never edited**, so every stock number can be explained. Only "Replace everything" clears it.
- **The product row is locked during a change** (PostgreSQL), so two buyers cannot take the last item.
- **The database also refuses negative stock**, in case the code has a bug.

Starter code was written with help from Claude (AI).
