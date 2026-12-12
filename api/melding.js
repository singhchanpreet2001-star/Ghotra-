import crypto from 'node:crypto';
import { waitUntil } from '@vercel/functions';
import { env, meldingGeheim, controleerNu } from '../lib/core.js';

const gelijk = (a, b) => { const x = crypto.createHash('sha256').update(String(a)).digest(); const y = crypto.createHash('sha256').update(String(b)).digest(); return crypto.timingSafeEqual(x, y); };

// Ontvangt meldingen "nieuwe mail": van Microsoft (Outlook) en van het Google-script (Gmail).
export default async function handler(req, res) {
  if (req.query.validationToken) {
    res.setHeader('Content-Type', 'text/plain');
    return res.status(200).send(String(req.query.validationToken));
  }
  if (req.method !== 'POST') return res.status(405).end();
  let ok = !!(req.query.key && env('WIDGET_KEY') && gelijk(req.query.key, env('WIDGET_KEY')));
  const v = req.body?.value;
  if (Array.isArray(v) && v.some((n) => n.clientState === meldingGeheim())) ok = true;
  res.status(202).end();
  if (ok) waitUntil(controleerNu().catch(() => {}));
}
