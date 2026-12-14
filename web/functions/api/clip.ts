// GET /api/clip?rider=<id>&year=<yyyy>: the season clip (the same shape as the static
// data/clips/<id>-<year>.json) built from GPS tracks the rider saved through /api/track. No tracks
// until the owner is approved (functions/api/power.ts).

import { athleteFor, hit, json, riderFrom, tables, visitor, type Ctx } from "../../server/lib";
import { TRACK_STEP, secs } from "../../src/intervals";
import { raceKey } from "../../src/data";

// Per visitor and hour, counted in the hits table under its own prefix. Loading a rider's results is the
// expensive part of a clip, so a visitor gets plenty for browsing a few riders' seasons, but no more.
const PER_IP_HOUR = 60;

export async function onRequestGet(ctx: Ctx) {
  const { request, env } = ctx;
  const q = new URL(request.url).searchParams, year = Number(q.get("year"));
  if (!env.DB) return json({ error: "Lagring er ikke satt opp." }, 404);
  const rider = await riderFrom(ctx, q.get("rider"));
  if (!rider || !(year > 2000 && year < 2100)) return json({ error: "Ukjent rytter eller år." }, 400);
  await tables(env.DB, ctx);
  if (await hit(env.DB, visitor(ctx, "clip:")) > PER_IP_HOUR) return json({ error: "For mange forespørsler. Prøv igjen om en time." }, 429);
  const { results } = await env.DB.prepare(`SELECT race_key, km, pts FROM ride JOIN owner USING (rider_id)
    WHERE rider_id = ? AND race_key LIKE ? AND ride.athlete_id = owner.athlete_id AND owner.approved = 1`)
    .bind(rider, `${year}-%`).all<{ race_key: string; km: number | null; pts: string }>();
  const a = await athleteFor(ctx, rider);
  if (!a) return json({ error: "Fant ikke rytteren." }, 404);
  const byKey = new Map(results.map((r) => [r.race_key, r]));
  // Tracks are spliced in as stored text: parsing them would cost CPU the free plan doesn't have.
  const races: string[] = [], skipped: string[] = [];
  for (const r of a.results.filter((x) => x.year === year)) {
    const ride = byKey.get(raceKey(r));
    const time = secs(r.time);
    if (!ride || ride.pts.length <= 2 || !time) { skipped.push(r.race); continue; }
    const head = JSON.stringify({ name: r.race, date: r.date, type: r.type, time, place: r.place, field: r.field, km: r.km ?? ride.km ?? 0 });
    races.push(`${head.slice(0, -1)},"pts":${ride.pts}}`);
  }
  return new Response(`{"year":${year},"step":${TRACK_STEP},"races":[${races.join(",")}],"skipped":${JSON.stringify(skipped)}}`,
    { headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
}
