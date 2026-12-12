"use strict";
// Ghotra Transport — server voor de dispatch (kantoor) en de chauffeursapp.
// Geen externe pakketten nodig: alleen Node.js 22.13 of nieuwer.
const http = require("http");
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
// Werkt met mappen (lib/, public/) én met alle bestanden los naast elkaar.
function load(name) {
  try { return require("./lib/" + name); }
  catch (e) { if (e.code !== "MODULE_NOT_FOUND" || !String(e.message).includes("./lib/" + name)) throw e; return require("./" + name); }
}
const store = load("db");
const auth = load("auth");
const mail = load("mail");
const ai = load("ai");
const push = load("push");
const here = load("here");
// Atlas en zijn hulpbestanden zijn optioneel: ontbreekt er één, dan draait de app gewoon verder zonder Atlas.
function tryLoad(name) { try { return load(name); } catch (e) { console.error(`LET OP: ${name}.js ontbreekt of bevat een fout (${e.message}). De app draait verder zonder Atlas.`); return null; } }
const pdf = tryLoad("pdf");
const ubl = tryLoad("ubl");
const createJarvis = tryLoad("jarvis");
const createPhone = tryLoad("phone");
process.on("unhandledRejection", e => console.error("Onverwachte fout (app draait verder):", e && e.stack || e));
process.on("uncaughtException", e => console.error("Onverwachte fout (app draait verder):", e && e.stack || e));

const PORT = +process.env.PORT || 3000;
const PUB = path.join(__dirname, "public");
const { db, FILE_DIR, COLS, uid } = store;

// ---------- eerste beheerder ----------
if (auth.userCount() === 0 && process.env.ADMIN_EMAIL && process.env.ADMIN_PASSWORD) {
  try { auth.createUser({ email: process.env.ADMIN_EMAIL, name: process.env.ADMIN_NAME || "Beheerder", role: "admin", password: process.env.ADMIN_PASSWORD }); console.log("Beheerder aangemaakt:", process.env.ADMIN_EMAIL); }
  catch (e) { console.error("Kon beheerder niet aanmaken:", e.message); }
}

// ---------- hulpfuncties ----------
const FLOW = ["Gepland", "Naar laadplaats", "Laden", "Naar losplaats", "Lossen", "Gelost"];
const ACTIVE = ["Naar laadplaats", "Laden", "Naar losplaats", "Lossen"];
const z = n => String(n).padStart(2, "0");
const ymd = d => d.getFullYear() + "-" + z(d.getMonth() + 1) + "-" + z(d.getDate());
const TZ = process.env.TZ_NAME || "Europe/Brussels";
const todayLocal = () => new Intl.DateTimeFormat("sv-SE", { timeZone: TZ }).format(new Date());
const addDays = (s, n) => { const d = new Date(s + "T12:00:00"); d.setDate(d.getDate() + n); return ymd(d); };
const fdate = s => s ? new Date(String(s).length > 10 ? s : s + "T12:00:00").toLocaleDateString("nl-BE", { day: "numeric", month: "short", year: "numeric", timeZone: TZ }) : "—";
const fdt = s => s ? new Date(s).toLocaleString("nl-BE", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
const r2 = n => Math.round((+n || 0) * 100) / 100;
function ogm(nr) { const d = String(nr).replace(/\D/g, "").slice(-10).padStart(10, "0"); let c = Number(BigInt(d) % 97n); if (c === 0) c = 97; const s = d + z(c); return "+++" + s.slice(0, 3) + "/" + s.slice(3, 7) + "/" + s.slice(7) + "+++"; }
function nextInvNr() { const y = new Date().getFullYear(), p = "F" + y + "-"; const n = store.all("invoices").filter(i => (i.nr || "").startsWith(p)).map(i => +i.nr.slice(p.length) || 0); return p + String((n.length ? Math.max(...n) : 0) + 1).padStart(4, "0"); }
const lineText = o => `Transport ${o.laadplaats || "?"} → ${o.losplaats || "?"} · rit ${o.ref}${o.referentieKlant ? " · uw ref. " + o.referentieKlant : ""} · geladen ${fdate(String(o.laaddatum || "").slice(0, 10))}`;
const calcTotals = (lines, btw) => { const sub = r2(lines.reduce((s, l) => s + (+l.bedrag || 0), 0)), b = r2(sub * (btw === "21" ? 0.21 : 0)); return { subtotaal: sub, btwBedrag: b, totaal: r2(sub + b) }; };
const bedrijf = () => store.get("config", "bedrijf") || {};

// Wachttijd: tijd ter plaatse boven de vrije tijd, per laad- en losplaats.
const numOrNull = v => (v === "" || v == null || isNaN(+v)) ? null : +v;
const fmin = m => { m = Math.round(m); const h = Math.floor(m / 60), mm = m % 60; return h && mm ? `${h} u ${z(mm)}` : h ? `${h} u` : `${mm} min`; };
const eurS = n => new Intl.NumberFormat("nl-BE", { style: "currency", currency: "EUR" }).format(+n || 0);
function waitLines(o) {
  const c = store.get("config", "facturatie") || {}; if (c.aan === "nee") return [];
  const vrij = numOrNull(o.vrijeUren) ?? numOrNull(c.vrijeUren) ?? 2, tarief = numOrNull(o.wachtTarief) ?? numOrNull(c.uurTarief), afr = numOrNull(c.afronding) || 15;
  if (!tarief) return [];
  const t = o.tijden || {};
  return [["Laden", t.Laden, t["Naar losplaats"], o.laadplaats], ["Lossen", t.Lossen, t.Gelost, o.losplaats]].map(([n, a, b, pl]) => {
    if (!a || !b) return null; const mins = (new Date(b) - new Date(a)) / 60000; const over = Math.max(0, mins - vrij * 60); if (!(over > 0)) return null;
    const extra = Math.ceil(over / afr) * afr, bedrag = r2(extra / 60 * tarief);
    return { orderId: o.id, soort: "wacht", omschrijving: `Wachttijd ${n.toLowerCase()} ${pl} · rit ${o.ref}: ${fmin(mins)} ter plaatse, ${fmin(vrij * 60)} vrij → ${fmin(extra)} × ${eurS(tarief)}/u`, bedrag };
  }).filter(Boolean);
}

function createConcept(klantId, orderIds, cmrCheck) {
  const k = store.get("customers", klantId) || {};
  const os = orderIds.map(id => store.get("orders", id)).filter(Boolean);
  const lines = os.flatMap(o => [{ orderId: o.id, omschrijving: lineText(o), bedrag: +o.prijs || 0 }, ...waitLines(o)]);
  const btw = /^BE/i.test(k.btw || "") || !k.btw ? "21" : "0v";
  const datum = todayLocal(), termijn = +k.termijn || 30, nr = nextInvNr(), id = uid();
  const inv = { nr, klantId, orderIds: os.map(o => o.id), lines, datum, termijn, vervaldatum: addDays(datum, termijn), btw, ...calcTotals(lines, btw), status: "Concept", ogm: ogm(nr), aangemaakt: new Date().toISOString(), ...(cmrCheck ? { cmrCheck } : {}) };
  emit("invoices", id, store.put("invoices", id, inv), null);
  for (const o of os) { const prev = store.get("orders", o.id); emit("orders", o.id, store.patch("orders", o.id, { factuurId: id }), prev); }
  return id;
}

// ---------- live updates (server-sent events) ----------
const clients = new Set();
function sse(res, obj) { try { res.write(`data: ${JSON.stringify(obj)}\n\n`); } catch {} }
function driverVisible(o, driverId) {
  if (!o || o.chauffeurId !== driverId || o.status === "Geannuleerd") return false;
  if (["Gelost", "Gefactureerd"].includes(o.status)) { const t = (o.tijden || {}).Gelost || (o.cmr || {}).at; if (t && Date.now() - new Date(t).getTime() > 3 * 864e5) return false; }
  return true;
}
function driverOrder(o) {
  const v = o.voertuigId ? store.get("vehicles", o.voertuigId) : null, k = o.klantId ? store.get("customers", o.klantId) : null;
  const pick = ["id", "ref", "status", "laadplaats", "laadadres", "laaddatum", "losplaats", "losadres", "losdatum", "goederen", "colli", "gewicht", "adr", "notities", "referentieKlant", "tijden", "gezien"];
  const out = {}; pick.forEach(f => { if (o[f] !== undefined) out[f] = o[f]; });
  out.klantNaam = k ? k.naam : "";
  out.voertuig = v ? { kenteken: v.kenteken, type: v.type, hoogte: v.hoogte, breedte: v.breedte, lengte: v.lengte, massa: v.massa } : null;
  out.cmr = o.cmr ? { id: o.cmr.id, name: o.cmr.name, type: o.cmr.type, at: o.cmr.at } : null;
  out.opdrachtPdf = o.opdrachtPdf ? { id: o.opdrachtPdf.id, name: o.opdrachtPdf.name } : null;
  return out;
}
function emit(col, id, doc, prev) {
  for (const c of clients) {
    if (auth.isOffice(c.user)) sse(c.res, { type: "rec", col, id, doc: doc || null });
    else if (c.user.role === "driver" && col === "orders") {
      const d = c.user.driverId;
      if ((doc && doc.chauffeurId === d) || (prev && prev.chauffeurId === d)) sse(c.res, { type: "order", id, order: driverVisible(doc, d) ? driverOrder(doc) : null });
    }
  }
}
// Publiek adres van de app (nodig voor Twilio): PUBLIC_URL, anders het Railway-domein, anders het laatst gebruikte adres.
let seenBase = "";
function rememberBase(req) { const h = req.headers["x-forwarded-host"] || req.headers.host; if (!h || /^(localhost|127\.|\[::1\])/.test(h)) return; const b = "https://" + h; if (b !== seenBase) { seenBase = b; try { if ((store.setting("publicBase") || "") !== b) store.setting("publicBase", b); } catch {} } }
function publicBase() { return (process.env.PUBLIC_URL || (process.env.RAILWAY_PUBLIC_DOMAIN ? "https://" + process.env.RAILWAY_PUBLIC_DOMAIN : "") || seenBase || store.setting("publicBase") || "").replace(/\/$/, ""); }
// Is de gebruiker nu in de app (scherm zichtbaar)? Zo niet, dan krijgt hij een melding als een taak van Atlas klaar is.
const presence = new Map(); // userId → { visible, at }
const inApp = userId => { const p = presence.get(userId); return !!p && p.visible && Date.now() - p.at < 10 * 60e3 && [...clients].some(c => c.user && c.user.id === userId); };
function taskDone(u, title, body, url = "/dispatch#vandaag") { try { if (u && !inApp(u.id)) push.notify(u.id, { title, body: String(body || "").replace(/\s+/g, " ").slice(0, 220), url }); } catch {} }
// Kantoormeldingen op de gsm: als Atlas aanstaat, komen die gebundeld in zijn update om de 2 uur.
function officePush(msg) { try { if (jarvis && jarvis.cfg().aan) return; } catch {} push.notifyRole(["admin", "dispatch"], msg); }
const officeOnline = userId => [...clients].some(c => c.user && c.user.id === userId);
function emitOffice(obj) { for (const c of clients) if (auth.isOffice(c.user)) sse(c.res, obj); }
setInterval(() => { for (const c of clients) { try { c.res.write(": ping\n\n"); } catch {} } }, 25000);

// Pushmelding naar de chauffeur bij toewijzen, wegnemen of wijzigen van een rit.
function notifyOrderChange(o, prev) {
  if (!o && prev && prev.chauffeurId) return push.notifyDriver(prev.chauffeurId, { title: `Rit ${prev.ref} geannuleerd`, body: `${prev.laadplaats} → ${prev.losplaats} staat niet meer op je lijst.`, url: "/chauffeur" });
  if (!o) return;
  const when = fdt(o.laaddatum);
  if (o.chauffeurId && (!prev || prev.chauffeurId !== o.chauffeurId)) push.notifyDriver(o.chauffeurId, { title: `Nieuwe rit ${o.ref}`, body: `${o.laadplaats} → ${o.losplaats} · laden ${when}`, url: "/chauffeur#rit-" + o.id });
  if (prev && prev.chauffeurId && prev.chauffeurId !== o.chauffeurId) push.notifyDriver(prev.chauffeurId, { title: `Rit ${prev.ref} is aan iemand anders gegeven`, body: `${prev.laadplaats} → ${prev.losplaats}`, url: "/chauffeur" });
  if (prev && o.chauffeurId && prev.chauffeurId === o.chauffeurId && ["laaddatum", "laadadres", "laadplaats", "losdatum", "losadres", "losplaats", "notities"].some(f => (prev[f] || "") !== (o[f] || "")) && !["Gelost", "Gefactureerd"].includes(o.status))
    push.notifyDriver(o.chauffeurId, { title: `Rit ${o.ref} gewijzigd`, body: `${o.laadplaats} → ${o.losplaats} · laden ${when}`, url: "/chauffeur#rit-" + o.id });
}

// ---------- bestanden ----------
function saveFile(buf, name, type, owner) {
  const id = uid();
  fs.writeFileSync(path.join(FILE_DIR, id), buf);
  db.prepare("INSERT INTO files(id,name,type,size,created,owner) VALUES(?,?,?,?,?,?)").run(id, String(name || "bestand").slice(0, 200), type || "application/octet-stream", buf.length, Date.now(), owner || "");
  return { id, name, type, size: buf.length };
}
function readFile(id) {
  if (!/^[a-z0-9]+$/i.test(id)) return null;
  const meta = db.prepare("SELECT * FROM files WHERE id=?").get(id); if (!meta) return null;
  const p = path.join(FILE_DIR, id); if (!fs.existsSync(p)) return null;
  return { meta, buf: fs.readFileSync(p) };
}
function deleteFile(id) { if (!/^[a-z0-9]+$/i.test(id)) return; db.prepare("DELETE FROM files WHERE id=?").run(id); try { fs.unlinkSync(path.join(FILE_DIR, id)); } catch {} }
function driverMayRead(user, fileId) {
  return store.all("orders").some(o => o.chauffeurId === user.driverId && ((o.cmr && o.cmr.id === fileId) || (o.opdrachtPdf && o.opdrachtPdf.id === fileId)));
}

// ---------- CMR verwerken: opslaan, controleren, conceptfactuur ----------
async function processCmr(orderId, buf, type, name, byUser, wait) {
  const o = store.get("orders", orderId); if (!o) throw httpErr(404, "Rit niet gevonden");
  const f = saveFile(buf, name, type, byUser.id);
  const now = new Date().toISOString();
  const prev = o;
  const upd = store.patch("orders", orderId, { cmr: { id: f.id, name: f.name, type: f.type, size: f.size, at: now, door: byUser.name || byUser.email }, status: o.status === "Gefactureerd" ? "Gefactureerd" : "Gelost", tijden: { Gelost: (o.tijden || {}).Gelost || now }, cmrCheck: null, cmrCheckErr: "" });
  emit("orders", orderId, upd, prev);
  if (byUser.role === "driver") officePush({ title: `CMR ontvangen voor ${o.ref}`, body: `${o.laadplaats} → ${o.losplaats} is gelost. De conceptfactuur staat klaar ter controle.`, url: "/dispatch#facturen" });
  const job = (async () => {
    let check = null;
    if (ai.configured()) {
      try { check = await ai.checkCmr({ buf, type, order: o }); const p2 = store.get("orders", orderId); emit("orders", orderId, store.patch("orders", orderId, { cmrCheck: check, cmrCheckErr: "" }), p2); }
      catch (e) { const p2 = store.get("orders", orderId); emit("orders", orderId, store.patch("orders", orderId, { cmrCheckErr: e.message }), p2); }
    }
    const fresh = store.get("orders", orderId);
    let invoiceId = fresh.factuurId || null;
    if (invoiceId) { const inv = store.get("invoices", invoiceId); if (inv && inv.status === "Concept" && check) emit("invoices", invoiceId, store.patch("invoices", invoiceId, { cmrCheck: check }), inv); }
    else if (fresh.klantId) invoiceId = createConcept(fresh.klantId, [orderId], check);
    if (jarvis) jarvis.kick();
    return { invoiceId, check };
  })();
  if (wait) return { ...(await job), order: store.get("orders", orderId) };
  job.catch(e => console.error("CMR-verwerking:", e.message));
  return { order: store.get("orders", orderId) };
}

// ---------- assistent: tools over de eigen gegevens ----------
function absOn(did, day) { return store.all("absences").find(a => a.chauffeurId === did && a.van && a.van <= day && (!a.tot || a.tot >= day)) || null; }
function aiTools() {
  const orders = () => store.all("orders"), byId = (c, id) => id ? store.get(c, id) : null;
  const invStatus = i => i.status === "Betaald" ? "Betaald" : i.status === "Concept" ? "Concept" : (i.vervaldatum && i.vervaldatum < todayLocal() ? "Te laat" : "Open");
  return [
    { name: "ritten", description: "Zoekt ritten. Optioneel: status, datum_van/datum_tot (YYYY-MM-DD, op laaddatum), zoek (vrije tekst in ref, plaats, klant, chauffeur, kenteken).", inputSchema: { type: "object", properties: { status: { type: "string" }, datum_van: { type: "string" }, datum_tot: { type: "string" }, zoek: { type: "string" } } },
      execute: a => orders().filter(o => (!a.status || o.status === a.status) && (!a.datum_van || String(o.laaddatum).slice(0, 10) >= a.datum_van) && (!a.datum_tot || String(o.laaddatum).slice(0, 10) <= a.datum_tot) && (!a.zoek || [o.ref, o.laadplaats, o.losplaats, o.goederen, o.referentieKlant, (byId("customers", o.klantId) || {}).naam, (byId("drivers", o.chauffeurId) || {}).naam, (byId("vehicles", o.voertuigId) || {}).kenteken].join(" ").toLowerCase().includes(String(a.zoek).toLowerCase()))).slice(0, 40)
        .map(o => ({ ref: o.ref, status: o.status, klant: (byId("customers", o.klantId) || {}).naam, van: o.laadplaats, naar: o.losplaats, laden: o.laaddatum, lossen: o.losdatum, chauffeur: (byId("drivers", o.chauffeurId) || {}).naam || null, prijs: o.prijs, cmr: !!o.cmr, tijden: o.tijden || {} })) },
    { name: "facturen", description: "Facturen met status (Concept, Open, Te laat, Betaald), klant, bedrag, vervaldatum.", inputSchema: { type: "object", properties: { status: { type: "string" } } },
      execute: a => store.all("invoices").map(i => ({ nr: i.nr, status: invStatus(i), klant: (byId("customers", i.klantId) || {}).naam, totaal: i.totaal, vervaldatum: i.vervaldatum })).filter(i => !a.status || i.status === a.status).slice(0, 60) },
    { name: "chauffeurs_en_afwezigheden", description: "Chauffeurs met vervaldatums en afwezigheden. Optioneel datum (YYYY-MM-DD) om te zien wie die dag beschikbaar is.", inputSchema: { type: "object", properties: { datum: { type: "string" } } },
      execute: a => { const day = a.datum || todayLocal(); return { datum: day, chauffeurs: store.all("drivers").map(d => ({ naam: d.naam, afwezig: (absOn(d.id, day) || {}).type || null, rijbewijs: d.rijbewijs, code95: d.code95 })), afwezigheden: store.all("absences").map(x => ({ chauffeur: (byId("drivers", x.chauffeurId) || {}).naam, soort: x.type, van: x.van, tot: x.tot || "tot nader bericht" })) }; } },
    { name: "klanten_voertuigen_documenten", description: "Klanten, voertuigen (keuring, maten) en bedrijfsdocumenten met vervaldatum.", inputSchema: { type: "object", properties: {} },
      execute: () => ({ klanten: store.all("customers").map(c => ({ naam: c.naam, email: c.email, btw: c.btw })), voertuigen: store.all("vehicles").map(v => ({ kenteken: v.kenteken, type: v.type, keuring: v.keuring })), documenten: store.all("documents").map(d => ({ naam: d.naam, soort: d.categorie, geldig_tot: d.vervaldatum || null })) }) },
    { name: "zoek_mail", description: "Zoekt in de mailbox (Gmail-zoeksyntax bij Gmail). Geeft afzender, onderwerp en datum van max. 10 berichten.", inputSchema: { type: "object", properties: { query: { type: "string" } }, required: ["query"] },
      execute: async a => { if (!mail.configured()) return { fout: "mail niet ingesteld" }; const r = await mail.list({ q: a.query, size: 10 }); return r.items.map(m => ({ van: m.fromName, onderwerp: m.subject, datum: m.date, ongelezen: m.unread })); } },
  ];
}

// ---------- HTTP ----------
const MIME = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json", ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon" };
function httpErr(status, msg, code) { return Object.assign(new Error(msg), { status, code }); }
function send(res, status, obj, headers = {}) { const b = JSON.stringify(obj); res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers }); res.end(b); }
function readBody(req, limit) {
  return new Promise((resolve, reject) => {
    const chunks = []; let n = 0;
    req.on("data", c => { n += c.length; if (n > limit) { reject(httpErr(413, "Bestand of bericht is te groot")); req.destroy(); } else chunks.push(c); });
    req.on("end", () => resolve(Buffer.concat(chunks))); req.on("error", reject);
  });
}
async function jsonBody(req) { const b = await readBody(req, 30 * 1024 * 1024); if (!b.length) return {}; try { return JSON.parse(b.toString("utf-8")); } catch { throw httpErr(400, "Ongeldige gegevens"); } }
const PUBLIC_FILES = new Set(["login.html", "dispatch.html", "driver.html", "sw.js", "app.css", "dispatch.js", "driver.js", "icon.svg", "manifest-dispatch.webmanifest", "manifest-chauffeur.webmanifest"]);
function findPublic(file) {
  const a = path.join(PUB, file);
  if (a.startsWith(PUB) && fs.existsSync(a) && !fs.statSync(a).isDirectory()) return a;
  const base = path.basename(file);
  if (!PUBLIC_FILES.has(base)) return null;
  for (const p of [path.join(PUB, "assets", base), path.join(PUB, base), path.join(__dirname, "assets", base), path.join(__dirname, base)]) if (fs.existsSync(p)) return p;
  return null;
}
function serveFile(res, file, extraHeaders = {}) {
  const p = findPublic(file);
  if (!p) { res.writeHead(404); return res.end("Niet gevonden"); }
  const ext = path.extname(p);
  // Altijd controleren of er een nieuwere versie is (304 als er niets veranderd is), zodat updates meteen zichtbaar zijn.
  const st = fs.statSync(p), etag = '"' + st.size.toString(36) + "-" + Math.floor(st.mtimeMs).toString(36) + '"';
  const headers = { "content-type": MIME[ext] || "application/octet-stream", "cache-control": "no-cache", etag, "x-content-type-options": "nosniff", ...extraHeaders };
  if (res.req && res.req.headers["if-none-match"] === etag) { res.writeHead(304, headers); return res.end(); }
  res.writeHead(200, headers);
  fs.createReadStream(p).pipe(res);
}
const redirect = (res, to) => { res.writeHead(302, { location: to }); res.end(); };

const routes = [];
const on = (method, pattern, handler, opts = {}) => routes.push({ method, re: new RegExp("^" + pattern.replace(/:(\w+)/g, "(?<$1>[^/]+)") + "$"), handler, opts });
const need = (u, kind) => {
  if (!u) throw httpErr(401, "Niet aangemeld");
  if (kind === "office" && !auth.isOffice(u)) throw httpErr(403, "Geen toegang");
  if (kind === "admin" && u.role !== "admin") throw httpErr(403, "Alleen een beheerder kan dit");
  if (kind === "driver" && u.role !== "driver") throw httpErr(403, "Alleen voor chauffeurs");
};

// --- pagina's ---
on("GET", "/", (req, res, u) => redirect(res, !u ? (auth.userCount() ? "/login" : "/login#setup") : auth.isOffice(u) ? "/dispatch" : "/chauffeur"));
on("GET", "/login", (req, res) => serveFile(res, "login.html"));
on("GET", "/dispatch", (req, res, u) => !u ? redirect(res, "/login") : !auth.isOffice(u) ? redirect(res, "/chauffeur") : serveFile(res, "dispatch.html"));
on("GET", "/chauffeur", (req, res, u) => !u ? redirect(res, "/login") : u.role !== "driver" ? redirect(res, "/dispatch") : serveFile(res, "driver.html"));
on("GET", "/sw.js", (req, res) => serveFile(res, "sw.js", { "service-worker-allowed": "/" }));
on("GET", "/health", (req, res) => send(res, 200, { ok: true }));

// --- aanmelden ---
on("GET", "/api/setup", (req, res) => send(res, 200, { needed: auth.userCount() === 0 }));
on("POST", "/api/setup", async (req, res) => {
  if (auth.userCount() > 0) throw httpErr(403, "De app is al ingesteld");
  const b = await jsonBody(req);
  const u = auth.createUser({ email: b.email, name: b.name, role: "admin", password: b.password });
  const t = auth.createSession(u.id);
  send(res, 200, { user: u }, { "set-cookie": auth.sessionCookie(req, t) });
});
on("POST", "/api/login", async (req, res) => {
  const b = await jsonBody(req);
  const key = (req.socket.remoteAddress || "") + "|" + String(b.email || "").toLowerCase();
  if (auth.tooMany(key)) throw httpErr(429, "Te veel mislukte pogingen. Wacht een kwartier en probeer opnieuw.");
  const u = auth.findByEmail(b.email);
  if (!u || !u.active || !auth.verifyPassword(b.password, u.pass)) { auth.noteFail(key); throw httpErr(401, "E-mailadres of wachtwoord klopt niet"); }
  auth.clearFail(key);
  const t = auth.createSession(u.id);
  send(res, 200, { user: auth.publicUser(u), go: auth.isOffice(u) ? "/dispatch" : "/chauffeur" }, { "set-cookie": auth.sessionCookie(req, t) });
});
on("POST", "/api/logout", (req, res, u) => { if (u) auth.endSession(u.token); send(res, 200, { ok: true }, { "set-cookie": auth.sessionCookie(req, "", true) }); });
on("GET", "/api/me", (req, res, u) => { need(u); const { token, ...me } = u; send(res, 200, { user: me }); });
on("POST", "/api/me/password", async (req, res, u) => {
  need(u); const b = await jsonBody(req); const full = auth.findById(u.id);
  if (!auth.verifyPassword(b.current, full.pass)) throw httpErr(400, "Huidig wachtwoord klopt niet");
  auth.updateUser(u.id, { password: b.password }); const t = auth.createSession(u.id);
  send(res, 200, { ok: true }, { "set-cookie": auth.sessionCookie(req, t) });
});

// --- live ---
on("POST", "/api/presence", async (req, res, u) => { need(u); const b = await jsonBody(req); presence.set(u.id, { visible: !!b.visible, at: Date.now() }); send(res, 200, { ok: true }); });
on("GET", "/api/events", (req, res, u) => {
  need(u);
  res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache, no-transform", connection: "keep-alive", "x-accel-buffering": "no" });
  res.write("retry: 4000\n\n");
  const c = { res, user: u }; clients.add(c);
  req.on("close", () => clients.delete(c));
});

// --- kantoor: gegevens ---
on("GET", "/api/data", (req, res, u) => {
  need(u, "office");
  const out = {}; COLS.forEach(c => out[c] = store.all(c));
  out.bedrijf = bedrijf(); out.facturatie = store.get("config", "facturatie") || {}; delete out.config;
  out.positions = db.prepare("SELECT * FROM positions").all();
  out.mailDringend = store.all("mailinfo").filter(i => i.dringend).length;
  out.status = { storageWarning: store.STORAGE_WARNING || "", mail: mail.configured(), mailGmail: /gmail\.com$/i.test(mail.config().imapHost), mailUser: mail.config().user, ai: ai.configured(), here: here.configured() };
  send(res, 200, out);
});
on("PUT", "/api/c/:col/:id", async (req, res, u, p) => {
  need(u, "office"); if (!COLS.includes(p.col)) throw httpErr(404, "Onbekende collectie");
  const b = await jsonBody(req); const prev = store.get(p.col, p.id);
  const doc = store.put(p.col, p.id, b); emit(p.col, p.id, doc, prev);
  if (p.col === "orders") notifyOrderChange(doc, prev);
  if (["orders", "absences", "invoices", "config"].includes(p.col) && jarvis) jarvis.kick();
  send(res, 200, doc);
});
on("PATCH", "/api/c/:col/:id", async (req, res, u, p) => {
  need(u, "office"); if (!COLS.includes(p.col)) throw httpErr(404, "Onbekende collectie");
  const b = await jsonBody(req); const prev = store.get(p.col, p.id); if (!prev) throw httpErr(404, "Niet gevonden");
  const doc = store.patch(p.col, p.id, b); emit(p.col, p.id, doc, prev);
  if (p.col === "orders") notifyOrderChange(doc, prev);
  if (["orders", "absences", "invoices", "config"].includes(p.col) && jarvis) jarvis.kick();
  send(res, 200, doc);
});
on("DELETE", "/api/c/:col/:id", (req, res, u, p) => {
  need(u, "office"); if (!COLS.includes(p.col)) throw httpErr(404, "Onbekende collectie");
  const prev = store.del(p.col, p.id); emit(p.col, p.id, null, prev);
  if (p.col === "orders") notifyOrderChange(null, prev);
  send(res, 200, { ok: true });
});

// --- bestanden ---
on("POST", "/api/files", async (req, res, u) => {
  need(u, "office");
  const buf = await readBody(req, 25 * 1024 * 1024); if (!buf.length) throw httpErr(400, "Leeg bestand");
  send(res, 200, saveFile(buf, decodeURIComponent(req.headers["x-filename"] || "bestand"), String(req.headers["content-type"] || "application/octet-stream").split(";")[0], u.id));
});
on("GET", "/api/files/:id", (req, res, u, p) => {
  need(u);
  if (!auth.isOffice(u) && !driverMayRead(u, p.id)) throw httpErr(403, "Geen toegang tot dit bestand");
  const f = readFile(p.id); if (!f) throw httpErr(404, "Bestand niet gevonden");
  const safe = /^(image\/(jpeg|png|webp|gif)|application\/pdf)$/.test(f.meta.type);
  res.writeHead(200, { "content-type": f.meta.type, "content-length": f.buf.length, "cache-control": "private, max-age=86400", "x-content-type-options": "nosniff",
    "content-disposition": `${safe && !("download" in Object.fromEntries(new URL(req.url, "http://x").searchParams)) ? "inline" : "attachment"}; filename*=UTF-8''${encodeURIComponent(f.meta.name)}`, "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:" });
  res.end(f.buf);
});
on("DELETE", "/api/files/:id", (req, res, u, p) => { need(u, "office"); deleteFile(p.id); send(res, 200, { ok: true }); });

// --- CMR (kantoor of de eigen chauffeur) ---
on("POST", "/api/orders/:id/cmr", async (req, res, u, p) => {
  need(u);
  const o = store.get("orders", p.id); if (!o) throw httpErr(404, "Rit niet gevonden");
  if (!auth.isOffice(u) && !(u.role === "driver" && o.chauffeurId === u.driverId)) throw httpErr(403, "Geen toegang tot deze rit");
  const buf = await readBody(req, 25 * 1024 * 1024); if (!buf.length) throw httpErr(400, "Leeg bestand");
  const type = String(req.headers["content-type"] || "image/jpeg").split(";")[0];
  if (!/^(image\/|application\/pdf)/.test(type)) throw httpErr(400, "Upload een foto of pdf van de CMR");
  const r = await processCmr(p.id, buf, type, decodeURIComponent(req.headers["x-filename"] || "cmr"), u, new URL(req.url, "http://x").searchParams.get("wait") === "1");
  send(res, 200, u.role === "driver" ? { ok: true, order: driverOrder(r.order) } : r);
});

// --- gebruikers ---
on("GET", "/api/users", (req, res, u) => { need(u, "office"); send(res, 200, auth.listUsers()); });
on("POST", "/api/users", async (req, res, u) => {
  need(u, "office"); const b = await jsonBody(req);
  if (b.role !== "driver" && u.role !== "admin") throw httpErr(403, "Alleen een beheerder kan kantoorlogins maken");
  if (b.role === "driver" && !store.get("drivers", b.driverId)) throw httpErr(400, "Chauffeur niet gevonden");
  try { send(res, 200, auth.createUser(b)); } catch (e) { throw httpErr(400, e.message); }
});
on("PATCH", "/api/users/:id", async (req, res, u, p) => {
  need(u, "office"); const t = auth.findById(p.id); if (!t) throw httpErr(404, "Login niet gevonden");
  if (t.role !== "driver" && u.role !== "admin") throw httpErr(403, "Alleen een beheerder kan kantoorlogins wijzigen");
  const b = await jsonBody(req);
  if (t.id === u.id && b.active === false) throw httpErr(400, "Je kunt jezelf niet uitschakelen");
  try { send(res, 200, auth.updateUser(p.id, b)); } catch (e) { throw httpErr(400, e.message); }
});
// Opnieuw beginnen: alle ritten en facturen wissen (koppelingen, klanten, chauffeurs, voertuigen en instellingen blijven).
on("POST", "/api/admin/reset", async (req, res, u) => {
  need(u, "admin"); const b = await jsonBody(req);
  if (String(b.bevestig || "").trim().toUpperCase() !== "WISSEN") throw httpErr(400, "Typ WISSEN om te bevestigen");
  const files = new Set(), n = {};
  for (const o of store.all("orders")) { if (o.cmr && o.cmr.id) files.add(o.cmr.id); if (o.opdrachtPdf && o.opdrachtPdf.id) files.add(o.opdrachtPdf.id); }
  for (const i of store.all("invoices")) { if (i.peppol && i.peppol.fileId) files.add(i.peppol.fileId); }
  for (const col of ["orders", "invoices", "maillog", "jarvis", "mailinfo"]) { const all = store.all(col); n[col] = all.length; for (const r of all) store.del(col, r.id); }
  for (const id of files) deleteFile(id);
  db.prepare("DELETE FROM track").run(); db.prepare("UPDATE positions SET orderId=NULL").run();
  store.setting("jarvisUpdate", null);
  emitOffice({ type: "reload" });
  console.log(`Opnieuw begonnen door ${u.email}:`, n);
  send(res, 200, { ok: true, ritten: n.orders, facturen: n.invoices });
});
on("DELETE", "/api/users/:id", (req, res, u, p) => {
  need(u, "office"); const t = auth.findById(p.id); if (!t) throw httpErr(404, "Login niet gevonden");
  if (t.role !== "driver" && u.role !== "admin") throw httpErr(403, "Alleen een beheerder kan kantoorlogins verwijderen");
  if (t.id === u.id) throw httpErr(400, "Je kunt je eigen login niet verwijderen");
  auth.deleteUser(p.id); send(res, 200, { ok: true });
});

// --- koppelingen instellen (beheerder) ---
on("PUT", "/api/settings/telefoon", async (req, res, u) => {
  need(u, "admin"); if (!phone) throw httpErr(503, "phone.js ontbreekt"); const b = await jsonBody(req), cur = store.setting("telefoon") || {};
  const next = { ...cur };
  for (const k of ["sid", "nummer", "gsm", "stem", "taal"]) if (typeof b[k] === "string") next[k] = b[k].trim();
  if (b.token) next.token = String(b.token).trim();
  for (const k of ["van", "tot"]) if (b[k] != null && b[k] !== "") next[k] = Math.max(0, Math.min(24, +b[k] || 0));
  if (typeof b.aan === "boolean") next.aan = b.aan;
  if (b.situaties && typeof b.situaties === "object") next.situaties = { ...(cur.situaties || {}), ...b.situaties };
  store.setting("telefoon", next); send(res, 200, { ok: true });
});
on("POST", "/api/settings/telefoon/test", async (req, res, u) => {
  need(u, "admin"); if (!phone) throw httpErr(503, "phone.js ontbreekt");
  try { send(res, 200, await phone.dial("Dit is een testoproep. Als je dit hoort, werkt bellen. Je kunt me nu iets vragen, bijvoorbeeld wat er morgen gepland staat.", "test")); } catch (e) { throw httpErr(e.status || 502, e.message); }
});
// Twilio: gesprekken met Atlas (geen login, wel een geldige Twilio-handtekening)
on("POST", "/api/phone/voice", async (req, res, u) => {
  if (!phone) { res.writeHead(503); return res.end(); }
  const raw = (await readBody(req, 1e6)).toString("utf-8"), params = Object.fromEntries(new URLSearchParams(raw));
  const url = publicBase() + req.url;
  if (!phone.validSignature(url, params, req.headers["x-twilio-signature"])) { console.warn("Telefoon: ongeldige Twilio-handtekening voor", url); res.writeHead(403); return res.end(); }
  let twiml;
  try { twiml = await phone.voice(params, new URL(req.url, "http://x").searchParams); }
  catch (e) { console.error("Telefoon:", e); twiml = "<Response><Say>Er ging iets mis. Probeer later opnieuw.</Say><Hangup/></Response>"; }
  res.writeHead(200, { "content-type": "text/xml; charset=utf-8", "cache-control": "no-store" }); res.end('<?xml version="1.0" encoding="UTF-8"?>' + twiml);
});
function relayKey() { const cur = store.setting("mail") || {}; if (process.env.MAIL_RELAY_KEY) return process.env.MAIL_RELAY_KEY; if (!cur.relayKey) store.setting("mail", { ...cur, relayKey: crypto.randomBytes(18).toString("base64url") }); return (store.setting("mail") || {}).relayKey; }
on("GET", "/api/settings", (req, res, u) => {
  need(u, "admin"); const m = mail.config(), a = ai.config();
  send(res, 200, {
    mail: { user: m.user, fromName: m.fromName, imapHost: m.imapHost, imapPort: m.imapPort, smtpHost: m.smtpHost, smtpPort: m.smtpPort, hasPass: !!m.pass, viaEnv: !!process.env.MAIL_USER, relayUrl: m.relayUrl, relayKey: relayKey() },
    ai: { model: a.model, hasKey: !!a.key, viaEnv: !!process.env.ANTHROPIC_API_KEY },
    here: { hasKey: here.configured(), viaEnv: !!process.env.HERE_API_KEY },
    telefoon: phone ? (() => { const c = phone.cfg(); return { aan: c.aan, sid: c.sid, hasToken: !!c.token, nummer: c.nummer, gsm: c.gsm, stem: c.stem, taal: c.taal, van: c.van, tot: c.tot, situaties: c.situaties, webhook: publicBase() + "/api/phone/voice", viaEnv: !!process.env.TWILIO_AUTH_TOKEN }; })() : null,
  });
});
on("PUT", "/api/settings/:name", async (req, res, u, p) => {
  need(u, "admin"); const b = await jsonBody(req); const cur = store.setting(p.name) || {};
  if (p.name === "mail") store.setting("mail", { ...cur, user: String(b.user || "").trim(), fromName: String(b.fromName || "").trim(), imapHost: String(b.imapHost || "").trim(), imapPort: +b.imapPort || 993, smtpHost: String(b.smtpHost || "").trim(), smtpPort: +b.smtpPort || 465, relayUrl: String(b.relayUrl || "").trim(), ...(b.pass ? { pass: String(b.pass).replace(/\s+/g, "") } : {}) });
  else if (p.name === "ai") store.setting("ai", { ...cur, model: String(b.model || cur.model || "claude-sonnet-5-5").trim(), ...(b.key ? { key: String(b.key).trim() } : {}) });
  else if (p.name === "here") store.setting("here", { ...cur, ...(b.key ? { key: String(b.key).trim() } : {}) });
  else throw httpErr(404, "Onbekende instelling");
  send(res, 200, { ok: true });
});
on("POST", "/api/settings/here/test", async (req, res, u) => { need(u, "admin"); send(res, 200, await here.test()); });
on("POST", "/api/settings/mail/test", async (req, res, u) => { need(u, "admin"); try { send(res, 200, await mail.test()); } catch (e) { send(res, 200, { ok: false, lezen: e.message, versturen: "" }); } });

// --- mail (kantoor) ---
const mailErr = e => { throw httpErr(e.code === "not_configured" ? 409 : e.code === "not_found" ? 404 : 502, e.message, e.code); };
on("GET", "/api/mail/list", async (req, res, u) => {
  need(u, "office"); const s = new URL(req.url, "http://x").searchParams;
  const cat = s.get("cat");
  if (cat) { // categorie van Atlas: uit de eigen opslag, zonder mailserver
    const all = store.all("mailinfo").filter(i => cat === "dringend" ? i.dringend : i.soort === cat).sort((a, b) => String(b.date).localeCompare(String(a.date)));
    return send(res, 200, { items: all.slice(0, 100).map(i => ({ uid: i.uid, from: i.from, fromName: i.fromName, subject: i.subject, date: i.date, hasAtt: i.hasAtt, unread: false, info: i })), next: null });
  }
  try {
    const r = await mail.list({ box: s.get("box") === "sent" ? "sent" : "inbox", q: s.get("q") || "", unread: s.get("unread") === "1", page: +s.get("page") || 0, size: 25 });
    if (s.get("box") !== "sent") r.items = (r.items || []).map(m => ({ ...m, info: store.get("mailinfo", "inbox-" + m.uid) || undefined }));
    send(res, 200, r);
  } catch (e) { mailErr(e); }
});
on("GET", "/api/mail/msg/:box/:uid", async (req, res, u, p) => { need(u, "office"); try { send(res, 200, await mail.getMessage(p.box === "sent" ? "sent" : "inbox", +p.uid)); } catch (e) { mailErr(e); } });
on("POST", "/api/mail/attachment", async (req, res, u) => {
  need(u, "office"); const b = await jsonBody(req);
  try { const a = await mail.getAttachment(b.box === "sent" ? "sent" : "inbox", +b.uid, +b.idx); send(res, 200, saveFile(a.bytes, a.name, a.type, u.id)); } catch (e) { mailErr(e); }
});
on("POST", "/api/mail/send", async (req, res, u) => {
  need(u, "office"); const b = await jsonBody(req);
  const ok = s => /^[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+$/.test(s);
  const to = (b.to || []).map(String).filter(Boolean), cc = (b.cc || []).map(String).filter(Boolean);
  if (!to.length || [...to, ...cc].some(x => !ok(x))) throw httpErr(400, "Controleer de e-mailadressen");
  const atts = [];
  for (const a of b.attachments || []) {
    if (a.fileId) { const f = readFile(a.fileId); if (!f) throw httpErr(400, "Bijlage niet gevonden"); atts.push({ filename: a.filename || f.meta.name, mime: f.meta.type, bytes: f.buf }); }
    else if (a.base64) atts.push({ filename: a.filename || "bijlage", mime: a.mime || "application/octet-stream", bytes: Buffer.from(a.base64, "base64") });
  }
  if (atts.reduce((s, a) => s + a.bytes.length, 0) > 24 * 1024 * 1024) throw httpErr(400, "De bijlagen samen zijn groter dan 24 MB");
  try { send(res, 200, await mail.send({ to, cc, subject: String(b.subject || ""), text: String(b.body || ""), attachments: atts, inReplyTo: b.inReplyTo || "", references: b.references || "" })); } catch (e) { mailErr(e); }
});
on("POST", "/api/mailinfo/:id", async (req, res, u, p) => {
  need(u, "office"); const b = await jsonBody(req); const prev = store.get("mailinfo", p.id); if (!prev) throw httpErr(404, "Niet gevonden");
  const d = store.patch("mailinfo", p.id, { dringend: !!b.dringend, ...(b.dringend ? {} : { afgehandeld: new Date().toISOString(), door: u.name || u.email }) });
  emitOffice({ type: "mailinfo", item: d }); send(res, 200, d);
});
on("GET", "/api/mail/unseen", async (req, res, u) => { need(u, "office"); try { send(res, 200, { unseen: await mail.unseenCount() }); } catch (e) { mailErr(e); } });

// --- AI (kantoor) ---
const aiErr = e => { throw httpErr(e.code === "not_configured" ? 409 : 502, e.message, e.code); };
on("POST", "/api/ai/order", async (req, res, u) => {
  need(u, "office"); const b = await jsonBody(req); const f = readFile(b.fileId); if (!f) throw httpErr(404, "Bestand niet gevonden");
  if (!/^(application\/pdf|image\/)/.test(f.meta.type)) throw httpErr(400, "Alleen pdf of foto");
  try { const r = await ai.orderFromFile({ buf: f.buf, type: f.meta.type, name: f.meta.name, company: bedrijf().naam || "Ghotra Transport", today: todayLocal(), sender: b.sender, subject: b.subject, body: b.body }); taskDone(u, "📥 Order gelezen", `${r.laadplaats || "?"} → ${r.losplaats || "?"}${r.laaddatum ? ", laden " + fdt(r.laaddatum) : ""}. Open de app om de rit te bewaren.`, "/dispatch#ritten"); send(res, 200, r); }
  catch (e) { taskDone(u, "⚠️ Order lezen lukte niet", e.message, "/dispatch#ritten"); aiErr(e); }
});
on("POST", "/api/ai/cmr/:id", async (req, res, u, p) => {
  need(u, "office"); const o = store.get("orders", p.id); if (!o || !o.cmr) throw httpErr(404, "Geen CMR bij deze rit");
  const f = readFile(o.cmr.id); if (!f) throw httpErr(404, "CMR-bestand niet gevonden");
  try {
    const check = await ai.checkCmr({ buf: f.buf, type: f.meta.type, order: o });
    emit("orders", o.id, store.patch("orders", o.id, { cmrCheck: check, cmrCheckErr: "" }), o);
    const inv = o.factuurId && store.get("invoices", o.factuurId); if (inv && inv.status === "Concept") emit("invoices", inv.id, store.patch("invoices", inv.id, { cmrCheck: check }), inv);
    send(res, 200, check);
  } catch (e) { aiErr(e); }
});
on("POST", "/api/ai/chat", async (req, res, u) => {
  need(u, "office"); const b = await jsonBody(req);
  const b2 = bedrijf();
  const system = `Je bent Atlas, de assistent in Ghotra Dispatch, de planningsapp van transportbedrijf ${b2.naam || "Ghotra Transport"}. Vandaag is ${new Date().toLocaleDateString("nl-BE", { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: TZ })}.
Beantwoord vragen over ritten, chauffeurs, afwezigheden, voertuigen, klanten, facturen, documenten en mail. Gebruik de tools en verzin niets. Antwoord kort en concreet in de taal van de gebruiker (standaard Nederlands), zonder markdown; gewone zinnen of korte opsommingen met streepjes. Bedragen in euro.
Je heet Atlas. Je kunt op het internet zoeken (bv. bedrijven, adressen, wegeninfo, regels) en met je tools vaste opdrachtgevers die met onderaannemers werken of kanalen om chauffeurs te vinden laten opzoeken. Je kunt op uitdrukkelijke vraag een rit toewijzen, een rit annuleren of een factuur op betaald zetten; vraag bij twijfel eerst kort om bevestiging en zeg daarna wat je gedaan hebt. Andere wijzigingen of mails doe je niet: zeg dan welk tabblad of welke knop daarvoor dient (Vandaag, Ritten, Planning, Mail, Facturen, Beheer).`;
  const msgs = (b.messages || []).filter(m => m && (m.role === "user" || m.role === "assistant") && m.content).slice(-14);
  if (!msgs.length || msgs[msgs.length - 1].role !== "user") throw httpErr(400, "Geen vraag");
  try { const text = await ai.chat({ system, messages: msgs, tools: aiTools().concat(jarvis ? jarvis.tools(u) : []), web: true }); taskDone(u, "🤖 Atlas heeft geantwoord", text, "/dispatch#chat"); send(res, 200, { text }); }
  catch (e) { taskDone(u, "⚠️ Atlas kon je vraag niet afmaken", e.message, "/dispatch#chat"); aiErr(e); }
});

// --- routes en posities ---
on("GET", "/api/route/:id", async (req, res, u, p) => {
  need(u);
  const o = store.get("orders", p.id); if (!o) throw httpErr(404, "Rit niet gevonden");
  if (!auth.isOffice(u) && o.chauffeurId !== u.driverId) throw httpErr(403, "Geen toegang tot deze rit");
  const s = new URL(req.url, "http://x").searchParams;
  const leg = s.get("leg") || "full";
  const laad = (o.laadadres || o.laadplaats || "").replace(/\n/g, ", "), los = (o.losadres || o.losplaats || "").replace(/\n/g, ", ");
  const gmaps = (a, b) => "https://www.google.com/maps/dir/?api=1&travelmode=driving" + (a ? "&origin=" + encodeURIComponent(a) : "") + "&destination=" + encodeURIComponent(b);
  const fallback = { configured: false, links: { laad: gmaps("", laad), los: gmaps(laad, los) } };
  if (!here.configured()) return send(res, 200, fallback);
  try {
    let from = null; const fp = (s.get("from") || "").split(",").map(Number);
    if (fp.length === 2 && fp.every(Number.isFinite)) from = { lat: fp[0], lng: fp[1], label: "Huidige positie" };
    const A = await here.geocode(laad), B = await here.geocode(los);
    if (!A || !B) throw httpErr(422, `Adres niet gevonden: ${!A ? laad : los}. Vul een volledig adres in bij de rit.`);
    const start = leg === "los" ? (from || A) : leg === "laad" ? (from || A) : A;
    const end = leg === "laad" ? A : B;
    const v = o.voertuigId ? store.get("vehicles", o.voertuigId) || {} : {};
    const r = start === end || (Math.abs(start.lat - end.lat) < 1e-4 && Math.abs(start.lng - end.lng) < 1e-4) ? null : await here.truckRoute(start, end, v, !!o.adr);
    send(res, 200, { configured: true, leg, start, end, laad: A, los: B, route: r, vehicle: { hoogte: v.hoogte, breedte: v.breedte, lengte: v.lengte, massa: v.massa }, links: fallback.links });
  } catch (e) { if (e.status) throw e; throw httpErr(502, e.message); }
});
on("GET", "/api/traffic/:z/:x/:y", async (req, res, u, p) => {
  need(u); const [z, x, y] = [p.z, p.x, p.y].map(Number);
  if (![z, x, y].every(Number.isInteger) || z < 5 || z > 19 || x < 0 || y < 0 || x >= 2 ** z || y >= 2 ** z) throw httpErr(400, "Ongeldige tegel");
  if (!here.configured()) throw httpErr(404, "Geen HERE-sleutel");
  let buf; try { buf = await here.trafficTile(z, x, y); } catch (e) { res.writeHead(204, { "cache-control": "no-store" }); return res.end(); }
  res.writeHead(200, { "content-type": "image/png", "content-length": buf.length, "cache-control": "private, max-age=120" }); res.end(buf);
});
on("POST", "/api/driver/position", async (req, res, u) => {
  need(u, "driver"); const b = await jsonBody(req);
  if (![b.lat, b.lng].every(Number.isFinite)) throw httpErr(400, "Ongeldige positie");
  const now = Date.now(), spd = Number.isFinite(+b.speed) && b.speed !== null ? Math.max(0, +b.speed) : null;
  const orderId = b.orderId && store.get("orders", b.orderId) && store.get("orders", b.orderId).chauffeurId === u.driverId ? b.orderId : null;
  db.prepare("INSERT INTO positions(driverId,lat,lng,acc,at,orderId) VALUES(?,?,?,?,?,?) ON CONFLICT(driverId) DO UPDATE SET lat=excluded.lat,lng=excluded.lng,acc=excluded.acc,at=excluded.at,orderId=excluded.orderId")
    .run(u.driverId, b.lat, b.lng, +b.acc || null, now, orderId);
  // Spoor: hoogstens één punt per 20 s; ouder dan 30 dagen wordt opgeruimd.
  const lastPt = db.prepare("SELECT at FROM track WHERE driverId=? ORDER BY at DESC LIMIT 1").get(u.driverId);
  if (!lastPt || now - lastPt.at >= 20000) db.prepare("INSERT INTO track(driverId,at,lat,lng,speed,orderId) VALUES(?,?,?,?,?,?)").run(u.driverId, now, b.lat, b.lng, spd, orderId);
  if (Math.random() < 0.01) db.prepare("DELETE FROM track WHERE at<?").run(now - 30 * 864e5);
  emitOffice({ type: "pos", pos: { driverId: u.driverId, lat: b.lat, lng: b.lng, acc: +b.acc || null, at: now, orderId, speed: spd } });
  send(res, 200, { ok: true });
});

on("GET", "/api/track/:driverId", (req, res, u, p) => {
  need(u, "office");
  const day = new URL(req.url, "http://x").searchParams.get("day") || todayLocal();
  const from = new Date(day + "T00:00:00").getTime() - 3 * 3600e3, to = from + 30 * 3600e3;
  const pts = db.prepare("SELECT at,lat,lng,speed FROM track WHERE driverId=? AND at BETWEEN ? AND ? ORDER BY at").all(p.driverId, from, to).filter(x => new Intl.DateTimeFormat("sv-SE", { timeZone: TZ }).format(new Date(x.at)) === day);
  send(res, 200, pts);
});

// --- chauffeur ---
on("GET", "/api/driver/me", (req, res, u) => {
  need(u, "driver"); const d = store.get("drivers", u.driverId) || {}; const b = bedrijf();
  send(res, 200, { user: { name: u.name, email: u.email }, driver: { id: u.driverId, naam: d.naam || u.name, tel: d.tel || "" }, bedrijf: { naam: b.naam || "Ghotra Transport", tel: b.tel || "" }, afwezig: absOn(u.driverId, todayLocal()), push: { key: push.keys().pub } });
});
on("GET", "/api/driver/orders", (req, res, u) => {
  need(u, "driver");
  send(res, 200, store.all("orders").filter(o => driverVisible(o, u.driverId)).map(driverOrder).sort((a, b) => String(a.laaddatum || "").localeCompare(String(b.laaddatum || ""))));
});
on("POST", "/api/driver/orders/:id/seen", (req, res, u, p) => {
  need(u, "driver"); const o = store.get("orders", p.id); if (!o || o.chauffeurId !== u.driverId) throw httpErr(404, "Rit niet gevonden");
  if (!o.gezien) emit("orders", o.id, store.patch("orders", o.id, { gezien: new Date().toISOString() }), o);
  send(res, 200, { ok: true });
});
on("POST", "/api/driver/orders/:id/status", async (req, res, u, p) => {
  need(u, "driver"); const b = await jsonBody(req);
  const o = store.get("orders", p.id); if (!o || o.chauffeurId !== u.driverId) throw httpErr(404, "Rit niet gevonden");
  const cur = FLOW.indexOf(o.status), next = FLOW.indexOf(b.status);
  if (next < 1 || next > 4) throw httpErr(400, "Deze stap kan niet");
  if (next !== cur + 1 && next !== cur - 1) throw httpErr(409, "De rit staat al op een andere stap. Vernieuw de pagina.");
  const upd = store.patch("orders", o.id, next > cur ? { status: b.status, tijden: { [b.status]: new Date().toISOString() } } : { status: b.status });
  emit("orders", o.id, upd, o);
  send(res, 200, driverOrder(upd));
});
on("POST", "/api/driver/orders/:id/gelost", (req, res, u, p) => {
  need(u, "driver"); const o = store.get("orders", p.id); if (!o || o.chauffeurId !== u.driverId) throw httpErr(404, "Rit niet gevonden");
  if (o.status !== "Lossen") throw httpErr(409, "De rit staat niet op lossen. Vernieuw de pagina.");
  const upd = (o.tijden || {}).Gelost ? o : store.patch("orders", o.id, { tijden: { Gelost: new Date().toISOString() } });
  if (upd !== o) emit("orders", o.id, upd, o);
  send(res, 200, driverOrder(upd));
});
on("POST", "/api/driver/ziek", async (req, res, u) => {
  need(u, "driver"); const b = await jsonBody(req);
  const today = todayLocal();
  if (absOn(u.driverId, today)) throw httpErr(409, "Je bent vandaag al afwezig gemeld");
  const id = uid(), d = store.get("drivers", u.driverId) || {};
  const doc = store.put("absences", id, { chauffeurId: u.driverId, type: "Ziek", van: today, tot: /^\d{4}-\d{2}-\d{2}$/.test(b.tot || "") ? b.tot : "", notitie: ("Gemeld via chauffeursapp. " + String(b.notitie || "")).trim(), gemeld: new Date().toISOString() });
  emit("absences", id, doc, null);
  if (jarvis) jarvis.kick();
  if (phone) phone.alert("ziek", `${d.naam || u.name} meldt zich ziek.`);
  // ziekmelding altijd meteen op de gsm, ook als Atlas aanstaat
  push.notifyRole(["admin", "dispatch"], { title: `🤒 ${d.naam || u.name} meldt zich ziek`, body: jarvis && jarvis.cfg().aan ? "Atlas zoekt meteen een vervanger voor zijn ritten. Je ziet het resultaat op Vandaag." : "Controleer de planning: ritten van vandaag hebben een andere chauffeur nodig.", url: "/dispatch#vandaag" });
  send(res, 200, { ok: true });
});

// --- AURIX (persoonlijke assistent van de eigenaar): alleen-lezen, alleen totalen ---
// Werkt enkel als AURIX_READ_KEY is ingesteld (Vercel: Settings → Environment Variables). Geen namen, adressen, chauffeurs of documenten:
// alleen aantallen en bedragen, zodat AURIX je cijfers kent zonder persoonsgegevens.
const aurixKeyOk = req => {
  const key = process.env.AURIX_READ_KEY || "";
  const got = String(req.headers.authorization || "").replace(/^Bearer\s+/i, "");
  if (key.length < 24 || !got) return false;
  const a = crypto.createHash("sha256").update(key).digest(), b = crypto.createHash("sha256").update(got).digest();
  return crypto.timingSafeEqual(a, b);
};
const aurixFails = new Map();
on("GET", "/api/aurix/summary", (req, res) => {
  const ip = String(req.headers["x-forwarded-for"] || req.socket.remoteAddress || "").split(",")[0].trim();
  const f = aurixFails.get(ip) || { n: 0, at: 0 };
  if (f.n >= 10 && Date.now() - f.at < 15 * 60e3) throw httpErr(429, "Te veel pogingen");
  if (!aurixKeyOk(req)) { aurixFails.set(ip, { n: f.n + 1, at: Date.now() }); throw httpErr(401, "Geen toegang"); }
  aurixFails.delete(ip);
  const today = todayLocal(), month = today.slice(0, 7), year = today.slice(0, 4);
  const prevMonth = (() => { const d = new Date(month + "-15T12:00:00"); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7); })();
  const week = (() => { const d = new Date(today + "T12:00:00"), wd = (d.getDay() + 6) % 7; const a = new Date(d); a.setDate(d.getDate() - wd); const b = new Date(a); b.setDate(a.getDate() + 6); return [a.toISOString().slice(0, 10), b.toISOString().slice(0, 10)]; })();
  const r2 = n => Math.round((+n || 0) * 100) / 100;
  const orders = store.all("orders").filter(o => o.status !== "Geannuleerd");
  const day = o => String(o.laaddatum || "").slice(0, 10);
  const ritten = list => ({ aantal: list.length, waarde: r2(list.reduce((s, o) => s + (+o.prijs || 0), 0)) });
  const perStatus = {}; for (const o of orders) perStatus[o.status || "?"] = (perStatus[o.status || "?"] || 0) + 1;
  const inv = store.all("invoices").filter(i => i.status !== "Concept");
  const omzet = pre => r2(inv.filter(i => String(i.datum || "").startsWith(pre)).reduce((s, i) => s + (+i.subtotaal || 0), 0));
  const open = inv.filter(i => i.status !== "Betaald"), late = open.filter(i => i.vervaldatum && i.vervaldatum < today);
  const som = list => r2(list.reduce((s, i) => s + (+i.totaal || 0), 0));
  const klanten = new Set(orders.filter(o => day(o) >= year + "-01-01").map(o => o.klantId).filter(Boolean));
  const atlas = store.all("jarvis"), kansen = store.all("kansen");
  send(res, 200, {
    datum: today,
    ritten: {
      vandaag: ritten(orders.filter(o => day(o) === today)),
      dezeWeek: ritten(orders.filter(o => day(o) >= week[0] && day(o) <= week[1])),
      dezeMaand: ritten(orders.filter(o => day(o).startsWith(month))),
      vorigeMaand: ritten(orders.filter(o => day(o).startsWith(prevMonth))),
      ditJaar: ritten(orders.filter(o => day(o).startsWith(year))),
      perStatus,
    },
    omzetExclBtw: { dezeMaand: omzet(month), vorigeMaand: omzet(prevMonth), ditJaar: omzet(year) },
    facturen: { open: { aantal: open.length, bedrag: som(open) }, teLaat: { aantal: late.length, bedrag: som(late) }, concepten: store.all("invoices").filter(i => i.status === "Concept").length },
    klantenDitJaar: klanten.size,
    vloot: { chauffeurs: store.all("drivers").filter(d => d.actief !== false).length, voertuigen: store.all("vehicles").length },
    atlas: { openVragen: atlas.filter(j => j.open && !j.klaar).length, kansen: kansen.filter(k => k.status === "nieuw" || !k.status).length },
  });
});

// --- Atlas (automatische piloot) ---
const needJarvis = () => { if (!jarvis) throw httpErr(503, "Atlas is niet geïnstalleerd: upload jarvis.js, pdf.js en ubl.js naast server.js."); };
on("GET", "/api/jarvis", (req, res, u) => {
  need(u, "office"); needJarvis();
  const all = store.all("jarvis").sort((a, b) => b.at.localeCompare(a.at));
  send(res, 200, { config: jarvis.cfg(), voertuigZoek: store.setting("voertuigZoek") || null, vacature: store.setting("vacatureTekst") || null, items: all.slice(0, 300), kansen: store.all("kansen").filter(k => k.soort !== "klant").sort((a, b) => b.at.localeCompare(a.at)).slice(0, 150), status: { mail: mail.configured(), ai: ai.configured(), here: here.configured() } });
});
on("POST", "/api/jarvis/item/:id/offer", async (req, res, u, p) => {
  need(u, "office"); needJarvis(); const b = await jsonBody(req);
  try { send(res, 200, await jarvis.offer(p.id, b, u)); } catch (e) { throw httpErr(e.status || 502, e.message); }
});
on("POST", "/api/jarvis/item/:id/:action", async (req, res, u, p) => {
  need(u, "office"); needJarvis(); if (!["doe", "klaar"].includes(p.action)) throw httpErr(400, "Onbekende actie");
  try { const d = await jarvis.resolve(p.id, p.action, u); if (p.action === "doe" && d.actie && d.actie.type === "retour") taskDone(u, "🔁 Retourvracht gezocht", "Atlas zocht retourvracht. Bekijk de resultaten onder Kansen.", "/dispatch#kansen"); send(res, 200, d); }
  catch (e) { if (p.action === "doe") taskDone(u, "⚠️ Atlas kon het niet uitvoeren", e.message); throw httpErr(e.status || 500, e.message); }
});
on("POST", "/api/jarvis/kansen/zoek", async (req, res, u) => {
  need(u, "office"); needJarvis(); const b = await jsonBody(req);
  const wat = b.soort === "chauffeur" ? "chauffeurs" : b.soort === "voertuig" ? "vrachtwagens" : "vaste opdrachtgevers";
  try { const r = b.soort === "voertuig" ? await jarvis.zoekVoertuigen(b.profiel || null) : b.soort === "partner" ? await jarvis.zoekPartners() : b.soort === "chauffeur" ? await jarvis.zoekChauffeurs() : (() => { throw Object.assign(new Error("Kies wat Atlas moet zoeken"), { status: 400 }); })();
    if (!r.bezig) taskDone(u, r.fout ? `⚠️ Zoeken naar ${wat} mislukt` : `🔎 Atlas is klaar met zoeken naar ${wat}`, r.fout ? "Atlas kon de resultaten niet lezen. Probeer het nog eens." : `${r.gevonden || 0} ${r.gevonden === 1 ? "resultaat" : "resultaten"} gevonden. Bekijk ze onder Kansen.`, "/dispatch#kansen");
    send(res, 200, r); }
  catch (e) { taskDone(u, `⚠️ Zoeken naar ${wat} mislukt`, e.message, "/dispatch#kansen"); throw httpErr(e.status || 502, e.message); }
});
// Kans wissen: weg uit de lijst, en Atlas stelt dit bedrijf niet meer voor.
on("DELETE", "/api/jarvis/kans/:id", (req, res, u, p) => {
  need(u, "office"); const k = store.get("kansen", p.id); if (!k) throw httpErr(404, "Niet gevonden");
  const weg = store.setting("kansenGewist") || []; const n = String((k.soort === "voertuig" ? k.website : k.naam) || "").toLowerCase(); if (n && !weg.includes(n)) store.setting("kansenGewist", [...weg, n].slice(-1000));
  store.del("kansen", p.id); emitOffice({ type: "kansen" }); send(res, 200, { ok: true });
});
on("POST", "/api/jarvis/kans/:id", async (req, res, u, p) => {
  need(u, "office"); const b = await jsonBody(req), k = store.get("kansen", p.id); if (!k) throw httpErr(404, "Niet gevonden");
  const st = ["nieuw", "gecontacteerd", "interessant", "niet interessant"].includes(b.status) ? b.status : k.status;
  const d = store.patch("kansen", p.id, { status: st, notitie: typeof b.notitie === "string" ? b.notitie.slice(0, 500) : k.notitie || "", door: u.name || u.email, gewijzigd: new Date().toISOString() });
  emitOffice({ type: "kansen" }); send(res, 200, d);
});
on("POST", "/api/jarvis/catchup", async (req, res, u) => { need(u, "office"); needJarvis(); try { const r = await jarvis.catchup(); send(res, 200, r); if (r.aantal) setTimeout(() => jarvis.whenIdle().then(() => taskDone(u, "📬 Atlas las je mails", `${r.aantal} ${r.aantal === 1 ? "mail" : "mails"} gelezen en gesorteerd. Kijk op Vandaag wat hij deed.`)), 1000); } catch (e) { throw httpErr(e.status || 502, e.message); } });
on("POST", "/api/jarvis/update", async (req, res, u) => { need(u, "office"); needJarvis(); send(res, 200, { text: await jarvis.update(true) }); });
on("POST", "/api/jarvis/run", async (req, res, u) => { need(u, "office"); needJarvis(); await jarvis.tick("hand"); send(res, 200, { ok: true }); });

// --- pushmeldingen ---
on("GET", "/api/push/key", (req, res, u) => { need(u); send(res, 200, { key: push.keys().pub }); });
on("POST", "/api/push/subscribe", async (req, res, u) => { need(u); const b = await jsonBody(req); try { push.subscribe(u.id, b.endpoint); } catch (e) { throw httpErr(400, e.message); } send(res, 200, { ok: true }); });
on("POST", "/api/push/unsubscribe", async (req, res, u) => { need(u); const b = await jsonBody(req); push.unsubscribe(b.endpoint); send(res, 200, { ok: true }); });
on("GET", "/api/notifications/pending", (req, res, u) => { need(u); send(res, 200, push.pending(u.id)); });
on("POST", "/api/push/test", (req, res, u) => { need(u); push.notify(u.id, { title: "Meldingen werken", body: "Je krijgt voortaan een melding bij nieuwe of gewijzigde ritten.", url: auth.isOffice(u) ? "/dispatch" : "/chauffeur" }); send(res, 200, { ok: true }); });

// ---------- server ----------
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  let u = null;
  try {
    u = auth.userFromReq(req);
    // Bescherming tegen verzoeken vanaf andere websites.
    if (!["GET", "HEAD"].includes(req.method) && url.pathname.startsWith("/api/") && !url.pathname.startsWith("/api/phone/") && req.headers["x-ghotra"] !== "1") throw httpErr(403, "Ongeldig verzoek");
    rememberBase(req);
    for (const r of routes) {
      if (r.method !== req.method && !(req.method === "HEAD" && r.method === "GET")) continue;
      const m = r.re.exec(url.pathname); if (!m) continue;
      const params = {}; for (const [k, v] of Object.entries(m.groups || {})) params[k] = decodeURIComponent(v);
      return await r.handler(req, res, u, params);
    }
    if (req.method === "GET" && /^\/(assets\/[\w.\-\/]+|manifest-(dispatch|chauffeur)\.webmanifest|icon\.svg|favicon\.ico)$/.test(url.pathname)) return serveFile(res, url.pathname.slice(1));
    throw httpErr(404, "Niet gevonden");
  } catch (e) {
    if (!e.status) console.error(req.method, url.pathname, e);
    if (res.headersSent) { try { res.end(); } catch {} return; }
    if (!url.pathname.startsWith("/api/") && e.status === 404) { res.writeHead(404, { "content-type": "text/plain; charset=utf-8" }); return res.end("Pagina niet gevonden"); }
    send(res, e.status || 500, { error: e.status ? e.message : "Er ging iets mis op de server", code: e.code || null });
  }
});
server.requestTimeout = 180000;
// ---------- nieuwe mail opvolgen: elke minuut, met melding naar kantoor ----------
const MAIL_POLL = Math.max(30, +process.env.MAIL_POLL_SECONDS || 60) * 1000;
let mailTimer = null, mailBusy = false;
async function pollMail() {
  if (mailBusy || !mail.configured()) return schedule(MAIL_POLL);
  mailBusy = true;
  try {
    const st = store.setting("mailPoll") || {};
    const same = st.user === mail.config().user;
    const r = await mail.newSince(same ? st.last || 0 : 0);
    const reset = same && st.validity && r.validity && st.validity !== r.validity;
    store.setting("mailPoll", { user: mail.config().user, last: r.last, validity: r.validity });
    const me = mail.config().user.toLowerCase();
    const fresh = reset ? [] : r.items.filter(m => m.from !== me);
    if (!reset && r.items.length && jarvis) jarvis.onNewMail(r.items); // ook mails die je naar jezelf stuurt (bv. doorgestuurde orders)
    if (fresh.length) {
      emitOffice({ type: "mail", items: fresh.map(m => ({ ...m, box: "inbox" })) });
      const m = fresh[0];
      officePush(fresh.length === 1
        ? { title: "Nieuwe mail van " + (m.fromName || m.from), body: (m.hasAtt ? "📎 " : "") + (m.subject || "(geen onderwerp)"), url: "/dispatch#mail" }
        : { title: fresh.length + " nieuwe mails", body: fresh.slice(0, 3).map(x => (x.fromName || x.from) + ": " + (x.subject || "")).join("\n"), url: "/dispatch#mail" });
    }
    schedule(MAIL_POLL);
  } catch (e) { console.error("Mail opvolgen:", e.message); schedule(5 * 60 * 1000); }
  finally { mailBusy = false; }
}
function schedule(ms) { clearTimeout(mailTimer); mailTimer = setTimeout(pollMail, ms); }
schedule(15000);

let phone = null;
try { if (createPhone) phone = createPhone({ store, ai, TZ, publicBase }); } catch (e) { console.error("Telefoon kon niet starten:", e.message); }
// Welk soort probleem is een vraag van Atlas? (bepaalt of Atlas je belt)
function phoneAlert(key, tekst) {
  if (!phone) return;
  const soort = /^mail-/.test(key) && /^🔴/.test(tekst) ? "dringend" : /^ziek-/.test(key) ? "ziek" : /^plan-/.test(key) && /niemand is vrij|geen andere chauffeur/i.test(tekst) ? "geenChauffeur" : /^waak-start-/.test(key) ? "nietVertrokken" : /^inv-/.test(key) && /^⚠️/.test(tekst) ? "cmrProbleem" : "";
  if (soort) phone.alert(soort, tekst);
}
let jarvis = null;
try { if (createJarvis && pdf && ubl) jarvis = createJarvis({ phoneAlert, store, push, mail, ai, here, db, emit, emitOffice, notifyOrderChange, createConcept, saveFile, readFile, absOn, todayLocal, fdate, fdt, eurS, ogm, lineText, calcTotals, bedrijf, uid, pdf, ubl, TZ, officeOnline }); } catch (e) { console.error("Atlas kon niet starten:", e.message); }
if (phone) phone.setup({
  tools: user => aiTools().concat(jarvis ? jarvis.tools(user) : []),
  who: () => { const a = db.prepare("SELECT name,email FROM users WHERE role='admin' AND active=1 ORDER BY created LIMIT 1").get() || {}; return { name: (a.name || "zaakvoerder") + " (telefoon)", email: a.email || "telefoon" }; },
  onLog: (t, fout) => { if (jarvis && jarvis.note) jarvis.note(t, fout); },
});

server.listen(PORT, () => console.log(`Ghotra draait op poort ${PORT} · gegevens in ${store.DATA_DIR}`));
