// Shared by the Pages Functions in functions/api (kept outside functions/ so it isn't a route).

import { sameName, validKey } from "../src/intervals";
import { loadAthlete, shardOf, type Athlete, type IndexRider, type Site } from "../src/data";
import { isRid, makeIds, type Ids, type IdMap } from "../src/ids";

export interface D1Result<T> { results: T[] }
export interface D1Stmt { bind(...v: unknown[]): D1Stmt; run(): Promise<{ meta?: { changes?: number } }>; all<T>(): Promise<D1Result<T>>; first<T>(): Promise<T | null> }
export interface D1 { prepare(sql: string): D1Stmt; batch(s: D1Stmt[]): Promise<unknown> }
export interface Env { DB?: D1; ASSETS: { fetch(req: Request | string): Promise<Response> }; TURNSTILE_SITEKEY?: string; TURNSTILE_SECRET?: string; TOKEN_SECRET?: string }
export interface Ctx { request: Request; env: Env }

// Fallback DDL when migrations (web/migrations/) have not been applied yet; owner.approved is added in ownerApproved().
// Run at most once per Worker isolate per DB instance.
const SCHEMA = [
  `CREATE TABLE IF NOT EXISTS owner (rider_id TEXT PRIMARY KEY, athlete_id TEXT NOT NULL, show_power INTEGER NOT NULL DEFAULT 0, saved_at TEXT NOT NULL)`,
  `CREATE TABLE IF NOT EXISTS power (rider_id TEXT NOT NULL, race_key TEXT NOT NULL, np INTEGER NOT NULL, ap INTEGER NOT NULL,
    athlete_id TEXT NOT NULL, saved_at TEXT NOT NULL, PRIMARY KEY (rider_id, race_key))`,
  `CREATE TABLE IF NOT EXISTS ride (rider_id TEXT NOT NULL, race_key TEXT NOT NULL, speed REAL, km REAL, secs INTEGER, pts TEXT NOT NULL,
    athlete_id TEXT NOT NULL, saved_at TEXT NOT NULL, PRIMARY KEY (rider_id, race_key))`,
  // hits: calls that reach intervals.icu, per visitor IP and hour ("*" = everyone), for rate limiting.
  `CREATE TABLE IF NOT EXISTS hits (ip TEXT NOT NULL, hour INTEGER NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (ip, hour))`,
  // meta: the random secret that signs save tokens when TOKEN_SECRET env secret is not set.
  `CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)`,
];

const initialized = new WeakSet<D1>();

// Only requests that reach intervals.icu (checking a key) count. A person saving uses one;
// the tracks that follow use the signed token instead, so they never reach intervals.icu.
const PER_IP_HOUR = 10, ALL_HOUR = 200;

export const thisHour = () => Math.floor(Date.now() / 3_600_000);
/** An IPv6 address by its /64 (one subscriber's LAN or one phone), since the host bits are free to
 *  rotate; anything with a "." (IPv4, IPv4-mapped) or not a plain IPv6 address stays as it is. */
function net64(ip: string): string {
  if (!ip.includes(":") || ip.includes(".")) return ip;
  const [head, tail, extra] = ip.toLowerCase().split("::");
  if (extra !== undefined) return ip;
  const left = head ? head.split(":") : [], right = tail ? tail.split(":") : [];
  const fill = 8 - left.length - right.length; // "::" stands for at least one group
  if (tail !== undefined && fill < 1) return ip;
  const groups = tail === undefined ? left : [...left, ...Array(fill).fill("0"), ...right];
  if (groups.length !== 8 || !groups.every((g) => /^[0-9a-f]{1,4}$/.test(g))) return ip;
  if (groups.slice(0, 5).every((g) => parseInt(g, 16) === 0) && parseInt(groups[5], 16) === 0xffff) return ip; // IPv4-mapped
  return groups.slice(0, 4).map((g) => parseInt(g, 16).toString(16)).join(":") + "::/64";
}

/** The visitor's IP (IPv6 by its /64), under a prefix so each limit counts on its own ("" for the key checks). */
export const visitor = (ctx: Ctx, prefix = "") => prefix + net64(ctx.request.headers.get("cf-connecting-ip") || "unknown");

/** Count one more hit for `who` this hour in the hits table, and return the new count. */
export async function hit(db: D1, who: string, hour = thisHour()): Promise<number> {
  const r = await db.prepare(`INSERT INTO hits (ip, hour, n) VALUES (?, ?, 1)
    ON CONFLICT (ip, hour) DO UPDATE SET n = n + 1 RETURNING n`).bind(who, hour).first<{ n: number }>();
  return r?.n ?? 0;
}

/** Refuse (429) when this visitor has checked too many keys this hour, or the global quota is already full.
 *  Does NOT increment the global "*" counter yet, so invalid keys cannot DoS legitimate users. */
export async function limitedIp(ctx: Ctx): Promise<Response | null> {
  const db = ctx.env.DB!;
  const hour = thisHour();
  const check = () => Promise.all([
    hit(db, visitor(ctx), hour),
    db.prepare("SELECT n FROM hits WHERE ip = '*' AND hour = ?").bind(hour).first<{ n: number }>().then((r) => r?.n ?? 0),
  ]);
  let mine: number, all: number;
  try {
    [mine, all] = await check();
  } catch {
    await tables(db, ctx);
    [mine, all] = await check();
  }
  if (mine > PER_IP_HOUR || all >= ALL_HOUR) return json({ error: "For mange forsøk. Prøv igjen om en time." }, 429);
  return null;
}

/** Increment the global hourly counter after a request's key has been validated against intervals.icu. */
export async function bumpGlobal(ctx: Ctx): Promise<Response | null> {
  const db = ctx.env.DB!;
  const hour = thisHour();
  const all = await hit(db, "*", hour);
  if (hour % 6 === 0) await db.prepare("DELETE FROM hits WHERE hour < ?").bind(hour - 24).run();
  if (all > ALL_HOUR) return json({ error: "For mange forsøk. Prøv igjen om en time." }, 429);
  return null;
}

async function secret(db: D1, envSecret?: string): Promise<CryptoKey> {
  let raw = envSecret?.trim();
  if (!raw) {
    let row = await db.prepare("SELECT v FROM meta WHERE k = 'token_secret'").first<{ v: string }>();
    if (!row) {
      const v = [...crypto.getRandomValues(new Uint8Array(32))].map((b) => b.toString(16).padStart(2, "0")).join("");
      await db.prepare("INSERT OR IGNORE INTO meta (k, v) VALUES ('token_secret', ?)").bind(v).run();
      row = await db.prepare("SELECT v FROM meta WHERE k = 'token_secret'").first<{ v: string }>();
    }
    raw = row!.v;
  }
  return crypto.subtle.importKey("raw", new TextEncoder().encode(raw), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
}

/** Bytes as base64url without padding. */
export const b64 = (b: ArrayBuffer | Uint8Array) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unb64 = (s: string) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

/** A short-lived token saying "this intervals.icu account may save for this rider", so the
 *  tracks after a save don't need the API key or another call to intervals.icu. */
export async function signToken(db: D1, rider: string, athlete: string, minutes = 30, envSecret?: string): Promise<string> {
  const body = new TextEncoder().encode(JSON.stringify({ r: rider, a: athlete, e: Date.now() + minutes * 60_000 }));
  return `${b64(body)}.${b64(await crypto.subtle.sign("HMAC", await secret(db, envSecret), body))}`;
}

export async function readToken(db: D1, token: unknown, rider: string, envSecret?: string): Promise<string | null> {
  if (typeof token !== "string" || token.length > 600) return null;
  const [p, sig] = token.split(".");
  if (!p || !sig) return null;
  try {
    const body = unb64(p);
    if (!await crypto.subtle.verify("HMAC", await secret(db, envSecret), unb64(sig), body)) return null;
    const t = JSON.parse(new TextDecoder().decode(body)) as { r: string; a: string; e: number };
    return t.r === rider && t.e > Date.now() ? t.a : null;
  } catch { return null; }
}

export async function tables(db: D1, ctx: Ctx) {
  if (initialized.has(db)) return;
  await db.batch(SCHEMA.map((q) => db.prepare(q)));
  await ownerApproved(db);
  await toOurIds(db, ctx);
  initialized.add(db);
}

/** Fallback for migrations/0002_owner_approved.sql: add owner.approved, and approve the owners that exist
 *  at that moment, only if this instance is the one that adds the column. One batch is one transaction, so
 *  if another instance added it first, the ALTER fails and the UPDATE is rolled back with it. */
async function ownerApproved(db: D1) {
  const cols = await db.prepare("PRAGMA table_info(owner)").all<{ name: string }>();
  if (cols.results.some((c) => c.name === "approved")) return;
  try {
    await db.batch([db.prepare("ALTER TABLE owner ADD COLUMN approved INTEGER NOT NULL DEFAULT 0"), db.prepare("UPDATE owner SET approved = 1")]);
  } catch (e) {
    if (!/duplicate column/i.test(String(e))) throw e;
  }
}

/** A file from the site's own static data. */
export async function staticJSON<T>(ctx: Ctx, path: string): Promise<T | null> {
  try {
    const r = await ctx.env.ASSETS.fetch(new URL(`/data/${path}`, ctx.request.url).toString());
    return r.ok ? await r.json() as T : null;
  } catch { return null; }
}

export async function siteIds(ctx: Ctx): Promise<Ids> { return makeIds((await staticJSON<IdMap>(ctx, "ids.json")) || {}); }

/** The data files' key for our rider id (a TurrittID until rivals.py moves to our ids), or null. */
export async function dataKey(ctx: Ctx, rid: string, index: IndexRider[]): Promise<string | null> {
  const keys = new Set(index.map((r) => r.id));
  return (await siteIds(ctx)).toKey(rid, (k) => keys.has(k));
}

/** One-time move of rows saved under TurrittIDs to our rider ids (data/aliases.json). Nothing is deleted:
 *  a row whose TurrittID has no id of ours yet stays as it is and is moved on a later call. */
async function toOurIds(db: D1, ctx: Ctx) {
  const done = await db.prepare("SELECT v FROM meta WHERE k = 'rider_ids'").first<{ v: string }>();
  if (done?.v === "ours") return;
  const old = await db.prepare(`SELECT rider_id FROM owner WHERE rider_id NOT LIKE 'r%' UNION SELECT rider_id FROM power WHERE rider_id NOT LIKE 'r%'
    UNION SELECT rider_id FROM ride WHERE rider_id NOT LIKE 'r%'`).all<{ rider_id: string }>();
  const m = await siteIds(ctx);
  const moves = old.results.map((r) => [r.rider_id, m.toRid(r.rider_id)] as const).filter((x): x is readonly [string, string] => !!x[1]);
  // OR IGNORE: if a row already exists under our id (saved after the switch), that newer row wins and the old one is left as it was.
  if (moves.length) await db.batch(moves.flatMap(([from, to]) => ["owner", "power", "ride"].map((t) =>
    db.prepare(`UPDATE OR IGNORE ${t} SET rider_id = ? WHERE rider_id = ?`).bind(to, from))));
  if (moves.length === old.results.length) await db.prepare("INSERT OR REPLACE INTO meta (k, v) VALUES ('rider_ids', 'ours')").run();
}

export const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });

/** Our rider id, e.g. "r17179" (see src/ids.ts). */
export const riderOk = (id: unknown): id is string => isRid(id);
/** Our rider id from a request: ours as is, or an old TurrittID mapped to ours. A page loaded before the
    switch to our ids still sends TurrittIDs until it is reloaded, and should keep working. Null when unknown. */
export async function riderFrom(ctx: Ctx, id: unknown): Promise<string | null> {
  if (riderOk(id)) return id;
  if (typeof id !== "string" || !/^\d{1,9}$/.test(id)) return null;
  return (await siteIds(ctx)).toRid(id);
}
/** The bot check (Cloudflare Turnstile) in front of a write: null when the request carries a token Cloudflare
 *  accepts, else a 403 with the site key, which the page uses to run the check and send again (src/turnstile.ts).
 *  Off, so always null, until both TURNSTILE_SITEKEY and TURNSTILE_SECRET are set on the Pages project. */
export async function botCheck(ctx: Ctx): Promise<Response | null> {
  const { TURNSTILE_SITEKEY: sitekey, TURNSTILE_SECRET: secret } = ctx.env;
  if (!sitekey || !secret) return null;
  const token = ctx.request.headers.get("x-turnstile-token") || "";
  if (token && token.length <= 2048) {
    const ok = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ secret, response: token, remoteip: ctx.request.headers.get("cf-connecting-ip") || undefined }),
    }).then((r) => r.json() as Promise<{ success?: boolean }>).then((v) => v.success === true).catch(() => false);
    if (ok) return null;
  }
  return json({ error: "Fikk ikke bekreftet at du er et menneske. Prøv igjen.", turnstile: sitekey }, 403);
}
export const NO_DB = () => json({ error: "Lagring er ikke satt opp på denne siden ennå." }, 503);
export const BAD_KEY = () => json({ error: "Det ser ikke ut som en API-nøkkel fra intervals.icu." }, 400);

/** The site sends JSON with a JSON content type. Requiring it means another site can't make a
 *  visitor's browser post here with a plain form (that would need a CORS preflight, which is refused). */
export const isJSON = (r: Request) => (r.headers.get("content-type") || "").toLowerCase().startsWith("application/json");

/** Parse a JSON body with a rider id and (unless noKey) a valid API key, or null. */
export async function body<T>(ctx: Ctx, maxBytes: number, noKey = false): Promise<(T & { key: string; rider: string }) | null> {
  if (!isJSON(ctx.request)) return null;
  const text = await ctx.request.text();
  if (text.length > maxBytes) return null;
  let b: T & { key?: unknown; rider?: unknown };
  try { b = JSON.parse(text); } catch { return null; }
  const key = typeof b.key === "string" ? b.key.trim() : "";
  const rider = await riderFrom(ctx, b.rider);
  return (noKey || validKey(key)) && rider ? { ...b, key, rider } : null;
}

/** The intervals.icu account behind a key, or an error response. */
export async function account(key: string): Promise<{ id: string; name: string } | Response> {
  let r: Response;
  try {
    r = await fetch("https://intervals.icu/api/v1/athlete/0", { headers: { Authorization: "Basic " + btoa("API_KEY:" + key) } });
  } catch { return json({ error: "Fikk ikke kontakt med intervals.icu. Prøv igjen." }, 502); }
  if (r.status === 401 || r.status === 403) return json({ error: "intervals.icu godtok ikke nøkkelen." }, 400);
  if (!r.ok) return json({ error: "Fikk ikke kontakt med intervals.icu. Prøv igjen." }, 502);
  const me = await r.json() as { id?: unknown; name?: unknown };
  return { id: String(me.id || ""), name: String(me.name || "") };
}

export interface ActivitySummary { type?: string; start_date_local?: string; distance?: number; average_speed?: number; icu_average_watts?: number; icu_weighted_avg_watts?: number }

/** The account's rides between two dates: whole-file summaries, used to sanity-check submitted numbers. */
export async function activities(key: string, oldest: string, newest: string): Promise<ActivitySummary[] | null> {
  try {
    const r = await fetch(`https://intervals.icu/api/v1/athlete/0/activities?oldest=${oldest}&newest=${newest}`, { headers: { Authorization: "Basic " + btoa("API_KEY:" + key) } });
    return r.ok ? await r.json() as ActivitySummary[] : null;
  } catch { return null; }
}

/** A rider's results from the site's own static data files, by our rider id. The shard is worked out from
 *  the data key (shardOf), so the 2.7 MB search index is never read; each file is fetched once per call. */
export async function athleteFor(ctx: Ctx, rid: string): Promise<Athlete | null> {
  const files = new Map<string, Promise<unknown>>();
  const get = <T,>(path: string): Promise<T> => {
    if (!files.has(path)) files.set(path, staticJSON(ctx, path).then((v) => { if (v == null) throw new Error(`${path} not found`); return v; }));
    return files.get(path) as Promise<T>;
  };
  try {
    const [site, map] = await Promise.all([get<Site>("site.json"), get<IdMap>("ids.json").catch(() => ({} as IdMap))]);
    // The same order as Ids.toKey: our id if the data is keyed by it, else the TurrittID it maps to.
    for (const key of [rid, map[rid]]) {
      if (!key) continue;
      const shard = shardOf(key);
      const inData = site.profiles.includes(key) || key in await get<Record<string, unknown>>(`riders/shard-${shard}.json`).catch(() => ({}));
      if (inData) return await loadAthlete(key, site, [{ id: key, name: "", club: "", races: 0, shard }], get);
    }
    return null;
  } catch { return null; }
}

/** The account is this rider if the names match (the same rule as the browser's). */
export const isRider = (me: { name: string }, a: Athlete) => !!me.name && sameName(me.name, a.name);

