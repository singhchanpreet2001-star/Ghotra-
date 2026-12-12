import { bewaak, laadMail, bewaar, vraag, concept, heranalyse, zetToken, verwijder, verwijderOverig } from '../lib/core.js';

export default async function handler(req, res) {
  zetToken(req);
  if (req.method !== 'POST') return res.status(405).end();
  if (!bewaak(req, res, { post: true })) return;
  const { type, id } = req.body || {};
  try {
    if (type === 'markeer') {
      const m = await laadMail(String(id));
      m.status = req.body.status === 'afgehandeld' ? 'afgehandeld' : 'open';
      await bewaar(m);
      return res.status(200).json({ ok: true });
    }
    if (type === 'vraag') return res.status(200).json({ antwoord: await vraag(String(id), String(req.body.vraag || '').slice(0, 2000)) });
    if (type === 'concept') { await concept(String(id), String(req.body.tekst || '')); return res.status(200).json({ ok: true }); }
    if (type === 'verwijder') { await verwijder(String(id)); return res.status(200).json({ ok: true }); }
    if (type === 'verwijder_overig') return res.status(200).json({ aantal: await verwijderOverig() });
    if (type === 'heranalyse') { await heranalyse(String(id)); return res.status(200).json({ ok: true }); }
    res.status(400).json({ fout: 'Onbekende actie' });
  } catch (e) {
    res.status(500).json({ fout: e.message });
  }
}
