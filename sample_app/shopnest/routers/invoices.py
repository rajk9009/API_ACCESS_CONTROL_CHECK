from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from .. import db
from ..auth import assert_owner, get_current_user

router = APIRouter(prefix="/invoices", tags=["invoices"])


class InvoiceUpdate(BaseModel):
    note: Optional[str] = None


@router.get("/{invoice_id}")
def get_invoice(invoice_id: int, user: dict = Depends(get_current_user)):
    # SAFE: ownership enforced
    return assert_owner(db.get_invoice(invoice_id), user)


@router.put("/{invoice_id}")
def update_invoice(invoice_id: int, body: InvoiceUpdate, user: dict = Depends(get_current_user)):
    # FLAW (inconsistent siblings): GET checks ownership, PUT forgot to
    invoice = db.get_invoice(invoice_id)
    if body.note is not None:
        invoice["note"] = body.note
    return invoice
