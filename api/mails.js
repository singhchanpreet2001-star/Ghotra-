import { bewaak, r, laadMail } from '../lib/core.js';

export default async function handler(req, res) {
  if (!bewaak(req, res)) return;
  try {
    if (req.query.id) {
      const m = await laadMail(String(req.query.id));
      return res.status(200).json(m);
    }
    const ids = (await r('ZREVRANGE', 'mails', '0', '399')) || [];
    const lijst = ids.length ? await r('MGET', ...ids.map((i) => 'sum:' + i)) : [];
    const [laatste, fout] = await Promise.all([r('GET', 'laatste_controle'), r('GET', 'laatste_fout')]);
    res.status(200).json({ mails: lijst.filter(Boolean).map((s) => JSON.parse(s)), laatste_controle: laatste, fout });
  } catch (e) {
    res.status(500).json({ fout: e.message });
  }
}
