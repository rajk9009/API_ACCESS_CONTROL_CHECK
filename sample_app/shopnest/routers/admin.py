from fastapi import APIRouter, Depends

from .. import db
from ..auth import get_current_user, require_admin

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/reports/revenue")
def revenue_report():
    # FLAW (no authentication): company revenue is public
    total = sum(o["total"] for o in db.DATA["orders"].values())
    return {"orders": len(db.DATA["orders"]), "revenue": round(total, 2)}


@router.get("/users")
def list_all_users(user: dict = Depends(get_current_user)):
    # FLAW (BFLA): signed-in check only, no admin role
    return [db.public_user(u) for u in db.DATA["users"].values()]


@router.post("/refunds", dependencies=[Depends(require_admin)])
def issue_refund(order_id: int):
    # SAFE: admin only
    return {"refunded": order_id}


@router.delete("/users/{user_id}")
def delete_user(user_id: int, admin: dict = Depends(require_admin)):
    # SAFE: admin only
    db.DATA["users"].pop(user_id, None)
    return {"deleted": user_id}
