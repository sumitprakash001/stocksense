"""API endpoints. Run with: python -m uvicorn app.main:app --reload"""
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .database import Base, engine, get_db
from .models import Product, StockMovement
from .stock import NotEnoughStock, ProductNotFound, record_movement


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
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


@app.post("/products", response_model=ProductOut, status_code=201)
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


@app.post("/products/{product_id}/movements", response_model=ProductOut)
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
