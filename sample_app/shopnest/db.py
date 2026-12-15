"""In-memory demo data for ShopNest. Resets every time the app starts.

All names, emails and keys below are fictional demo values.
"""
from __future__ import annotations

import copy
from typing import Optional

_SEED = {
    "users": {
        1: {"id": 1, "username": "alice", "password": "alice-demo-pass", "role": "customer", "active": True,
            "email": "alice@shopnest.example", "phone": "+1-555-0101", "address": "12 Elm St, Springfield"},
        2: {"id": 2, "username": "bob", "password": "bob-demo-pass", "role": "customer", "active": True,
            "email": "bob@shopnest.example", "phone": "+1-555-0102", "address": "48 Oak Ave, Shelbyville"},
        3: {"id": 3, "username": "carol", "password": "carol-demo-pass", "role": "admin", "active": True,
            "email": "carol@shopnest.example", "phone": "+1-555-0103", "address": "HQ"},
        99: {"id": 99, "username": "temp-contractor", "password": "temp-demo-pass", "role": "customer", "active": True,
             "email": "contractor@shopnest.example", "phone": "+1-555-0199", "address": "n/a"},
    },
    "orders": {
        1001: {"id": 1001, "owner_id": 1, "items": ["Desk lamp"], "total": 39.90, "card_last4": "4242", "status": "shipped"},
        1002: {"id": 1002, "owner_id": 2, "items": ["Noise-cancelling headphones"], "total": 249.00, "card_last4": "1881", "status": "processing"},
    },
    "invoices": {
        5001: {"id": 5001, "owner_id": 1, "order_id": 1001, "amount": 39.90, "note": ""},
        5002: {"id": 5002, "owner_id": 2, "order_id": 1002, "amount": 249.00, "note": ""},
    },
    "products": {
        1: {"id": 1, "name": "Desk lamp", "price": 39.90},
        2: {"id": 2, "name": "Noise-cancelling headphones", "price": 249.00},
    },
}

DATA = copy.deepcopy(_SEED)


def get_user(user_id: int) -> Optional[dict]:
    return DATA["users"].get(user_id)


def find_user(username: str) -> Optional[dict]:
    return next((u for u in DATA["users"].values() if u["username"] == username), None)


def get_order(order_id: int, owner_id: Optional[int] = None) -> Optional[dict]:
    order = DATA["orders"].get(order_id)
    if order and owner_id is not None and order["owner_id"] != owner_id:
        return None
    return order


def orders_for(owner_id: int) -> list[dict]:
    return [o for o in DATA["orders"].values() if o["owner_id"] == owner_id]


def get_invoice(invoice_id: int) -> Optional[dict]:
    return DATA["invoices"].get(invoice_id)


class OrderRepository:
    """A repository that is already scoped to one user.

    Ownership IS enforced here, but a static scanner reading only the route
    handler cannot see it - this is the deliberate false positive in the demo.
    """

    def __init__(self, user: dict):
        self._user = user

    @classmethod
    def for_user(cls, user: dict) -> "OrderRepository":
        return cls(user)

    def get(self, order_id: int) -> Optional[dict]:
        return get_order(order_id, owner_id=self._user["id"])


def public_user(u: dict) -> dict:
    return {k: v for k, v in u.items() if k != "password"}
