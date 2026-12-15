# ShopNest: deliberately vulnerable demo API

A small e-commerce API with **seven planted access-control flaws, one deliberate false positive and one reviewed suppression**. All data is in memory and resets on restart; all names, passwords and keys are fake.

```bash
uvicorn sample_app.shopnest.main:app --port 8011
```

Demo accounts: `alice` / `alice-demo-pass` (customer, plays the attacker), `bob` / `bob-demo-pass` (customer, the victim), `carol` / `carol-demo-pass` (admin), and `temp-contractor` (id 99, a sacrificial account for DELETE probes).

## Answer key

| # | Endpoint | Flaw | Expected rule | Verifier |
|---|---|---|---|---|
| 1 | `GET /api/orders/{order_id}` | Any customer can read any order (BOLA) | GC003 | ✅ confirmed |
| 2 | `GET /api/users/{user_id}/profile` | Exposes other customers' email/phone/address | GC003 | ✅ confirmed |
| 3 | `PUT /api/invoices/{invoice_id}` | GET checks ownership, PUT forgot | GC004 | ✅ confirmed |
| 4 | `DELETE /api/users/{user_id}` | Any customer can deactivate any account | GC002 | ✅ confirmed |
| 5 | `GET /api/admin/users` | Signed-in only, no admin role | GC002 | ✅ confirmed |
| 6 | `GET /api/admin/reports/revenue` | No authentication at all | GC001 | ✅ confirmed |
| 7 | `GET /api/debug/config` | Debug endpoint leaks (fake) secrets | GC005 | ✅ confirmed |
| FP | `GET /api/orders/{order_id}/tracking` | **Safe**: ownership is enforced inside `OrderRepository.for_user()`, which the scanner can't see | GC003 | ➖ not reproduced |
| S | `GET /api/products` | Intentionally public, suppressed inline with a reason | GC001 | suppressed |

Safe routes that must **not** be flagged: `GET /api/orders`, `GET /api/invoices/{invoice_id}`, `GET /api/users/me`, `POST /api/admin/refunds`, `DELETE /api/admin/users/{user_id}`, `GET /health`, `POST /api/auth/login`.
