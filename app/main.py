"""API endpoints. Run with: python -m uvicorn app.main:app --reload"""
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .database import Base, SessionLocal, engine, get_db
from .demo import DEMO, fill_demo, view_only
from .forecast import NotEnoughHistory, forecast, product_sales, shop_sales
from .models import Product, StockMovement
from .reorder import suggest
from .stock import NotEnoughStock, ProductNotFound, record_movement


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    if DEMO:
        with SessionLocal() as db:
            fill_demo(db)
    yield


app = FastAPI(title="StockSense", lifespan=lifespan)


class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)


class ProductOut(ProductIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    on_hand: int


class MovementIn(BaseModel):
    kind: Literal["inward", "outward"]
    quantity: int = Field(gt=0, le=1_000_000)


class MovementOut(MovementIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime


@app.post("/products", response_model=ProductOut, status_code=201, dependencies=[Depends(view_only)])
def create_product(body: ProductIn, db: Session = Depends(get_db)):
    product = Product(**body.model_dump(), on_hand=0)
    db.add(product)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A product with this SKU already exists")
    return product


@app.get("/products", response_model=list[ProductOut])
def list_products(db: Session = Depends(get_db)):
    return db.scalars(select(Product).order_by(Product.id)).all()


@app.post("/products/{product_id}/movements", response_model=ProductOut, dependencies=[Depends(view_only)])
def move_stock(product_id: int, body: MovementIn, db: Session = Depends(get_db)):
    try:
        return record_movement(db, product_id, body.kind, body.quantity)
    except ProductNotFound:
        raise HTTPException(404, "Product not found")
    except NotEnoughStock:
        raise HTTPException(409, "Not enough stock")


@app.get("/products/{product_id}/movements", response_model=list[MovementOut])
def list_movements(product_id: int, db: Session = Depends(get_db)):
    if db.get(Product, product_id) is None:
        raise HTTPException(404, "Product not found")
    return db.scalars(select(StockMovement).where(StockMovement.product_id == product_id)
                      .order_by(StockMovement.id)).all()


class ForecastOut(BaseModel):
    product_id: int
    start: date
    total: int
    daily: list[float]


@app.get("/products/{product_id}/forecast", response_model=ForecastOut)
def get_forecast(product_id: int, db: Session = Depends(get_db)):
    """Expected sales for the 4 weeks after the last recorded sale."""
    if db.get(Product, product_id) is None:
        raise HTTPException(404, "Product not found")
    sales = product_sales(db, product_id)
    if not sales:
        raise HTTPException(409, "No sales recorded for this product")
    start = max(sales) + timedelta(days=1)
    try:
        daily = forecast(sales, shop_sales(db), start)
    except NotEnoughHistory as error:
        raise HTTPException(409, str(error))
    return ForecastOut(product_id=product_id, start=start, total=round(sum(daily)),
                       daily=[round(d, 1) for d in daily])


class SuggestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    product_id: int
    name: str
    on_hand: int
    expected_sales: int
    days_left: int
    order: int
    urgent: bool
    reason: str


class ReorderOut(BaseModel):
    suggestions: list[SuggestionOut]
    skipped: list[str]  # products without enough sales history to forecast


@app.get("/reorder", response_model=ReorderOut)
def get_reorder(db: Session = Depends(get_db)):
    """What to order for the next 4 weeks. Products that run out soonest come first."""
    shop = shop_sales(db)
    suggestions, skipped = [], []
    for product in db.scalars(select(Product).order_by(Product.id)):
        sales = product_sales(db, product.id)
        try:
            if not sales:
                raise NotEnoughHistory("No sales recorded")
            daily = forecast(sales, shop, max(sales) + timedelta(days=1))
        except NotEnoughHistory:
            skipped.append(product.name)
            continue
        suggestions.append(suggest(product.id, product.name, product.on_hand, daily))
    suggestions.sort(key=lambda s: (s.days_left, -s.order))
    return ReorderOut(suggestions=suggestions, skipped=skipped)


@app.get("/config", include_in_schema=False)
def config():
    return {"demo": DEMO}


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).parent / "static" / "index.html")
