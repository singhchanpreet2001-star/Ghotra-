import { wachtwoordOk, loginCookie, ingelogd, env, accounts, outlookAccounts, msOk } from '../lib/core.js';

export default async function handler(req, res) {
  if (req.method === 'GET') {
    const ok = ingelogd(req);
    return res.status(200).json({
      ingelogd: ok,
      ingesteld: !!env('APP_WACHTWOORD'),
      accounts: ok ? accounts().map((a) => a.user) : [],
      outlook: ok ? await outlookAccounts() : [],
      ms_ok: ok ? msOk() : false,
      model: ok ? env('MODEL', env('ANTHROPIC_API_KEY') ? 'claude-sonnet-5-5' : 'anthropic/claude-sonnet-5.5 (via Vercel)') : '',
    });
  }
  if (req.method === 'POST') {
    if (!env('APP_WACHTWOORD')) return res.status(500).json({ fout: 'APP_WACHTWOORD is nog niet ingesteld in Vercel.' });
    if (!wachtwoordOk(req.body?.wachtwoord || '')) {
      await new Promise((s) => setTimeout(s, 1500));
      return res.status(401).json({ fout: 'Verkeerd wachtwoord' });
    }
    res.setHeader('Set-Cookie', loginCookie());
    return res.status(200).json({ ok: true });
  }
  if (req.method === 'DELETE') {
    res.setHeader('Set-Cookie', 'mw=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0');
    return res.status(200).json({ ok: true });
  }
  res.status(405).end();
}
