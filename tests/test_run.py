import json

import pytest

from factories import make_listing
from logement import store
from logement.errors import Blocked, DriftError
from logement.run import check_drift, run

NOW = "2026-11-15T10:00:00+00:00"


def profile_with(profile, *enabled):
    for name, opts in profile["sources"].items():
        opts["enabled"] = name in enabled
    return profile


def ok_fetcher(*listings):
    return lambda profile: list(listings)


def test_one_failing_source_does_not_stop_the_others(profile):
    p = profile_with(profile, "bienici", "leboncoin")
    def boom(_):
        raise RuntimeError("secret detail that must not be stored")
    state = store.empty()
    res = run(p, state, NOW, fetchers={"bienici": ok_fetcher(make_listing()), "leboncoin": boom})
    assert res["report"]["bienici"]["status"] == "ok"
    assert res["report"]["leboncoin"] == {"status": "error", "error": "RuntimeError"}
    assert [a.key for a in res["alerts"]] == ["bienici:a1"]
    assert res["run_failed"] is False
    assert state["health"]["leboncoin"]["last_error"] == "RuntimeError"


def test_all_sources_failing_fails_the_run(profile):
    p = profile_with(profile, "bienici")
    def boom(_):
        raise RuntimeError
    assert run(p, store.empty(), NOW, fetchers={"bienici": boom})["run_failed"] is True


def test_blocked_source_is_retried_once_then_succeeds(profile):
    p = profile_with(profile, "bienici")
    calls, waits = [], []
    def flaky(_):
        calls.append(1)
        if len(calls) == 1:
            raise Blocked("403")
        return [make_listing()]
    res = run(p, store.empty(), NOW, fetchers={"bienici": flaky}, sleep=waits.append)
    assert len(calls) == 2 and waits == [p["poll"]["retry_wait_s"]]
    assert res["report"]["bienici"]["status"] == "ok"


def test_repeated_blocks_trigger_a_cooldown_and_then_resume(profile):
    p = profile_with(profile, "bienici")
    p["poll"].update(cooldown_after=2, cooldown_base_min=60)
    def blocked(_):
        raise Blocked("403")
    state = store.empty()
    fetchers = {"bienici": blocked}
    run(p, state, NOW, fetchers=fetchers, sleep=lambda s: None)
    run(p, state, NOW, fetchers=fetchers, sleep=lambda s: None)
    assert state["health"]["bienici"]["cooldown_until"] == "2026-11-15T11:00:00+00:00"
    before = json.dumps(state, sort_keys=True)
    res = run(p, state, "2026-11-15T10:30:00+00:00", fetchers=fetchers, sleep=lambda s: None)
    assert res["report"]["bienici"]["status"] == "cooldown"
    assert json.dumps(state, sort_keys=True) == before
    fetchers["bienici"] = ok_fetcher(make_listing())
    res = run(p, state, "2026-11-15T11:01:00+00:00", fetchers=fetchers, sleep=lambda s: None)
    assert res["report"]["bienici"]["status"] == "ok"
    assert state["health"]["bienici"]["cooldown_until"] is None


def test_cooldown_doubles_on_each_failed_probe_up_to_the_cap_and_a_deep_only_source_starts_longer(profile):
    from logement.run import cooldown_minutes
    poll = {"cooldown_base_min": 30, "deep_cooldown_base_min": 90, "cooldown_max_min": 180}
    assert [cooldown_minutes(poll, n, False) for n in (1, 2, 3, 4)] == [30, 60, 120, 180]
    assert [cooldown_minutes(poll, n, True) for n in (1, 2, 3)] == [90, 180, 180]
    assert cooldown_minutes({}, 1, False) == 30  # a profile that never mentions the keys (the cloud secret) still backs off

    p = profile_with(profile, "bienici")
    p["poll"].update(cooldown_after=2, cooldown_base_min=60)
    def blocked(_):
        raise Blocked("403")
    state = store.empty()
    for _ in range(2):
        run(p, state, NOW, fetchers={"bienici": blocked}, sleep=lambda s: None)
    h = state["health"]["bienici"]
    assert h["cooldown_level"] == 1 and h["cooldown_until"] == "2026-11-15T11:00:00+00:00"
    run(p, state, "2026-11-15T11:01:00+00:00", fetchers={"bienici": blocked}, sleep=lambda s: None)  # ONE failed probe is enough now
    assert h["cooldown_level"] == 2 and h["cooldown_until"] == "2026-11-15T13:01:00+00:00"


def test_backoff_eases_one_step_per_three_good_runs_and_recovery_is_reported_once(profile):
    p = profile_with(profile, "bienici")
    p["poll"].update(cooldown_after=1, cooldown_base_min=10)
    def blocked(_):
        raise Blocked("403")
    state = store.empty()
    for n in range(3):  # three blocked runs = failing (fail_threshold 3), with cooldowns in between
        run(p, state, f"2026-11-15T{10 + n}:00:00+00:00", fetchers={"bienici": blocked}, sleep=lambda s: None)
    h = state["health"]["bienici"]
    assert h["consecutive_failures"] >= p["health"]["fail_threshold"] and h["cooldown_level"] == 3
    good = {"bienici": ok_fetcher(make_listing())}
    res = run(p, state, "2026-11-15T14:00:00+00:00", fetchers=good, sleep=lambda s: None)
    assert res["recovered"] == ["bienici"] and h["cooldown_level"] == 3  # back, but still cautious
    res = run(p, state, "2026-11-15T14:10:00+00:00", fetchers=good, sleep=lambda s: None)
    assert res["recovered"] == []  # said once
    run(p, state, "2026-11-15T14:20:00+00:00", fetchers=good, sleep=lambda s: None)
    assert h["cooldown_level"] == 2 and h["ok_streak"] == 0
    from logement.run import back_text
    assert back_text(["bienici", "leboncoin"]) == "bienici is back."  # Leboncoin stays silent


def test_a_persistently_failing_source_stops_changing_state(profile):
    p = profile_with(profile, "bienici")
    def boom(_):
        raise RuntimeError
    state = store.empty()
    for _ in range(p["health"]["fail_threshold"] + 1):
        run(p, state, NOW, fetchers={"bienici": boom})
    before = json.dumps(state, sort_keys=True)
    run(p, state, NOW, fetchers={"bienici": boom})
    assert json.dumps(state, sort_keys=True) == before


def test_failure_threshold_is_reported_once(profile):
    p = profile_with(profile, "bienici")
    p["health"]["fail_threshold"] = 2
    def boom(_):
        raise RuntimeError
    state = store.empty()
    assert run(p, state, NOW, fetchers={"bienici": boom})["newly_failing"] == []
    assert run(p, state, NOW, fetchers={"bienici": boom})["newly_failing"] == ["bienici"]
    assert run(p, state, NOW, fetchers={"bienici": boom})["newly_failing"] == []
    assert run(p, state, NOW, fetchers={"bienici": boom})["failing"] == ["bienici"]


def test_drift_is_an_error_not_an_empty_result(profile):
    p = profile_with(profile, "bienici")
    broken = [make_listing(source_id=f"x{i}", rent_cc=None) for i in range(6)]
    res = run(p, store.empty(), NOW, fetchers={"bienici": ok_fetcher(*broken)})
    assert res["report"]["bienici"] == {"status": "error", "error": "DriftError"}


def test_check_drift_ignores_small_samples_and_healthy_data():
    check_drift([make_listing(rent_cc=None)], 0.5)
    check_drift([make_listing(source_id=str(i)) for i in range(6)], 0.5)
    with pytest.raises(DriftError):
        check_drift([make_listing(source_id=str(i), url="") for i in range(6)], 0.5)


def test_filters_and_flags_are_applied_before_state(profile):
    p = profile_with(profile, "bienici")
    good = make_listing(source_id="g", description="Visale accepté")
    too_dear = make_listing(source_id="d", rent_cc=p["max_rent_cc"] + 500)
    res = run(p, store.empty(), NOW, fetchers={"bienici": ok_fetcher(good, too_dear)})
    assert [a.key for a in res["alerts"]] == ["bienici:g"]
    assert res["alerts"][0].flags == ["visale"] and res["alerts"][0].found_by == "bienici"
    assert res["report"]["bienici"] == {"status": "ok", "fetched": 2, "kept": 1}


def test_odd_value_from_one_source_does_not_crash_the_run(profile):
    p = profile_with(profile, "bienici", "leboncoin")
    odd = make_listing(source="bienici", source_id="o1", rent_cc="450")
    res = run(p, store.empty(), NOW, fetchers={"bienici": ok_fetcher(odd), "leboncoin": ok_fetcher(make_listing(source="leboncoin", source_id="l1"))})
    assert res["report"]["bienici"] == {"status": "error", "error": "TypeError"}
    assert res["report"]["leboncoin"]["status"] == "ok"
    assert [a.key for a in res["alerts"]] == ["leboncoin:l1"]


def test_an_empty_result_is_an_error_and_never_makes_listings_stale(profile):
    p = profile_with(profile, "bienici")
    state = store.empty()
    run(p, state, NOW, fetchers={"bienici": ok_fetcher(make_listing())})
    later = "2026-11-15T23:00:00+00:00"  # 13 hours later, past stale_after_minutes
    res = run(p, state, later, fetchers={"bienici": ok_fetcher()})
    assert res["report"]["bienici"] == {"status": "error", "error": "EmptyResult"}
    assert state["listings"]["bienici:a1"]["status"] == "active"
    assert state["health"]["bienici"]["consecutive_failures"] == 1


def test_deep_flag_is_passed_to_fetchers_only_when_set(profile):
    profile_with(profile, "bienici")
    seen = []
    def fetcher(p):
        seen.append(p.get("deep", False))
        return [make_listing(source="bienici", source_id="1")]
    run(profile, {}, NOW, fetchers={"bienici": fetcher}, deep=True)
    run(profile, {}, NOW, fetchers={"bienici": fetcher})
    assert seen == [True, False]


def test_deep_only_sources_are_skipped_on_light_runs_and_run_on_deep_runs(profile):
    p = profile_with(profile, "bienici", "leboncoin")
    p["sources"]["leboncoin"]["deep_only"] = True
    fetchers = {"bienici": ok_fetcher(make_listing()), "leboncoin": ok_fetcher(make_listing(source="leboncoin", source_id="l1"))}
    light = run(p, store.empty(), NOW, fetchers=fetchers)
    assert light["report"]["leboncoin"] == {"status": "skipped"} and light["report"]["bienici"]["status"] == "ok"
    assert run(p, store.empty(), NOW, fetchers=fetchers, deep=True)["report"]["leboncoin"]["status"] == "ok"


def test_only_listings_that_meet_the_owners_criteria_raise_alerts_but_all_are_kept(profile):
    p = profile_with(profile, "bienici")
    p["collect"] = {"max_rent_cc": 1200, "near_miss_margin": 0, "furnished": "any", "kinds": {"allowed": ["studio", "t1", "t2", "t3+", "room", "coloc"], "max_surface_for_t1": 60}}
    seen = {}
    def fetch(prof):
        seen["max"] = prof["max_rent_cc"]
        return [make_listing(source_id="cheap", rent_cc=500.0), make_listing(source_id="dear", rent_cc=950.0)]
    state = store.empty()
    res = run(p, state, NOW, fetchers={"bienici": fetch})
    assert seen["max"] == 1200  # the source is asked with the wide net
    assert [a.key for a in res["alerts"]] == ["bienici:cheap"]
    assert set(state["listings"]) == {"bienici:cheap", "bienici:dear"} and state["listings"]["bienici:dear"]["listing"]["match"] is False


def test_alert_text_names_the_cookie_fix_for_seloger_and_skips_leboncoin():
    from logement.run import alert_text
    assert "Refresh Leboncoin + SeLoger" in alert_text(["seloger"])
    assert alert_text(["leboncoin"]) is None  # blocked in the cloud by design: not worth a ping
    both = alert_text(["leboncoin", "seloger", "paruvendu"]).split("\n")
    assert len(both) == 2 and both[1].startswith("paruvendu")
    assert alert_text([]) is None


def test_a_source_with_no_address_in_any_wanted_city_is_skipped_not_failing(profile):
    """SeLoger has only the home city's address: when the desk wants only another city it has nothing to ask,
    which must not count as a failure (it sent a false "cookie expired" phone alert before)."""
    p = profile_with(profile, "bienici", "leboncoin")
    p["health"]["fail_threshold"] = 1
    registry = {"nanterre-92": {"key": "nanterre-92", "name": "Nanterre", "dept": "92", "postal_codes": ["92000"], "lat": 48.89, "lng": 2.2,
                                "sources": {"bienici": {"zone_ids": ["x"]}}}}
    called = []
    state = store.empty()
    for _ in range(3):
        res = run(p, state, NOW, fetchers={"bienici": ok_fetcher(make_listing()), "leboncoin": lambda _: called.append(1) or []},
                  cities=["nanterre-92"], registry=registry)
    assert called == []  # never even asked
    assert res["report"]["leboncoin"] == {"status": "n/a"}
    assert res["newly_failing"] == [] and res["failing"] == [] and res["run_failed"] is False
    assert state["health"].get("leboncoin", {}).get("consecutive_failures", 0) == 0


def test_strict_counts_only_sources_a_cloud_runner_should_answer():
    from logement.run import strict_failures
    report = {"bienici": {"status": "ok"}, "pap": {"status": "skipped"}, "leboncoin": {"status": "blocked"}, "seloger": {"status": "blocked"},
              "foncia": {"status": "blocked"}, "paruvendu": {"status": "error"}, "immojeune": {"status": "cooldown"}, "x": {"status": "n/a"}}
    assert strict_failures(report) == ["foncia", "immojeune", "paruvendu"]
    assert strict_failures({"bienici": {"status": "ok"}, "pap": {"status": "skipped"}}) == []


def test_a_source_that_needs_a_deep_run_is_skipped_quietly_on_a_light_run(profile):
    """SeLoger's expired cookie on a light run is expected (only the hourly deep sweep has a browser): it must not count towards the
    3-failure phone alert, which kept saying 'cookie expired' while the deep sweeps were working."""
    from logement.errors import NotThisRun
    p = profile_with(profile, "bienici", "leboncoin")  # the example profile has no seloger; any source raising NotThisRun behaves the same
    p["health"]["fail_threshold"] = 1

    def needs_deep(_):
        raise NotThisRun("no cookie")
    state = store.empty()
    for _ in range(3):
        res = run(p, state, NOW, fetchers={"bienici": ok_fetcher(make_listing()), "leboncoin": needs_deep})
    assert res["report"]["leboncoin"] == {"status": "skipped"}
    assert res["newly_failing"] == [] and res["failing"] == [] and res["run_failed"] is False
    assert state["health"].get("leboncoin", {}).get("consecutive_failures", 0) == 0
