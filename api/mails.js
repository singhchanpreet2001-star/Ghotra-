import { bewaak, r, laadMail, pasRegelsToe } from '../lib/core.js';

export default async function handler(req, res) {
  if (!bewaak(req, res)) return;
  try {
    if (req.query.id) {
      const m = await laadMail(String(req.query.id));
      pasRegelsToe(m.analyse, m.afzender, m.overig);
      return res.status(200).json(m);
    }
    const ids = (await r('ZREVRANGE', 'mails', '0', '399')) || [];
    const lijst = ids.length ? await r('MGET', ...ids.map((i) => 'sum:' + i)) : [];
    const [laatste, fout] = await Promise.all([r('GET', 'laatste_controle'), r('GET', 'laatste_fout')]);
    res.status(200).json({ mails: lijst.filter(Boolean).map((s) => { const x = JSON.parse(s); return pasRegelsToe(x, x.afzender); }), laatste_controle: laatste, fout });
  } catch (e) {
    res.status(500).json({ fout: e.message });
  }
}
