"""ShopNest - a deliberately vulnerable demo API for GateCheck.

Run:  uvicorn sample_app.shopnest.main:app --port 8011
The answer key of planted flaws is in sample_app/README.md.
"""
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import db
from .auth import issue_token
from .routers import admin, debug, invoices, orders, products, users

app = FastAPI(title="ShopNest API (demo, intentionally vulnerable)")

app.include_router(orders.router, prefix="/api")
app.include_router(invoices.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(products.router, prefix="/api")
app.include_router(debug.router, prefix="/api")


class Login(BaseModel):
    username: str
    password: str


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/auth/login")
def login(body: Login):
    user = db.find_user(body.username)
    if not user or user["password"] != body.password:
        raise HTTPException(401, "Invalid credentials")
    return {"access_token": issue_token(user["id"]), "token_type": "bearer"}
