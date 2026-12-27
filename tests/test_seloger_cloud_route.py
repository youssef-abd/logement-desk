"""SeLoger cloud entry point: cookie first, the Scrapling browser as the fallback on deep sweeps only."""
import sys
import types

import pytest

from logement.errors import Blocked
from logement.sources import seloger

PROFILE = {"max_photos": 2, "deep": False, "sources": {"seloger": {"urls": ["https://www.seloger.com/x"], "deep_pages": 2}}}


def test_light_run_without_a_cookie_stays_blocked_and_never_opens_a_browser(monkeypatch):
    monkeypatch.delenv("SELOGER_COOKIE", raising=False)
    monkeypatch.setattr(seloger, "fetch_with_browser", lambda p: pytest.fail("no browser on a light run"))
    from logement.errors import NotThisRun
    with pytest.raises(NotThisRun):
        seloger.fetch(dict(PROFILE))


def test_deep_run_falls_back_to_the_browser_when_there_is_no_cookie_or_it_expired(monkeypatch):
    monkeypatch.setattr(seloger, "fetch_with_browser", lambda p: ["from-browser"])
    deep = dict(PROFILE, deep=True)
    monkeypatch.delenv("SELOGER_COOKIE", raising=False)
    assert seloger.fetch(deep) == ["from-browser"]
    monkeypatch.setenv("SELOGER_COOKIE", "datadome=x")

    def stale(cookie, profile, identity=None):
        raise Blocked("HTTP 403")
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", stale)
    assert seloger.fetch(deep) == ["from-browser"]
    from logement.errors import NotThisRun
    with pytest.raises(NotThisRun):  # the same stale cookie on a light run: not this run, no browser
        seloger.fetch(dict(PROFILE))


def test_a_working_cookie_is_used_without_the_browser(monkeypatch):
    monkeypatch.setenv("SELOGER_COOKIE", '{"cookie": "datadome=x", "identity": null}')
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", lambda c, p, i=None: ["from-cookie"])
    monkeypatch.setattr(seloger, "fetch_with_browser", lambda p: pytest.fail("cookie worked"))
    assert seloger.fetch(dict(PROFILE, deep=True)) == ["from-cookie"]


def test_the_browser_route_reads_the_embedded_listings_and_refuses_a_403(monkeypatch):
    class Page:
        def __init__(self, status, html):
            self.status, self.html_content = status, html

    class Sess:
        pages = []

        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def fetch(self, url, **kw):
            return Sess.pages.pop(0)
    fake = types.ModuleType("scrapling.fetchers")
    fake.StealthySession = Sess
    monkeypatch.setitem(sys.modules, "scrapling", types.ModuleType("scrapling"))
    monkeypatch.setitem(sys.modules, "scrapling.fetchers", fake)
    monkeypatch.setattr(seloger, "SLEEP", lambda s: None)
    from logement import headed
    monkeypatch.setattr(headed, "SLEEP", lambda s: None)
    Sess.pages = [Page(403, "x")] * 3
    with pytest.raises(Blocked):
        seloger.fetch_with_browser(dict(PROFILE))
    Sess.pages = [Page(200, "<html>nothing here</html>")]
    with pytest.raises(Exception, match="embedded listing data"):
        seloger.fetch_with_browser(dict(PROFILE))


def test_light_run_with_a_dead_cookie_is_not_this_run_rather_than_a_failure(monkeypatch):
    from logement.errors import NotThisRun
    monkeypatch.setenv("SELOGER_COOKIE", "datadome=x")

    def stale(cookie, profile, identity=None):
        raise Blocked("HTTP 403")
    monkeypatch.setattr(seloger, "fetch_with_cached_cookie", stale)
    with pytest.raises(NotThisRun):
        seloger.fetch(dict(PROFILE))
