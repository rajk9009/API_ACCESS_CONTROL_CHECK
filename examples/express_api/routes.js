// Express service (static-analysis example only; not run in the demo).
const express = require('express');
const { authenticate, requireRole } = require('./middleware/auth');
const Payment = require('./models/payment');

const router = express.Router();

router.get('/status', (req, res) => res.json({ ok: true }));

router.get('/payments/:paymentId', authenticate, async (req, res) => {
  // FLAW: no ownership check
  const payment = await Payment.findById(req.params.paymentId);
  res.json(payment);
});

router.get('/payments/:paymentId/receipt', authenticate, async (req, res) => {
  const payment = await Payment.findById(req.params.paymentId);
  if (!payment || payment.ownerId !== req.user.id) {
    return res.status(404).json({ error: 'Not found' });
  }
  res.json({ receipt: payment.receiptUrl });
});

router.delete('/payments/:paymentId', authenticate, requireRole('finance'), async (req, res) => {
  await Payment.deleteOne({ _id: req.params.paymentId });
  res.status(204).end();
});

router.post('/admin/payouts', authenticate, async (req, res) => {
  // FLAW: admin action without a role check
  res.json({ queued: true, auth: req.get('Authorization') ? 'yes' : 'no' });
});

router.get('/internal/metrics', (req, res) => {
  // FLAW: no authentication
  res.json({ rps: 120 });
});

module.exports = router;
