import json
import random
from datetime import date, datetime
from zoneinfo import ZoneInfo

import alert
from alert import close_reason, evaluate, in_alert_window, is_optimal, next_state
import pytest

from flair import CLOSE_LINES, LINES, WEATHER_LINES, build_message, holiday_for, weather_kind

TZ = ZoneInfo("America/Toronto")
GOOD = {"temp": 19, "humidity": 50, "dew_point": 8, "precip": 0, "wind": 10,
        "min_temp_soon": 17, "rain_soon": False}


def at(h, m=0, day=22):  # Oct 22 2026 = Thursday, Oct 24 = Saturday
    return datetime(2026, 10, day, h, m, tzinfo=TZ)


@pytest.fixture(autouse=True)
def _test_home_location(monkeypatch):
    """The real location lives in GitHub secrets; tests use a generic spot."""
    monkeypatch.setitem(alert.CONFIG, "lat", 45.50)
    monkeypatch.setitem(alert.CONFIG, "lon", -73.57)
    # main() runs at a fixed awake time, so results don't depend on the wall clock
    monkeypatch.setattr(alert, "_now", lambda cfg=alert.CONFIG: at(12))
    # CI sets GITHUB_ACTIONS=true; tests must behave the same locally and on the runner
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def test_good_moment_passes():
    assert evaluate(at(12), GOOD)[0]
    assert evaluate(at(17), GOOD)[0]


def test_weekday_slots():
    assert in_alert_window(at(12, 0))
    assert in_alert_window(at(12, 29))
    assert not in_alert_window(at(12, 30))
    assert in_alert_window(at(17, 0))
    assert not in_alert_window(at(17, 30))
    assert not in_alert_window(at(8, 0))
    assert not in_alert_window(at(23, 0))


def test_weekend_window():
    assert in_alert_window(at(10, 0, day=24))
    assert in_alert_window(at(21, 59, day=24))
    assert not in_alert_window(at(9, 59, day=24))
    assert not in_alert_window(at(22, 0, day=24))


def test_temp_edges():
    assert evaluate(at(12), {**GOOD, "temp": 15})[0]
    assert evaluate(at(12), {**GOOD, "temp": 22})[0]
    assert not evaluate(at(12), {**GOOD, "temp": 14.9})[0]
    assert not evaluate(at(12), {**GOOD, "temp": 22.1})[0]


def test_humidity_edges():
    assert evaluate(at(12), {**GOOD, "humidity": 65})[0]
    assert evaluate(at(12), {**GOOD, "humidity": 30})[0]
    assert not evaluate(at(12), {**GOOD, "humidity": 65.1})[0]
    assert not evaluate(at(12), {**GOOD, "humidity": 29.9})[0]


def test_dew_precip_wind():
    assert not evaluate(at(12), {**GOOD, "dew_point": 15})[0]
    assert not evaluate(at(12), {**GOOD, "precip": 0.1})[0]
    assert not evaluate(at(12), {**GOOD, "wind": 30})[0]


def test_no_open_when_rain_or_cold_coming():
    assert not evaluate(at(12), {**GOOD, "rain_soon": True})[0]
    assert not evaluate(at(12), {**GOOD, "min_temp_soon": 12.9})[0]


def test_optimal():
    assert is_optimal({**GOOD, "temp": 18})
    assert not is_optimal({**GOOD, "temp": 17.9})


def test_close_reason():
    assert close_reason(GOOD) is None
    assert close_reason({**GOOD, "rain_soon": True}) == "rain"
    assert close_reason({**GOOD, "precip": 0.3}) == "rain"
    assert close_reason({**GOOD, "temp": 12.9}) == "cold"
    assert close_reason({**GOOD, "min_temp_soon": 12.5}) == "cold"


def test_one_open_alert_per_day_then_close():
    s = {"day": "", "open": False, "last_alert": ""}
    s, a = next_state(s, "d1", True, None)
    assert a == "open"
    s, a = next_state(s, "d1", True, None)        # still good: no repeat
    assert a is None
    s, a = next_state(s, "d1", False, "rain")     # rain: close reminder
    assert a == "close" and not s["open"]
    s, a = next_state(s, "d1", True, None)        # good again same day: still only 1/day
    assert a is None
    s, a = next_state(s, "d2", True, None)        # next day: allowed again
    assert a == "open"


def test_close_only_after_open():
    s = {"day": "d1", "open": False, "last_alert": ""}
    s, a = next_state(s, "d1", False, "cold")
    assert a is None


def test_open_forgotten_on_new_day():
    s = {"day": "d1", "open": True, "last_alert": "d1"}
    s, a = next_state(s, "d2", False, "cold")
    assert a is None and not s["open"]


def test_holidays():
    assert holiday_for(date(2026, 10, 31)) == "halloween"
    assert holiday_for(date(2026, 10, 24)) == "halloween"
    assert holiday_for(date(2026, 10, 22)) is None
    assert holiday_for(date(2026, 10, 12)) == "thanksgiving"
    assert holiday_for(date(2026, 12, 25)) == "christmas"
    assert holiday_for(date(2027, 1, 1)) == "newyear"
    assert holiday_for(date(2026, 6, 24)) == "stjean"


def test_message_builds():
    t, b = build_message(date(2026, 10, 22), GOOD, rng=random.Random(1))
    assert t and "19 C" in b
    t, b = build_message(date(2026, 10, 22), GOOD, spoken=True)
    assert "degrees" in b
    assert build_message(date(2026, 10, 30), GOOD)[0]
    assert build_message(date(2026, 10, 22), GOOD, close="rain") in [x[:2] for x in CLOSE_LINES["en"]["rain"]]
    assert build_message(date(2026, 10, 22), GOOD, close="cold") in [x[:2] for x in CLOSE_LINES["en"]["cold"]]


def test_weather_kind():
    assert weather_kind({**GOOD, "temp": 16}) == "cool"
    assert weather_kind({**GOOD, "temp": 18}) == "mild"
    assert weather_kind({**GOOD, "temp": 20}) == "mild"
    assert weather_kind({**GOOD, "temp": 21}) == "warm"
    assert weather_kind({**GOOD, "wind": 20}) == "breezy"


def test_titles_match_weather_and_temp():
    d = date(2026, 10, 22)
    for kind, w in (("cool", {**GOOD, "temp": 16}), ("mild", GOOD),
                    ("warm", {**GOOD, "temp": 21.6}), ("breezy", {**GOOD, "wind": 25})):
        allowed = {t for t, *_ in WEATHER_LINES["en"][kind]}
        for seed in range(10):
            t, _ = build_message(d, w, rng=random.Random(seed))
            deg = f"{w['temp']:.0f}°"
            assert deg in t and t.replace(deg, "{deg}") in allowed
    assert "19 degrees" in build_message(d, GOOD, spoken=True)[0]
    assert build_message(date(2026, 10, 30), GOOD)[0].endswith(", 19°")  # holiday title

def test_announce_shows_text_on_screen(monkeypatch):
    sent = {}

    class Resp:
        status_code = 200

        def raise_for_status(self):
            pass

    def fake_post(url, timeout, json):
        sent.update(json)
        return Resp()

    monkeypatch.setattr(alert.requests, "post", fake_post)
    alert._announce("Open up", "19 degrees outside", "t", "d")
    assert sent["token"] == "t" and sent["device"] == "d"
    assert sent["speech"] == "Open up. 19 degrees outside"
    assert sent["text_display"] == "Open up\n19 degrees outside"
    assert sent["display_seconds"] == alert.CONFIG["display_seconds"]


OTHER = '{"name": "Cottage", "lat": 46.81, "lon": -71.21, "tz": "America/Toronto", "notifyme": "abc"}'


def test_load_homes_main_plus_others():
    env = {"NOTIFYME_ACCESS_CODE": "mine", "MODE": "announce",
           "ALL_SECRETS": json.dumps({"HOME_COTTAGE": OTHER, "HOME_BAD": "oops",
                                      "VOICEMONKEY_TOKEN": "x", "GITHUB_TOKEN": "y"})}
    homes = alert.load_homes(env)
    assert [h["name"] for h in homes] == ["main", "Cottage"]   # broken code skipped
    assert homes[1]["id"] == alert.anon_id(OTHER) and "cottage" not in homes[1]["id"]   # no name in public ids
    main, cot = homes
    assert main["notifyme"] == "mine" and main["mode"] == "announce"
    assert cot["name"] == "Cottage" and cot["lat"] == 46.81 and cot["notifyme"] == "abc"
    assert cot["mode"] == "auto" and cot["vm_token"] == ""
    assert alert.home_cfg(cot)["lat"] == 46.81 and alert.home_cfg(cot)["temp_min"] == 15.0
    assert [h["id"] for h in alert.load_homes({})] == ["main"]


def test_send_uses_each_homes_codes(monkeypatch):
    calls = []
    monkeypatch.setattr(alert, "_notify_me", lambda t, m, code: calls.append(("nm", code)))
    monkeypatch.setattr(alert, "_announce", lambda t, m, tok, dev, ch: calls.append(("vm", tok)))
    home = {"mode": "auto", "notifyme": "abc", "vm_token": "", "vm_device": "", "chime": ""}
    alert.send(home, "t", "m", speak=True)
    assert calls == [("nm", "abc")]   # no Voice Monkey set up: silent only
    calls.clear()
    alert.send({**home, "vm_token": "tok", "vm_device": "dev"}, "t", "m", speak=True)
    assert calls == [("nm", "abc"), ("vm", "tok")]


def test_old_state_file_becomes_main(tmp_path, monkeypatch):
    f = tmp_path / "state.json"
    f.write_text('{"day": "2026-10-22", "open": true, "last_alert": "2026-10-22", "heartbeat": "2026-10-22"}')
    monkeypatch.setattr(alert, "STATE_FILE", f)
    s = alert.load_state()
    assert s == {"heartbeat": "2026-10-22",
                 "homes": {"main": {"day": "2026-10-22", "open": True, "last_alert": "2026-10-22"}}}
    f.unlink()
    assert alert.load_state()["homes"]["main"] == alert.BLANK


def test_one_broken_home_does_not_stop_others(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(alert, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setenv("ALL_SECRETS", json.dumps({"HOME_COTTAGE": OTHER}))
    monkeypatch.delenv("FORCE_TEST", raising=False)
    monkeypatch.delenv("DRY_RUN", raising=False)
    seen = []

    def fake_run(home, state, dry, force):
        seen.append(home["id"])
        if home["id"] == "main":
            raise RuntimeError("https://x/?accessCode=SECRET")
        return {"day": "d", "open": True, "last_alert": "d"}

    monkeypatch.setattr(alert, "run_home", fake_run)
    assert alert.main() == 0   # a service outage is a warning, not a failed job
    assert seen == ["main", alert.anon_id(OTHER)]
    out = capsys.readouterr()
    assert "::warning::[main] RuntimeError" in out.out
    assert "SECRET" not in out.out + out.err   # error text is never printed
    saved = json.loads((tmp_path / "state.json").read_text())
    assert saved["homes"][alert.anon_id(OTHER)]["open"] is True     # cottage's state still saved
    assert saved["homes"]["main"] == alert.BLANK     # main left as it was


def test_test_alert_only_goes_to_chosen_home(tmp_path, monkeypatch):
    monkeypatch.setattr(alert, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setenv("ALL_SECRETS", json.dumps({"HOME_COTTAGE": OTHER}))
    monkeypatch.setenv("FORCE_TEST", "1")
    seen = []
    monkeypatch.setattr(alert, "run_home", lambda h, s, d, f: seen.append(h["id"]) or s)
    monkeypatch.setenv("TEST_HOME", "Cottage")
    assert alert.main() == 0 and seen == [alert.anon_id(OTHER)]
    seen.clear()
    monkeypatch.delenv("TEST_HOME")
    assert alert.main() == 0 and seen == ["main"]
    monkeypatch.setenv("TEST_HOME", "nobody")
    assert alert.main() == 1


def test_25_unique_lines_per_pool_in_both_languages():
    for pools in (WEATHER_LINES, CLOSE_LINES):
        assert set(pools) == {"en", "fr"}
        assert set(pools["en"]) == set(pools["fr"])
        for lang in pools:
            for kind, lines in pools[lang].items():
                assert len(lines) == 25, (lang, kind)
                assert len({t for t, *_ in lines}) == 25, (lang, kind)   # no repeated titles
                assert any(not sun for *_, sun in lines)                 # always a cloudy-day option
    for kind, lines in WEATHER_LINES["fr"].items():
        assert all("{deg}" in t for t, *_ in lines), kind
    assert set(LINES["en"]) == set(LINES["fr"])


def test_french_messages():
    d = date(2026, 10, 22)
    for seed in range(20):
        t, b = build_message(d, GOOD, rng=random.Random(seed), lang="fr")
        assert "19°" in t and t.replace("19°", "{deg}") in {x for x, *_ in WEATHER_LINES["fr"]["mild"]}
        assert "19 C dehors, 50 pour cent d'humidité, point de rosée 8." in b
    t, b = build_message(d, GOOD, spoken=True, lang="fr")
    assert "19 degrés" in t and "19 degrés dehors" in b
    assert build_message(d, GOOD, close="rain", lang="fr") in [x[:2] for x in CLOSE_LINES["fr"]["rain"]]
    assert build_message(date(2026, 10, 30), GOOD, lang="fr") [0].endswith(", 19°")
    assert build_message(date(2026, 10, 30), GOOD, lang="fr")[0].replace(", 19°", "") in \
        {x for x, *_ in LINES["fr"]["halloween"]}
    assert build_message(d, GOOD, lang="xx")[1].endswith("dew point 8.")  # unknown -> English


def test_homes_carry_their_language():
    fr = json.dumps({**json.loads(OTHER), "lang": "fr"})
    homes = alert.load_homes({"ALERT_LANG": "FR", "ALL_SECRETS": json.dumps(
        {"HOME_COTTAGE": OTHER, "HOME_CONDO": fr})})
    assert [h["lang"] for h in homes] == ["fr", "fr", "en"]   # main, CONDO, COTTAGE
    assert alert.load_homes({})[0]["lang"] == "en"


def test_sun_jokes_only_when_sunny():
    d, hot = date(2026, 10, 22), {**GOOD, "temp": 21}
    sun_titles = {t for lang in ("en", "fr") for t, _, s in WEATHER_LINES[lang]["warm"] if s}
    for lang in ("en", "fr"):
        for seed in range(200):
            t, _ = build_message(d, {**hot, "sunny": False}, rng=random.Random(seed), lang=lang)
            assert t.replace("21°", "{deg}") not in sun_titles
    seen = {build_message(d, {**hot, "sunny": True}, rng=random.Random(s))[0].replace("21°", "{deg}")
            for s in range(300)}
    assert seen & sun_titles   # sunny days can get them


def test_compact_home_code():
    code = json.dumps({"n": "Condo", "p": [46.813, -71.208], "l": "fr", "c": "abc"})
    vm_only = json.dumps({"n": "Chalet", "p": [45.5, -73.6], "l": "en", "z": "America/Halifax",
                          "t": "tok", "d": "echo-1"})
    homes = {h["name"].lower(): h for h in alert.load_homes({"ALL_SECRETS": json.dumps(
        {"HOME_CONDO": code, "HOME_CHALET": vm_only})})}
    j, c = homes["condo"], homes["chalet"]
    assert (j["name"], j["lat"], j["lon"], j["lang"], j["notifyme"], j["mode"], j["tz"]) == \
        ("Condo", 46.813, -71.208, "fr", "abc", "auto", "America/Toronto")
    assert (c["mode"], c["tz"], c["vm_token"], c["vm_device"], c["notifyme"]) == \
        ("announce", "America/Halifax", "tok", "echo-1", "")


def test_answer_should_i_open():
    late = at(23, 30)   # asking outside the alert slots still gets a real answer
    assert alert.answer(GOOD, late, "en", rng=random.Random(1)).startswith("Yes! 19 degrees")
    assert alert.answer(GOOD, late, "fr").startswith("Oui! 19 degrés")
    assert alert.answer({**GOOD, "precip": 1, "rain_soon": True}, late, "en") == \
        "Not right now: it's raining right now."
    assert alert.answer({**GOOD, "temp": 9, "min_temp_soon": 6}, late, "fr") == \
        "Pas maintenant : il fait juste 9 degrés, trop frais et ça descend à 6 degrés bientôt."
    assert "too warm" in alert.answer({**GOOD, "temp": 25}, late, "en")
    assert "too dry" in alert.answer({**GOOD, "humidity": 20}, late, "en")
    assert "kilomètres à l'heure" in alert.answer({**GOOD, "wind": 40}, late, "fr")


PHONE_CODE = '{"n": "Chalet", "p": [46.81, -71.21], "l": "fr", "g": "fenetres-abc123"}'


def test_phone_homes_get_pushes(monkeypatch):
    env = {"ALL_SECRETS": json.dumps({"PHONE_CHALET": PHONE_CODE, "HOME_COTTAGE": OTHER, "GHOME_OLD": PHONE_CODE,
                                      "GHOME_BAD": '{"n": "x"}', "GHOME_SLASH": '{"p": [1, 2], "g": "a/b"}'})}
    homes = alert.load_homes(env)
    assert [h["name"] for h in homes] == ["main", "Chalet", "Cottage", "Chalet"]   # broken codes skipped, old GHOME_ read
    assert homes[3]["id"] == alert.anon_id(PHONE_CODE, "p")
    g = homes[3]
    assert g["mode"] == "push" and g["ntfy"] == "fenetres-abc123" and g["lang"] == "fr"
    assert g["lat"] == 46.81 and g["tz"] == "America/Toronto" and g["notifyme"] == ""
    calls = []
    monkeypatch.setattr(alert, "_ntfy", lambda t, m, topic, kind: calls.append((topic, kind)))
    monkeypatch.setattr(alert, "_notify_me", lambda *a: calls.append("nm"))
    monkeypatch.setattr(alert, "_announce", lambda *a: calls.append("vm"))
    alert.send(g, "t", "m", speak=False)
    alert.send(g, "t", "m", speak=True, kind="rain")
    assert calls == [("fenetres-abc123", "open"), ("fenetres-abc123", "rain")]


def test_ntfy_payload(monkeypatch):
    sent = {}

    class Resp:
        def raise_for_status(self):
            pass

    def fake_post(url, timeout, json):
        sent.update(json, url=url)
        return Resp()

    monkeypatch.setattr(alert.requests, "post", fake_post)
    alert._ntfy("Fenêtre ouverte 19°", "Il fait doux", "fenetres-abc123", "cold")
    assert sent["url"] == "https://ntfy.sh/" and sent["topic"] == "fenetres-abc123"
    assert sent["title"] == "Fenêtre ouverte 19°" and sent["message"] == "Il fait doux"
    assert "tags" not in sent and sent["priority"] == 4   # no emoji: phones may read it aloud


def test_test_alert_finds_phone_home_by_name(tmp_path, monkeypatch):
    monkeypatch.setattr(alert, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setenv("ALL_SECRETS", json.dumps({"PHONE_CHALET": PHONE_CODE}))
    monkeypatch.setenv("FORCE_TEST", "1")
    seen = []
    monkeypatch.setattr(alert, "run_home", lambda h, s, d, f: seen.append(h["id"]) or s)
    monkeypatch.setenv("TEST_HOME", "chalet")
    assert alert.main() == 0 and seen == [alert.anon_id(PHONE_CODE, "p")]


def test_names_and_towns_never_reach_public_logs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(alert, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setenv("ALL_SECRETS", json.dumps({"PHONE_CHALET": PHONE_CODE, "HOME_BAD": '{"n": "Secretville"}'}))
    monkeypatch.delenv("FORCE_TEST", raising=False)
    monkeypatch.setattr(alert, "fetch_weather", lambda cfg: {**GOOD, "sunny": False})
    monkeypatch.setattr(alert, "_ntfy", lambda *a: None)
    alert.main()
    out = capsys.readouterr()
    logs = out.out + out.err + (tmp_path / "state.json").read_text()
    for private in ("Chalet", "chalet", "CHALET", "Secretville", "46.81", "-71.21", "fenetres-abc123"):
        assert private not in logs


def test_ci_masks_codes_and_mask_lines_are_the_only_place_they_appear(tmp_path, monkeypatch, capsys):
    # GitHub swallows ::add-mask:: lines; every other log line must still be clean
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(alert, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setenv("ALL_SECRETS", json.dumps({"PHONE_CHALET": PHONE_CODE}))
    monkeypatch.delenv("FORCE_TEST", raising=False)
    monkeypatch.setattr(alert, "fetch_weather", lambda cfg: {**GOOD, "sunny": False})
    monkeypatch.setattr(alert, "_ntfy", lambda *a: None)
    alert.main()
    lines = capsys.readouterr().out.splitlines()
    assert "::add-mask::46.81" in lines
    public = "\n".join(l for l in lines if not l.startswith("::add-mask::"))
    for private in ("Chalet", "46.81", "-71.21", "fenetres-abc123"):
        assert private not in public


def test_quiet_hours_do_nothing_unless_forced(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(alert, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.delenv("ALL_SECRETS", raising=False)
    monkeypatch.delenv("DRY_RUN", raising=False)
    monkeypatch.delenv("FORCE_TEST", raising=False)
    seen = []
    monkeypatch.setattr(alert, "run_home", lambda h, s, d, f: seen.append(h["id"]) or s)
    for t in (at(9, 59), at(22, 0), at(23, 30), at(9, 59, day=24)):
        monkeypatch.setattr(alert, "_now", lambda cfg=alert.CONFIG, t=t: t)
        assert alert.main() == 0
    assert seen == [] and not (tmp_path / "state.json").exists()
    assert "Quiet hours" in capsys.readouterr().out
    monkeypatch.setattr(alert, "_now", lambda cfg=alert.CONFIG: at(10, 0))
    assert alert.main() == 0 and seen == ["main"]
    seen.clear()
    monkeypatch.setattr(alert, "_now", lambda cfg=alert.CONFIG: at(23, 30))
    monkeypatch.setenv("FORCE_TEST", "1")
    assert alert.main() == 0 and seen == ["main"]   # a manual test still goes out at night


def test_main_without_location_is_skipped_not_failed(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(alert.CONFIG, "lat", None)
    monkeypatch.setitem(alert.CONFIG, "lon", None)
    monkeypatch.setattr(alert, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.delenv("ALL_SECRETS", raising=False)
    monkeypatch.delenv("FORCE_TEST", raising=False)
    monkeypatch.delenv("DRY_RUN", raising=False)
    monkeypatch.setattr(alert, "run_home", lambda *a: pytest.fail("must not run"))
    assert alert.main() == 0
    assert "no location set" in capsys.readouterr().out


def test_location_comes_from_secrets(monkeypatch):
    monkeypatch.setenv("MAIN_LAT", "45.5")
    monkeypatch.setenv("MAIN_LON", "bad")
    assert alert._coord("MAIN_LAT") == 45.5
    assert alert._coord("MAIN_LON") is None
    assert alert._coord("NOPE_NOT_SET") is None


# ------------------------------------------------ locked homes (homes.txt) ---
def _keys():
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric import rsa
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = k.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()).decode()
    return k.public_key(), pem


def test_locked_homes_unlock_and_load(tmp_path, monkeypatch):
    import lock
    pub, pem = _keys()
    f = tmp_path / "homes.txt"
    f.write_text("# comment\n"
                 + lock.lock({"k": "MAIN", "p": [45.5, -73.57]}, pub) + "  # main\n"
                 + lock.lock({"k": "HOME", "n": "Chalet", "p": [46.81, -71.21], "l": "fr", "c": "abc"}, pub) + "\n"
                 + lock.lock({"k": "PHONE", "n": "Condo", "p": [46.81, -71.21], "g": "fenetres-x1"}, pub) + "\n"
                 + "olf1:garbage\n")
    monkeypatch.setattr(alert, "HOMES_FILE", f)
    monkeypatch.setitem(alert.CONFIG, "lat", None)
    monkeypatch.setitem(alert.CONFIG, "lon", None)
    homes = {h["name"].lower(): h for h in alert.load_homes({"HOMES_KEY": pem.replace("\n", "\\n")})}
    assert (homes["main"]["lat"], homes["main"]["lon"]) == (45.5, -73.57)
    assert homes["chalet"]["notifyme"] == "abc" and homes["chalet"]["lang"] == "fr"
    assert homes["condo"]["mode"] == "push" and homes["condo"]["ntfy"] == "fenetres-x1"
    assert len(homes) == 3   # garbage line skipped, others kept


def test_locked_homes_ignored_without_key(tmp_path, monkeypatch):
    import lock
    pub, _ = _keys()
    f = tmp_path / "homes.txt"
    f.write_text(lock.lock({"k": "HOME", "n": "Chalet", "p": [1, 2], "c": "x"}, pub) + "\n")
    monkeypatch.setattr(alert, "HOMES_FILE", f)
    assert [h["id"] for h in alert.load_homes({})] == ["main"]


def test_locked_code_never_printed(tmp_path, monkeypatch, capsys):
    _, pem = _keys()
    f = tmp_path / "homes.txt"
    f.write_text("olf1:SECRETSTUFF\n")
    monkeypatch.setattr(alert, "HOMES_FILE", f)
    alert.load_homes({"HOMES_KEY": pem})
    out = capsys.readouterr()
    assert "SECRETSTUFF" not in out.err + out.out and "line 1" in out.err


def test_homes_key_paste_mistakes_are_tolerated_or_explained(tmp_path, monkeypatch, capsys):
    import lock
    pub, pem = _keys()
    f = tmp_path / "homes.txt"
    f.write_text(lock.lock({"k": "MAIN", "p": [45.5, -73.57]}, pub) + "\n")
    monkeypatch.setattr(alert, "HOMES_FILE", f)
    messy = '"  ' + pem.replace("\n", "\r\n  \n  ") + '  "'   # quotes, CRLF, indents, blank lines
    assert alert.load_locked({"HOMES_KEY": messy})[0] == (45.5, -73.57)
    bare = "".join(l for l in pem.splitlines() if not l.startswith("-----"))   # no BEGIN/END lines
    assert alert.load_locked({"HOMES_KEY": bare})[0] == (45.5, -73.57)
    assert alert.load_locked({"HOMES_KEY": "not a key"}) == (None, {})
    assert "not a readable private key" in capsys.readouterr().out
    _, other = _keys()   # a real key, but not the site's: the lock.js check names that case
    monkeypatch.setattr(alert, "_key_matches_site", lambda k: False)
    alert.load_locked({"HOMES_KEY": other})
    out = capsys.readouterr()
    assert "not the one docs/lock.js locks with" in out.out and "line 1" in out.err
    assert "PRIVATE KEY-----\n" not in out.out + out.err


def test_announce_retries_when_alexa_drops_it(monkeypatch):
    codes = [500, 429, 200]

    class Resp:
        def __init__(self, c):
            self.status_code = c

        def raise_for_status(self):
            assert self.status_code == 200

    monkeypatch.setattr(alert.requests, "post", lambda url, timeout, json: Resp(codes.pop(0)))
    monkeypatch.setattr(alert.time, "sleep", lambda s: None)
    alert._announce("t", "m", "tok", "dev")
    assert codes == []


def test_echo_gets_spoken_wording_in_auto(monkeypatch):
    spoken = []
    monkeypatch.setattr(alert, "_notify_me", lambda *a: None)
    monkeypatch.setattr(alert, "_announce", lambda t, m, *a: spoken.append((t, m)))
    home = {"mode": "auto", "notifyme": "x", "vm_token": "tok", "vm_device": "dev", "chime": ""}
    alert.send(home, "-1\u00b0", "-1 C", speak=True, voice=("minus 1 degrees", "minus 1 degrees"))
    assert spoken == [("minus 1 degrees", "minus 1 degrees")]
