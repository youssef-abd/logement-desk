# logement-desk

Personal furnished-housing search for Lyon (and other French cities), built like the job desk:
a Cloudflare Worker cron dispatches a GitHub Actions scrape, which saves state to the repo and
publishes to a small desk app.

```
cron-worker (Cloudflare Worker, every 10 min)
      │  dispatches workflow_dispatch
      ▼
run.yml (GitHub Actions) ── python -m logement.run ── logement/sources/*.py
      │  commits state/seen_listings.json
      ▼
scripts/save_state.sh  ── publishes payload + web push ──▶  desk (Cloudflare Pages)
                                                              https://logement-3168d2.pages.dev
```

## Layout

- `logement/` — the scraper. `run.py` orchestrates; `sources/*.py` is one adapter per site
  (Bien'ici, Leboncoin, SeLoger, Logic-Immo, PAP, Foncia, ParuVendu, ImmoJeune, Studapart,
  La Carte des Colocs, AVendreALouer, EasyLogement). `dedupe.py`, `filters.py`, `liveness.py`,
  `export.py` handle cross-source matching, profile filters, closing taken-down ads, and
  building the desk's JSON payload (with per-source `health`).
- `desk/` — the Cloudflare Pages app (`public/` static frontend, `functions/api/*` for
  listings, marks, push subscriptions and the owner-only "run now" trigger, `lib/` shared
  auth/helpers). Deployed via `wrangler pages deploy public`.
- `cron-worker/` — the Cloudflare Worker that fires the GitHub Actions run every 10 minutes
  and relays "run now" requests from the desk (keeps the GitHub token out of Pages).
- `state/` — committed JSON state (`seen_listings.json`): every listing ever seen, dedupe
  links, and source health. This is the source of truth the desk reads from.
- `profile.json` — the live search profile (cities, budget, filters, which sources are
  enabled/deep-only). `profile.example.json` is the template; `profile.json` is gitignored-ish
  personal config, not committed as a secret but edited locally.
- `tests/` — pytest suite, one file per source/module.
- `scripts/` — one-off and glue scripts (`save_state.sh`, city-generation, PC-only helpers
  for cookie-gated sources).
- `HANDOFF.md` — the detailed, continuously-updated engineering handoff: current state,
  per-source status, known issues, decisions. Read this before making changes.

## Sources

Each source in `profile.json.sources` can be `enabled` and optionally `deep_only` (only runs
on the hourly deep sweep, not every light poll). See `HANDOFF.md` for live status, known
blocks (Datadome-protected sites, cookie-gated sources refreshed from the PC) and fixes.

## Running

```
python -m logement.run              # real run, writes state
python -m logement.run --check      # dry run, writes nothing
```

In CI, the same entry point is driven by `.github/workflows/run.yml`
(`gh workflow run run.yml -f mode=full|check -f deep=true|false`).

## Desk

```
cd desk
wrangler pages deploy public --branch main --commit-dirty=true   # manual deploy fallback
```

Normally deploys automatically via the `deploy-desk` GitHub Action on push to `main`
(needs `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` repo secrets).

## Tests

```
pip install -r requirements-dev.txt
pytest
```
