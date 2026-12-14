# rittresultater: agent guide

Cycling race results for Pedår and the riders who asked for theirs: a Python pipeline that
reads the timers' result lists into committed JSON, and a static site (`web/`) built from it.

## Where each truth lives

- `README.md`: the pipeline, its sources and caching, the data files and their formats.
- `docs/DEPLOY.md` (Norwegian): Cloudflare Pages, the Functions under `web/functions/api/`, the
  D1 database, Turnstile and the commands only the site owner runs.
- `.github/workflows/`: what runs on a schedule (weekly data update, the fetch queue every two
  hours, the nightly harvest) and what CI checks. Each file's header says why.

## Facts to know before changing anything

- A push to `main` publishes the site (Cloudflare Pages builds `web/` from `main`); other
  branches get a preview deploy.
- The scheduled workflows commit regenerated data straight to `main` ("Update race data",
  "Add requested riders"), so `data/` and `cache/` change under any open branch.
- `cache/*.json` holds every result list ever fetched and is committed on purpose: lists are
  fetched once. Every module reads and writes them through `jsonio.py`: strict reads, atomic writes.

## Verify

```sh
python3 -m unittest discover -s tests            # the pipeline
cd web && pnpm install --frozen-lockfile && pnpm typecheck && pnpm test && pnpm build
```

`python3 rivals.py` and `python3 export_web.py` run offline on the committed caches; run them in
a scratch copy to check a change to the site data, since they rewrite `data/`.
