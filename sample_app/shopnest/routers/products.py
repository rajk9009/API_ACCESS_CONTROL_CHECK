from fastapi import APIRouter

from .. import db

router = APIRouter(prefix="/products", tags=["products"])


# gatecheck: ignore[GC001] Public product catalogue - reviewed by security team
@router.get("")
def list_products():
    return list(db.DATA["products"].values())
