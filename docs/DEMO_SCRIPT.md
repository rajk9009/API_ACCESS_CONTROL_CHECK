# Demo script (about 3 minutes)

## Before you go on stage
- [ ] `./scripts/demo.sh` is running and the dashboard is open at http://127.0.0.1:8700 (browser zoom 125–150%).
- [ ] **Do not** click Verify all yet: the reveal is part of the demo. (Restart the script to reset the in-memory data and report.)
- [ ] The GitHub PR tab is open on the `demo/new-endpoint` pull request (see below) with the GateCheck comment visible.
- [ ] The backup video is on the desktop, playable in one click.
- [ ] Notifications are off, and the laptop is on power.
- [ ] Optional: run with `--ai claude` once beforehand so the AI reviews are cached (`.gatecheck/ai-cache.json`); the demo then needs no network.

## Script

| Time | Do | Say |
|---|---|---|
| 0:00 | Overview screen | "This is ShopNest, a normal e-commerce API. GateCheck read the code and found every route: 16 of them, 8 with access-control gaps." |
| 0:20 | Click **Verify all** | "Static tools stop here and leave you with a list to argue about. We go further: GateCheck signs in as two real customers and an anonymous visitor and *tries* each gap." |
| 0:35 | Banner updates | "7 proven exploitable. And one finding, the tracking endpoint, was **not** reproduced: ownership is enforced somewhere the scanner couldn't see, so GateCheck filters out its own false positive." |
| 0:55 | **Access matrix** | "This is the picture every security lead wants: who can reach what. Solid red is proven." |
| 1:10 | Click the red cell on `GET /api/orders/{order_id}` | "Alice changes one number in the URL and gets Bob's order, including his card's last four digits. Here are both requests: Bob's legitimate one and Alice's attack, both HTTP 200." *(pause)* |
| 1:35 | Scroll to code + fix | "It points to the exact line, explains the risk in plain English, and gives the fix in our own code conventions. Copy, paste, done." |
| 1:55 | Switch to the GitHub PR tab | "But the real value is prevention. A developer opened this PR adding a new endpoint. GateCheck commented within a minute, only about what's *new*, and failed the check." |
| 2:20 | Show the fix commit with the check green | "Fix pushed, gate green. That vulnerability never reached production." |
| 2:35 | Settings screen | "It is safe to run in a real company: it refuses to test any host outside the allow-list, sends GET requests only by default, masks secrets, and the AI step is optional." |
| 2:50 | Back to Overview | "GateCheck: find it, prove it, block it." |

## Preparing the PR demo (once)

```bash
git checkout -b demo/new-endpoint
# add a new handler to sample_app/shopnest/routers/orders.py, e.g.
#
# @router.get("/{order_id}/receipt")
# def get_receipt(order_id: int, user: dict = Depends(get_current_user)):
#     return {"order_id": order_id, "card_last4": db.get_order(order_id)["card_last4"]}
#
git commit -am "Add order receipt endpoint" && git push -u origin demo/new-endpoint
gh pr create --fill
```
The baseline (`.gatecheck/baseline.json`) already accepts the 8 known findings, so the comment lists **only** the new receipt endpoint and the gate fails. Then push the fix (add `owner_id=user["id"]` to the lookup) to show the check turning green.

## If something breaks
* The dashboard doesn't load: run `gatecheck serve` again; the report is on disk.
* Verify shows "error": the demo API isn't running (`uvicorn sample_app.shopnest.main:app --port 8011`).
* Anything else: play the backup video and keep talking.
