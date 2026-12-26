# logement-desk: handoff

Read this first. State on 2026-12-19: the pipeline, the Cloudflare cron Worker (runs every 10 minutes, deep sweep on the hourly tick), the Pages desk (photos, stages, filters, city picker, Web Push code) and 11 sources are live. Tests: 243 Python (`.venv/Scripts/python -m pytest -q`), 53 JS (`node --test desk/tests/*.test.mjs`). Phone alerts and the phone test are still postponed (no device subscribed yet). Sections "Sources today", "Collect vs match" and "Cities" below are the current picture; "Source facts" was verified on 2026-11-15 and is now partly stale (see "Sources today" for DataDome sites instead).

## Sources today (11 total)
- **Cloud, plain HTTP, always on:** Bien'ici, ParuVendu, Foncia (through the desk relay, `relay: true`), ImmoJeune (private ads each run; residence units via each residence page on deep runs; deep paging follows the page's `rel="next"` link), Studapart (its own search API, plain HTTP, no browser; see "Studapart API" below), La Carte des Colocs (fallback only for the owner, coloc-only).
- **Cloud via Scrapling (deep sweep only, `deep_only: true` — the browser is installed only then, `run.yml`):**
  - PAP works since 2026-12-13 through Scrapling's stealth browser with its Cloudflare solver (`StealthySession(headless=False, solve_cloudflare=True, network_idle=True)`, profile `pap: {scrapling: true, deep_only: true}`) — PAP's protection is Cloudflare Bot Management, which this solver targets directly. `headless=True` is refused by Cloudflare's challenge (confirmed 2026-12-24); it needs a real display, hence `xvfb-run` under `run.yml`. Other cities too: the run looks the place code up in PAP's own suggestion service (`https://www.pap.fr/json/ac-geo?q=<name>`, `pap_place` in `logement/cities.py`) and builds `.../location-appartement-<slug>-<dept>-g<code>`.
  - AVendreALouer, added 2026-12-19 (`logement/sources/avendrealouer.py`): its protection is DataDome, not Cloudflare, so the Cloudflare solver finds nothing to solve and still gets refused — but Scrapling's `real_chrome=True` mode (a genuine Chrome binary, not Scrapling's own patched one) gets through on its own, confirmed from both a home IP and a GitHub Actions runner, no cookie or PC step needed at all. Slow (~90s/page), hence deep-only. Cards are parsed via named `data-testid` fields (`property-price`, `property-card-wide-title`), not loose digit/€ scanning — a card's raw markup has several unrelated price-like numbers from a nested "similar listings" widget that a naive scan would wrongly grab. Some listings' photos come from `img.leboncoin.fr`'s own CDN: this site republishes at least part of Leboncoin's own inventory, so there is real overlap with the `leboncoin` source — still worth having since Leboncoin's own cloud runs are frequently blocked.
- **Cloud via a cookie shared from the PC (optional secret; falls back to a usually-blocked plain/no-op call when unset):** Leboncoin, Logic-Immo and SeLoger are all DataDome-protected. A real Chrome visit on a home IP earns a session cookie that then replays over plain HTTP (`curl_cffi`, the `safari_ios` TLS profile — `chrome` with the same cookie is refused) for many requests, no further browser needed:
  - **Leboncoin**: the PC visit needs no human interaction (a normal automated page load clears it); cookie shared via the `LBC_COOKIE` secret. `logement/sources/leboncoin.py`.
  - **Logic-Immo**: same shape; its old plain (no-cookie) request stopped working at some point (confirmed 403 even from the home IP on 2026-12-19) and now needs the same cookie trick. No human interaction needed, and it tolerates an automated reload in the same session (unlike SeLoger) without getting re-challenged. Cookie shared via `LOGICIMMO_COOKIE`. `logement/sources/logicimmo.py`.
  - **SeLoger**: stricter — confirmed 2026-12-19 that a real Chrome visit driven by actual human interaction clears it, while the same visit driven further by automation (a `.reload()`, a second `.goto()`) gets the session re-challenged mid-visit. `logement/sources/seloger.py` and its PC-side capture (`scripts/seloger_pc.py`) have had further work since (including an automatic slider-challenge solver) that is outside what this note covers in detail — read those files directly for their current exact behavior. Cookie shared via `SELOGER_COOKIE`.
  - All three share one PC entry point, `scripts/leboncoin_pc.py` (registered as the `logement-leboncoin://` URL, pointing at `pythonw.exe` so it runs with no visible window), with its own Chrome profile/port per site, a single-instance file lock, and live status on the desk (`/api/leboncoin-status`, shown in Settings) instead of console output. A credential only ever reaches the cloud when the owner's own PC-button click actually caused a fresh Chrome visit (or, for SeLoger, when a cached cookie the PC run already trusted is still good) — never on a schedule.
- Dead ends, do not retry: headless Chrome from GitHub; Scrapling's Cloudflare solver against DataDome sites (finds nothing to solve, still refused — it targets the wrong vendor); CloakBrowser and free public proxies likewise refused from GitHub's IP; Locservice (teaser only), Jinka (needs an account), FJT directory (no prices), Appartager (coloc-only, same category as La Carte des Colocs which is already fallback-only). A 2026-12 run of 6 browser fingerprints x 2 header sets (50 attempts against Leboncoin/SeLoger/Logic-Immo from GitHub's IP, all refused) predates headed/`real_chrome` Scrapling testing and should not be read as settled: a later lab (2026-12-27) got SeLoger and Logic-Immo through from a runner with `headless=False, real_chrome=True` — see those sources' own files for the current state. Leboncoin stayed refused in every variant tested; keep it on the PC-cookie path.
- The desk relay (`/api/relay`, x-push-token, hosts allowlisted in `desk/lib/relay.js`) fetches pages from Cloudflare's network for sites that refuse GitHub.
- The desk is NOT deployed by `deploy-desk.yml` (no Cloudflare token secret): deploy by hand with `cd desk && npx wrangler pages deploy public --branch main`. Bump `VER` in `desk/public/sw.js` when the interface files change.

## Studapart API (since 2026-12-14)
- The page's data comes from `POST https://search-api.studapart.com/property` (no cookie or token; a default Python User-Agent gets 403, a browser one works; also from a GitHub runner). `logement/sources/studapart.py` sends the page's own query, stored in `studapart_bodies.json` (one body for studio searches, one for apartment searches, captured from Lyon). Per request it swaps in the city's tags and refreshes the time windows (availability today..+60 days, scoring origin = now, boosts = last 7 days); the server reads only `data` and `filters.page`.
- City tags: `search-<slug>` (the slug in the Studapart URL, so any city `cities.py` builds works); Lyon, Paris and Marseille use postcodes instead (`POSTCODE_CITIES`). A few towns have extra alias tags on the site (Bordeaux +canejan, Saint-Etienne +st-etienne): the single slug tag misses those few ads. Counts matched the browser: Lyon 55, Paris 201, Angers 9 studios.
- Pages: up to `scrolls` (4) pages of 48 per URL, 1 s apart; a run costs about 2-9 s. Colocation (room-by-room) ads have no page URL and are skipped by the parser, as before.
- If the API fails (403, bad JSON, no results list) the adapter falls back to the old Playwright page load. Chrome is NO LONGER installed in `run.yml`, so on the cloud a failure is reported (`blocked`/`drift`) instead of falling back; the fallback works on the PC. If Studapart changes the API, re-capture the two bodies (open the search page with Playwright and save the `/property` POST body).
- `deep_only` is still set for Studapart in the private profile (`PROFILE_JSON`), so it still runs hourly; remove it from the profile and the secret to run it every 10 minutes.

## Runs and timing
- A deep run takes about 8 minutes (Studapart's Chrome, PAP's Scrapling browser, paging, the liveness check); `run.yml` allows 20. The workflow checks out `main` at job start (`ref: main`): a run that waited behind another one used to start from a stale state file and fail to push (seen 2026-12-13).
- ParuVendu: a search that ends exactly on a full page answers the next page with 404; that ends the results (fixed 2026-12-13, it had failed the whole source on deep runs).

## Collect vs match
- Profile `collect` (private): the net the sources are asked with (currently up to 1200 EUR, furnished or not, all kinds). The top-level `max_rent_cc`, `near_miss_margin`, `furnished`, `kinds` are the owner's own criteria. `Listing.match` says whether a listing meets them; only `match` listings raise phone alerts (desk `ingest.js` checks it). Deploy the desk BEFORE widening `collect`, otherwise an old desk would alert on everything.
- The desk filters (max rent slider, furnished, room type, city) start from `criteria` in the payload and are saved per browser.

## Cities
- Any French commune works. In Settings the owner types a name; the desk (`/api/city-search`, a proxy of geo.api.gouv.fr) returns city records `{key, name, dept, postal_codes, lat, lng, region}`; the choice is stored in KV (`/api/search`). ONE city at a time: `MAX_CITIES` in `desk/lib/search.js` is the only number to raise for 2 or 3.
- The run (`logement/cities.py`) reads the choice (`desk_cities`, fallback: profile `cities`, then Lyon) and builds each source's requests from the record at run time (`options_for`: one address pattern per source; Bien'ici zone ids come from its suggest service). Lyon stays the profile's own hand-tuned setup. `data/cities.json` (from `python scripts/make_cities.py`, run from the PC) holds 11 cities whose options were VERIFIED against the real sites; a verified entry wins over the generated options.
- `run()` makes one pass per city per source; a failing city keeps the others; listings carry `city`; a site that gives no area gets the searched city's name. The payload's `cities[].sources` says per source what the last run found (`ok`/`none`/`blocked`/`error`/`n/a`, with counts); Settings shows it, so a source that finds nothing for a town is visible, not silent.
- Switching city leaves the old city's listings active for about 12 hours; the desk defaults its city filter to the collected city. The Where map and area ranking are Lyon's and are hidden for other cities.
- Tested end to end on 2026-11-22 with Angers (not in the registry): picked in the UI, collected on the cloud, shown on the desk; the test listings were then purged from the state.

## What exists
- `logement/`: the pipeline. `python -m logement.run --check --show --profile profile.json` is the local dry run; `--strict` exits 1 if any source is not ok.
- State: `state/seen_listings.json`, committed by `scripts/save_state.sh` only when it changed.
- Workflows: `ci` (tests on push), `run` (by hand: `gh workflow run run.yml -f mode=full|check`), `contract` (weekly live check).
- Tests: `.venv/Scripts/python -m pytest -q` (expect 243 passed).

## Access code switch and dark mode (desk)
- The owner's access code can be switched OFF without a redeploy: KV key `auth_off` = `1` in the desk's namespace (id in `desk/wrangler.toml`). OFF = `npx wrangler kv key put --namespace-id <id> auth_off 1 --remote`; ON again = `npx wrangler kv key delete --namespace-id <id> auth_off --remote`. While off, only the harmless parts are open (`canUse` in `desk/lib/auth.js`: listings, marks, pending, city choice). Run now and the push endpoints always need the code (`isOwner`), and ingest/relay need the push token. As of 2026-11-22 it is OFF at the owner's request (the code blocked them on mobile): turn it back ON when the owner says so.
- Dark mode: `desk/public/app.css` has light tokens in `:root` and dark tokens in `@media (prefers-color-scheme: dark)` plus `[data-theme="dark"]`; `theme.js` (external, because the CSP forbids inline scripts) applies a saved choice before paint; Settings has Automatic / Light / Dark (`ld-theme` in localStorage).

## Phone layout (desk)
- One breakpoint, `max-width: 900px`, in `desk/public/app.css` (the last block). Phone: top bar with Settings, bottom tab bar (New / Saved / Following / Closed), search box + "Filters (n)" + "Map and areas" buttons (both fold away; `ui` and `mobileBar()` in `app.js`), listing cards with a full-width photo and 44px controls, every form field 16px (iOS does not zoom), Settings dialog opens focused on Close (no keyboard pop-up), photo gallery swipes.
- Checked in Edge at 360, 390 and 768 px: no sideways scroll, no touch target under 40px, desktop unchanged. Bump `VER` in `desk/public/sw.js` after interface changes, then deploy by hand with wrangler.

## Taken-down ads
- Besides the 12-hour "not seen" rule, the hourly deep run opens listing pages itself (`logement/liveness.py`, profile `liveness: {enabled, max_per_run (80), recheck_hours (6)}`, all optional): least recently checked first, never-checked oldest first. A gone listing is closed at once (`status stale`, `gone` timestamp) and revives if the results show it again.
- Only signals seen on the real sites count: Bien'ici single-ad API `status.onTheMarket == false`; ImmoJeune redirect to a search page (a residence unit is gone when its page no longer offers it); HTTP 404/410 or a redirect to another path elsewhere. A redirect to a login page is "unknown". Leboncoin, ParuVendu and La Carte des Colocs closed ads still load normally, so those are never guessed gone. Foncia is checked through the desk relay (404 only).
- Validated 2026-11-22 on real data: Bien'ici 6/6 live and 6/6 closed separated, ImmoJeune 6/6 and 6/6; a Studapart live ad that redirects to `/fr/login` made the login rule necessary.

## Rules
- The repo and its Actions logs are PUBLIC. Logs print counts and status words only. Never print listing text, the profile or secrets.
- The real profile is the Actions secret `PROFILE_JSON` and the gitignored `profile.json`. The repo only has `profile.example.json`.
- No proxies, no IP rotation. A blocked source is retried once, then cooled down.
- The tool never contacts landlords.
- Decision (owner, 2026-11-15): state is committed to this PUBLIC repo. `state/seen_listings.json` holds the listings that matched, so the area, rent band and kind of flat are inferable from it. Accepted knowingly; the alternative (a private state repo with a token secret) is documented in the final review and can be adopted later.

## Secrets (names only)
`PROFILE_JSON` (required), `NTFY_TOPIC` (optional, failure alerts).

## Source facts (verified 2026-11-15)
- Bien'ici: JSON endpoint; filter key `isFurnished` (not `furnished`); `price` includes charges.
- Leboncoin: `lbc==1.1.9`, server-side `real_estate_type=["2"]` and `furnished=["1"]` (string lists); poster from `ad.raw["owner"]["type"]`; charges are added to the price only when `charges_included` is explicitly "2".
- La Carte des Colocs: JSON-LD, needs `curl_cffi` browser impersonation; coloc only (disabled by default). The parser assumes `about` and `offers` are dicts and `image` is a string (live shape).
- ParuVendu: HTML cards, plain GET; last priority. Poster: `pseudoinfo` span "Particulier", else agency; a card with `alt="pro : ..."` is an agency. The price must be read after the `<!-- Prix -->` comment (a photo-count digit precedes it).
- (Stale as of 2026-12-19 — see "Sources today" above) PAP, AVendreALouer, SeLoger and Logic-Immo are all now reachable from the cloud, PAP and AVendreALouer with no PC step at all.

## Gotchas
- Status `stale` means "not in the latest results", not "taken": the poll reads only the newest page.
- `last_seen` is rewritten at most every `touch_minutes`, on purpose (no commit on unchanged runs).
- When a source returns data but no prices, the run reports `DriftError`: the site changed its format.
- Carte des Colocs: a schema.org array variant of `about`/`offers`/`image` would break the parser and need hardening; the weekly contract check should catch it.
- Parking guard (`reject_title_patterns`) applies only when the room count is unknown AND the title does not say studio/t1/f1.
- `find_match` only matches ACTIVE entries; a stale listing seen again refreshes `last_seen`.
- Cooldown is time-based (`poll.block_cooldown_minutes`, state field `cooldown_until`); `consecutive_failures` is capped at `fail_threshold + 1` so an outage does not rewrite state every run.
- The idempotency test reruns 5 minutes later, so time-dependent state changes are caught.
- The first real run marks every kept listing as not yet notified (up to ~60), so the push step of plan 2 must seed or batch the first run.
- A repost more than `stale_after_minutes` after the original left the newest page alerts again; ParuVendu and La Carte des Colocs have no postal code, so they never dedupe.
- `--strict` (weekly contract check) fails while a source is in cooldown or returns nothing, by design.

## Next
Phone test of Web Push; widen the profile (T2, suburbs) if the volume is still thin. Adding sources: spec section 16. Adding a city: add its name to `CANDIDATES` in `scripts/make_cities.py` and run it.
