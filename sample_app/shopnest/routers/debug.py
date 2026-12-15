from fastapi import APIRouter

router = APIRouter(prefix="/debug", tags=["debug"])


@router.get("/config")
def dump_config():
    # FLAW (debug endpoint left in production). Values are fake demo strings.
    return {
        "ENV": "production",
        "DATABASE_URL": "postgres://shopnest:demo-db-password@db.internal:5432/shop",
        "STRIPE_SECRET_KEY": "sk_demo_51HxFAKEFAKEFAKEFAKE",
        "JWT_SIGNING_SECRET": "demo-signing-secret-do-not-use",
    }
