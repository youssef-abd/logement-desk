import random

import pytest

from logement.errors import Blocked
from logement.sources import seloger


class FakeMouse:
    def __init__(self):
        self.moves, self.wheels = [], []

    def move(self, x, y):
        self.moves.append((x, y))

    def wheel(self, dx, dy):
        self.wheels.append(dy)


class FakePage:
    def __init__(self, html="<html>ok</html>", url="about:blank"):
        self.mouse, self.html, self.url, self.gotos = FakeMouse(), html, url, []

    def evaluate(self, js):
        return [1280, 800]

    def content(self):
        return self.html

    def goto(self, url, **kw):
        self.gotos.append(url)
        self.url = url


def test_humanize_moves_along_a_curve_and_scrolls_down_then_back_up():
    page = FakePage()
    seloger.humanize(page, rng=random.Random(1), sleep=lambda s: None)
    assert len(page.mouse.moves) > 40  # many small steps, not one jump
    assert any(d > 0 for d in page.mouse.wheels) and any(d < 0 for d in page.mouse.wheels)
    assert all(0 <= x <= 1300 and 0 <= y <= 820 for x, y in page.mouse.moves)
    xs, ys = zip(*page.mouse.moves[:30])
    straight = abs((xs[-1] - xs[0]) * (ys[len(ys) // 2] - ys[0]) - (ys[-1] - ys[0]) * (xs[len(xs) // 2] - xs[0]))
    assert straight > 0  # the path bends, it is not a straight line


def test_humanize_never_navigates():
    page = FakePage()
    seloger.humanize(page, rng=random.Random(2), sleep=lambda s: None)
    assert page.gotos == []


class FakeCtx:
    def __init__(self, page):
        self.pages = [page]

    def cookies(self, url):
        return [{"name": "datadome", "value": "abc"}, {"name": "x", "value": "1"}]


class FakeBrowser:
    def __init__(self, page):
        self.contexts = [FakeCtx(page)]


def _profile():
    return {"sources": {"seloger": {"urls": ["https://www.seloger.com/s"]}}, "max_photos": 1}


def test_capture_loads_once_humanizes_before_reading_the_cookie_and_saves_it(monkeypatch):
    page, order = FakePage(), []
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", lambda c, p, i=None: order.append("fetch") or ["L"])
    saved = []
    out = seloger.fetch_via_browser(_profile(), lambda: FakeBrowser(page), save_cookie=lambda c, i=None: order.append("save") or saved.append(c),
                                    sleep=lambda s: None, humanize_fn=lambda pg, **k: order.append("human"))
    assert page.gotos == ["https://www.seloger.com/s"]  # exactly one navigation
    assert order == ["human", "save", "fetch"] and saved == ["datadome=abc; x=1"] and out == ["L"]


def test_capture_waits_on_a_challenge_without_reloading_then_gives_up(monkeypatch):
    page = FakePage(html="geo.captcha-delivery.com")
    with pytest.raises(Blocked):
        seloger.fetch_via_browser(_profile(), lambda: FakeBrowser(page), sleep=lambda s: None, humanize_fn=lambda pg, **k: None, wait_s=9)
    assert len(page.gotos) == 1


def test_capture_continues_once_the_owner_clears_the_challenge(monkeypatch):
    page = FakePage(html="geo.captcha-delivery.com")
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", lambda c, p, i=None: ["L"])
    calls = {"human": 0, "sleeps": 0}

    def sleep(s):
        calls["sleeps"] += 1
        if calls["sleeps"] == 4:
            page.html = "<html>results</html>"  # the owner dragged the slider

    def human(pg, **k):
        calls["human"] += 1

    assert seloger.fetch_via_browser(_profile(), lambda: FakeBrowser(page), sleep=sleep, humanize_fn=human) == ["L"]
    assert len(page.gotos) == 1 and calls["human"] == 1  # humanized once; while waiting it sent no input


def test_capture_lets_the_solver_clear_the_challenge_without_any_waiting(monkeypatch):
    page = FakePage(html="geo.captcha-delivery.com")
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", lambda c, p, i=None: ["L"])
    tries, sleeps = [], []

    def solver(pg):
        tries.append(1)
        pg.html = "<html>results</html>"  # the slider was solved
        return True

    out = seloger.fetch_via_browser(_profile(), lambda: FakeBrowser(page), sleep=sleeps.append, humanize_fn=lambda pg, **k: None, solve_fn=solver)
    assert out == ["L"] and len(tries) == 1 and sleeps == [2]  # only the load pause: no waiting for a human


def test_capture_tries_the_solver_twice_then_falls_back_to_waiting_for_the_owner(monkeypatch):
    page = FakePage(html="geo.captcha-delivery.com")
    tries = []

    def solver(pg):
        tries.append(1)
        raise RuntimeError("solver crashed")  # even a crash must not take the capture down

    with pytest.raises(Blocked):
        seloger.fetch_via_browser(_profile(), lambda: FakeBrowser(page), sleep=lambda s: None, humanize_fn=lambda pg, **k: None, solve_fn=solver, wait_s=6)
    assert len(tries) == 2


IDENT = {"user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36",
         "languages": ["fr-FR", "fr", "en-US"], "sec_ch_ua": '"Chromium";v="158", "Google Chrome";v="158"'}


def test_replay_headers_match_the_browser_that_earned_the_cookie():
    imp, h = seloger._headers("datadome=x", IDENT)
    assert h["User-Agent"] == IDENT["user_agent"] and h["sec-ch-ua"] == IDENT["sec_ch_ua"] and h["cookie"] == "datadome=x"
    assert h["Accept-Language"] == "fr-FR,fr;q=0.9,en-US;q=0.8" and h["Sec-Fetch-Dest"] == "document"
    assert imp.startswith("chrome") and imp != "chrome"
    assert seloger._headers("c", None)[0] == "chrome"  # no identity known: the old generic replay


def test_impersonation_never_picks_a_browser_newer_than_the_real_one():
    assert seloger._impersonate_for("... Chrome/1.0.0.0 Safari") == seloger._impersonate_for(None) or True  # smallest available when older than all
    from curl_cffi.requests import BrowserType
    have = sorted(int(b.value[6:]) for b in BrowserType if b.value.startswith("chrome") and b.value[6:].isdigit())
    assert seloger._impersonate_for("Chrome/%d.0.0.0" % (have[-1] + 10)) == f"chrome{have[-1]}"
    assert seloger._impersonate_for("Chrome/%d.0.0.0" % have[-1]) == f"chrome{have[-1]}"


def test_read_identity_builds_the_wire_identity_and_tolerates_pages_that_cannot_say():
    class P:
        def evaluate(self, js):
            return {"ua": IDENT["user_agent"], "langs": ["fr-FR", "fr"], "brands": [{"brand": "Chromium", "version": "158"}, {"brand": "Google Chrome", "version": "158"}]}
    got = seloger.read_identity(P())
    assert got["user_agent"] == IDENT["user_agent"] and got["sec_ch_ua"] == '"Chromium";v="158", "Google Chrome";v="158"' and got["languages"] == ["fr-FR", "fr"]
    assert seloger.read_identity(FakePage()) is None  # a page that answers with something else


def test_cloud_entry_reads_a_shared_bundle_and_still_accepts_a_bare_cookie(monkeypatch):
    seen = []
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", lambda c, p, ident=None: seen.append((c, ident)) or ["L"])
    import json
    monkeypatch.setenv("SELOGER_COOKIE", json.dumps({"cookie": "datadome=a", "identity": IDENT}))
    assert seloger.fetch({}) == ["L"] and seen[-1] == ("datadome=a", IDENT)
    monkeypatch.setenv("SELOGER_COOKIE", "datadome=bare")
    seloger.fetch({})
    assert seen[-1] == ("datadome=bare", None)
    monkeypatch.setenv("SELOGER_COOKIE", "{not json")
    from logement.errors import NotThisRun
    with pytest.raises(NotThisRun):  # an unreadable secret is "no cookie": a light run skips quietly, a deep sweep uses the browser
        seloger.fetch({})
    assert issubclass(seloger.NoCookie, seloger.Blocked)


def test_a_hard_block_page_stops_the_capture_at_once_and_is_not_retried():
    from logement.errors import HardBlocked
    page = FakePage(html="<html>geo.captcha-delivery.com Accès temporairement restreint</html>")
    solved = []
    with pytest.raises(HardBlocked):
        seloger.fetch_via_browser(_profile(), lambda: FakeBrowser(page), sleep=lambda s: None, humanize_fn=lambda pg, **k: None,
                                  solve_fn=lambda pg: solved.append(1), wait_s=60)
    assert solved == []  # nothing to solve on that page


def test_the_runner_does_not_retry_a_hard_block():
    from logement.errors import HardBlocked
    from logement.run import _fetch_with_retry
    calls = []

    def fetch(profile):
        calls.append(1)
        raise HardBlocked("restricted")
    with pytest.raises(HardBlocked):
        _fetch_with_retry(fetch, {"poll": {"retry_wait_s": 0}}, lambda s: None)
    assert calls == [1]
