"""scripts/leboncoin_pc.py is a standalone script, not part of the logement package, but its single-instance
lock is simple, pure logic worth testing directly: a race here means two Chrome launches fight over the same
profile directory and debug port (seen for real in testing) rather than one cleanly skipping."""
import importlib.util
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location("leboncoin_pc", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "leboncoin_pc.py"))
leboncoin_pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leboncoin_pc)


def test_a_second_instance_is_refused_while_the_first_lock_is_fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(leboncoin_pc, "LOCK_PATH", str(tmp_path / "x.lock"))
    assert leboncoin_pc.acquire_lock() is True
    assert leboncoin_pc.acquire_lock() is False  # the exact race seen in testing: a second near-simultaneous launch


def test_an_old_lock_is_treated_as_a_crashed_previous_run_not_a_live_one(tmp_path, monkeypatch):
    lock = tmp_path / "x.lock"
    monkeypatch.setattr(leboncoin_pc, "LOCK_PATH", str(lock))
    monkeypatch.setattr(leboncoin_pc, "LOCK_MAX_AGE", 0.05)
    assert leboncoin_pc.acquire_lock() is True
    time.sleep(0.1)
    assert leboncoin_pc.acquire_lock() is True  # stale now: treated as a crash, not a live second instance


def test_release_frees_it_for_the_next_run(tmp_path, monkeypatch):
    monkeypatch.setattr(leboncoin_pc, "LOCK_PATH", str(tmp_path / "x.lock"))
    assert leboncoin_pc.acquire_lock() is True
    leboncoin_pc.release_lock()
    assert leboncoin_pc.acquire_lock() is True
    leboncoin_pc.release_lock()  # idempotent: removing an already-removed lock must not raise
    leboncoin_pc.release_lock()


def test_push_cookie_secret_reads_the_cookie_and_shells_out_to_gh(tmp_path, monkeypatch):
    cookie_path = tmp_path / "cookie.json"
    cookie_path.write_text('{"cookie": "datadome=abc123"}', encoding="utf-8")
    monkeypatch.setattr(leboncoin_pc, "COOKIE_PATH", str(cookie_path))
    calls = []
    monkeypatch.setattr(leboncoin_pc.subprocess, "run", lambda *a, **k: calls.append((a, k)))
    leboncoin_pc.push_cookie_secret()
    assert calls[0][0][0] == ["gh", "secret", "set", "LBC_COOKIE", "-R", leboncoin_pc.GITHUB_REPO]
    assert calls[0][1]["input"] == "datadome=abc123"


def test_push_cookie_secret_is_best_effort_and_never_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(leboncoin_pc, "COOKIE_PATH", str(tmp_path / "missing.json"))
    leboncoin_pc.push_cookie_secret()  # no cookie file at all: must not raise


def test_summarize_is_ok_when_one_site_got_through_and_names_each():
    rep = {"leboncoin": {"status": "blocked"}, "seloger": {"status": "ok", "fetched": 30, "kept": 17}, "logicimmo": {"status": "blocked"}, "easylogement": {"status": "blocked"}}
    state, f = leboncoin_pc.summarize(rep, 4)
    assert state == "ok" and (f["fetched"], f["kept"], f["new"]) == (30, 17, 4)
    assert f["message"] == "Leboncoin: blocked · SeLoger: ok 17/30 · Logic-Immo: blocked · EasyLogement: blocked"
    rep["pap"] = {"status": "ok", "fetched": 14, "kept": 9}
    assert leboncoin_pc.summarize(rep, 4)[1]["message"].endswith("PAP: ok 9/14")


def test_summarize_blocked_only_when_both_blocked_otherwise_error():
    rep = {n: {"status": "blocked"} for n in ("leboncoin", "seloger", "logicimmo", "easylogement")}
    assert leboncoin_pc.summarize(rep, 0)[0] == "blocked"
    rep2 = {"leboncoin": {"status": "blocked"}, "seloger": {"status": "error"}, "logicimmo": {"status": "blocked"}, "easylogement": {"status": "blocked"}}
    assert leboncoin_pc.summarize(rep2, 0)[0] == "error"
    assert leboncoin_pc.summarize({}, 0)[0] == "error"


def test_narrowed_profile_enables_only_the_pc_sources():
    prof = {"sources": {n: {"enabled": True} for n in ("bienici", "leboncoin", "seloger", "logicimmo", "pap")}}
    out = leboncoin_pc.narrowed_profile(prof)
    assert {n for n, o in out["sources"].items() if o["enabled"]} == {"leboncoin", "seloger", "logicimmo", "pap"}  # the fixture has no easylogement
    assert out["sources"]["pap"]["deep_only"] is False and out["sources"]["pap"]["scrapling"] is False  # PAP runs every time here, through the relay
    prof2 = {"sources": {"logicimmo": {"enabled": True, "deep_only": True}, "seloger": {"enabled": True, "deep_only": True}}}
    assert all(o["deep_only"] is False for o in leboncoin_pc.narrowed_profile(prof2)["sources"].values())  # a cloud deep-only flag must not skip them on the button
    assert prof["sources"]["bienici"]["enabled"] is True  # the original is untouched
