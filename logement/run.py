import argparse
import copy
import importlib
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from . import store
from . import cities as citymod
from . import liveness
from .config import load_profile
from .dedupe import process
from .errors import Blocked, DriftError, EmptyResult, HardBlocked, NotThisRun
from .export import build_payload
from .filters import hard_filter
from .flags import apply_flags

DEFAULT_HEALTH = {"consecutive_failures": 0, "blocked_runs": 0, "cooldown_until": None,
                  "last_success": None, "last_error": None, "cooldown_level": 0, "ok_streak": 0}


def load_fetch(name):
    return importlib.import_module(f"logement.sources.{name}").fetch


def check_drift(listings, ratio, min_count=5):
    """Results that miss rent, url or id are a broken parser, not an empty market."""
    if len(listings) < min_count:
        return
    bad = sum(1 for l in listings if l.rent_cc is None or not l.url or not l.source_id)
    if bad / len(listings) > ratio:
        raise DriftError(f"{bad}/{len(listings)} listings miss rent, url or id")


def _fetch_with_retry(fetch, profile, sleep):
    try:
        return fetch(profile)
    except HardBlocked:
        raise  # a retry would open another browser against a block that is already in place
    except Blocked:
        sleep(profile["poll"]["retry_wait_s"])
        return fetch(profile)


def cooldown_minutes(poll, level, deep_only):
    """How long a blocked source rests: doubles with each level, from a base that fits how often the source is asked
    (10 minutes for a light source, an hour for a deep-only one), up to a cap. The keys have defaults, so a profile that
    does not mention them (the PROFILE_JSON secret) still gets the backoff."""
    base = poll.get("deep_cooldown_base_min", 90) if deep_only else poll.get("cooldown_base_min", 30)
    return min(poll.get("cooldown_max_min", 180), base * 2 ** (max(level, 1) - 1))


def _record_success(h, now, profile):
    h["consecutive_failures"] = 0
    h["blocked_runs"] = 0
    h["cooldown_until"] = None
    h["last_error"] = None
    if h.get("cooldown_level"):  # only a backed-off source counts: a healthy one must not change the state (and so commit) on every run
        h["ok_streak"] = h.get("ok_streak", 0) + 1  # the level eases one step per 3 good runs, not at once: a source that passes half the time stays cautious
        if h["ok_streak"] >= profile["poll"].get("recover_after", 3):
            h["cooldown_level"] -= 1
            h["ok_streak"] = 0
    if h["last_success"] is None or store.age_minutes(now, h["last_success"]) >= profile["touch_minutes"]:
        h["last_success"] = now


def _note(city_report, key, source, status, fetched=0):
    if city_report is not None:
        city_report.setdefault(key, {})[source] = {"status": status, "fetched": fetched, "kept": 0}


def _fetch_cities(fetch, name, fetch_profile, passes, sleep, city_report=None):
    """One fetch per wanted city, each with that city's verified options for this source; a city that fails does not lose the others."""
    items, errors, tried = [], [], 0
    for key, _name, _codes, overrides in passes:
        if overrides is None:
            p = fetch_profile  # the home city: the profile's own settings
        elif name in overrides:
            p = {**fetch_profile, "sources": {**fetch_profile["sources"], name: {**fetch_profile["sources"][name], **overrides[name]}}}
        else:
            _note(city_report, key, name, "n/a")  # no address pattern for this source in that city
            continue
        tried += 1
        try:
            got = _fetch_with_retry(fetch, p, sleep)
        except Exception as e:
            errors.append(e)
            print(f"  {name}/{key}: {type(e).__name__}: {str(e)[:200]}")  # the status line alone hides why
            _note(city_report, key, name, "skipped" if isinstance(e, NotThisRun) else ("blocked" if isinstance(e, Blocked) else "error"))
            continue
        for l in got:
            l.city = key
            if overrides is not None and not l.district:
                l.district = _name  # some sites give only the département: the city pass knows which city this is
        _note(city_report, key, name, "ok" if got else "none", fetched=len(got))
        items += got
    if not items and errors:
        raise errors[0]
    return items if tried else None  # None: this source has no address in ANY wanted city, which is not a failure


def run(profile, state, now, fetchers=None, sleep=time.sleep, deep=False, cities=None, registry=None):
    fetch_profile = {**profile, **(profile.get("collect") or {}), **({"deep": True} if deep else {})}  # sources are asked with the wide net
    passes = citymod.plan(profile, citymod.load_registry() if registry is None else registry, cities)
    city_report = {}
    codes = [p[2] for p in passes]
    allowed = [] if any(not c for c in codes) else sorted({x for c in codes for x in c})  # an unrestricted city leaves the area filter off
    profile = {**profile, "areas": {**profile["areas"], "allowed_postal_codes": allowed}}
    fetchers = fetchers or {}
    state.setdefault("listings", {})
    health = state.setdefault("health", {})
    threshold = profile["health"]["fail_threshold"]
    report, kept_all, ok, newly_failing, recovered = {}, [], set(), [], []
    for name, opts in profile["sources"].items():
        if not opts.get("enabled"):
            continue
        if opts.get("deep_only") and not deep:  # costly sources (a real browser) run on the hourly deep sweep only
            report[name] = {"status": "skipped"}
            continue
        h = health.setdefault(name, dict(DEFAULT_HEALTH))
        if h["cooldown_until"] and store.age_minutes(now, h["cooldown_until"]) < 0:
            report[name] = {"status": "cooldown"}
            continue
        fetch = fetchers.get(name) or load_fetch(name)
        try:
            items = _fetch_cities(fetch, name, fetch_profile, passes, sleep, city_report)
            if items is None:  # nothing to ask this source in the wanted cities (e.g. SeLoger when the desk only wants Nanterre)
                report[name] = {"status": "n/a"}
                continue
            check_drift(items, profile["health"]["drift_ratio"])
            if not items:
                raise EmptyResult("no listings")
            for l in items:
                l.found_by = name
                apply_flags(l, profile)
            kept = [l for l in items if hard_filter(l, profile)]
            for l in kept:
                if l.city in city_report and name in city_report[l.city]:
                    city_report[l.city][name]["kept"] += 1
        except NotThisRun:  # expected on this kind of run: not a failure, the health counters stay as they are
            report[name] = {"status": "skipped"}
            continue
        except Blocked:
            h["consecutive_failures"] = min(h["consecutive_failures"] + 1, threshold + 1)
            h["blocked_runs"] += 1
            h["last_error"] = "blocked"
            h["ok_streak"] = 0
            level = h.get("cooldown_level", 0)
            # first block after a rest is a probe that failed: back off again at once; otherwise wait for a few blocks in a row
            if h["blocked_runs"] >= (1 if level else profile["poll"].get("cooldown_after", 3)):
                level = min(level + 1, 6)
                h["cooldown_level"] = level
                h["cooldown_until"] = (datetime.fromisoformat(now) + timedelta(
                    minutes=cooldown_minutes(profile["poll"], level, bool(opts.get("deep_only"))))).isoformat(timespec="seconds")
                h["blocked_runs"] = 0
            report[name] = {"status": "blocked"}
        except Exception as e:  # one source must never stop the run; only the class name is kept (logs are public)
            h["consecutive_failures"] = min(h["consecutive_failures"] + 1, threshold + 1)
            h["last_error"] = type(e).__name__
            print(f"  {name}: {type(e).__name__}: {str(e)[:200]}")
            report[name] = {"status": "error", "error": type(e).__name__}
        else:
            if h["consecutive_failures"] >= threshold:
                recovered.append(name)
            _record_success(h, now, profile)
            kept_all += kept
            ok.add(name)
            report[name] = {"status": "ok", "fetched": len(items), "kept": len(kept)}
            continue
        if h["consecutive_failures"] == threshold:
            newly_failing.append(name)
    alerts = [l for l in process(state, kept_all, ok, now, profile) if l.match]
    store.prune(state, now, profile["prune_days"])
    attempted = [r for r in report.values() if r["status"] in ("ok", "error", "blocked")]
    failing = sorted(n for n, h in health.items() if h["consecutive_failures"] >= threshold)
    return {"cities": [{"key": k, "name": n, "postal_codes": c, "sources": city_report.get(k, {})} for k, n, c, _ in passes], "alerts": alerts, "report": report, "failing": failing, "newly_failing": newly_failing,
            "recovered": recovered, "run_failed": bool(attempted) and not ok}


# What the phone alert says per source (the generic line is just the name). SeLoger runs in the cloud on a cookie that
# only a real Chrome on the PC can earn, so a block there means "click the PC button", and the alert says so.
HINTS = {"seloger": "SeLoger is blocked in the cloud (3 hourly deep sweeps in a row: the cookie and the browser route both failed). On your PC: desk > Settings > Refresh Leboncoin + SeLoger."}
# The cloud run is blocked by Leboncoin almost every time by design (the PC button is its real route): an alert would be noise.
SILENT = {"leboncoin"}


# Sources a cloud runner cannot reach without the owner's PC (their cookie is earned by a real Chrome there): the weekly check cannot judge them,
# and the normal run already pings when SeLoger's cookie expires.
PC_ONLY = SILENT | {"seloger", "logicimmo", "easylogement"}


def strict_failures(report):
    """The sources a --strict check counts as broken: asked and not answered. Skipped (deep-only), n/a and PC-only sources do not count."""
    return sorted(n for n, r in report.items() if r["status"] in ("blocked", "error", "cooldown") and n not in PC_ONLY)


def alert_text(names):
    """The ntfy text for sources that just started failing, or None when nothing is worth a ping."""
    names = [n for n in names if n not in SILENT]
    if not names:
        return None
    return "\n".join(HINTS.get(n, f"{n} is failing (3 runs in a row).") for n in names)


def back_text(names):
    """The ntfy text for sources that answer again after failing (3+ runs in a row), or None."""
    names = [n for n in names if n not in SILENT]
    return "\n".join(f"{n} is back." for n in names) if names else None


def notify(topic, text, click=None):
    headers = {"Title": "logement-desk", "Tags": "warning"}
    if click:
        headers["Click"] = click  # tapping the notification opens the desk
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=text.encode("utf-8"), method="POST", headers=headers)
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception:
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="logement.run")
    ap.add_argument("--check", action="store_true", help="dry run: write nothing")
    ap.add_argument("--strict", action="store_true", help="exit 1 if a source that should answer from a cloud runner did not")
    ap.add_argument("--show", action="store_true", help="print the new listings (local use only: Actions logs are public)")
    ap.add_argument("--deep", action="store_true", help="deep sweep: all result pages")
    ap.add_argument("--profile")
    ap.add_argument("--state", default="state/seen_listings.json")
    a = ap.parse_args(argv)

    profile = load_profile(a.profile)
    state = store.load(a.state)
    working = copy.deepcopy(state) if a.check else state
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    forced = [c.strip() for c in os.environ.get("CITIES", "").split(",") if c.strip()]  # a manual run can pin the cities (tests)
    wanted = forced or citymod.desk_cities() or profile.get("cities")
    res = run(profile, working, now, deep=a.deep, cities=wanted)

    if a.deep:  # open a few listing pages to catch taken-down ads sooner than the 12-hour "not seen" rule
        live = liveness.sweep(working, now, profile)
        print(f"liveness: checked={live['checked']} gone={live['gone']} unknown={live['unknown']}")
    for name, r in res["report"].items():  # counts only: the Actions log of a public repo is public
        extra = f" fetched={r['fetched']} kept={r['kept']}" if r["status"] == "ok" else ""
        print(f"{name}: {r['status']}{extra}")
    active = sum(1 for e in working["listings"].values() if e["listing"] and e["status"] == "active")
    print(f"new={len(res['alerts'])} active={active}")
    if a.show:
        for l in res["alerts"]:
            print(f"  {l.rent_cc} EUR | {l.surface_m2} m2 | {l.district} | {l.poster} | {' '.join(l.flags + l.tags)} | {l.url}")
    if not a.check:
        store.save(a.state, state)
        os.makedirs("out", exist_ok=True)
        with open("out/desk.json", "w", encoding="utf-8", newline="\n") as f:
            json.dump(build_payload(state, res["report"], now, profile, res["cities"]), f, ensure_ascii=False)
        topic = os.environ.get("NTFY_TOPIC", "")
        text = alert_text(res["newly_failing"])
        if topic and text:
            notify(topic, text, click=os.environ.get("DESK_URL") or None)
        text = back_text(res["recovered"])
        if topic and text:
            notify(topic, text, click=os.environ.get("DESK_URL") or None)
    if res["run_failed"]:
        return 1
    if a.strict and strict_failures(res["report"]):
        print("strict check: broken source(s): " + ", ".join(strict_failures(res["report"])))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
