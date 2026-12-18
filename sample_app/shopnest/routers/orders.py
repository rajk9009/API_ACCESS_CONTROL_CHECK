from fastapi import APIRouter, Depends, HTTPException

from .. import db
from ..auth import get_current_user

router = APIRouter(prefix="/orders", tags=["orders"])


@router.get("")
def list_my_orders(user: dict = Depends(get_current_user)):
    # SAFE: only the caller's orders
    return db.orders_for(user["id"])


@router.get("/{order_id}")
def get_order(order_id: int, user: dict = Depends(get_current_user)):
    # FLAW (BOLA): any signed-in user can read any order, including card details
    order = db.get_order(order_id)
    if order is None:
        raise HTTPException(404, "Not found")
    return order


@router.get("/{order_id}/tracking")
def get_tracking(order_id: int, user: dict = Depends(get_current_user)):
    # SAFE, but enforced inside a scoped repository the scanner cannot see.
    # GateCheck flags it statically; the dynamic verifier proves it is a false positive.
    order = db.OrderRepository.for_user(user).get(order_id)
    if order is None:
        raise HTTPException(404, "Not found")
    return {"order_id": order_id, "status": order["status"]}


@router.get("/{order_id}/receipt")
def get_receipt(order_id: int, user: dict = Depends(get_current_user)):
    order = db.get_order(order_id, owner_id=user["id"])
    if order is None:
        raise HTTPException(404, "Not found")
    return {"order_id": order_id, "card_last4": order["card_last4"]}
