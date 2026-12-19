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
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", lambda c, p: order.append("fetch") or ["L"])
    saved = []
    out = seloger.fetch_via_browser(_profile(), lambda: FakeBrowser(page), save_cookie=lambda c: order.append("save") or saved.append(c),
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
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", lambda c, p: ["L"])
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
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", lambda c, p: ["L"])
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
