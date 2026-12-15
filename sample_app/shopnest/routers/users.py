from fastapi import APIRouter, Depends, HTTPException

from .. import db
from ..auth import get_current_user

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    # SAFE
    return db.public_user(user)


@router.get("/{user_id}/profile")
def get_profile(user_id: int, user: dict = Depends(get_current_user)):
    # FLAW (BOLA): exposes another customer's email, phone and address
    target = db.get_user(user_id)
    if target is None:
        raise HTTPException(404, "Not found")
    return db.public_user(target)


@router.delete("/{user_id}")
def deactivate_user(user_id: int, user: dict = Depends(get_current_user)):
    # FLAW (BFLA): any customer can deactivate any account
    target = db.get_user(user_id)
    if target is None:
        raise HTTPException(404, "Not found")
    target["active"] = False
    return {"deactivated": user_id}
