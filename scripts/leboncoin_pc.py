"""Leboncoin, SeLoger AND Logic-Immo from this PC's own IP, in one run (SeLoger joined 2026-12-19: same DataDome
cookie flow; Logic-Immo joined the same day once its own plain request stopped working and needed the same fix).
Run by hand, or via the "Refresh Leboncoin + SeLoger" button on the desk, which opens
this (a logement-leboncoin:// link registered once, pointing straight at pythonw.exe running this script: no
console window, runs quietly). Progress and the result are reported to the desk's /api/leboncoin-status instead
of a window, so there's something to look at there rather than nothing at all.

The plain API is refused by DataDome even from a clean residential IP (tested 2026-12-18), but a real, normally-
launched Chrome clears its device check on page load, and the session cookie it earns is then accepted over
plain HTTP too (curl_cffi, the safari_ios TLS profile — the chrome profile with the same cookie was refused;
tested 2026-12-18). So most runs cost no Chrome launch at all: leboncoin.fetch_fast tries the cookie cached from
the last real visit first, and only falls back to a fresh Chrome visit when there is none yet or it stopped
working. Reuses the exact same dedupe/state/alert pipeline as the cloud run (a narrowed profile with only
Leboncoin enabled): nothing about the other 7 sources is touched, and listings merge in rather than replace what
the cloud side has already stored there.

Usage: python scripts/leboncoin_pc.py [--deep]
Needs: Chrome installed, this checkout's profile.json and .vapid.json (both private, already on this machine),
       git configured to push to main (same as the cloud run; see HANDOFF.md).
"""
import copy
import shutil
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)  # launched from a registered logement-leboncoin:// link: the working directory is whatever Windows started it in
sys.path.insert(0, ROOT)

from logement import cities as citymod  # noqa: E402
from logement import store  # noqa: E402
from logement.config import load_profile  # noqa: E402
from logement.export import build_payload  # noqa: E402
from logement.run import run  # noqa: E402
from logement.sources import leboncoin, logicimmo, seloger  # noqa: E402

DESK_URL = os.environ.get("DESK_URL", "https://logement-3168d2.pages.dev")
GITHUB_REPO = "youssef-abd/logement-desk"
DEBUG_PORT = 9222
PROFILE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", r"C:\ChromeLeboncoinPC"), "ChromeLeboncoinPC")
STATE_PATH = os.path.join(ROOT, "state", "seen_listings.json")
COOKIE_PATH = os.path.join(ROOT, "leboncoin_cookie.json")  # gitignored: a device-tied session credential, not for the repo
SELOGER_PORT = 9223  # its own port and profile, same as scripts/seloger_pc.py: the two sites never share a Chrome
SELOGER_RUNS_DIR = os.path.join(os.environ.get("LOCALAPPDATA", r"C:\ChromeSelogerPC"), "ChromeSelogerRuns")
# A NEW Chrome profile for every SeLoger run, deleted afterwards. Measured 2026-12-19: every clean profile loaded SeLoger
# with no challenge (and an IP that a reused profile was hard-blocked on still loaded fine in a clean one), while the
# reused profile got a slider, then "Accès temporairement restreint", on every run. DataDome remembers a profile.
SELOGER_COOKIE_PATH = os.path.join(ROOT, "seloger_cookie.json")  # gitignored too
LOGICIMMO_PORT = 9224  # its own port and profile: no automated navigation needed here (unlike SeLoger), so it shares leboncoin's simple pattern
LOGICIMMO_PROFILE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", r"C:\ChromeLogicImmoPC"), "ChromeLogicImmoPC")
LOGICIMMO_COOKIE_PATH = os.path.join(ROOT, "logicimmo_cookie.json")  # gitignored too
PC_SOURCES = ("leboncoin", "seloger", "logicimmo", "easylogement", "pap")  # EasyLogement needs no browser, but GitHub's servers (and the relay) get a 403 from it: your PC does not  # what this run collects; every other source is left to the cloud run
LOCK_PATH = os.path.join(ROOT, "leboncoin_pc.lock")
CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)


def _chrome_exe():
    for p in CHROME_PATHS:
        if os.path.exists(p):
            return p
    raise SystemExit("Chrome not found in the usual install locations")


def _wait_ready(port, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2)
            return
        except Exception:
            time.sleep(0.5)
    raise SystemExit("Chrome's debug port never became ready")


def launch_chrome(playwright, port=DEBUG_PORT, profile_dir=PROFILE_DIR, start_url="about:blank", settle=0):
    """A real, normally-launched Chrome with a stable profile (so its DataDome cookie carries over between
    runs instead of starting from a fresh, more suspicious-looking device each time). Returns a connected
    Playwright browser; the caller is responsible for closing it and ending the subprocess."""
    proc = subprocess.Popen(
        [_chrome_exe(), f"--remote-debugging-port={port}", f"--user-data-dir={profile_dir}",
         "--no-first-run", "--no-default-browser-check", start_url],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    _wait_ready(port)
    time.sleep(settle)  # SeLoger: let Chrome load and pass its own device check BEFORE any automation attaches (a connection made mid-load got the "bloqué(e)" page; attaching ~15 s later did not)
    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    browser._pc_proc = proc  # closed by the caller alongside the browser
    return browser


LOCK_MAX_AGE = 420  # seconds; longer than two Chrome fallbacks in a row (SeLoger may wait up to 90 s for a hand-dragged slider)


def acquire_lock():
    """False if another instance is already running (a fresh lock file exists). A lock older than
    LOCK_MAX_AGE is treated as stale (a crashed previous run left it behind), not a live instance. Without
    this, two near-simultaneous launches (seen in testing: a double Start-Process call) race on the same
    Chrome profile directory and debug port and both fail."""
    try:
        if time.time() - os.path.getmtime(LOCK_PATH) < LOCK_MAX_AGE:
            return False
    except OSError:
        pass  # no lock file yet
    with open(LOCK_PATH, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    return True


def release_lock():
    try:
        os.remove(LOCK_PATH)
    except OSError:
        pass


def narrowed_profile(profile):
    """A deep copy with only Leboncoin and SeLoger enabled: the other sources stay untouched by this run entirely."""
    p = copy.deepcopy(profile)
    for name, opts in p["sources"].items():
        opts["enabled"] = name in PC_SOURCES
    pap = p["sources"].get("pap")
    if pap:  # PAP is a deep-only cloud source; here it runs every time, through the desk relay (the stealth browser is not installed on this PC)
        pap["deep_only"] = False
        pap["scrapling"] = False
    for name in ("logicimmo", "seloger"):  # deep-only in the cloud (headed browser); the button run reads them with its cookie every time
        if name in p["sources"]:
            p["sources"][name]["deep_only"] = False
    return p


def git(*args):
    subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True)


def _push_token():
    return json.load(open(os.path.join(ROOT, ".vapid.json"), encoding="utf-8"))["push_token"]


def publish(payload):
    req = urllib.request.Request(
        DESK_URL.rstrip("/") + "/api/ingest", data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"x-push-token": _push_token(), "content-type": "application/json", "user-agent": "logement-leboncoin-pc"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def push_status(state, **fields):
    """Tells the desk what this run is doing, so clicking the button has something to look at there instead of
    a console window. Never lets a reporting failure break the actual run: best-effort only."""
    body = {"state": state, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **fields}
    req = urllib.request.Request(
        DESK_URL.rstrip("/") + "/api/leboncoin-status", data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"x-push-token": _push_token(), "content-type": "application/json", "user-agent": "logement-leboncoin-pc"},
    )
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception:
        pass


def push_cookie_secret(secret="LBC_COOKIE", path=None, bundle=False):
    """Shares the just-refreshed cookie with the cloud run, so its next 10-minute pass can also use it
    instead of the usual (mostly-blocked) plain call. Only called when this PC run actually made Chrome
    mint a fresh one (see main()): a human clicking the button is what puts a credential in the cloud,
    never a schedule. Best-effort, like push_status."""
    try:
        saved = json.load(open(path or COOKIE_PATH, encoding="utf-8"))
        cookie = json.dumps({"cookie": saved["cookie"], "identity": saved.get("identity")}) if bundle else saved["cookie"]  # SeLoger needs the browser's identity along with the cookie
        subprocess.run(["gh", "secret", "set", secret, "-R", GITHUB_REPO], input=cookie,
                        capture_output=True, text=True, check=True)
    except Exception as e:
        print(f"could not share the cookie with the cloud run: {e}")


def summarize(report, new):
    """One desk status for the two sites: ok when at least one got through; the message says how each did."""
    names = {"leboncoin": "Leboncoin", "seloger": "SeLoger", "logicimmo": "Logic-Immo", "easylogement": "EasyLogement", "pap": "PAP"}
    rows = {n: report.get(n, {}) for n in names if n != "pap" or "pap" in report}  # PAP shows only when this profile has it
    parts = [f"{names[n]}: {r['status']} {r['kept']}/{r['fetched']}" if r.get("status") == "ok" else f"{names[n]}: {r.get('status', 'error')}"
             for n, r in rows.items()]
    ok = [r for r in rows.values() if r.get("status") == "ok"]
    state = "ok" if ok else ("blocked" if all(r.get("status") == "blocked" for r in rows.values()) else "error")
    return state, {"fetched": sum(r.get("fetched") or 0 for r in ok), "kept": sum(r.get("kept") or 0 for r in ok), "new": new,
                   "message": " · ".join(parts)[:200]}


def main():
    deep = "--deep" in sys.argv[1:]

    git("pull", "--rebase", "--autostash", "-q")  # start from what the cloud run last saved, so this merges in
                                                   # rather than overwrites; autostash so a dirty tree doesn't crash this
    profile = narrowed_profile(load_profile())
    os.environ.setdefault("DESK_URL", DESK_URL)  # PAP goes through the desk relay (logement/relay.py reads these two)
    os.environ["PUSH_TOKEN"] = _push_token()
    state = store.load(STATE_PATH)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # Chrome only actually launches if fetch_fast decides it needs to (no cached cookie yet, or DataDome no
    # longer accepts it): most runs instead reuse the cookie from the last real visit over plain HTTP, in
    # under a second. `launched` records what (if anything) got started, so it's torn down correctly below.
    launched = {}
    shutil.rmtree(SELOGER_RUNS_DIR, ignore_errors=True)  # leftovers of a crashed run
    seloger_profile_dir = os.path.join(SELOGER_RUNS_DIR, str(int(time.time())))
    mtime = lambda p: os.path.getmtime(p) if os.path.exists(p) else None  # noqa: E731
    before = {"leboncoin": mtime(COOKIE_PATH), "seloger": mtime(SELOGER_COOKIE_PATH), "logicimmo": mtime(LOGICIMMO_COOKIE_PATH)}

    shared = {}  # ONE Playwright session for the whole run: a second sync_playwright() while the first is open raises
                 # "Sync API inside the asyncio loop", which hid SeLoger whenever another source also needed a Chrome

    def playwright_session():
        if "pw" not in shared:
            from playwright.sync_api import sync_playwright

            shared["cm"] = sync_playwright()
            shared["pw"] = shared["cm"].__enter__()
        return shared["pw"]

    def lazy_launcher(key, port, profile_dir, start_url="about:blank", settle=0):
        def launch():
            if key in launched:  # run() retries a blocked source: reuse the open Chrome, never start a second one
                return launched[key]["browser"]
            launched[key] = {"browser": launch_chrome(playwright_session(), port, profile_dir, start_url, settle)}
            return launched[key]["browser"]
        return launch

    sl_urls = profile["sources"].get("seloger", {}).get("urls") or []
    seloger_start_url = sl_urls[0] if sl_urls else "https://www.seloger.com/"  # opened by Chrome itself, like a typed address: SeLoger blocks a page our script navigates to
    try:
        lbc = lambda prof: leboncoin.fetch_fast(prof, lazy_launcher("leboncoin", DEBUG_PORT, PROFILE_DIR), COOKIE_PATH)  # noqa: E731
        sl = lambda prof: seloger.fetch_fast(prof, lazy_launcher("seloger", SELOGER_PORT, seloger_profile_dir, seloger_start_url, settle=15), SELOGER_COOKIE_PATH)  # noqa: E731
        li = lambda prof: logicimmo.fetch_fast(prof, lazy_launcher("logicimmo", LOGICIMMO_PORT, LOGICIMMO_PROFILE_DIR), LOGICIMMO_COOKIE_PATH)  # noqa: E731
        try:
            wanted = citymod.desk_cities({"DESK_URL": DESK_URL, "PUSH_TOKEN": _push_token()}) or profile.get("cities")  # the cities picked on the desk, like the cloud run
        except Exception:
            wanted = profile.get("cities")
        res = run(profile, state, now, fetchers={"leboncoin": lbc, "seloger": sl, "logicimmo": li}, deep=deep, cities=wanted)
    finally:
        for g in launched.values():
            try:
                g["browser"].close()
            finally:
                g["browser"]._pc_proc.terminate()
        if "cm" in shared:
            shared["cm"].__exit__(None, None, None)
        time.sleep(2)  # let Chrome let go of its files
        shutil.rmtree(SELOGER_RUNS_DIR, ignore_errors=True)

    if mtime(COOKIE_PATH) is not None and mtime(COOKIE_PATH) != before["leboncoin"]:
        push_cookie_secret()
    # SeLoger's cloud cookie is the one saved here, so whenever this PC run got through (cookie known good) the
    # secret is brought in line with it, not only when Chrome minted a new one: a cached cookie can be newer than the secret.
    if res["report"].get("seloger", {}).get("status") == "ok":
        push_cookie_secret("SELOGER_COOKIE", SELOGER_COOKIE_PATH, bundle=True)
    if mtime(LOGICIMMO_COOKIE_PATH) is not None and mtime(LOGICIMMO_COOKIE_PATH) != before["logicimmo"]:
        push_cookie_secret("LOGICIMMO_COOKIE", LOGICIMMO_COOKIE_PATH)

    for name, r in res["report"].items():
        extra = f" fetched={r['fetched']} kept={r['kept']}" if r["status"] == "ok" else ""
        print(f"{name}: {r['status']}{extra}")
    print(f"new={len(res['alerts'])}")

    store.save(STATE_PATH, state)
    git("add", "--", "state/seen_listings.json")
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode
    if diff != 0:  # something changed: commit and push, same retry-on-conflict shape as save_state.sh
        git("commit", "-q", "-m", f"state: {now} (leboncoin + seloger, PC)")
        for attempt in range(3):
            try:
                git("pull", "--rebase", "--autostash", "-q")
                git("push", "-q")
                break
            except subprocess.CalledProcessError:
                subprocess.run(["git", "rebase", "--abort"], cwd=ROOT, capture_output=True)
                time.sleep(3)
        else:
            print("state push failed after 3 attempts (desk publish still runs below)")

    # build_payload only shows a source's health row when it's a key in `report`: since this run never
    # touches the other 7, give them an empty (still-shown, just no fresh "run" line) entry instead of
    # letting the cloud pipeline's next run be the only thing that keeps their rows from vanishing.
    full_report = {name: {} for name in state.get("health", {})}
    full_report.update(res["report"])
    payload = build_payload(state, full_report, now, profile, res["cities"])
    out = publish(payload)
    print({k: out.get(k) for k in ("ok", "stored", "fresh", "sent")})

    state_, fields = summarize(res["report"], len(res["alerts"]))
    push_status(state_, **fields)


if __name__ == "__main__":
    # Launched via pythonw.exe (the registered logement-leboncoin:// handler): there is no console at all, so
    # sys.stdout/stderr are None by default. Everything printed goes to the log file instead, nothing is lost,
    # just nothing pops up on screen.
    sys.stdout = sys.stderr = open(os.path.join(ROOT, "leboncoin_pc.log"), "w", encoding="utf-8")
    if not acquire_lock():
        print("another run is already in progress; exiting")
        push_status("error", message="another run was already in progress")
        sys.exit(0)
    push_status("running")
    try:
        main()  # run() already reports a blocked fetch as {"status": "blocked"} without raising; an occasional
                # challenge just shows up in the printed report and the pushed status, nothing further to catch here
    except Exception as e:
        push_status("error", message=f"{type(e).__name__}: {e}"[:200])
        raise
    finally:
        release_lock()
