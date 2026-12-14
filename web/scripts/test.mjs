// pnpm test: the site's own logic, loaded through Vite (ssrLoadModule) so the TypeScript runs as is.
// Small fixtures in scripts/fixtures keep it independent of the weekly data commits; the one check on
// live data (the shard formula against data/riders/index.json) is an invariant every data commit must keep.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { createServer } from "vite";

const fixture = (name) => JSON.parse(readFileSync(new URL(`fixtures/${name}`, import.meta.url), "utf8"));
const server = await createServer({ root: new URL("..", import.meta.url).pathname, server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const load = (path) => server.ssrLoadModule(path);
const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test("loadAthlete: DNF and invalid places drop out, in both profile formats", async () => {
  const { loadAthlete } = await load("/src/data.ts");
  const rider = fixture("rider.json");
  const id = rider.id;
  const athlete = (results, full = false) => loadAthlete(id, { profiles: full ? [id] : [] }, [{ id, shard: "45" }], async (path) => {
    if (path === "videos.json") return {};
    const profile = { ...rider, results };
    return full ? profile : { [id]: profile };
  });
  const dnf = rider.results.find((r) => r.time === "DNF");
  const a = await athlete(rider.results);
  assert.equal(a.results.length, rider.results.length - 1);
  assert.ok(!a.results.some((r) => r.race === "Prøverunden" && r.year === 2019));
  assert.equal(Math.min(...a.results.map((r) => r.place)), 1);
  assert.deepEqual(a.results.map((r) => r.date), [...a.results.map((r) => r.date)].sort());
  for (const full of [false, true]) {
    for (const place of [null, undefined, "", 0, -1, "invalid", Infinity, 97]) {
      assert.equal((await athlete([{ ...dnf, time: "01:40:00", overall_place: place, place, top: 0, top_pct: 0 }], full)).results.length, 0, `place ${place}`);
    }
    // A DNF has no placing, even with a numeric place and top.
    assert.equal((await athlete([{ ...dnf, place: 1, overall_place: 1, top: 1 }], full)).results.length, 0);
    // A missing overall place still allows a valid class placing.
    const valid = await athlete([{ ...dnf, time: "01:40:00", place: 2, top_pct: 2 / 96 * 100 }], full);
    assert.equal(valid.results[0].place, 2);
    assert.ok(valid.results[0].beaten < 100);
  }
});

test("headToHead: wins, losses, ties and DNF from the shared result lists", async () => {
  const races = fixture("races.json");
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (url) => (String(url) === "data/races.json" ? new Response(JSON.stringify(races)) : new Response("", { status: 404 }));
  try {
    const { headToHead } = await load("/src/data.ts");
    const o = await headToHead("A", { id: "B", name: "Berit B", club: "", races: 5, shard: null, sex: "K" });
    assert.deepEqual(o.ms.map((m) => [m.race, m.res]), [
      ["Første prøve", "w"], ["Andre prøve", "d"], ["Tredje prøve", "l"], ["Fjerde prøve", "d"], ["Femte prøve", "w"],
    ]); // by date; a race without B is left out; the year is dropped from the name
    const [win, tie, lost, bothDnf, theyDnf] = o.ms;
    assert.deepEqual([win.gs, win.gp, win.pl], [-100, -2.7, -2]); // 100 s and one rider (C) between them
    assert.deepEqual([tie.gs, tie.gp, tie.pl], [0, 0, null]);
    assert.deepEqual([lost.gs, lost.gp, lost.pl, lost.same], [null, null, null, false]); // A DNF, other class
    assert.deepEqual([bothDnf.gs, theyDnf.gs], [null, null]);
    assert.deepEqual([o.w, o.l, o.med, o.sex], [2, 1, -1.35, "K"]); // ties count as neither; median of the gaps with times
  } finally { globalThis.fetch = realFetch; }
});

test("sameName: the ownership gate", async () => {
  const { sameName } = await load("/src/intervals.ts");
  for (const [a, b] of [
    ["Peder Solland", "peder solland"], ["Thomas Nærland", "Thomas Naerland"], ["Søren Øst", "Soren Ost"],
    ["Anne-Lise Berg", "Anne Lise Berg"], ["Peder Solland", "Peder Holterman Solland"], ["José Núñez", "Jose Nunez"],
    ["Pedår Holterman Solland", "Peder Holterman Solland"], // different first names, shared middle name
  ]) assert.ok(sameName(a, b), `${a} = ${b}`);
  for (const [a, b] of [
    ["Pedår Solland", "Peder Solland"], // spelling variants of a first name don't match
    ["Peder Solland", "Petter Solland"], ["Peder Solland", "Peder Sollan"], ["Solland", "Peder Solland"],
    ["Peder Solland", ""], ["", ""], ["Solland Peder", "Peder Solland"], ["Kari Holm Berg", "Ola Holm Hansen"],
  ]) assert.ok(!sameName(a, b), `${a} != ${b}`);
});

test("checkPower and checkKm: the bands around intervals.icu's whole-ride numbers", async () => {
  const { checkPower, checkKm } = await load("/server/checks.ts");
  const acts = [{ icu_weighted_avg_watts: 200, icu_average_watts: 200, distance: 10_000 }];
  const p = (np, ap) => checkPower({ race_key: "k", np, ap }, acts);
  assert.deepEqual(p(230, 220), { race_key: "k", np: 230, ap: 220 });
  assert.ok(p(170, 170) && p(300, 300)); // NP 0.85-1.5 x, avg 0.85-1.7 x
  assert.equal(p(169, 169), null);
  assert.equal(p(301, 296), null);
  assert.equal(p(250, 169), null);
  assert.equal(p(250, 256), null); // avg more than 5 W over NP
  assert.ok(p(250, 255));
  assert.equal(p(230.5, 220), null); // whole watts only
  assert.equal(p("230", 220), null);
  assert.equal(p(230, undefined), null);
  assert.equal(checkPower({ race_key: "k", np: 230, ap: 220 }, [{ icu_average_watts: 200 }]), null); // nothing to compare with
  assert.equal(checkPower({ race_key: "k", np: 230, ap: 220 }, []), null);
  const km = (v) => checkKm({ race_key: "k", km: v }, acts);
  assert.equal(km(10), 10);
  assert.equal(km(10.2), 10.2); // up to 2 % over the file's distance
  assert.equal(km(10.3), null);
  assert.equal(km(0), null);
  assert.equal(km(-5), null);
  assert.equal(km(Number.NaN), null);
});

test("signToken and readToken: round trip, tampering, expiry", async () => {
  const { signToken, readToken, b64 } = await load("/server/lib.ts");
  const meta = new Map();
  const db = { prepare: (sql) => { let args = []; const s = {
    bind: (...v) => { args = v; return s; },
    first: async () => (sql.startsWith("SELECT v FROM meta") && meta.has("token_secret") ? { v: meta.get("token_secret") } : null),
    run: async () => { if (sql.startsWith("INSERT OR IGNORE INTO meta") && !meta.has("token_secret")) meta.set("token_secret", args[0]); return {}; },
  }; return s; } };
  for (const secret of ["env-secret", undefined]) { // TOKEN_SECRET, or the random one kept in D1
    const t = await signToken(db, "r17179", "i42", 30, secret);
    assert.equal(await readToken(db, t, "r17179", secret), "i42");
    assert.equal(await readToken(db, t, "r1", secret), null); // another rider
    const [body, sig] = t.split(".");
    const forged = b64(new TextEncoder().encode(JSON.stringify({ r: "r17179", a: "i666", e: Date.now() + 60_000 })));
    assert.equal(await readToken(db, `${forged}.${sig}`, "r17179", secret), null);
    assert.equal(await readToken(db, `${body}.${sig.slice(0, -2)}${sig.endsWith("AA") ? "BB" : "AA"}`, "r17179", secret), null);
    assert.equal(await readToken(db, body, "r17179", secret), null);
    assert.equal(await readToken(db, await signToken(db, "r17179", "i42", -1, secret), "r17179", secret), null); // expired
    for (const bad of [undefined, null, 42, "", ".", "x".repeat(601)]) assert.equal(await readToken(db, bad, "r17179", secret), null);
  }
  assert.ok(meta.has("token_secret"));
  const t = await signToken(db, "r17179", "i42", 30, "env-secret");
  assert.equal(await readToken(db, t, "r17179", "other-secret"), null);
  assert.equal(await readToken(db, t, "r17179", undefined), null);
});

test("shardOf: the shard from the data key, as rivals.py writes them", async () => {
  const { shardOf } = await load("/src/data.ts");
  // Expected values from rivals.py shard(); the last is past 2^53, where a plain Number would round.
  for (const [key, shard] of [["1069", "45"], ["29229", "45"], ["r2251", "11"], ["eq81051", "27"], ["64", "00"], ["5", "05"], ["", "00"], ["99999999999999999999", "63"]]) {
    assert.equal(shardOf(key), shard, key);
  }
  // Every rider the site has: the server finds shards without reading this index.
  const index = JSON.parse(readFileSync(new URL("../../data/riders/index.json", import.meta.url), "utf8"));
  const off = index.filter((r) => r.shard !== shardOf(r.id));
  assert.equal(off.length, 0, `shardOf disagrees with data/riders/index.json for ${off.slice(0, 5).map((r) => r.id).join(", ")}`);
});

test("athleteFor: our id to the data key and shard, without the riders index", async () => {
  const { athleteFor } = await load("/server/lib.ts");
  const rider = fixture("rider.json");
  const files = { "/data/site.json": { default_rider: "1", profiles: [] }, "/data/ids.json": { r2251: rider.id }, "/data/riders/shard-45.json": { [rider.id]: rider } };
  const asked = [];
  const ctx = { request: new Request("https://example.test/api/power"), env: { ASSETS: { fetch: async (url) => {
    const path = new URL(url).pathname;
    asked.push(path);
    return path in files ? new Response(JSON.stringify(files[path])) : new Response("", { status: 404 });
  } } } };
  const a = await athleteFor(ctx, "r2251");
  assert.equal(a?.name, rider.name);
  assert.equal(a.results.length, 2);
  assert.ok(!asked.includes("/data/riders/index.json"));
  assert.equal(asked.filter((p) => p === "/data/riders/shard-45.json").length, 1); // fetched once
  assert.equal(await athleteFor(ctx, "r9"), null);
});

// A D1-shaped wrapper around node:sqlite, enough for the Pages Functions: bind, first, all, run, and batch as one transaction.
const d1 = (sqlite) => {
  const stmt = (sql, args = []) => ({
    bind: (...v) => stmt(sql, v),
    first: async () => sqlite.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
    run: async () => ({ meta: { changes: Number(sqlite.prepare(sql).run(...args).changes) } }),
    exec: () => sqlite.prepare(sql).run(...args),
  });
  return { prepare: (sql) => stmt(sql), batch: async (list) => {
    sqlite.exec("BEGIN");
    try { const out = list.map((s) => s.exec()); sqlite.exec("COMMIT"); return out; } catch (e) { sqlite.exec("ROLLBACK"); throw e; }
  } };
};
const migration = (name) => readFileSync(new URL(`../migrations/${name}`, import.meta.url), "utf8");
// The fixture rider as the server sees it: our id r2251, data key 1069 in shard 45.
const siteFiles = () => {
  const rider = fixture("rider.json");
  return { "/data/site.json": { default_rider: "1", profiles: [] }, "/data/ids.json": { r2251: rider.id }, "/data/riders/shard-45.json": { [rider.id]: rider } };
};
const assets = (files) => ({ fetch: async (url) => {
  const path = new URL(url).pathname;
  return path in files ? new Response(JSON.stringify(files[path])) : new Response("", { status: 404 });
} });
const approvedOf = (sqlite) => Object.fromEntries(sqlite.prepare("SELECT rider_id, approved FROM owner ORDER BY rider_id").all().map((r) => [r.rider_id, r.approved]));

test("tables: adds owner.approved once, approving only the owners there at that moment", async () => {
  const { tables } = await load("/server/lib.ts");
  const ctx = { request: new Request("https://example.test/api/power"), env: { ASSETS: assets(siteFiles()) } };
  const ownerRow = (sqlite, rid) => sqlite.prepare("INSERT INTO owner (rider_id, athlete_id, show_power, saved_at) VALUES (?, 'i1', 0, '2026-01-01')").run(rid);
  // A database from before the column: the lazy path adds it and approves the owner already there.
  const old = new DatabaseSync(":memory:");
  old.exec(migration("0001_init.sql"));
  ownerRow(old, "r1");
  await tables(d1(old), ctx);
  assert.deepEqual(approvedOf(old), { r1: 1 });
  ownerRow(old, "r2"); // a claim after the column exists starts pending
  await tables(d1(old), ctx); // another isolate: the column is there, so nothing is approved again
  assert.deepEqual(approvedOf(old), { r1: 1, r2: 0 });
  // An isolate that saw no column, but another added it first: its ALTER fails and its UPDATE is rolled back with it.
  const stale = d1(old);
  const prepare = stale.prepare;
  stale.prepare = (sql) => (sql.startsWith("PRAGMA table_info") ? { all: async () => ({ results: [] }) } : prepare(sql));
  await tables(stale, ctx);
  assert.deepEqual(approvedOf(old), { r1: 1, r2: 0 });
  // The migration does the same, and the lazy path then leaves it alone.
  const migrated = new DatabaseSync(":memory:");
  migrated.exec(migration("0001_init.sql"));
  ownerRow(migrated, "r1");
  migrated.exec(migration("0002_owner_approved.sql"));
  ownerRow(migrated, "r2");
  await tables(d1(migrated), ctx);
  assert.deepEqual(approvedOf(migrated), { r1: 1, r2: 0 });
});

test("power and clip: a new owner's numbers stay hidden from others until approved", async () => {
  const power = await load("/functions/api/power.ts");
  const clip = await load("/functions/api/clip.ts");
  const sqlite = new DatabaseSync(":memory:"); // empty: the lazy path creates everything
  const env = { DB: d1(sqlite), ASSETS: assets(siteFiles()) };
  const race = "2023-05-01|Testrittet"; // the year is dropped from the race name
  let athlete = { id: "i42", name: "Ola Testrytter" };
  const realFetch = globalThis.fetch;
  // Stands in for intervals.icu: the account behind the key, and its ride on the race day.
  globalThis.fetch = async (url) => {
    const u = String(url);
    if (u === "https://intervals.icu/api/v1/athlete/0") return new Response(JSON.stringify(athlete));
    if (u.startsWith("https://intervals.icu/api/v1/athlete/0/activities?")) return new Response(JSON.stringify([
      { type: "Ride", start_date_local: "2023-05-01T10:00:00", icu_weighted_avg_watts: 200, icu_average_watts: 200, average_speed: 10, distance: 61_000 }]));
    throw new Error(`unexpected fetch ${u}`);
  };
  let n = 0; // each call from its own visitor IP, so the per-visitor limit stays out of the way
  const call = async (handler, method, payload) => {
    const ctx = { env, request: method === "GET"
      ? new Request(`https://example.test/api/${payload}`)
      : new Request("https://example.test/api/power", { method, headers: { "content-type": "application/json", "cf-connecting-ip": `10.0.0.${++n}` }, body: JSON.stringify(payload) }) };
    const r = await handler(ctx);
    return { status: r.status, body: await r.json() };
  };
  const key = "k".repeat(32);
  const save = () => call(power.onRequestPost, "POST", { key, rider: "r2251", rows: [{ race_key: race, np: 230, ap: 220, speed: 36, km: 60 }], show: true });
  const get = async () => (await call(power.onRequestGet, "GET", "power?rider=r2251")).body;
  const clipRaces = async () => (await call(clip.onRequestGet, "GET", "clip?rider=r2251&year=2023")).body.races;
  try {
    // A new claim is pending: saved, but nothing of it shows.
    const first = await save();
    assert.equal(first.status, 200, JSON.stringify(first.body));
    assert.equal(first.body.pending, true);
    sqlite.prepare("UPDATE ride SET pts = '[[59.9,10.7],[59.91,10.71]]' WHERE rider_id = 'r2251'").run();
    assert.deepEqual(await get(), { enabled: true, rows: [], rides: [], clipYears: [], hidden: false, pending: true });
    assert.deepEqual(await clipRaces(), []);
    // Another account with the same name still can't take the rider over.
    athlete = { id: "i666", name: "Ola Testrytter" };
    assert.equal((await save()).status, 403);
    athlete = { id: "i42", name: "Ola Testrytter" };
    // Approved: everything shows, as before.
    sqlite.prepare("UPDATE owner SET approved = 1 WHERE rider_id = 'r2251'").run();
    const shown = await get();
    assert.equal(shown.pending, undefined);
    assert.deepEqual(shown.rows, [{ race_key: race, np: 230, ap: 220 }]);
    assert.deepEqual(shown.rides, [{ race_key: race, speed: 36, km: 60 }]);
    assert.deepEqual(shown.clipYears, [2023]);
    assert.equal((await clipRaces()).length, 1);
    // A re-save by the approved owner stays approved.
    assert.equal((await save()).body.pending, false);
    assert.deepEqual(approvedOf(sqlite), { r2251: 1 });
    // Delete removes the owner, so the next claim starts pending again.
    assert.equal((await call(power.onRequestDelete, "DELETE", { key, rider: "r2251" })).body.deleted, 2);
    assert.deepEqual(approvedOf(sqlite), {});
    assert.equal((await save()).body.pending, true);
    assert.equal((await get()).pending, true);
    // A pending owner can still hide the watts and delete.
    assert.equal((await call(power.onRequestPatch, "PATCH", { key, rider: "r2251", show: false })).status, 200);
    assert.equal((await call(power.onRequestDelete, "DELETE", { key, rider: "r2251" })).body.deleted, 2);
  } finally { globalThis.fetch = realFetch; }
});

test("visitor: an IPv6 address counts by its /64, so rotating host bits shares one limit", async () => {
  const { visitor } = await load("/server/lib.ts");
  const of = (ip, prefix) => visitor({ request: new Request("https://example.test/", { headers: ip ? { "cf-connecting-ip": ip } : {} }) }, prefix);
  const key = of("2001:db8:a:b::1");
  for (const ip of ["2001:db8:a:b:ffff:ffff:ffff:ffff", "2001:0DB8:000a:000b:1:2:3:4", "2001:db8:a:b:0::9"]) assert.equal(of(ip), key, ip);
  for (const ip of ["2001:db8:a:c::1", "2001:db8::1", "::1"]) assert.notEqual(of(ip), key, ip);
  assert.equal(of("2001:db8::1"), of("2001:db8:0:0:5::"));
  assert.equal(of("::1"), of("::2"));
  // IPv4 and IPv4-mapped addresses, and a missing header, stay as they are.
  assert.equal(of("203.0.113.7"), "203.0.113.7");
  assert.equal(of("::ffff:203.0.113.7"), "::ffff:203.0.113.7");
  // Hex IPv4-mapped, and malformed addresses (too many groups, a "::" that stands for nothing): as they are, no throw.
  for (const ip of ["::ffff:cb00:7107", "1:2:3:4:5::6:7:8:9", "1:2:3:4::5:6:7:8", "1::2::3", "2001:db8:a:b:c:d:e"]) assert.equal(of(ip), ip, ip);
  assert.equal(of(null), "unknown");
  assert.equal(of("2001:db8:a:b::1", "clip:"), "clip:" + key);
});

let failed = 0;
try {
  for (const [name, fn] of tests) {
    try { await fn(); console.log(`ok   ${name}`); } catch (e) { failed++; console.error(`FAIL ${name}\n${e.stack || e}`); }
  }
} finally { await server.close(); }
console.log(`${tests.length - failed} of ${tests.length} passed`);
process.exit(failed ? 1 : 0);
