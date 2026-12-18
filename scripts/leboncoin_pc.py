"""Leboncoin from this PC's own IP. Run by hand, or via the "Run Leboncoin now" button on the desk, which opens
this (a logement-leboncoin:// link registered once, pointing straight at this script).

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

from logement import store  # noqa: E402
from logement.config import load_profile  # noqa: E402
from logement.export import build_payload  # noqa: E402
from logement.run import run  # noqa: E402
from logement.sources import leboncoin  # noqa: E402

DESK_URL = os.environ.get("DESK_URL", "https://logement-3168d2.pages.dev")
DEBUG_PORT = 9222
PROFILE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", r"C:\ChromeLeboncoinPC"), "ChromeLeboncoinPC")
STATE_PATH = os.path.join(ROOT, "state", "seen_listings.json")
COOKIE_PATH = os.path.join(ROOT, "leboncoin_cookie.json")  # gitignored: a device-tied session credential, not for the repo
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


def launch_chrome(playwright):
    """A real, normally-launched Chrome with a stable profile (so its DataDome cookie carries over between
    runs instead of starting from a fresh, more suspicious-looking device each time). Returns a connected
    Playwright browser; the caller is responsible for closing it and ending the subprocess."""
    proc = subprocess.Popen(
        [_chrome_exe(), f"--remote-debugging-port={DEBUG_PORT}", f"--user-data-dir={PROFILE_DIR}",
         "--no-first-run", "--no-default-browser-check", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    _wait_ready(DEBUG_PORT)
    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{DEBUG_PORT}")
    browser._leboncoin_pc_proc = proc  # closed by the caller alongside the browser
    return browser


def narrowed_profile(profile):
    """A deep copy with only Leboncoin enabled: the other 7 sources stay untouched by this run entirely."""
    p = copy.deepcopy(profile)
    for name, opts in p["sources"].items():
        opts["enabled"] = name == "leboncoin"
    return p


def git(*args):
    subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True)


def publish(payload):
    token = json.load(open(os.path.join(ROOT, ".vapid.json"), encoding="utf-8"))["push_token"]
    req = urllib.request.Request(
        DESK_URL.rstrip("/") + "/api/ingest", data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"x-push-token": token, "content-type": "application/json", "user-agent": "logement-leboncoin-pc"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def main():
    deep = "--deep" in sys.argv[1:]

    git("pull", "--rebase", "--autostash", "-q")  # start from what the cloud run last saved, so this merges in
                                                   # rather than overwrites; autostash so a dirty tree doesn't crash this
    profile = narrowed_profile(load_profile())
    state = store.load(STATE_PATH)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # Chrome only actually launches if fetch_fast decides it needs to (no cached cookie yet, or DataDome no
    # longer accepts it): most runs instead reuse the cookie from the last real visit over plain HTTP, in
    # under a second. `launched` records what (if anything) got started, so it's torn down correctly below.
    launched = {}

    def lazy_launch_chrome():
        from playwright.sync_api import sync_playwright

        pw_cm = sync_playwright()
        pw = pw_cm.__enter__()
        launched["pw_cm"] = pw_cm
        launched["browser"] = launch_chrome(pw)
        return launched["browser"]

    try:
        fetcher = lambda prof: leboncoin.fetch_fast(prof, lazy_launch_chrome, COOKIE_PATH)  # noqa: E731
        res = run(profile, state, now, fetchers={"leboncoin": fetcher}, deep=deep)
    finally:
        if "browser" in launched:
            try:
                launched["browser"].close()
            finally:
                launched["browser"]._leboncoin_pc_proc.terminate()
                launched["pw_cm"].__exit__(None, None, None)

    for name, r in res["report"].items():
        extra = f" fetched={r['fetched']} kept={r['kept']}" if r["status"] == "ok" else ""
        print(f"{name}: {r['status']}{extra}")
    print(f"new={len(res['alerts'])}")

    store.save(STATE_PATH, state)
    git("add", "--", "state/seen_listings.json")
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode
    if diff != 0:  # something changed: commit and push, same retry-on-conflict shape as save_state.sh
        git("commit", "-q", "-m", f"state: {now} (leboncoin, PC)")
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
    payload = build_payload(state, full_report, now, profile)
    out = publish(payload)
    print({k: out.get(k) for k in ("ok", "stored", "fresh", "sent")})


class _Tee:
    """Everything printed also lands in leboncoin_pc.log, so a run is verifiable afterward, not just trusted by eye."""

    def __init__(self, *streams):
        self.streams = streams

    def write(self, s):
        for stream in self.streams:
            stream.write(s)

    def flush(self):
        for stream in self.streams:
            stream.flush()


if __name__ == "__main__":
    os.system("title Logement: Leboncoin (this PC)")
    log = open(os.path.join(ROOT, "leboncoin_pc.log"), "w", encoding="utf-8")
    sys.stdout = sys.stderr = _Tee(sys.stdout, log)
    try:
        main()  # run() already reports a blocked fetch as {"status": "blocked"} without raising; an occasional
                # challenge just shows up in the printed report above, nothing further to catch here
    finally:
        input("\n---- done, press enter to close ----")  # launched as a visible window: keep it open to read the result
