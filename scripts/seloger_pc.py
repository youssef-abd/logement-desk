"""SeLoger cookie capture from this PC, shared with the cloud run.

Opens a real, visible Chrome (its own stable profile, so the DataDome cookie carries over between runs), loads
SeLoger once, moves the cursor and scrolls up and down like a person (seloger.humanize), then lifts the cookie
out, checks it works over plain HTTP, saves it to seloger_cookie.json and shares it with the cloud run as the
SELOGER_COOKIE secret. If a challenge page still shows, finish it by hand in the open window: the script waits.

Usage: python scripts/seloger_pc.py [--keep-open] [--no-share]
Needs: Chrome installed, `gh` logged in (for the secret), profile.json (its sources.seloger.urls, when set, is
       the first page visited and the one used to check the cookie).
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

from logement.config import load_profile  # noqa: E402
from logement.errors import Blocked  # noqa: E402
from logement.sources import seloger  # noqa: E402

GITHUB_REPO = "youssef-abd/logement-desk"
DEBUG_PORT = 9223  # not Leboncoin's 9222: the two scripts can never fight over one port or profile
PROFILE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", r"C:\ChromeSelogerPC"), "ChromeSelogerPC")
COOKIE_PATH = os.path.join(ROOT, "seloger_cookie.json")  # gitignored: a device-tied session credential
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
    proc = subprocess.Popen(
        [_chrome_exe(), f"--remote-debugging-port={DEBUG_PORT}", f"--user-data-dir={PROFILE_DIR}",
         "--no-first-run", "--no-default-browser-check", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    _wait_ready(DEBUG_PORT)
    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{DEBUG_PORT}")
    browser._seloger_pc_proc = proc
    return browser


def share_cookie_with_cloud(cookie):
    """Best-effort, like the Leboncoin one: a human running this is what puts a credential in the cloud."""
    try:
        subprocess.run(["gh", "secret", "set", "SELOGER_COOKIE", "-R", GITHUB_REPO], input=cookie,
                       capture_output=True, text=True, check=True)
        return True
    except Exception as e:
        print(f"could not share the cookie with the cloud run: {e}")
        return False


def main():
    profile = load_profile()
    profile.setdefault("sources", {}).setdefault("seloger", {})
    captured = {}
    launched = {}

    def lazy_launch():
        from playwright.sync_api import sync_playwright

        pw_cm = sync_playwright()
        launched["pw_cm"] = pw_cm
        launched["browser"] = launch_chrome(pw_cm.__enter__())
        return launched["browser"]

    def save(cookie, identity=None):
        captured["cookie"], captured["identity"] = cookie, identity
        json.dump({"cookie": cookie, "identity": identity}, open(COOKIE_PATH, "w", encoding="utf-8"))

    print("opening Chrome, loading SeLoger, moving the cursor and scrolling...")
    verified = None
    try:
        try:
            listings = seloger.fetch_via_browser(profile, lazy_launch, save_cookie=save)
            verified = len(listings)
        except Blocked as e:
            print(f"blocked: {e}")
        except Exception as e:
            # no search url configured yet, or the page shape changed: the cookie itself may still be good
            print(f"cookie captured but not verified over plain HTTP: {type(e).__name__}: {e}")
    finally:
        if "browser" in launched and "--keep-open" not in sys.argv[1:]:
            try:
                launched["browser"].close()
            finally:
                launched["browser"]._seloger_pc_proc.terminate()
                launched["pw_cm"].__exit__(None, None, None)

    if not captured:
        print("no cookie captured")
        return 1
    names = [p.split("=", 1)[0] for p in captured["cookie"].split("; ")]
    print(f"captured {len(names)} cookies ({'datadome present' if 'datadome' in names else 'NO datadome cookie'})")
    if verified is not None:
        print(f"plain-HTTP check OK: {verified} listings")
    bundle = json.dumps({"cookie": captured["cookie"], "identity": captured.get("identity")})  # the cloud replays with the browser's identity too
    shared = share_cookie_with_cloud(bundle) if "datadome" in names and "--no-share" not in sys.argv[1:] else False
    print("shared with the cloud run" if shared else "not shared with the cloud run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
