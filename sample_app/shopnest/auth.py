"""Very small token auth for the demo app (do not copy into production)."""
from __future__ import annotations

import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import db

_bearer = HTTPBearer(auto_error=False)
_TOKENS: dict[str, int] = {}


def issue_token(user_id: int) -> str:
    token = secrets.token_urlsafe(24)
    _TOKENS[token] = user_id
    return token


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if creds is None or creds.credentials not in _TOKENS:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    user = db.get_user(_TOKENS[creds.credentials])
    if not user or not user["active"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account disabled")
    return user


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    return user


def assert_owner(record: dict | None, user: dict) -> dict:
    """Return 404 (not 403) so callers cannot discover which IDs exist."""
    if record is None or record["owner_id"] != user["id"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return record
