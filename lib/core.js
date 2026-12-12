// MailWacht - gedeelde logica (Gmail via IMAP, Claude, opslag in Upstash Redis)
import crypto from 'node:crypto';
import zlib from 'node:zlib';
import { ImapFlow } from 'imapflow';
import { simpleParser } from 'mailparser';
import Redis from 'ioredis';

export const env = (k, d = '') => String(process.env[k] ?? d).trim();
// AI: standaard via Vercel AI Gateway (geen aparte sleutel nodig op Vercel, betaalt via Vercel-tegoed).
// Wie toch een eigen Anthropic-sleutel wil: zet ANTHROPIC_API_KEY.
let OIDC = '';
export function zetToken(req) { OIDC = req?.headers?.['x-vercel-oidc-token'] || OIDC; }
const direct = () => !!env('ANTHROPIC_API_KEY');
const MODEL = () => env('MODEL', direct() ? 'claude-sonnet-5-5' : 'anthropic/claude-sonnet-5.5');
const DAGEN = () => parseInt(env('DAGEN_TERUG', '14'), 10) || 14;

// ------------------------------------------------------------ opslag (Upstash Redis REST)
let RC = null;
export async function r(...cmd) {
  const url = env('KV_REST_API_URL') || env('UPSTASH_REDIS_REST_URL');
  const tok = env('KV_REST_API_TOKEN') || env('UPSTASH_REDIS_REST_TOKEN');
  if (!url || !tok) {
    const ru = env('REDIS_URL');
    if (!ru) throw new Error('Geen database gekoppeld. Voeg een Redis-database toe in Vercel (Storage).');
    if (!RC) RC = new Redis(ru, { maxRetriesPerRequest: 2, connectTimeout: 10000 });
    const [c, ...a] = cmd.map(String);
    return RC.call(c, ...a);
  }
  const res = await fetch(url, {
    method: 'POST',
    headers: { Authorization: `Bearer ${tok}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(cmd.map(String)),
  });
  const j = await res.json();
  if (j.error) throw new Error('Database: ' + j.error);
  return j.result;
}

// ------------------------------------------------------------ accounts & login
export function accounts() {
  const a = [];
  for (let i = 1; i <= 5; i++) {
    const user = env(`GMAIL_${i}_ADRES`);
    const pass = env(`GMAIL_${i}_WACHTWOORD`).replace(/\s/g, '');
    if (user && pass) a.push({ nr: i, user, pass });
  }
  return a;
}

const sha = (s) => crypto.createHash('sha256').update(String(s)).digest();
const token = () => crypto.createHmac('sha256', env('APP_WACHTWOORD')).update('mailwacht-sessie-v1').digest('hex');
export const wachtwoordOk = (pw) => !!env('APP_WACHTWOORD') && crypto.timingSafeEqual(sha(pw), sha(env('APP_WACHTWOORD')));
export const loginCookie = () => `mw=${token()}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=31536000`;
export function ingelogd(req) {
  if (!env('APP_WACHTWOORD')) return false;
  const m = (req.headers.cookie || '').match(/(?:^|;\s*)mw=([a-f0-9]{64})/);
  return !!m && crypto.timingSafeEqual(Buffer.from(m[1]), Buffer.from(token()));
}

// Gebruik in elke API-route: geeft true als het verzoek mag doorgaan.
export function bewaak(req, res, { post = false } = {}) {
  if (!ingelogd(req)) { res.status(401).json({ fout: 'Niet ingelogd' }); return false; }
  if (post && !(req.headers['content-type'] || '').includes('application/json')) {
    res.status(415).json({ fout: 'Ongeldig verzoek' }); return false;
  }
  return true;
}

// ------------------------------------------------------------ mail lezen
export function htmlNaarTekst(h = '') {
  return h
    .replace(/<(script|style|head)[^>]*>[\s\S]*?<\/\1>/gi, ' ')
    .replace(/<br\s*\/?>|<\/p>|<\/div>|<\/tr>|<\/li>|<\/h\d>/gi, '\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&euro;/g, '€')
    .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(+n))
    .replace(/[ \t\r\f\v ]+/g, ' ')
    .replace(/\n\s*\n+/g, '\n\n')
    .trim();
}

export async function parse(source) {
  const m = await simpleParser(source);
  const bijlagen = [];
  for (const a of m.attachments || []) {
    const data = a.content || Buffer.alloc(0);
    if (!a.filename) {
      if ((a.contentType || '').startsWith('image/') && data.length > 60000) bijlagen.push({ naam: 'afbeelding', type: a.contentType, data });
      continue;
    }
    const type = (a.contentType || '').toLowerCase();
    if (type.startsWith('image/') && data.length < 25000) continue; // logo of handtekening
    bijlagen.push({ naam: a.filename, type, data });
  }
  let tekst = (m.text || '').trim();
  if (tekst.length < 40 && m.html) tekst = htmlNaarTekst(m.html);
  const adres = (x) => x?.value?.[0]?.address || '';
  return {
    afzender: m.from?.text || '',
    aan: Array.isArray(m.to) ? m.to.map((t) => t.text).join(', ') : m.to?.text || '',
    onderwerp: m.subject || '(geen onderwerp)',
    datum: (m.date && !isNaN(m.date) ? m.date : new Date()).toISOString(),
    tekst,
    bijlagen,
    messageId: m.messageId || '',
    references: [].concat(m.references || []).join(' '),
    antwoordAdres: adres(m.replyTo) || adres(m.from),
  };
}

// Mini-zip lezer voor .docx/.xlsx (zonder extra pakketten)
function zipBestand(buf, naam) {
  let eocd = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 70000); i--) {
    if (buf.readUInt32LE(i) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) return null;
  let p = buf.readUInt32LE(eocd + 16);
  const n = buf.readUInt16LE(eocd + 10);
  for (let k = 0; k < n; k++) {
    if (buf.readUInt32LE(p) !== 0x02014b50) return null;
    const methode = buf.readUInt16LE(p + 10), csize = buf.readUInt32LE(p + 20);
    const nl = buf.readUInt16LE(p + 28), el = buf.readUInt16LE(p + 30), cl = buf.readUInt16LE(p + 32);
    const off = buf.readUInt32LE(p + 42);
    const fn = buf.slice(p + 46, p + 46 + nl).toString();
    if (fn === naam) {
      const start = off + 30 + buf.readUInt16LE(off + 26) + buf.readUInt16LE(off + 28);
      const data = buf.slice(start, start + csize);
      return (methode === 8 ? zlib.inflateRawSync(data) : data).toString('utf8');
    }
    p += 46 + nl + el + cl;
  }
  return null;
}
const xmlTekst = (x) => htmlNaarTekst(x.replace(/<\/w:p>/g, '\n').replace(/<w:tab\/>/g, '\t').replace(/<\/t>/g, '\n'));

const AFB = { 'image/jpeg': 'image/jpeg', 'image/jpg': 'image/jpeg', 'image/png': 'image/png', 'image/gif': 'image/gif', 'image/webp': 'image/webp' };

export function bouwInhoud(p) {
  const blokken = [{ type: 'text', text: `=== E-MAIL ===\nVan: ${p.afzender}\nAan: ${p.aan}\nDatum: ${p.datum}\nOnderwerp: ${p.onderwerp}\n\n${p.tekst.slice(0, 40000)}` }];
  const overgeslagen = [];
  let totaal = 0, docs = 0, afbs = 0;
  for (const a of p.bijlagen) {
    const ext = (a.naam.toLowerCase().match(/\.[a-z0-9]+$/) || [''])[0];
    try {
      if ((a.type === 'application/pdf' || ext === '.pdf') && docs < 5 && totaal + a.data.length < 20e6) {
        blokken.push({ type: 'text', text: `=== BIJLAGE: ${a.naam} ===` });
        blokken.push({ type: 'document', source: { type: 'base64', media_type: 'application/pdf', data: a.data.toString('base64') }, title: a.naam.slice(0, 200) });
        docs++; totaal += a.data.length;
      } else if (AFB[a.type] && afbs < 5 && a.data.length < 4.5e6 && totaal + a.data.length < 20e6) {
        if (a.data.length < 25000) continue; // logo of handtekening
        blokken.push({ type: 'text', text: `=== BIJLAGE (afbeelding): ${a.naam} ===` });
        blokken.push({ type: 'image', source: { type: 'base64', media_type: AFB[a.type], data: a.data.toString('base64') } });
        afbs++; totaal += a.data.length;
      } else if (ext === '.docx') {
        blokken.push({ type: 'text', text: `=== BIJLAGE: ${a.naam} ===\n${xmlTekst(zipBestand(a.data, 'word/document.xml') || '').slice(0, 40000)}` });
      } else if (ext === '.xlsx') {
        blokken.push({ type: 'text', text: `=== BIJLAGE (spreadsheet): ${a.naam} ===\n${xmlTekst(zipBestand(a.data, 'xl/sharedStrings.xml') || '').slice(0, 20000)}` });
      } else if (a.type.startsWith('text/') || ext === '.txt' || ext === '.csv') {
        blokken.push({ type: 'text', text: `=== BIJLAGE: ${a.naam} ===\n${a.data.toString('utf8').slice(0, 20000)}` });
      } else overgeslagen.push(a.naam);
    } catch { overgeslagen.push(a.naam); }
  }
  if (overgeslagen.length) blokken.push({ type: 'text', text: 'Bijlagen die niet gelezen konden worden: ' + overgeslagen.join(', ') });
  return blokken;
}

// ------------------------------------------------------------ Claude
export async function claude(system, messages, maxTokens = 3000) {
  let url, headers;
  if (direct()) {
    url = 'https://api.anthropic.com/v1/messages';
    headers = { 'x-api-key': env('ANTHROPIC_API_KEY') };
  } else {
    const tok = env('AI_GATEWAY_API_KEY') || OIDC || env('VERCEL_OIDC_TOKEN');
    if (!tok) { const e = new Error('Geen toegang tot de AI (AI Gateway). Probeer opnieuw.'); e.fataal = true; throw e; }
    url = 'https://ai-gateway.vercel.sh/v1/messages';
    headers = { Authorization: `Bearer ${tok}` };
  }
  for (let poging = 0; poging < 4; poging++) {
    let res;
    try {
      res = await fetch(url, {
        method: 'POST',
        headers: { ...headers, 'anthropic-version': '2023-06-01', 'content-type': 'application/json' },
        body: JSON.stringify({ model: MODEL(), max_tokens: maxTokens, system, messages }),
      });
    } catch (e) {
      if (poging < 3) { await new Promise((s) => setTimeout(s, 3000)); continue; }
      throw new Error('Geen verbinding met de AI.');
    }
    if (res.ok) {
      const j = await res.json();
      return (j.content || []).filter((b) => b.type === 'text').map((b) => b.text).join('');
    }
    const detail = (await res.text()).slice(0, 400);
    if ([429, 500, 502, 503, 529].includes(res.status) && poging < 3) { await new Promise((s) => setTimeout(s, 4000 * (poging + 1))); continue; }
    let msg = `AI fout ${res.status}: ${detail}`;
    if (res.status === 401) msg = 'AI-toegang geweigerd (sleutel of Vercel-token ongeldig).';
    if (res.status === 402 || /credit/i.test(detail)) msg = 'AI-tegoed is op. Vul tegoed aan in Vercel → AI Gateway (of bij Anthropic).';
    const e = new Error(msg);
    e.fataal = [401, 402, 403, 404].includes(res.status) || /credit|model/i.test(detail);
    throw e;
  }
}

export const SYSTEEM = `Je bent een geduldige, nauwkeurige persoonlijke administratieve assistent.
De gebruiker woont in België en spreekt Nederlands. Je leest zijn/haar e-mails en bijlagen
(polissen, facturen, contracten, brieven van overheid, bank, verzekeraar, mutualiteit, werk ...)
en legt ze uit in eenvoudige, duidelijke taal, zonder jargon. Gebruik je een vakterm, leg die dan uit.
Je bent eerlijk: als iets onduidelijk is of je het niet zeker weet, zeg je dat.
Je let op: termijnen, bedragen, prijsverhogingen, opzegtermijnen, automatische verlengingen,
wat er gebeurt als men niets doet, en verdachte mails (phishing).`;

const OPDRACHT = (vandaag) => `Vandaag is het ${vandaag}.
Analyseer bovenstaande e-mail en alle bijlagen. Antwoord UITSLUITEND met één geldig JSON-object, zonder tekst ervoor of erna:
{
 "urgentie": "dringend" | "belangrijk" | "normaal" | "laag",
 "categorie": "verzekering" | "bank" | "belastingen" | "overheid" | "factuur" | "medisch" | "werk" | "wonen" | "abonnement" | "school" | "persoonlijk" | "nieuwsbrief" | "reclame" | "andere",
 "titel": "korte duidelijke titel, max 8 woorden",
 "samenvatting": "1 korte zin: waar gaat dit over",
 "uitleg": "KORT: max 2-3 korte zinnen in gewone taal, enkel wat de gebruiker echt moet weten (bij polissen/contracten: wat verandert er, wat kost het)",
 "actie_nodig": true/false,
 "acties": ["max 3 korte concrete stappen, of lege lijst als er niets te doen is"],
 "deadline": "JJJJ-MM-DD" of null,
 "deadline_uitleg": "wat moet tegen die datum",
 "antwoord_nodig": true/false,
 "voorstel_antwoord": "kant-en-klaar antwoord in de taal van de afzender, of lege tekst",
 "belangrijke_gegevens": [{"label": "bv. Polisnummer / Bedrag / IBAN / Vervaldag", "waarde": "..."}] (max 4),
 "bijlagen": [{"naam": "bestandsnaam", "uitleg": "1 korte zin"}],
 "let_op": ["max 2, enkel als echt belangrijk: prijsstijging, automatische verlenging, gevolgen als je niets doet"],
 "verdacht": true/false,
 "verdacht_reden": ""
}
Urgentie:
- dringend: betaling of reactie nodig binnen ~7 dagen, aanmaning, deurwaarder, boete, beveiligingsmelding, schadegeval, wettelijke gevolgen, of phishing.
- belangrijk: je moet iets doen of weten (nieuwe/gewijzigde polis, premie- of prijswijziging, contract, belastingen, officiële documenten, factuur met latere vervaldag, iemand die antwoord verwacht).
- normaal: nuttige info zonder actie.
- laag: nieuwsbrieven, reclame, meldingen zonder belang.
Facturen (categorie "factuur"): denk zelf na of de gebruiker echt iets moet doen.
- Betaald via domiciliëring, Peppol, automatische betaling, kredietkaart, of staat er "betaald"/"niets te doen" → urgentie "normaal", actie_nodig false, geen deadline.
- Aanmaning, herinnering, achterstallig, of zelf betalen binnen ~7 dagen → "dringend".
- Zelf betalen met een latere vervaldag → "belangrijk" met die deadline.
Wees kort en to the point: de gebruiker leest dit op een gsm en wil niet scrollen.
Verzin geen gegevens die niet in de mail of bijlagen staan.`;

export function parseJson(t) {
  t = t.trim().replace(/^```(?:json)?\s*|\s*```$/g, '');
  const a = t.indexOf('{'), b = t.lastIndexOf('}');
  if (a < 0 || b < 0) throw new Error('Geen geldig antwoord van Claude');
  return JSON.parse(t.slice(a, b + 1));
}

function normaliseer(x) {
  const d = { urgentie: 'normaal', categorie: 'andere', titel: '', samenvatting: '', uitleg: '', actie_nodig: false, acties: [],
    deadline: null, deadline_uitleg: '', antwoord_nodig: false, voorstel_antwoord: '', belangrijke_gegevens: [], bijlagen: [],
    let_op: [], verdacht: false, verdacht_reden: '' };
  for (const [k, v] of Object.entries(x || {})) if (v !== undefined && v !== null) d[k] = v;
  if (!['dringend', 'belangrijk', 'normaal', 'laag'].includes(d.urgentie)) d.urgentie = 'normaal';
  if (d.deadline && !/^\d{4}-\d{2}-\d{2}$/.test(String(d.deadline))) d.deadline = null;
  return d;
}

const vandaag = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Europe/Brussels' });

export async function analyseer(p) {
  const inhoud = bouwInhoud(p);
  inhoud.push({ type: 'text', text: OPDRACHT(vandaag()) });
  return normaliseer(parseJson(await claude(SYSTEEM, [{ role: 'user', content: inhoud }], 4000)));
}

// ------------------------------------------------------------ Gmail
export async function verbind(acc) {
  const c = new ImapFlow({ host: 'imap.gmail.com', port: 993, secure: true, auth: { user: acc.user, pass: acc.pass }, logger: false });
  try { await c.connect(); } catch (e) {
    const err = new Error(`Inloggen bij ${acc.user} mislukt. Controleer het app-wachtwoord (16 letters). (${e.responseText || e.message})`);
    err.fataal = true; throw err;
  }
  return c;
}

// Afzenders waarvan mails nooit "te doen" zijn (bv. Lucy: facturen die al via Peppol betaald worden).
const geenActieLijst = () => env('GEEN_ACTIE_AFZENDERS', 'lucy').toLowerCase().split(',').map((x) => x.trim()).filter(Boolean);
export const isGeenActie = (afz = '') => geenActieLijst().some((w) => String(afz).toLowerCase().includes(w));
export function pasRegelsToe(x, afzender, overig = false) {
  if (!x) return x;
  // Outlook "Overige" (en spam): nooit bij "te doen"
  if (overig || x.overig) {
    x.overig = true;
    if (x.urgentie === 'dringend' || x.urgentie === 'belangrijk') x.urgentie = 'normaal';
    x.actie_nodig = false; x.antwoord_nodig = false; x.deadline = null;
  }
  if (isGeenActie(afzender)) {
    if (!x.verdacht && (x.urgentie === 'dringend' || x.urgentie === 'belangrijk')) x.urgentie = 'normaal';
    x.actie_nodig = false; x.antwoord_nodig = false; x.deadline = null; x.geen_actie = true;
  }
  return x;
}

export const samenvatting = (m) => pasRegelsToe({
  id: m.id, account: m.account, afzender: m.afzender, onderwerp: m.onderwerp, datum: m.datum, status: m.status,
  fout: m.fout, bijlagen: m.bijlagen.length, urgentie: m.analyse?.urgentie || 'normaal', deadline: m.analyse?.deadline || null,
  titel: m.analyse?.titel || '', samenvatting: m.analyse?.samenvatting || '', categorie: m.analyse?.categorie || '',
  actie_nodig: !!m.analyse?.actie_nodig, antwoord_nodig: !!m.analyse?.antwoord_nodig, verdacht: !!m.analyse?.verdacht,
  overig: !!m.overig,
}, m.afzender, m.overig);

export async function bewaar(m) {
  await r('SET', 'mail:' + m.id, JSON.stringify(m));
  await r('SET', 'sum:' + m.id, JSON.stringify(samenvatting(m)));
}

async function verwerk(acc, uid, id, source, bestaand = null, extra = {}) {
  const p = await parse(source);
  let analyse = null, fout = '';
  try { analyse = await analyseer(p); } catch (e) { if (e.fataal) throw e; fout = e.message; }
  if (analyse) pasRegelsToe(analyse, p.afzender, extra.overig);
  if (analyse && isGeenActie(p.afzender)) {
    analyse.let_op = ['Afzender op je lijst "geen actie" (bv. Lucy, Satellic): meestal al betaald.', ...(analyse.let_op || []).slice(0, 1)];
  }
  const m = {
    ...(bestaand || { status: 'open', vragen: [] }),
    id, account: acc.user, nr: acc.nr, uid, afzender: p.afzender, onderwerp: p.onderwerp, datum: p.datum,
    tekst: p.tekst.slice(0, 20000), bijlagen: p.bijlagen.filter((b) => b.naam !== 'afbeelding').map((b) => b.naam),
    analyse, fout, messageId: p.messageId, references: p.references, antwoordAdres: p.antwoordAdres,
    bron: 'gmail', ...extra,
  };
  await bewaar(m);
  if (!bestaand) {
    await r('ZADD', 'mails', Date.parse(p.datum) || Date.now(), id);
    await r('SADD', 'ids', id);
  }
}

// Controleert alle accounts. Stopt met nieuwe mails beginnen na budgetMs.
export async function controleer(budgetMs = 45000) {
  const start = Date.now();
  const lijst = accounts();
  const olLijst = await outlookAccounts();
  if (!lijst.length && !olLijst.length) throw new Error('Nog geen mailaccount ingesteld (Gmail in Vercel, of koppel Outlook bij ⚙).');
  const slot = await r('SET', 'slot:controle', '1', 'NX', 'EX', '330');
  if (!slot) return { bezig: true, verwerkt: 0, resterend: 0, fouten: [] };
  let verwerkt = 0, resterend = 0;
  const fouten = [];
  try {
    for (const acc of lijst) {
      if (Date.now() - start > budgetMs) { resterend++; continue; }
      let c;
      try { c = await verbind(acc); } catch (e) { fouten.push(e.message); continue; }
      try {
        const lock = await c.getMailboxLock('INBOX', { readOnly: true });
        try {
          let q = `newer_than:${DAGEN()}d`;
          if (env('PROMOTIES_TONEN').toLowerCase() !== 'ja') q += ' -category:promotions -category:social';
          q += ' -in:spam -in:trash';
          const uids = (await c.search({ gmraw: q }, { uid: true })) || [];
          if (!uids.length) continue;
          const items = [];
          for await (const msg of c.fetch(uids, { uid: true, emailId: true }, { uid: true })) {
            if (msg.emailId) items.push({ uid: msg.uid, id: String(msg.emailId) });
          }
          if (!items.length) continue;
          const bekend = await r('SMISMEMBER', 'ids', ...items.map((x) => x.id));
          const todo = items.filter((_, i) => !Number(bekend[i])).sort((a, b) => b.uid - a.uid);
          let gedaan = 0;
          for (const t of todo) {
            if (Date.now() - start > budgetMs) break;
            const msg = await c.fetchOne(String(t.uid), { source: true }, { uid: true });
            if (msg?.source) { await verwerk(acc, t.uid, t.id, msg.source); verwerkt++; }
            gedaan++;
          }
          resterend += todo.length - gedaan;
        } finally { lock.release(); }
      } catch (e) {
        if (e.fataal) throw e;
        fouten.push(`${acc.user}: ${e.message}`);
      } finally { await c.logout().catch(() => {}); }
    }
    for (const mail of olLijst) {
      if (Date.now() - start > budgetMs) { resterend++; continue; }
      try {
        const res = await outlookControle(mail, start, budgetMs);
        verwerkt += res.verwerkt; resterend += res.resterend;
      } catch (e) {
        if (e.fataal && !e.account) throw e;
        fouten.push(`${mail}: ${e.message}`);
      }
    }
    await outlookAbonnementen(olLijst).catch(() => {});
  } finally {
    await r('DEL', 'slot:controle');
    await r('SET', 'laatste_controle', new Date().toISOString());
  }
  if (fouten.length) await r('SET', 'laatste_fout', fouten.join(' | '), 'EX', '86400');
  else await r('DEL', 'laatste_fout');
  return { bezig: false, verwerkt, resterend, fouten };
}

// Verwijdert een mail uit MailWacht (niet uit je mailbox). De id blijft gekend, zodat ze niet terugkomt.
export async function verwijder(id) {
  await r('DEL', 'mail:' + id, 'sum:' + id);
  await r('ZREM', 'mails', id);
}
export async function verwijderOverig() {
  const ids = (await r('ZREVRANGE', 'mails', '0', '-1')) || [];
  if (!ids.length) return 0;
  const sums = await r('MGET', ...ids.map((i) => 'sum:' + i));
  let n = 0;
  for (let k = 0; k < ids.length; k++) {
    if (sums[k] && JSON.parse(sums[k]).overig) { await verwijder(ids[k]); n++; }
  }
  return n;
}

export async function laadMail(id) {
  const s = await r('GET', 'mail:' + id);
  if (!s) throw new Error('Mail niet gevonden');
  return JSON.parse(s);
}

async function haalBron(m) {
  if (m.bron === 'outlook') return graph(m.account, `/me/messages/${encodeURIComponent(m.graphId)}/$value`, {}, true);
  const acc = accounts().find((a) => a.user === m.account);
  if (!acc) return null;
  const c = await verbind(acc);
  try {
    const lock = await c.getMailboxLock('INBOX', { readOnly: true });
    try {
      let msg = await c.fetchOne(String(m.uid), { source: true, emailId: true }, { uid: true });
      if (!msg || String(msg.emailId) !== String(m.id)) {
        // mail is verplaatst of gearchiveerd: zoek in Alle e-mail
        lock.release();
        const alle = (await c.list()).find((x) => x.specialUse === '\\All');
        if (!alle) return null;
        const l2 = await c.getMailboxLock(alle.path, { readOnly: true });
        try {
          const u = await c.search({ emailId: String(m.id) }, { uid: true });
          if (!u?.length) return null;
          msg = await c.fetchOne(String(u[0]), { source: true }, { uid: true });
        } finally { l2.release(); }
        return msg?.source || null;
      }
      lock.release();
      return msg.source;
    } catch (e) { try { lock.release(); } catch {} throw e; }
  } finally { await c.logout().catch(() => {}); }
}

export async function heranalyse(id) {
  const m = await laadMail(id);
  const bron = await haalBron(m);
  if (!bron) throw new Error('Originele mail niet meer gevonden in Gmail.');
  const acc = m.bron === 'outlook' ? { user: m.account, nr: 'o' } : accounts().find((a) => a.user === m.account);
  await verwerk(acc, m.uid, m.id, bron, m, m.bron === 'outlook' ? { bron: 'outlook', graphId: m.graphId, webLink: m.webLink, overig: !!m.overig } : {});
}

export async function vraag(id, tekst) {
  const m = await laadMail(id);
  let inhoud;
  try {
    const bron = await haalBron(m);
    inhoud = bron ? bouwInhoud(await parse(bron)) : null;
  } catch { inhoud = null; }
  if (!inhoud) inhoud = [{ type: 'text', text: `Onderwerp: ${m.onderwerp}\nVan: ${m.afzender}\n\n${m.tekst}` }];
  const berichten = [];
  (m.vragen || []).forEach((v, i) => {
    berichten.push({ role: 'user', content: [...(i === 0 ? inhoud : []), { type: 'text', text: v.vraag }] });
    berichten.push({ role: 'assistant', content: v.antwoord });
  });
  berichten.push({ role: 'user', content: [...(berichten.length ? [] : inhoud), { type: 'text', text:
    `Vraag over deze mail: ${tekst}\n\nAntwoord kort en duidelijk in eenvoudig Nederlands, zonder opmaaktekens zoals ** of #.` }] });
  const antwoord = (await claude(SYSTEEM, berichten, 1500)).trim();
  m.vragen = [...(m.vragen || []), { vraag: tekst, antwoord, tijd: new Date().toISOString() }];
  await bewaar(m);
  return antwoord;
}

const b64h = (s) => (/^[\x20-\x7e]*$/.test(s) ? s : '=?UTF-8?B?' + Buffer.from(s).toString('base64') + '?=');

export async function concept(id, tekst) {
  const m = await laadMail(id);
  if (m.bron === 'outlook') {
    await graph(m.account, `/me/messages/${encodeURIComponent(m.graphId)}/createReply`, { method: 'POST', body: JSON.stringify({ comment: tekst }) });
    return;
  }
  const acc = accounts().find((a) => a.user === m.account);
  if (!acc) throw new Error('Account niet meer ingesteld');
  const s = m.onderwerp || '';
  const onderwerp = /^(re|antw|aw):/i.test(s) ? s : 'Re: ' + s;
  const lijnen = [
    `From: ${acc.user}`, `To: ${m.antwoordAdres}`, `Subject: ${b64h(onderwerp)}`,
    `Date: ${new Date().toUTCString()}`, 'MIME-Version: 1.0',
  ];
  if (m.messageId) { lijnen.push(`In-Reply-To: ${m.messageId}`, `References: ${(m.references + ' ' + m.messageId).trim()}`); }
  lijnen.push('Content-Type: text/plain; charset=UTF-8', 'Content-Transfer-Encoding: base64', '',
    Buffer.from(tekst).toString('base64').replace(/.{76}/g, '$&\r\n'));
  const raw = lijnen.join('\r\n');
  const c = await verbind(acc);
  try {
    const map = (await c.list()).find((x) => x.specialUse === '\\Drafts')?.path || '[Gmail]/Drafts';
    await c.append(map, raw, ['\\Draft']);
  } finally { await c.logout().catch(() => {}); }
}

// ------------------------------------------------------------ Outlook (Microsoft Graph, OAuth)
const MS_SCOPES = 'offline_access openid email User.Read Mail.ReadWrite';
const msAuth = () => `https://login.microsoftonline.com/${env('MS_TENANT', 'consumers')}/oauth2/v2.0`;
export const msOk = () => !!(env('MS_CLIENT_ID') && env('MS_CLIENT_SECRET'));

export async function msStartUrl(redirect) {
  const state = crypto.randomBytes(16).toString('hex');
  await r('SET', 'msstate:' + state, '1', 'EX', '600');
  const p = new URLSearchParams({ client_id: env('MS_CLIENT_ID'), response_type: 'code', redirect_uri: redirect,
    response_mode: 'query', scope: MS_SCOPES, state, prompt: 'select_account' });
  return `${msAuth()}/authorize?${p}`;
}

async function msToken(params) {
  const res = await fetch(`${msAuth()}/token`, {
    method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ client_id: env('MS_CLIENT_ID'), client_secret: env('MS_CLIENT_SECRET'), scope: MS_SCOPES, ...params }),
  });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) {
    const e = new Error('Microsoft-login mislukt: ' + String(j.error_description || j.error || res.status).split(/\r?\n/)[0]);
    e.fataal = true; e.account = true; throw e;
  }
  return j;
}

export async function msTerug(code, state, redirect) {
  if (!state || !(await r('GET', 'msstate:' + state))) throw new Error('De koppeling is verlopen. Probeer opnieuw.');
  await r('DEL', 'msstate:' + state);
  const t = await msToken({ grant_type: 'authorization_code', code, redirect_uri: redirect });
  const me = await (await fetch('https://graph.microsoft.com/v1.0/me', { headers: { Authorization: 'Bearer ' + t.access_token } })).json();
  const mail = String(me.mail || me.userPrincipalName || '').toLowerCase();
  if (!mail) throw new Error('Kon je Outlook-adres niet ophalen.');
  await r('SET', 'outlook:' + mail, JSON.stringify({ refresh: t.refresh_token }));
  await r('SET', 'mstok:' + mail, t.access_token, 'EX', String(Math.max(60, (t.expires_in || 3600) - 300)));
  await r('SADD', 'outlook_lijst', mail);
  await abonneer(mail).catch(() => {});
  return mail;
}

export async function outlookAccounts() {
  try { return (await r('SMEMBERS', 'outlook_lijst')) || []; } catch { return []; }
}
export async function outlookWeg(mail) {
  await r('SREM', 'outlook_lijst', mail);
  await r('DEL', 'outlook:' + mail, 'mstok:' + mail, 'msabo:' + mail);
}

async function msAccess(mail) {
  const cache = await r('GET', 'mstok:' + mail);
  if (cache) return cache;
  const s = await r('GET', 'outlook:' + mail);
  if (!s) { const e = new Error('Outlook is niet meer gekoppeld. Koppel opnieuw bij ⚙.'); e.fataal = true; e.account = true; throw e; }
  const t = await msToken({ grant_type: 'refresh_token', refresh_token: JSON.parse(s).refresh });
  if (t.refresh_token) await r('SET', 'outlook:' + mail, JSON.stringify({ refresh: t.refresh_token }));
  await r('SET', 'mstok:' + mail, t.access_token, 'EX', String(Math.max(60, (t.expires_in || 3600) - 300)));
  return t.access_token;
}

async function graph(mail, pad, opt = {}, raw = false) {
  const tok = await msAccess(mail);
  const url = pad.startsWith('https://') ? pad : 'https://graph.microsoft.com/v1.0' + pad;
  const res = await fetch(url, { ...opt, headers: { Authorization: 'Bearer ' + tok, Prefer: 'IdType="ImmutableId"',
    ...(opt.body ? { 'Content-Type': 'application/json' } : {}) } });
  if (res.status === 401) await r('DEL', 'mstok:' + mail);
  if (!res.ok) throw new Error(`Outlook fout ${res.status}: ${(await res.text()).slice(0, 200)}`);
  if (raw) return Buffer.from(await res.arrayBuffer());
  return res.status === 202 || res.status === 204 ? null : res.json().catch(() => null);
}

const olId = (gid) => 'ol' + crypto.createHash('sha1').update(gid).digest('hex').slice(0, 30);

async function outlookControle(mail, start, budgetMs) {
  const sinds = new Date(Date.now() - DAGEN() * 864e5).toISOString();
  let url = `/me/mailFolders/inbox/messages?$filter=${encodeURIComponent('receivedDateTime ge ' + sinds)}` +
    `&$orderby=${encodeURIComponent('receivedDateTime desc')}&$top=100&$select=id,receivedDateTime,webLink,inferenceClassification`;
  const items = [];
  while (url && items.length < 300) {
    const j = await graph(mail, url);
    for (const m of j?.value || []) items.push({ gid: m.id, id: olId(m.id), webLink: m.webLink || '', overig: m.inferenceClassification === 'other' });
    url = j?.['@odata.nextLink'] || null;
  }
  if (!items.length) return { verwerkt: 0, resterend: 0 };
  const bekend = await r('SMISMEMBER', 'ids', ...items.map((x) => x.id));
  let todo = items.filter((_, i) => !Number(bekend[i]));
  // Mails uit "Overige" worden niet getoond en niet uitgelegd (spaart ook AI-kosten)
  if (env('OVERIGE_TONEN').toLowerCase() !== 'ja') {
    const overig = todo.filter((t) => t.overig);
    if (overig.length) await r('SADD', 'ids', ...overig.map((t) => t.id));
    todo = todo.filter((t) => !t.overig);
  }
  let verwerkt = 0;
  for (const t of todo) {
    if (Date.now() - start > budgetMs) break;
    const bron = await graph(mail, `/me/messages/${encodeURIComponent(t.gid)}/$value`, {}, true);
    await verwerk({ user: mail, nr: 'o' }, null, t.id, bron, null, { bron: 'outlook', graphId: t.gid, webLink: t.webLink, overig: t.overig });
    verwerkt++;
  }
  return { verwerkt, resterend: todo.length - verwerkt };
}

// Meteen-meldingen: Microsoft laat weten als er een nieuwe Outlook-mail binnenkomt; Gmail via een Google-script.
export const meldingGeheim = () => crypto.createHmac('sha256', env('APP_WACHTWOORD') || env('MS_CLIENT_SECRET') || 'mw').update('ms-melding-v1').digest('hex').slice(0, 40);
const appUrl = () => env('APP_URL').replace(/\/$/, '');
async function abonneer(mail) {
  if (!appUrl()) return;
  const verloop = new Date(Date.now() + 4000 * 60000).toISOString();
  const s = await r('GET', 'msabo:' + mail);
  if (s) {
    const a = JSON.parse(s);
    if (Date.parse(a.tot) - Date.now() > 36 * 3600000) return;
    try {
      await graph(mail, '/subscriptions/' + a.id, { method: 'PATCH', body: JSON.stringify({ expirationDateTime: verloop }) });
      await r('SET', 'msabo:' + mail, JSON.stringify({ id: a.id, tot: verloop }));
      return;
    } catch { /* opnieuw aanmaken */ }
  }
  const j = await graph(mail, '/subscriptions', { method: 'POST', body: JSON.stringify({
    changeType: 'created', notificationUrl: appUrl() + '/api/melding', resource: "me/mailFolders('inbox')/messages",
    expirationDateTime: verloop, clientState: meldingGeheim() }) });
  if (j?.id) await r('SET', 'msabo:' + mail, JSON.stringify({ id: j.id, tot: verloop }));
}
export async function outlookAbonnementen(lijst) {
  for (const mail of lijst) {
    try { await abonneer(mail); await r('DEL', 'msabo_fout:' + mail); }
    catch (e) { await r('SET', 'msabo_fout:' + mail, e.message, 'EX', '86400'); }
  }
}
export async function controleerNu() {
  if (!(await r('SET', 'melding:wacht', '1', 'NX', 'EX', '60'))) return;
  await new Promise((s) => setTimeout(s, 5000));
  await r('DEL', 'melding:wacht');
  for (let i = 0; i < 4; i++) {
    const x = await controleer(150000);
    if (!x.bezig) return x;
    await new Promise((s) => setTimeout(s, 15000));
  }
}
