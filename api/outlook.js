import { ingelogd, bewaak, msOk, msStartUrl, msTerug, outlookWeg, env } from '../lib/core.js';

const redirectUri = (req) => (env('APP_URL') ? env('APP_URL').replace(/\/$/, '') : `https://${req.headers['x-forwarded-host'] || req.headers.host}`) + '/api/outlook';

export default async function handler(req, res) {
  const terug = (msg) => { res.statusCode = 302; res.setHeader('Location', '/?outlook=' + encodeURIComponent(msg)); res.end(); };
  if (req.method === 'POST') {
    if (!bewaak(req, res, { post: true })) return;
    try { await outlookWeg(String(req.body?.adres || '').toLowerCase()); return res.status(200).json({ ok: true }); }
    catch (e) { return res.status(500).json({ fout: e.message }); }
  }
  if (!ingelogd(req)) return terug('Log eerst in bij MailWacht en probeer opnieuw.');
  if (!msOk()) return terug('MS_CLIENT_ID en MS_CLIENT_SECRET zijn nog niet ingesteld in Vercel.');
  try {
    if (req.query.error) return terug('Microsoft: ' + String(req.query.error_description || req.query.error).split(/\r?\n/)[0]);
    if (req.query.code) {
      const mail = await msTerug(String(req.query.code), String(req.query.state || ''), redirectUri(req));
      return terug('✓ ' + mail + ' is gekoppeld');
    }
    res.statusCode = 302;
    res.setHeader('Location', await msStartUrl(redirectUri(req)));
    res.end();
  } catch (e) {
    return terug(e.message);
  }
}
