import { bewaak, controleer, env, zetToken } from '../lib/core.js';

export default async function handler(req, res) {
  zetToken(req);
  // Dagelijkse automatische controle door Vercel Cron
  if (req.method === 'GET') {
    const geheim = env('CRON_SECRET');
    if (!geheim || req.headers.authorization !== `Bearer ${geheim}`) return res.status(401).json({ fout: 'Niet toegestaan' });
    try { return res.status(200).json(await controleer(240000)); } catch (e) { return res.status(500).json({ fout: e.message }); }
  }
  if (req.method !== 'POST' || !bewaak(req, res, { post: true })) return req.method === 'POST' ? undefined : res.status(405).end();
  try {
    res.status(200).json(await controleer(40000));
  } catch (e) {
    res.status(500).json({ fout: e.message });
  }
}
