import crypto from 'node:crypto';
import { r, env, pasRegelsToe } from '../lib/core.js';

// Compacte samenvatting voor de widget op het vergrendelscherm (Scriptable).
const U = { dringend: 0, belangrijk: 1, normaal: 2, laag: 3 };
const isF = (m) => m.categorie === 'factuur' || m.geen_actie;
const todo = (m) => m.status !== 'afgehandeld' && !m.overig && (m.urgentie === 'dringend' ||
  (!isF(m) && (m.urgentie === 'belangrijk' || m.actie_nodig || m.antwoord_nodig || m.fout)));
const gelijk = (a, b) => { const x = crypto.createHash('sha256').update(String(a)).digest(); const y = crypto.createHash('sha256').update(String(b)).digest(); return crypto.timingSafeEqual(x, y); };

export default async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store');
  const sleutel = env('WIDGET_KEY');
  if (!sleutel || !gelijk(req.query.key || '', sleutel)) return res.status(401).json({ fout: 'Niet toegestaan' });
  try {
    const ids = (await r('ZREVRANGE', 'mails', '0', '399')) || [];
    const lijst = ids.length ? await r('MGET', ...ids.map((i) => 'sum:' + i)) : [];
    const mails = lijst.filter(Boolean).map((s) => { const x = JSON.parse(s); return pasRegelsToe(x, x.afzender); }).filter(todo);
    mails.sort((a, b) => (U[a.urgentie] - U[b.urgentie]) || String(b.datum).localeCompare(String(a.datum)));
    res.status(200).json({
      todo: mails.length,
      dringend: mails.filter((m) => m.urgentie === 'dringend').length,
      items: mails.slice(0, 3).map((m) => ({ titel: String(m.titel || m.onderwerp || '').slice(0, 45), urgentie: m.urgentie })),
      laatste: await r('GET', 'laatste_controle'),
    });
  } catch (e) {
    res.status(500).json({ fout: e.message });
  }
}
