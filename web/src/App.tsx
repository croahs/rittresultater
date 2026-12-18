import { useEffect, useMemo, useRef, useState } from "react";
import { flags, getJSON, ids, loadAthlete, withPower, withSaved, womenOnly, type Athlete, type IndexRider, type Site } from "./data";
import { firstName, fold, initials, safeHref } from "./format";
import { BrandMark, Icon, TipProvider } from "./ui";
import { Sources } from "./sources";
import Overview from "./pages/Overview";
import Development from "./pages/Development";
import Rivals from "./pages/Rivals";
import Races from "./pages/Races";
import Clip from "./pages/Clip";
import Welcome from "./pages/Welcome";
import FindMe from "./pages/FindMe";
import Race from "./pages/Race";
import Top, { TOP_KINDS, type TopKind } from "./pages/Top";
import Alle, { openAlleRider } from "./pages/Alle";
import { searchAlle, type AlleHit } from "./alle";
import { SelProvider } from "./state";
import { KlasseProvider } from "./klasse";
import type { RacePower } from "./intervals";
import { getSaved } from "./saved";
import { addRecent, clearRecent, getRecent, type Recent } from "./recent";

const KOFI = "https://ko-fi.com/pederhsx";

export type Tab = "oversikt" | "utvikling" | "rivaler" | "ritt" | "klipp";
const TABS: { id: Tab; label: string; icon: () => JSX.Element }[] = [
  { id: "oversikt", label: "Oversikt", icon: Icon.overview },
  { id: "utvikling", label: "Utvikling", icon: Icon.trend },
  { id: "rivaler", label: "Rivaler", icon: Icon.rivals },
  { id: "ritt", label: "Alle ritt", icon: Icon.races },
  { id: "klipp", label: "Sesongklipp", icon: Icon.clip },
];

/* Hash: #/r/<our id without the r>/<tab>, e.g. #/r/17179/oversikt. No rider means the front page.
   Old links (#/<TurrittID>/<tab>) still open the right rider and are rewritten to the new form. */
function readHash(): { rid?: string; legacy?: string; tab?: Tab; find?: boolean; race?: string; top?: TopKind; alle?: string } {
  try {
    const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
    if (parts[0] === "finn") return { find: true }; // «Fant du deg ikke?»
    if (parts[0] === "ritt" && parts[1]) return { race: decodeURIComponent(parts[1]) }; // one race's result list
    // A rider or race from every harvested list (pages/Alle.tsx): #/alle/rytter/<EQ id>, #/alle/ritt/<EQ event>
    if (parts[0] === "alle" && (parts[1] === "rytter" || parts[1] === "ritt") && /^\d{1,10}$/.test(parts[2] || "")) return { alle: `${parts[1]}/${parts[2]}` };
    if (parts[0] === "topp" && TOP_KINDS.includes(parts[1] as TopKind)) return { top: parts[1] as TopKind }; // a front-page top list
    const tab = parts.find((p): p is Tab => TABS.some((t) => t.id === p));
    if (parts[0] === "r" && /^\d+$/.test(parts[1] || "")) return { rid: "r" + parts[1], tab };
    const legacy = parts.find((p) => /^(eq)?\d+$/.test(p)); // a TurrittID, or eq<id> for a rider not yet given an id of ours
    return { legacy, tab };
  } catch { return {}; }
}

/** The data key for the rider in the hash, or null. */
async function hashRider(index: IndexRider[]): Promise<string | null> {
  const h = readHash();
  if (!h.rid && !h.legacy) return null;
  const inData = (k: string) => index.some((r) => r.id === k);
  if (h.legacy && inData(h.legacy)) return h.legacy;
  const m = await ids();
  const rid = h.rid || (h.legacy ? m.toRid(h.legacy) : null);
  return rid ? m.toKey(rid, inData) : null;
}

type Theme = "light" | "dark";
function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    try { return localStorage.getItem("theme") === "dark" ? "dark" : "light"; } catch { return "light"; }
  });
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? "#0f1022" : "#eef0f6");
    try { localStorage.setItem("theme", theme); } catch { /* private mode */ }
  }, [theme]);
  return [theme, setTheme];
}

export default function App() {
  const [site, setSite] = useState<Site | null>(null);
  const [index, setIndex] = useState<IndexRider[]>([]);
  const [riderId, setRiderId] = useState<string | null>(null);
  const [athlete, setAthlete] = useState<Athlete | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>(() => readHash().tab || "oversikt");
  const [theme, setTheme] = useTheme();
  const indexRef = useRef<IndexRider[]>([]);
  // «Fant du deg ikke?»: null when closed, else the name the visitor searched for.
  const [find, setFind] = useState<string | null>(() => (readHash().find ? "" : null));
  // «Åpen | Kvinner»: kept while browsing, so women can compare women with women; only women's pages use it.
  const [women, setWomen] = useState(false);
  const [race, setRace] = useState<string | null>(() => readHash().race ?? null);
  const [top, setTop] = useState<TopKind | null>(() => readHash().top ?? null);
  const [alle, setAlle] = useState<string | null>(() => readHash().alle ?? null);
  const [findEq, setFindEq] = useState(""); // an EQ Timing link to fill in on «Fant du deg ikke?»
  const [missing, setMissing] = useState(false); // the link named a rider we don't have
  const replaceNext = useRef(false); // the next page replaces this one in the history (a redirect)

  useEffect(() => {
    Promise.all([getJSON<Site>("site.json"), getJSON<IndexRider[]>("riders/index.json")])
      .then(async ([s, i]) => { flags.activityLinks = !!s.activity_links; indexRef.current = i; const r = await hashRider(i); const h = readHash(); setMissing(!r && !!(h.rid || h.legacy)); setSite(s); setIndex(i); setRiderId(r); })
      .catch(() => setError("Fant ikke dataene. Kjør python3 export_web.py og bygg på nytt."));
    const onHash = async () => { const h = readHash(); const r = await hashRider(indexRef.current); setMissing(!r && !!(h.rid || h.legacy)); setTab(h.tab || "oversikt"); setRiderId(r); setFind((f) => (h.find ? f ?? "" : null)); setRace(h.race ?? null); setTop(h.top ?? null); setAlle(h.alle ?? null); if (h.race || h.top || h.alle) window.scrollTo({ top: 0 }); };
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (!site || !riderId) { setAthlete(null); setError(null); return; }
    let live = true;
    setAthlete(null); setError(null);
    loadAthlete(riderId, site, index).then(async (a) => {
      if (!live) return;
      setAthlete(a);
      // Numbers the rider saved on the site (only riders without watts in the static data).
      if (a.power) return;
      const saved = await getSaved(a.id);
      if (live && (saved.power.size || saved.speed.size || saved.clipYears.length || saved.hidden)) setAthlete((x) => (x && x.id === a.id ? withSaved(x, saved) : x));
    }).catch(() => live && setError("Fant ikke denne rytteren i resultatlistene."));
    return () => { live = false; };
  }, [site, riderId, index]);

  useEffect(() => {
    // A new rider (or the front page) gets its own history entry, so Back returns to where you were; a tab change does not.
    if (!site) return; // until the data has loaded, the hash is still the link the visitor opened
    let live = true;
    (async () => {
      const rid = riderId ? (await ids()).toRid(riderId) : null;
      if (!live) return;
      const want = alle !== null ? `#/alle/${alle}` : top !== null ? `#/topp/${top}` : race !== null ? `#/ritt/${encodeURIComponent(race)}` : find !== null ? "#/finn" : !riderId ? "#/" : rid ? `#/r/${rid.slice(1)}/${tab}` : `#/${riderId}/${tab}`;
      try {
        if (location.hash !== want && replaceNext.current) { history.replaceState(null, "", want); replaceNext.current = false; return; }
        if (location.hash === want || (!riderId && find === null && race === null && top === null && alle === null && !location.hash)) return;
        // Same rider (a tab change, or an old link being rewritten): replace. A new rider: its own history entry.
        const h = readHash();
        const same = find === null && race === null && top === null && alle === null && ((h.rid && h.rid === rid) || (h.legacy && h.legacy === riderId) || (!h.rid && !h.legacy && !h.find && !h.race && !h.top && !riderId));
        if (same) history.replaceState(null, "", want);
        else history.pushState(null, "", want);
      } catch { /* sandboxed preview */ }
    })();
    return () => { live = false; };
  }, [site, riderId, tab, find, race, top, alle]);

  const go = (t: Tab) => { setTab(t); window.scrollTo({ top: 0 }); };
  const open = (id: string | null, t: Tab = "oversikt") => { setMissing(false); setFind(null); setRace(null); setTop(null); setAlle(null); setRiderId(id); setTab(t); window.scrollTo({ top: 0 }); };
  const findMe = (q: string, eq = "") => { setRiderId(null); setRace(null); setTop(null); setAlle(null); setFindEq(eq); setFind(q); window.scrollTo({ top: 0 }); };
  // The data key of a rider's own profile, for an EQ Timing id from the harvested lists; null when they have none.
  const profileFor = async (uid: number) => {
    const rid = (await getJSON<Record<string, string>>("eq.json").catch(() => ({} as Record<string, string>)))[uid];
    return rid ? (await ids()).toKey(rid, (k) => indexRef.current.some((r) => r.id === k)) : null;
  };
  // Public site: every profile, the owner's included, is written in the third person.
  const isMe = false;
  const home = !riderId && find === null && race === null && top === null && alle === null;
  const riderName = athlete?.name || index.find((r) => r.id === riderId)?.name || "";
  const isWoman = athlete?.sex === "K";
  const shown = useMemo(() => (athlete && isWoman && women ? womenOnly(athlete) : athlete), [athlete, isWoman, women]);
  const klasse = useMemo(() => ({ on: isWoman, women: isWoman && women, setWomen }), [isWoman, women]);
  const raceKlasse = useMemo(() => ({ on: true, women, setWomen }), [women]); // a race list can show the women for anyone
  // Remember the rider for the search box's «Sist besøkt» list, once the name is known.
  useEffect(() => {
    if (!riderId || !riderName) return;
    addRecent({ id: riderId, name: riderName, club: athlete?.club || index.find((r) => r.id === riderId)?.club || "" });
  }, [riderId, riderName]); // eslint-disable-line react-hooks/exhaustive-deps
  const search = <RiderPicker index={index} current={riderId} onPick={(id) => open(id)} onFind={findMe} profileFor={profileFor} />;

  return (
    <TipProvider>
      <div className="app">
        <button type="button" className="skip" onClick={() => { const m = document.getElementById("innhold"); m?.focus(); m?.scrollIntoView(); }}>Hopp til innholdet</button>
        <header className="topbar">
          <a className="brand" href="#/" aria-label="Rittresultater, til forsiden" onClick={(e) => { e.preventDefault(); open(null); }}><BrandMark /><div>Ritt<br /><small>resultater</small></div></a>
          {riderId && (
            // The tabs are views of one rider, so they sit in one group with that rider's name in front.
            <div className="rider-nav">
              {riderName && <span className="who-chip"><button type="button" className="who-btn" title={`${riderName}: oversikt`} aria-label={`${riderName}, til oversikten`} onClick={() => go("oversikt")}><span className="ini" aria-hidden="true">{initials(riderName)}</span><span className="nm">{firstName(riderName)}</span></button>
                {safeHref(athlete?.channel) && <a className="yt-link" href={safeHref(athlete?.channel)} target="_blank" rel="noopener" title={`${firstName(riderName)} på YouTube`} aria-label={`${riderName} på YouTube`}><Icon.youtube /></a>}</span>}
              <nav className="nav" aria-label={riderName ? `Sider for ${riderName}` : "Sider for rytteren"}>
                {TABS.map((t) => (
                  <button key={t.id} type="button" aria-current={tab === t.id ? "page" : undefined} onClick={() => go(t.id)}>
                    <t.icon /><span>{t.label}</span>
                  </button>
                ))}
              </nav>
            </div>
          )}
          {home ? <div className="spacer" /> : search}
          <div className="theme" role="group" aria-label="Fargetema">
            {([["light", "Lys modus", Icon.sun], ["dark", "Mørk modus", Icon.moon]] as const).map(([k, l, I]) => (
              <button key={k} type="button" aria-pressed={theme === k} title={l} aria-label={l} onClick={() => setTheme(k)}><I /></button>
            ))}
          </div>
        </header>

        <main className="page" id="innhold" tabIndex={-1}>
          {error && <div className="card empty"><b>{error}</b><button className="btn" onClick={() => open(null)}>Til forsiden</button></div>}
          {home && site && <Welcome example={site.default_rider} onRider={(id, t) => open(id, t)} search={search} />}
          {missing && home && <div className="card empty" role="alert"><b>Fant ikke rytteren</b>Lenken kan være gammel, eller rytteren er ikke med i resultatlistene ennå. Søk etter navnet under.</div>}
          {race !== null && <KlasseProvider value={raceKlasse}><Race id={race} index={index} onRider={(id) => open(id)} /></KlasseProvider>}
          {top !== null && <Top kind={top} onRider={(id) => open(id)} />}
          {alle !== null && <Alle path={alle} profileFor={profileFor} onProfile={(key, redirect) => { replaceNext.current = !!redirect; open(key); }} onFind={findMe} />}
          {find !== null && <FindMe key={find + findEq} name={find} eq={findEq} onDone={() => open(null)} />}
          {riderId && !error && !athlete && <div className="loading">Henter resultater …</div>}
          {shown && (
            <KlasseProvider value={klasse}>
            <SelProvider key={shown.id} a={shown}>
              <Page key={tab} tab={tab} athlete={shown} isMe={isMe} go={go} onRider={(id) => setRiderId(id)} index={index}
                onPower={(p) => setAthlete((a) => (a ? withPower(a, p) : a))}
                onSaved={async (id) => { const s = await getSaved(id); setAthlete((a) => (a && a.id === id ? withSaved(a, s) : a)); }} />
            </SelProvider>
            </KlasseProvider>
          )}
          {/* The tip jar: after the content on every page, never in the way of it. A plain link, so the CSP stays as it is. */}
          <a className="kofi" href={KOFI} target="_blank" rel="noopener">
            <span className="kofi-icon"><Icon.gel /></span>
            <span><b>Liker du siden?</b> <span className="muted">Hjelp Peder å gjøre den bedre ved å spandere hans neste gel.</span></span>
            <span className="kofi-go">Spander en gel →</span>
          </a>
          <footer className="site">
            <span>Plassering: DNF telles med i feltet. Watt og fart gjelder bare selve rittet.</span>
            <span>Resultater fra <Sources />. Watt fra <a href="https://intervals.icu" target="_blank" rel="noopener">intervals.icu</a>.</span>
            {site?.contact && <span>Feil i dataene, eller vil du ikke være med? Skriv til <a href={`mailto:${site.contact}`}>{site.contact}</a>.</span>}
          </footer>
        </main>
      </div>
    </TipProvider>
  );
}

function Page({ tab, athlete, isMe, go, onRider, index, onPower, onSaved }: { tab: Tab; athlete: Athlete; isMe: boolean; go: (t: Tab) => void; onRider: (id: string) => void; index: IndexRider[]; onPower: (p: Map<string, RacePower>) => void; onSaved: (id: string) => void }) {
  switch (tab) {
    case "oversikt": return <Overview a={athlete} isMe={isMe} go={go} />;
    case "utvikling": return <Development a={athlete} isMe={isMe} onPower={onPower} onSaved={onSaved} />;
    case "rivaler": return <Rivals a={athlete} isMe={isMe} onRider={onRider} index={index} />;
    case "ritt": return <Races a={athlete} />;
    case "klipp": return <Clip a={athlete} isMe={isMe} />;
  }
}

function RiderPicker({ index, current, onPick, onFind, profileFor }: { index: IndexRider[]; current: string | null; onPick: (id: string) => void; onFind: (q: string) => void; profileFor: (uid: number) => Promise<string | null> }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(0);
  const [recent, setRecent] = useState<Recent[]>([]);
  const box = useRef<HTMLDivElement>(null);
  const keyed = useMemo(() => index.map((r) => [fold(`${r.name} ${r.club}`), r] as const), [index]);
  const hits = useMemo(() => {
    const s = fold(q.trim());
    if (s.length < 2) return [];
    const words = s.split(/\s+/);
    return keyed.filter(([k]) => words.every((w) => k.includes(w))).map(([, r]) => r)
      .sort((a, b) => b.races - a.races).slice(0, 12);
  }, [q, keyed]);
  // Riders from every harvested list (api/alle), asked for once typing pauses. Those with a profile of
  // their own open it, and aren't listed twice.
  const [more, setMore] = useState<{ q: string; hits: (AlleHit & { key?: string | null })[] }>({ q: "", hits: [] });
  useEffect(() => {
    const s = q.trim();
    if (fold(s).replace(/\s/g, "").length < 3) return;
    let live = true;
    const t = setTimeout(async () => {
      try {
        const found = await searchAlle(s);
        const keyed = await Promise.all(found.map(async (h) => Object.assign([...h] as AlleHit, { key: await profileFor(h[0]) })));
        if (live) setMore({ q: s, hits: keyed });
      } catch { /* the static index still works */ }
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [q]);
  const shownIds = new Set(hits.map((r) => r.id));
  const extra = more.q === q.trim() ? more.hits.filter((h) => !(h.key && shownIds.has(h.key))).slice(0, Math.max(0, 12 - hits.length)) : [];
  useEffect(() => {
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const pick = (r: { id: string; uid?: number }) => { if (r.uid != null) openAlleRider(r.uid); else onPick(r.id); setQ(""); setOpen(false); (document.activeElement as HTMLElement)?.blur(); };
  // With nothing typed yet, the list shows the riders this browser opened last.
  const typing = q.trim().length >= 2;
  type Item = { id: string; name: string; club: string; races?: number; uid?: number };
  const list: Item[] = typing ? [...hits, ...extra.map((h): Item => (h.key ? { id: h.key, name: h[1], club: h[2], races: h[3] } : { id: `alle:${h[0]}`, uid: h[0], name: h[1], club: h[2], races: h[3] }))]
    : recent.filter((r) => r.id !== current);
  const show = open && (typing || list.length > 0);
  return (
    <div className="picker" ref={box}>
      <Icon.search />
      <input type="search" id="rider-search" role="combobox" aria-expanded={show} aria-controls="rider-hits" aria-autocomplete="list"
        placeholder="Søk etter rytter …"
        aria-label="Søk etter rytter" value={q} autoComplete="off"
        onChange={(e) => { setQ(e.target.value); setOpen(true); setHi(0); }}
        onFocus={() => { setRecent(getRecent()); setHi(0); setOpen(true); }} onClick={() => { if (!open) { setRecent(getRecent()); setOpen(true); } }} onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setHi((h) => Math.min(h + 1, list.length - 1)); }
          if (e.key === "ArrowUp") { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)); }
          if (e.key === "Enter" && show && list[hi]) { e.preventDefault(); pick(list[hi]); }
          else if (e.key === "Enter" && !list.length && typing) { e.preventDefault(); const v = q.trim(); setQ(""); setOpen(false); onFind(v); }
          if (e.key === "Escape") setOpen(false);
        }} />
      {show && (
        <ul className="hits" id="rider-hits" role="listbox" aria-label={typing ? "Ryttere" : "Sist besøkt"}>
          {!typing && <li className="recent-head" role="presentation"><span>Sist besøkt</span>
            <button type="button" className="linkish" onMouseDown={(e) => { e.preventDefault(); clearRecent(); setRecent([]); setOpen(false); }}>Tøm listen</button></li>}
          {typing && list.length === 0 && <li className="none">Ingen ryttere med det navnet i resultatlistene.
            {" "}<button type="button" className="linkish" onMouseDown={(e) => { e.preventDefault(); const v = q.trim(); setQ(""); setOpen(false); onFind(v); }}>Fant du deg ikke?</button></li>}
          {list.map((r, i) => (
            <li key={r.id} role="option" aria-selected={i === hi} onMouseEnter={() => setHi(i)} onMouseDown={(e) => { e.preventDefault(); pick(r); }}>
              <span className="who"><b>{r.name}</b><small>{r.club || "Uten klubb"}</small></span>
              {r.races != null && <small className="tnum">{r.races} ritt</small>}
            </li>
          ))}
          {typing && index.length <= 1 && <li className="note">Bare din egen profil er lastet inn ennå.</li>}
        </ul>
      )}
    </div>
  );
}
