# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch follows the app in front: which group it is, what Home shows with it, the plain notch during a film, and arranging
the groups in "Customize your notch"."""
import json
import os
import subprocess
import sys
import textwrap
import threading
import types
from pathlib import Path

import AppKit
import pytest

from mint import widgets
from mint.core import prefs
from mint.ui import notch_board, notch_follow, notch_studio
from mint.widgets import boards, home, moments

ROOT = Path(__file__).resolve().parents[1]
SPOTIFY, TERMINAL, CHROME, SLACK, VLC = "com.spotify.client", "com.apple.Terminal", "com.google.Chrome", "com.tinyspeck.slackmacgap", "org.videolan.vlc"


@pytest.fixture(autouse=True)
def quiet_mac(monkeypatch):
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setattr(prefs, "_notify", prefs._tell)
    monkeypatch.setattr(notch_board, "_listening", [])
    monkeypatch.setattr(notch_board, "_home_kept", {"of": None, "home": None})
    monkeypatch.setattr(notch_board, "threading", types.SimpleNamespace(
        Lock=threading.Lock, Thread=lambda target, **k: types.SimpleNamespace(start=lambda: None)))
    for module in (notch_board, notch_studio):
        monkeypatch.setattr(module.AppHelper, "callAfter", lambda fn, *a: fn(*a))
        monkeypatch.setattr(module.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(notch_studio.AppKit, "NSBeep", lambda: None)
    for name in ("calendar", "reminders", "battery", "windows"):
        monkeypatch.setattr(type(widgets.get(name)), "available", lambda self: True)
        monkeypatch.setattr(type(widgets.get(name)), "allowed", lambda self: True)
    prefs.set("notch_mode", True)
    prefs.set(moments.FOLLOW, True)


@pytest.fixture
def follow():
    return notch_follow.follow


@pytest.fixture
def studio():
    one = notch_studio.Studio()
    one._build()
    one.on = home.ID
    one.refresh()
    yield one
    one.closed()


# --- which group ----------------------------------------------------------------------------------------------------------------------

def test_the_ready_groups_are_whole_and_fill_the_place_beside_mint():
    ready = moments.ready()
    assert [m["id"] for m in ready] == ["calls", "films", "music", "coding", "chat", "web", "writing"]
    apps = [a for m in ready for a in m["apps"]]
    assert len(apps) == len(set(apps)) and [m["id"] for m in ready if m["quiet"]] == ["films"]
    for m in ready:
        raw = json.loads((moments.FOLDER / f"{m['id']}.json").read_text(encoding="utf-8"))
        assert raw["apps"] == m["apps"] and [(i["w"], i["size"]) for i in raw["items"]] == [(i["w"], i["size"]) for i in m["items"]]
        for item in m["items"]:
            assert item["size"] in widgets.get(item["w"]).sizes
        assert m["rows"] == 2 and sum(int(i["size"][0]) for i in m["items"]) == 4 and len(m["name"]) <= 8 and moments.about(m["id"])


@pytest.mark.parametrize("app, ident", [(SPOTIFY, "music"), (TERMINAL, "coding"), (CHROME, "web"), (SLACK, "chat"), (VLC, "films"),
                                        ("com.apple.finder", None), ("", None)])
def test_the_app_in_front_says_which_group_it_is(app, ident):
    assert (moments.now(app) or {}).get("id") == ident


def test_a_call_and_a_film_come_before_the_app():
    assert moments.now(CHROME, call=True)["id"] == "calls" and moments.now(CHROME, film=True)["id"] == "films"
    every = moments.every()
    moments.save([{**m, "on": m["id"] != "calls"} for m in every])
    assert moments.now(CHROME, call=True)["id"] == "web"                       # that group is off: the app counts
    prefs.set(moments.FOLLOW, False)
    assert moments.now(CHROME) is None


@pytest.mark.parametrize("stored", [None, 5, "x", {}, [], [None, 3, "x"], {"a": 1}])
def test_whatever_was_stored_there_are_groups(stored):
    prefs.set(moments.PREF, stored)
    assert moments.every() and all(m["id"] != home.ID and m["rows"] <= home.MOST_ROWS for m in moments.every())


def test_a_stored_group_is_made_whole():
    one = moments.clean({"id": "home", "name": "  A   b ", "apps": ["ok.app", 3, "bad app", "ok.app", ["x"]], "also": "moon", "quiet": 1, "items": "x"}, 4)
    assert one["id"] == "m4" and one["name"] == "A b" and one["apps"] == ["ok.app"] and not one["also"] and not one["quiet"] and one["on"]
    assert one["items"] == []                                                  # (not Home's usual ones)


def test_an_app_belongs_to_one_group():
    every = moments.every()
    music = next(m for m in every if m["id"] == "music")
    new = moments.with_one(every, {**music, "apps": [*music["apps"], SLACK]})
    assert [m["id"] for m in new if SLACK in m["apps"]] == ["music"]
    moments.save(new)
    assert moments.now(SLACK)["id"] == "music"


def test_as_it_came_nothing_is_stored():
    moments.save(moments.every())
    assert prefs.get(moments.PREF) == []


# --- Home with it ---------------------------------------------------------------------------------------------------------------------

def test_home_shows_what_fits_the_app_and_goes_back(follow):
    mine = notch_board.home_now()
    follow.app = SPOTIFY
    now = notch_board.home_now()
    assert now["id"] == "music" and now["side"] == "widgets" and now["buttons"] == mine["buttons"]
    assert min(c for _, c, r, _, _ in notch_board.pack(now) if r < 2) == 2 and notch_board.home_width() == notch_board.board_width(4, notch_board.HOME_CELL)
    follow.app = "com.apple.finder"
    assert notch_board.home_now() == mine
    follow.app = SPOTIFY
    prefs.set(moments.FOLLOW, False)
    assert notch_board.home_now() == mine


def test_a_ready_group_leaves_out_what_is_not_allowed_and_never_asks(monkeypatch, follow):
    follow.app = SLACK
    monkeypatch.setattr(type(widgets.get("reminders")), "allowed", lambda self: False)
    assert [i["w"] for i in notch_board.home_now()["items"]] == ["calendar"]
    monkeypatch.setattr(type(widgets.get("calendar")), "allowed", lambda self: False)
    prefs.set("notch_home_side", "none")                                       # (anything: it is looked at anew)
    assert notch_board.home_now()["id"] == home.ID                             # nothing is left: Home as the user made it


def test_what_a_group_came_with_never_asks_also_after_a_change(monkeypatch):
    monkeypatch.setattr(type(widgets.get("calendar")), "allowed", lambda self: False)
    chat = next(m for m in moments.ready() if m["id"] == "chat")
    assert any(i["w"] == "calendar" for i in chat["items"])
    changed = {**chat, "apps": [*chat["apps"], "com.example.chat"]}
    assert "calendar" not in [i["w"] for i in (moments.on_home(changed, home.now()) or {"items": []})["items"]]
    own = {**changed, "items": [{"id": "w12ab34cd", "w": "calendar", "size": "2x1", "set": {}}]}
    assert [i["w"] for i in moments.on_home(own, home.now())["items"]] == ["calendar"]          # the user put it there: it may ask


def test_a_group_without_widgets_only_makes_the_notch_plain(follow):
    moments.save([{**m, "items": [], "quiet": True} if m["id"] == "music" else m for m in moments.every()])
    follow.app = SPOTIFY
    assert follow.quiet() and notch_board.home_now()["id"] == home.ID


# --- looking at the Mac ------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def mac(monkeypatch, follow):
    """The Mac as this test says: the app in front, full screen, who keeps the display on, who uses the microphone."""
    now = {"front": ("", 0), "full": False, "video": False, "mic": [], "later": [], "kicks": 0, "time": 1000.0}
    monkeypatch.setattr(notch_follow, "_front", lambda: now["front"])
    monkeypatch.setattr(notch_follow, "_fills_screen", lambda: now["full"])
    monkeypatch.setattr(notch_follow, "_video", lambda app, pid: now["video"])
    monkeypatch.setattr(notch_follow.AppHelper, "callLater", lambda s, fn, *a: now["later"].append((s, lambda: fn(*a))))
    now["again"] = lambda: now["later"][-1][1]()                               # the last look that was asked for comes
    monkeypatch.setattr(notch_follow, "time", types.SimpleNamespace(monotonic=lambda: now["time"]))
    monkeypatch.setattr(notch_follow.gfx, "kick", lambda: now.update(kicks=now["kicks"] + 1))
    from mint.voice import devices
    monkeypatch.setattr(devices, "mic_users", lambda *a: [{"pid": 9, "bundle": b, "name": b} for b in now["mic"]])
    return now


def test_a_video_that_fills_the_screen_in_a_browser_is_a_film(mac, follow):
    mac.update(front=(CHROME, 50), full=True)
    follow.look(changed=True)
    assert not follow.film and len(mac["later"]) == 1
    follow.look()
    assert len(mac["later"]) == 1                                              # looked at again once, not twice
    mac["video"] = True
    mac["again"]()
    assert follow.film and follow.quiet() and mac["kicks"] == 1
    mac["video"] = False                                                       # paused: still a film
    follow.look()
    assert follow.film
    mac["full"] = False
    follow.look()
    assert not follow.film and not follow.quiet() and mac["kicks"] == 2


def test_a_film_ends_a_while_after_its_video(mac, follow):
    mac.update(front=(CHROME, 50), full=True, video=True)
    follow.look(changed=True)
    mac["video"] = False
    mac["time"] += notch_follow.PAUSED - 1
    follow.look()
    assert follow.film
    mac["time"] += 2
    mac["again"]()
    assert not follow.film and follow.moment()["id"] == "web"


def test_it_looks_ever_less_often(mac, follow):
    mac.update(front=(CHROME, 50), full=True)
    follow.look(changed=True)
    for _ in range(8):
        mac["again"]()
    assert [s for s, _ in mac["later"]] == [4, 8, 16, 20, 20, 20, 20, 20, 20]
    mac["later"][0][1]()                                                       # (one that something else took the place of)
    assert len(mac["later"]) == 9
    follow.look(changed=True)                                                  # another Space, the same browser: soon again
    assert mac["later"][-1][0] == 4
    mac["front"] = (TERMINAL, 51)
    follow.look(changed=True)
    count = len(mac["later"])
    mac["again"]()
    assert len(mac["later"]) == count and not follow.wait
    mac["front"] = (CHROME, 50)
    follow.look(changed=True)
    prefs.set("notch_mode", False)
    count = len(mac["later"])
    mac["again"]()
    assert len(mac["later"]) == count                                          # no notch: no looking


def test_a_browser_that_is_not_full_yet_is_looked_at_once_more(mac, follow):
    mac.update(front=(CHROME, 50), video=True)
    follow.look(changed=True)
    assert not follow.film
    mac["full"] = True                                                         # (macOS says it late)
    mac["again"]()
    assert follow.film
    mac["full"] = False
    mac["again"]()
    assert not follow.film and not follow.wait


def test_opening_the_notch_does_not_stop_that_look(mac, follow):
    mac.update(front=(CHROME, 50), video=True)
    follow.look(changed=True)
    follow.look()                                                              # (the notch opens)
    mac["full"] = True
    mac["again"]()
    assert follow.film


def test_a_look_that_fails_is_tried_again(monkeypatch, mac, follow):
    mac.update(front=(CHROME, 50), full=True, video=True)
    follow.look(changed=True)
    with monkeypatch.context() as broken:
        broken.setattr(notch_follow, "_video", lambda app, pid: 1 / 0)
        mac["again"]()
    mac["full"] = False
    mac["again"]()
    assert not follow.film and not follow.wait


def test_switching_it_off_ends_the_looking(mac, follow):
    mac.update(front=(CHROME, 50), full=True)
    follow.look(changed=True)
    prefs.set(moments.FOLLOW, False)
    count = len(mac["later"])
    mac["again"]()
    assert len(mac["later"]) == count and not follow.wait


def test_nobody_watches_a_film_while_mints_settings_are_in_front(mac, follow):
    mac["front"] = (VLC, 50)
    follow.look(changed=True)
    assert follow.quiet()
    kicks, mac["front"] = mac["kicks"], ("dev.mint.app", os.getpid())
    follow.look(changed=True)
    assert not follow.quiet() and follow.moment()["id"] == "films" and mac["kicks"] == kicks + 1
    mac["front"] = (VLC, 50)
    follow.look(changed=True)
    assert follow.quiet()


def test_a_call_that_ends_in_the_same_app(mac, follow):
    mac.update(front=(CHROME, 50), mic=["com.google.Chrome.helper"])
    follow.look(changed=True)
    assert follow.moment()["id"] == "calls"
    mac["mic"] = []
    mac["again"]()
    assert follow.moment()["id"] == "web" and not follow.wait


def test_only_safari_has_its_videos_in_a_process_of_macos(monkeypatch):
    monkeypatch.setattr(notch_follow, "_awake", lambda: {77: ["PreventUserIdleDisplaySleep"]})
    monkeypatch.setattr(notch_follow, "_is_webkit", lambda pid: pid == 77)
    assert notch_follow._video("com.apple.Safari", 50) and not notch_follow._video(CHROME, 50)
    assert notch_follow._video(CHROME, 77)


def test_a_browser_in_full_screen_without_a_video_is_the_web(mac, follow):
    mac.update(front=(CHROME, 50), full=True)
    follow.look()
    assert follow.moment()["id"] == "web" and not follow.quiet()


def test_a_call_in_the_app_in_front(mac, follow):
    mac.update(front=(CHROME, 50), mic=["com.google.Chrome.helper"], full=True, video=True)
    follow.look()
    assert follow.moment()["id"] == "calls" and not follow.film                # a call in full screen is no film
    mac.update(front=(SLACK, 51), mic=["com.google.Chrome.helper"])
    follow.look()
    assert follow.moment()["id"] == "chat"                                     # somebody else's microphone
    mac.update(front=(TERMINAL, 52), mic=[TERMINAL])
    follow.look()
    assert follow.moment()["id"] == "coding"                                   # (dictating isn't a call)
    mac.update(front=("com.apple.Safari", 53), mic=["com.apple.WebKit.GPU"])
    follow.look()
    assert follow.moment()["id"] == "calls"


def test_mints_own_windows_change_nothing(mac, follow):
    mac["front"] = (SPOTIFY, 50)
    follow.look()
    mac["front"] = ("dev.mint.app", os.getpid())
    follow.look()
    assert follow.app == SPOTIFY


def test_another_app_wakes_a_closed_notch_only_when_it_shows(mac, follow):
    for app in (SPOTIFY, TERMINAL, SLACK):
        mac["front"] = (app, 50)
        follow.look()
    assert mac["kicks"] == 0
    mac["front"] = (VLC, 50)                                                   # plain from now on
    follow.look()
    assert mac["kicks"] == 1
    follow.open = True
    mac["front"] = (VLC, 50)
    follow.look()
    mac["front"] = (SPOTIFY, 50)
    follow.look()
    assert mac["kicks"] == 2


def test_nothing_is_looked_at_while_it_is_off(monkeypatch, mac, follow):
    prefs.set(moments.FOLLOW, False)
    monkeypatch.setattr(notch_follow, "_front", lambda: pytest.fail("looked"))
    follow.look()


def test_who_keeps_the_display_on_can_be_read():
    assert all(isinstance(pid, int) and all(isinstance(k, str) for k in kinds) for pid, kinds in notch_follow._awake().items())


# --- a real notch ------------------------------------------------------------------------------------------------------------------------

SCRIPT = textwrap.dedent("""
    import json, os, sys, pathlib, types
    os.environ["HOME"] = sys.argv[2]
    sys.path.insert(0, sys.argv[1])
    from mint.core import powerstate, prefs
    powerstate._probe = lambda: (False, False)
    prefs.PATH = pathlib.Path(sys.argv[2]) / "settings.json"
    prefs.PATH.write_text(json.dumps({"notch_mode": True, "notch_follow": True, "mic": False}))
    import AppKit
    from PyObjCTools import AppHelper
    from mint.ui import hud as hud_mod, notch, notch_follow
    real_geometry = notch.geometry
    def geometry():                                  # off screen: the user's own notch is not touched
        screen, cx, top, nw, nh, real = real_geometry()
        return screen, cx - 40000, top, nw, nh, real
    notch.geometry = geometry
    front = ["com.apple.finder"]
    notch_follow._front = lambda: (front[0], 1)
    notch_follow._fills_screen = lambda: False
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    h = hud_mod.HUD()
    h._state = "sleeping"
    h.build()
    h.set_state("sleeping")
    n = notch.notch
    n._in_call = lambda: False
    n._scenes = lambda *a: None                      # (the first wake of the day has a greeting)
    result = {}

    def look(name):
        n.tick()
        result[name] = [n._mode_now, n.st.quiet, (n._home_as() or {}).get("id"), n._side_kind(), round(n._home_w())]

    def begin():
        n._idle_at = 0.0
        look("finder")
        front[0] = "org.videolan.vlc"
        notch_follow.follow.look()
        n._idle_at = 0.0
        n.battery_peek_until = 1e12                   # plugged in, during the film
        real, agents = n._agents_mod, types.SimpleNamespace(
            wing=lambda: {"state": "waiting", "app": "claude", "key": "k"}, alerts_for=lambda kind: False)
        n._agents_hooked, n._agents_mod, n._sync_at = True, lambda: agents, 0.0
        n._bar_info = lambda: {"key": "k"}
        look("film")
        result["film"].append(n._rim_status)
        h._state = "awake"
        look("film, listening, mic off")
        prefs.set("mic", True)
        n._bar_width = lambda info: 200
        look("film, listening")
        result["film, listening"] += [n._rim_status, n._ind]
        n._agents_hooked, n._agents_mod, n._bar_info, n._wing = False, real, lambda: None, None
        h._state = "sleeping"
        n.battery_peek_until = 0.0
        n.pinned = True
        look("film, open")
        n.pinned = False
        front[0] = "com.spotify.client"
        notch_follow.follow.look()
        n.pinned = True
        n._idle_at = 0.0
        look("spotify, open")
        print("RESULT " + json.dumps(result), flush=True)
        os._exit(0)
    AppHelper.callLater(1.5, begin)
    AppHelper.runEventLoop(installInterrupt=False)
""")


def test_a_real_notch_is_plain_during_a_film_and_opens_with_the_sound(tmp_path):
    place = tmp_path / "home"
    place.mkdir()
    done = subprocess.run([sys.executable, "-c", SCRIPT, str(ROOT), str(place)], capture_output=True, text=True, timeout=120,
                          env=dict(os.environ, HOME=str(place), MINT_TESTS_ALLOW_NET=""), cwd=str(tmp_path))
    line = [x for x in done.stdout.splitlines() if x.startswith("RESULT ")]
    assert line, (done.stdout[-1500:], done.stderr[-1500:])
    result = json.loads(line[0][7:])
    assert result["finder"][:3] == ["compact", False, "home"]
    assert result["film"][:2] == ["plain", True], result                        # no face, no battery; alerts wait
    assert result["film"][5][0] is None                                        # nor the light of an agent that waits
    assert result["film, listening, mic off"][0] == "plain"
    assert result["film, listening"][0] == "compact", result                   # the microphone is on: that always shows,
    assert result["film, listening"][5][0] is None and result["film, listening"][6] == "bars"        # and nothing else does
    assert result["film, open"][0] == "home" and result["film, open"][2:4] == ["films", "widgets"], result
    assert result["spotify, open"][:4] == ["home", False, "music", "widgets"], result


# --- arranging the groups ------------------------------------------------------------------------------------------------------------------

def _titles(studio):
    return [str(v.title()) for v in studio.bar.subviews() if isinstance(v, AppKit.NSButton) and v.title() not in ("", "Button")]


def test_a_group_is_arranged_like_home(studio):
    studio.pick("coding")
    assert studio.homely and not studio.at_home and not studio.mint.view.isHidden() and not studio.side.isHidden()
    assert _titles(studio) == ["Save", "Versions", "Calls", "Films", "Music", "Coding", "Chat", "Web", "Writing"]
    before = studio.now
    studio.put_on(widgets.get("clock"))
    assert [i["w"] for i in moments.every()[3]["items"]] == ["agents", "system", "timer", "clock"] and home.now()["side"] != "widgets"
    assert set(prefs.get(moments.PREF)[3]) == set(moments.ready()[3])            # nothing of Home is stored with it
    studio.undo()
    assert studio.now == before and studio.on == "coding" and prefs.get(moments.PREF) == []
    studio.rename("coding", "Code")
    assert moments.every()[3]["name"] == "Code"


def test_the_round_buttons_are_homes(studio):
    studio.pick("coding")
    x = studio.mint.view.frame().origin.x + studio.mint.pane.frame().origin.x + 5
    y = notch_studio.HEAD + notch_studio.TOP + 111
    assert studio.mint.under(x, y) == "mic"
    studio.down(x, y)
    studio.dragged(x + 200, y)
    studio.up(x + 200, y)
    assert studio.now["buttons"] == home.now()["buttons"] == [key for key, _, _ in home.BUTTONS] and not studio.past


def test_a_group_can_not_hold_more_than_home(studio):
    studio.pick("music")
    for _ in range(12):
        studio.put_on(widgets.get("day"))
    assert home.rows(studio.now["items"], studio.now["cols"]) <= home.MOST_ROWS and str(studio.hint.stringValue()) == notch_studio.FULL_HOME


def test_the_switches_and_the_apps_of_a_group(studio, monkeypatch):
    monkeypatch.setattr(notch_studio.kit, "installed", lambda app: app in (SPOTIFY, "com.apple.Music"))
    studio.pick("music")
    names = [str(v.stringValue()) for v in studio._list[1].documentView().subviews() if isinstance(v, AppKit.NSTextField)]
    assert sum(name in (notch_studio.kit.app_name(SPOTIFY), notch_studio.kit.app_name("com.apple.Music")) for name in names) == 3    # the group's name is Music too
    assert not any("Deezer" in name for name in names)                         # (known, but not on this Mac)
    crosses = [v for v in studio._list[1].documentView().subviews() if isinstance(v, AppKit.NSButton) and v.toolTip() == "Take it off"]
    assert len(crosses) == 2
    crosses[1].performClick_(None)
    now = studio.with_apps["apps"]
    assert "com.apple.Music" not in now and SPOTIFY in now and "com.deezer.deezer-desktop" in now
    studio.set_group("music", "quiet", lambda _: True)
    studio.set_group("music", "on", lambda _: False)
    assert studio.with_apps["quiet"] and not studio.with_apps["on"] and "off" in str(studio.hint.stringValue())
    studio.undo()
    studio.undo()
    studio.undo()
    assert prefs.get(moments.PREF) == []


def test_a_group_of_the_users_own_and_deleting_one(studio):
    studio.pick("calls")
    studio.new_group()
    new = studio.on
    assert new not in {m["id"] for m in moments.ready()} and studio.now["name"] == "New group" and studio.now["items"] == []
    studio.set_group(new, "apps", lambda now: [*now, SLACK])
    assert moments.now(SLACK)["id"] == new
    studio.delete_group(new)
    assert studio.on == "calls" and SLACK not in [a for m in moments.every() for a in m["apps"]]       # (it had left the ready one)
    studio.undo()
    assert studio.on == new and moments.now(SLACK)["id"] == new
    while len(moments.every()) < moments.MOST:
        studio.new_group()
    studio.new_group()
    assert len(moments.every()) == moments.MOST
    frames = sorted((v.frame().origin.x, v.frame().origin.x + v.frame().size.width) for v in studio.bar.subviews())
    assert all(end <= start + 0.5 for (_, end), (start, _) in zip(frames, frames[1:]))


@pytest.mark.parametrize("board, on", [("coding", "coding"), (notch_studio.APPS, "calls"), (home.ID, home.ID), ("gone", "")])
def test_the_window_opens_on_a_group(studio, board, on):
    studio.where_to_begin(board)
    assert studio.on == on


def test_a_swipe_goes_through_the_groups_and_boards_stay_apart(studio):
    studio.pick("calls")
    studio.turn(1)
    assert studio.on == "films" and prefs.get(boards.NOW) == ""
    studio.turn(-1)
    studio.turn(-1)
    assert studio.on == "calls"


def test_the_groups_of_someone_else_changed_meanwhile(studio):
    studio.pick("music")
    moments.save(moments.without(moments.every(), "music"))
    studio.from_outside()
    assert studio.on == boards.current()["id"] and studio.window is not None
