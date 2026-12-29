# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors
"""Mint's one set of hands (mint/screen/hands.py) and how the screen operator uses it: the quietest route first
(accessibility, then Mint's background pointer, the user's real pointer last), never switching the user's Space,
borrowing the front only for a step and only in a pause, and working in the app the job is about. Every system call
is faked: nothing is really clicked or typed."""
import types

import pytest

from mint.screen import hands
from mint.screen import operator as op


class _Sent:
    def __init__(self, landed=False, checked=True, why="no ordinary app window at that point"):
        self.landed, self.checked, self.why, self.sent, self.target, self.before = landed, checked, why, landed, \
            None, None


@pytest.fixture(autouse=True)
def _no_app_data(monkeypatch):
    """verify never asks a real app's data (osascript) from a test."""
    monkeypatch.setattr(op, "_saved_in_app", lambda app, text, gone=False: None)


@pytest.fixture
def world(monkeypatch):
    """A fake Mac: who is in front, whether the user is typing, where the app's window is, and a log of every
    route used."""
    w = types.SimpleNamespace(front=100, idle=30.0, on_space=True, log=[], forward_ok=True, ax=None,
                              bg=_Sent(False))
    from mint.screen import bg_pointer, effect, ground
    monkeypatch.setattr(hands, "front_pid", lambda: w.front)
    monkeypatch.setattr(hands, "_hands_idle", lambda: w.idle)
    monkeypatch.setattr(hands, "_spark", lambda *a, **k: None)
    monkeypatch.setattr(op, "on_current_space", lambda pid: w.on_space)

    def forward(pid):
        w.log.append(("forward", pid))
        if w.forward_ok:
            w.front = pid
        return w.forward_ok
    monkeypatch.setattr(hands, "_forward", forward)
    monkeypatch.setattr(hands, "app_of", lambda pid: types.SimpleNamespace(pid=pid, executableURL=lambda: None) if pid else None)

    def bring_forward(app, wait=1.0):
        w.log.append(("back", app.pid))
        w.front = app.pid
        return True
    monkeypatch.setattr(ground, "bring_forward", bring_forward)
    monkeypatch.setattr(hands, "_ax_click", lambda element, inv: w.ax)

    def bg_click(x, y, button="left", count=1, pid=None):
        w.log.append(("bg", pid))
        return w.bg
    monkeypatch.setattr(bg_pointer, "click", bg_click)
    monkeypatch.setattr(hands, "_real_click", lambda x, y, b, c: w.log.append(("real", x, y)))
    monkeypatch.setattr(effect, "pointer_at", lambda: (5.0, 5.0))
    monkeypatch.setattr(effect, "give_pointer_back", lambda was, at: w.log.append(("pointer back", was)))
    monkeypatch.setattr(ground, "_learn", lambda mine: None)
    hands._needs_front.clear()
    control = __import__("mint.app.control", fromlist=["stopped"])
    monkeypatch.setattr(control, "stopped", lambda: False)
    return w


# --- clicking ---------------------------------------------------------------------------------------------

def test_a_control_with_its_own_press_is_pressed_through_accessibility(world):
    world.ax = hands.Result(hands.ACCESSIBILITY, hands.CONFIRMED, "pressed")
    done = hands.click(10, 10, pid=200, element={"ref": object()}, inv={})
    assert done.route == hands.ACCESSIBILITY and world.log == []          # no pointer of any kind


def test_without_one_mints_background_pointer_clicks_and_the_user_keeps_theirs(world):
    world.bg = _Sent(landed=True)
    done = hands.click(10, 10, pid=200)
    assert done.route == hands.BACKGROUND and world.log == [("bg", 200)] and world.front == 100


def test_the_real_pointer_is_last_and_goes_back_where_the_user_had_it(world):
    world.idle = 30.0                                                      # the user is watching: Mint may front it
    done = hands.click(10, 10, pid=200)
    assert done.route == hands.REAL
    assert ("real", 10, 10) in world.log and ("pointer back", (5.0, 5.0)) in world.log


def test_never_switches_the_users_space_without_asking(world):
    world.on_space = False                                                 # behind a full-screen video
    done = hands.click(10, 10, pid=200)
    assert done.effect == hands.REFUSED and "another desktop" in done.detail and "Ask the user" in done.detail
    assert not any(step[0] in ("forward", "real") for step in world.log) and world.front == 100


def test_when_the_user_is_busy_the_front_is_borrowed_for_one_step_then_given_back(world, monkeypatch):
    world.idle = 0.1                                                       # typing in their own app ...
    waits = []

    def wait(seconds):
        waits.append(seconds)
        world.idle = 1.5                                                   # ... then a pause in their typing
    clock = iter(range(0, 10_000))
    front = hands.Front(200, sleep=wait, clock=lambda: next(clock))
    with front:
        assert world.front == 200
    assert waits, "waited for a pause in their typing first"
    assert world.front == 100 and ("back", 100) in world.log and front.borrowed


def test_when_the_user_is_idle_the_app_just_stays_in_front(world):
    with hands.Front(200) as front:
        pass
    assert world.front == 200 and not front.borrowed and not any(s[0] == "back" for s in world.log)


def test_an_app_that_ignored_mint_from_behind_is_done_in_front_from_then_on(world):
    world.ax = hands.Result(hands.ACCESSIBILITY, hands.CONFIRMED, "pressed")
    hands.needs_front(200)
    done = hands.click(10, 10, pid=200, element={"ref": object()}, inv={})
    assert ("forward", 200) in world.log and done.route == hands.ACCESSIBILITY


def test_a_press_from_behind_says_how_to_tell_it_worked(world):
    world.ax = hands.Result(hands.ACCESSIBILITY, hands.CONFIRMED, "pressed")
    done = hands.click(10, 10, pid=200, element={"ref": object()}, inv={})
    assert "do it once more" in done.words("clicked")


def test_a_focused_field_is_not_mistaken_for_a_press_that_did_nothing(world):
    world.ax = hands.Result(hands.ACCESSIBILITY, hands.CONFIRMED,
                            "the field has the keyboard focus now - type into it next")
    words = hands.click(10, 10, pid=200, element={"ref": object()}, inv={}).words("clicked")
    assert "type into it" in words and "do it once more" not in words


# --- the keyboard -----------------------------------------------------------------------------------------

def test_select_all_behind_the_users_app_needs_no_keys(world, monkeypatch):
    monkeypatch.setattr(hands, "_select_all", lambda pid: True)
    pressed = []
    fastinput = __import__("mint.tools.fastinput", fromlist=["press_key"])
    monkeypatch.setattr(fastinput, "press_key", lambda *a, **k: pressed.append(a) or "ok")
    done = hands.keys("a", ["command"], pid=200)
    assert done.route == hands.ACCESSIBILITY and pressed == [] and world.front == 100


def test_other_keys_go_to_that_app_only_with_it_in_front(world, monkeypatch):
    sent = []
    fastinput = __import__("mint.tools.fastinput", fromlist=["press_key"])
    monkeypatch.setattr(fastinput, "press_key", lambda key, mods=None, pid=None, **k: sent.append((key, pid)) or "ok")
    hands.keys("b", ["command"], pid=200)
    assert sent == [("b", 200)] and ("forward", 200) in world.log


def test_typing_into_a_native_field_goes_through_accessibility(world, monkeypatch):
    from mint.screen import axkit, effect
    monkeypatch.setattr(hands, "password_focused", lambda pid=None: False)
    monkeypatch.setattr(axkit, "focused_element", lambda pid=None: "field")
    monkeypatch.setattr(axkit, "attr", lambda el, name: "AXTextArea" if name == "AXRole" else "")
    monkeypatch.setattr(effect, "ax_insert", lambda el, text, at="caret": ("complete", len(text), ""))
    done = hands.type_text("milk", pid=200)
    assert done.route == hands.ACCESSIBILITY and done.effect == hands.CONFIRMED and world.front == 100


def test_never_types_into_a_password_field(world, monkeypatch):
    monkeypatch.setattr(hands, "password_focused", lambda pid=None: True)
    done = hands.type_text("hunter2", pid=200)
    assert done.effect == hands.REFUSED and "password" in done.detail


# --- the operator: which app, which windows ---------------------------------------------------------------

def _row(wid, pid, layer=0, box=(100, 100, 800, 600), on=True, alpha=1.0):
    return {"kCGWindowNumber": wid, "kCGWindowOwnerPID": pid, "kCGWindowLayer": layer, "kCGWindowAlpha": alpha,
            "kCGWindowIsOnscreen": on, "kCGWindowBounds": dict(zip(("X", "Y", "Width", "Height"), box))}


def test_the_picture_is_the_apps_window_even_on_another_space(monkeypatch):
    monkeypatch.setattr(op, "_regular_pids", lambda: {200, 300})
    monkeypatch.setattr(op, "_own_pids", lambda: {999})
    axkit = __import__("mint.screen.axkit", fromlist=["window_id"])
    monkeypatch.setattr(axkit, "focused_window", lambda pid: "w")
    monkeypatch.setattr(axkit, "window_id", lambda w: 11)
    rows = [_row(50, 300, box=(0, 0, 1440, 900)),                # the user's full-screen app in front
            _row(12, 200, box=(0, 0, 1440, 29)),                 # a strip of the app's own (not its window)
            _row(11, 200, on=False),                             # its working window, on another Space
            _row(60, 400, layer=27), _row(61, 400, layer=-200),  # a helper's overlay and a backdrop
            _row(62, 999)]                                       # Mint's own window
    ids, main = op.app_windows(200, rows)
    assert ids == [11] and main == (100, 100, 800, 600)


def test_menus_and_helper_panels_over_the_window_are_in_the_picture(monkeypatch):
    monkeypatch.setattr(op, "_regular_pids", lambda: {200, 300})
    monkeypatch.setattr(op, "_own_pids", lambda: {999})
    axkit = __import__("mint.screen.axkit", fromlist=["window_id"])
    monkeypatch.setattr(axkit, "focused_window", lambda pid: "w")
    monkeypatch.setattr(axkit, "window_id", lambda w: 11)
    rows = [_row(13, 200, layer=101, box=(150, 150, 200, 300)),          # its context menu
            _row(70, 500, box=(200, 200, 500, 400)),                     # the Open/Save panel service
            _row(50, 300, box=(120, 120, 300, 300)),                     # the user's own app over it: left out
            _row(11, 200)]
    assert op.app_windows(200, rows)[0] == [13, 70, 11]


def test_the_job_starts_in_the_running_app_it_names(monkeypatch):
    apps = [types.SimpleNamespace(localizedName=lambda n=n: n, processIdentifier=lambda p=p: p)
            for n, p in (("Brave Browser", 300), ("Notes", 200), ("Note", 201))]
    monkeypatch.setattr(op, "_running_regular_apps", lambda: apps)
    monkeypatch.setattr(op, "app_windows", lambda pid, rows=None: ([1], (0, 0, 10, 10)))
    monkeypatch.setattr(op, "_own_pids", lambda: set())
    assert op._named_app("Create a note in the Notes app") == 200
    assert op._named_app("write it down somewhere") is None


def _run_at(target):
    r = op.Run("goal")
    r.target_pid = target
    return r


def test_mint_follows_an_app_only_when_its_own_step_brought_it_forward(monkeypatch):
    focus_guard = __import__("mint.screen.focus_guard", fromlist=["_hands_idle"])
    monkeypatch.setattr(op, "_own_pids", lambda: {999})
    monkeypatch.setattr(hands, "app_of", lambda pid: types.SimpleNamespace(localizedName=lambda: "X"))
    # The user's app was in front before and after: nothing changed because of Mint (13 Dec: Mint used to "follow"
    # a full-screen video the user was watching).
    monkeypatch.setattr(hands, "front_pid", lambda: 300)
    monkeypatch.setattr(focus_guard, "_hands_idle", lambda: 99.0)
    r = _run_at(200)
    op._follow(r, "click", op.time.monotonic(), "clicked", front_before=300)
    assert r.target_pid == 200
    # Mint's click opened another app and the user touched nothing meanwhile: Mint works there now.
    op._follow(r, "click", op.time.monotonic(), "clicked", front_before=200)
    assert r.target_pid == 300


def test_the_user_switching_apps_mid_step_is_not_followed(monkeypatch):
    focus_guard = __import__("mint.screen.focus_guard", fromlist=["_hands_idle"])
    monkeypatch.setattr(op, "_own_pids", lambda: {999})
    monkeypatch.setattr(hands, "front_pid", lambda: 300)
    monkeypatch.setattr(focus_guard, "_hands_idle", lambda: 0.0)          # they just pressed something
    r = _run_at(200)
    op._follow(r, "click", op.time.monotonic() - 2.0, "clicked (in the background; ...)", front_before=200)
    assert r.target_pid == 200


def test_opening_an_app_already_running_works_in_it_without_raising_it(monkeypatch):
    from mint.screen import ground
    macos = __import__("mint.tools.macos", fromlist=["open_app"])
    monkeypatch.setattr(macos, "open_app", lambda *a, **k: pytest.fail("the app was opened (raised)"))
    monkeypatch.setattr(ground, "running_app", lambda name: types.SimpleNamespace(
        processIdentifier=lambda: 200, localizedName=lambda: "Notes"))
    monkeypatch.setattr(op, "app_windows", lambda pid, rows=None: ([1], (0, 0, 10, 10)))
    r = _run_at(300)
    monkeypatch.setattr(op, "_run", r)
    import PIL.Image
    said = op.act({"action": "open_app", "name": "Notes"}, op.Shot(1, PIL.Image.new("RGB", (4, 4)), (0, 0), 1.0,
                                                                     (4, 4)))
    assert r.target_pid == 200 and "work in it now" in said


def test_a_new_app_is_launched_behind_the_users(monkeypatch):
    from mint.screen import ground
    macos = __import__("mint.tools.macos", fromlist=["open_app"])
    opened = []
    monkeypatch.setattr(macos, "open_app", lambda name, background=False: opened.append(background) or "Opened")
    state = {"running": None}
    monkeypatch.setattr(ground, "running_app", lambda name: state["running"])
    monkeypatch.setattr(op, "app_windows", lambda pid, rows=None: ([1], (0, 0, 10, 10)))
    monkeypatch.setattr(op.time, "sleep", lambda s: state.update(running=types.SimpleNamespace(
        processIdentifier=lambda: 200, localizedName=lambda: "Notes")))
    r = _run_at(300)
    monkeypatch.setattr(op, "_run", r)
    import PIL.Image
    op.act({"action": "open_app", "name": "Notes"}, op.Shot(1, PIL.Image.new("RGB", (4, 4)), (0, 0), 1.0, (4, 4)))
    assert opened == [True] and r.target_pid == 200


@pytest.mark.parametrize("path,risky", [("Format > Font > Bold", False), ("Edit > Delete", True),
                                        ("File > Close", True), ("Disk > Format", True)])
def test_a_menu_is_judged_by_the_command_it_chooses(path, risky):
    import PIL.Image
    shot = op.Shot(1, PIL.Image.new("RGB", (4, 4)), (0, 0), 1.0, (4, 4))
    assert bool(op._risk_words({"action": "menu", "path": path}, shot)) is risky


# --- T2: elements that matter, new ones marked; T3: verify, close-ups, batches -----------------------------------

def _inv_shot(elements, title="Notes"):
    import PIL.Image
    shot = op.Shot(1, PIL.Image.new("RGB", (400, 300)), (0, 0), 1.0, (400, 300), 0, "Notes", title)
    shot.pid = 200
    return shot


def _e(label, role="AXButton", y=10, **extra):
    return {"label": label, "role": role, "kind": role, "box": (10, y, 20, 10), "actionable": True, **extra}


def test_with_too_many_elements_the_ones_the_task_names_are_kept_in_reading_order(monkeypatch):
    from mint.screen import ground
    many = [_e(f"Thing {i}", y=i % 250) for i in range(200)] + [_e("Export as PDF", y=280)]
    monkeypatch.setattr(ground, "inventory", lambda app=None, budget=1.2: {"elements": many, "title": "Doc"})
    shot = _inv_shot([])
    op.read_elements(shot, about="export this document as a PDF")
    labels = [label for _n, _r, label, _xy, _e in shot.elements]
    assert len(labels) == op.MAX_ELEMENTS and "Export as PDF" in labels
    assert [n for n, *_ in shot.elements] == list(range(1, op.MAX_ELEMENTS + 1))


def test_elements_new_since_the_last_step_are_marked(monkeypatch):
    from mint.screen import ground
    monkeypatch.setattr(ground, "inventory", lambda app=None, budget=1.2: {"elements": [_e("Save"), _e("Cancel")]})
    shot = _inv_shot([])
    op.read_elements(shot, previous={("AXButton", "Cancel")})
    text = op.elements_text(shot)
    assert '[1]* AXButton "Save"' in text and '[2] AXButton "Cancel"' in text and "new since" in text


def test_verify_reads_the_apps_own_text_first(monkeypatch):
    shot = _inv_shot([])
    shot.inv = {"elements": [{"label": "Note body", "value": "milk\neggs\nbutter"}]}
    monkeypatch.setattr(op, "_read_picture", lambda s: pytest.fail("read the picture although the tree had it"))
    assert op._verify({"text": "butter"}, shot).startswith("CHECKED: yes")
    monkeypatch.setattr(op, "_read_picture", lambda s: ["milk", "eggs"])     # gone: the picture is read too
    assert op._verify({"text": "jam", "gone": True}, shot).startswith("CHECKED: yes")


def test_verify_falls_back_to_the_picture_and_a_no_is_an_answer_not_an_error(monkeypatch):
    shot = _inv_shot([])
    shot.inv = {"elements": []}
    monkeypatch.setattr(op, "_read_picture", lambda s: ["Order placed", "Thank you"])
    assert op._verify({"text": "order placed"}, shot).startswith("CHECKED: yes")
    said = op._verify({"text": "Payment failed"}, shot)
    assert said.startswith("CHECKED: no") and not said.startswith("NOT")


def test_a_close_up_maps_its_pixels_back_to_the_right_screen_points(monkeypatch):
    import PIL.Image
    from mint.screen import capture as cap
    big = PIL.Image.new("RGB", (2880, 1800))                       # a Retina display, 1440 x 900 points
    monkeypatch.setattr(cap, "_cg", lambda ids, area: big)
    monkeypatch.setattr(op, "displays", lambda: [(0, 0, 1440, 900)])
    monkeypatch.setattr(op, "pick_display", lambda d=None: 0)
    shot = op.capture(zoom=(720, 450, 2.5))
    assert shot.size[0] <= op.SHOT_W
    cx, cy = shot.to_screen(shot.size[0] / 2, shot.size[1] / 2)
    assert abs(cx - 720) < 2 and abs(cy - 450) < 2                 # the middle of the close-up is the spot
    x0, _ = shot.to_screen(0, 0)
    assert abs(x0 - (720 - 1440 / 2.5 / 2)) < 2


def test_a_batch_stops_at_the_first_failure_and_says_what_was_not_done(monkeypatch):
    done = []

    def act(a, shot):
        done.append(a["action"])
        if a["action"] == "key":
            raise ValueError("needs the app in front")
        return "ok"
    monkeypatch.setattr(op, "act", act)
    r = op.Run("goal")
    said = op._act_steps({"steps": [{"action": "click", "x": 1, "y": 1}, {"action": "key", "keys": "cmd+down"},
                                    {"action": "type", "text": "butter"}]}, _inv_shot([]), r,
                         __import__("mint.app.control", fromlist=["generation"]).generation())
    assert done == ["click", "key"] and said.startswith("NOT ALL DONE") and "1 not done" in said


def test_a_batch_may_hold_only_simple_actions():
    assert op._steps_problem({"steps": [{"action": "drag"}]})
    assert op._steps_problem({"steps": [{"action": "click"}] * (op.STEPS_MAX + 1)})
    assert not op._steps_problem({"steps": [{"action": "click"}, {"action": "type"}, {"action": "verify"}]})


def test_a_risky_step_inside_a_batch_still_pauses_the_run():
    shot = _inv_shot([])
    shot.elements = [(1, "AXButton", "Send", (10, 10), {})]
    words = op._risk_words({"action": "steps", "steps": [{"action": "type", "text": "hi"},
                                                         {"action": "click", "element": 1}]}, shot)
    assert "send" in words


# --- T4: text selection and scrolling into view, from behind -------------------------------------------------------

class _Field:
    def __init__(self, value):
        self.value, self.range, self.focused = value, None, False


def test_select_text_sets_the_fields_own_selection(monkeypatch):
    from mint.screen import axkit, effect
    field = _Field("milk\neggs 🥚\nbread")
    monkeypatch.setattr(axkit, "attr", lambda el, name: {"AXValue": el.value, "AXFocused": el.focused}.get(name))

    class _Ax:
        @staticmethod
        def set(el, name, value):
            if name == "AXSelectedTextRange":
                el.range = value
            if name == "AXFocused":
                el.focused = value
            return 0

        @staticmethod
        def text_range(start, length):
            return (start, length)
    monkeypatch.setattr(effect, "LIVE", _Ax)
    done = hands.select_text(field, "bread")
    assert done.effect == hands.CONFIRMED and field.range == (len("milk\neggs ") + 2 + 1, 5)  # 🥚 = 2 UTF-16 units
    assert hands.select_text(field, "butter").effect == hands.REFUSED
    hands.select_text(field, "")
    assert field.range == (0, len("milk\neggs \nbread") + 2)


def test_select_and_reveal_are_allowed_in_a_batch():
    assert not op._steps_problem({"steps": [{"action": "select", "text": "x"}, {"action": "reveal", "text": "y"}]})


# --- audit 1 (10 Dec): safety ---------------------------------------------------------------------------------------

def test_a_click_that_got_through_unseen_is_never_sent_again_with_the_real_pointer(world, monkeypatch):
    from mint.screen import bg_pointer
    marked = []
    monkeypatch.setattr(bg_pointer, "mark_no_reach", lambda pid, why="": (marked.append(pid),
                                                                          world.log.append(("set aside", pid))))
    world.bg = _Sent(landed=False, why="the window did not change")
    world.bg.sent = True
    hands._unseen_at.clear()
    done = hands.click(10, 10, pid=200)
    assert not any(step[0] == "real" for step in world.log) and done.effect == hands.UNSEEN
    assert marked == []                  # clicking into a field often shows nothing: Mint's pointer stays on ...
    assert "look at the next picture first" in done.words("clicked") and "try another way" not in done.words("x")
    hands.click(12, 11, pid=200)
    assert marked == [200]               # ... but the same spot again: Mint's pointer is set aside first,
    assert world.log.index(("set aside", 200)) < len(world.log) - 1   # before the retry is sent (another way)


def test_each_job_starts_without_the_last_ones_notes(world):
    hands.needs_front(200)
    hands._unseen_at[200] = (1, 1)
    hands.reset()
    assert not hands._needs_front and not hands._unseen_at


def test_a_batch_approved_once_doesnt_approve_a_different_batch():
    shot = _inv_shot([])
    a = {"action": "steps", "steps": [{"action": "click", "x": 1, "y": 1}, {"action": "key", "keys": "cmd+delete"}]}
    b = {"action": "steps", "steps": [{"action": "key", "keys": "cmd+delete"}, {"action": "click", "x": 300, "y": 9}]}
    assert op._step_key(a, shot) != op._step_key(b, shot)


def test_per_app_rules_apply_to_risky_steps_too(monkeypatch):
    prefs = __import__("mint.core.prefs", fromlist=["get"])
    monkeypatch.setattr(prefs, "get", lambda key, *a: {"Notes": "never"} if key == "operator_apps" else None)
    shot = _inv_shot([])
    shot.elements = [(1, "AXButton", "Delete", (10, 10), {})]
    with pytest.raises(op._NotAllowed):
        op._step_words({"action": "click", "element": 1}, shot, op.Run("x"))
    monkeypatch.setattr(prefs, "get", lambda key, *a: {"Notes": "ask"} if key == "operator_apps" else None)
    words = op._step_words({"action": "click", "element": 1}, shot, op.Run("x"))
    assert "delete" in words and "work in Notes" in words


def test_no_input_goes_anywhere_when_the_apps_window_is_gone(monkeypatch):
    shot = _inv_shot([])
    shot.no_window = True
    monkeypatch.setattr(hands, "click", lambda *a, **k: pytest.fail("clicked although the app has no window"))
    monkeypatch.setattr(hands, "type_text", lambda *a, **k: pytest.fail("typed although the app has no window"))
    for action in ({"action": "click", "x": 5, "y": 5}, {"action": "type", "text": "hi"}):
        with pytest.raises(ValueError, match="no window"):
            op.act(action, shot)


def test_in_a_desktop_picture_there_is_no_pointer_or_keyboard(monkeypatch):
    shot = _inv_shot([])
    shot.pid, shot.app = None, "the Desktop (windows hidden in this picture)"
    monkeypatch.setattr(hands, "click", lambda *a, **k: pytest.fail("clicked the user's window under the Desktop"))
    with pytest.raises(ValueError):
        op.act({"action": "click", "x": 5, "y": 5}, shot)


def test_a_batch_clicks_later_controls_by_element_not_by_old_pixels():
    assert op._steps_problem({"steps": [{"action": "click", "x": 1, "y": 1}, {"action": "click", "x": 9, "y": 9}]})
    assert not op._steps_problem({"steps": [{"action": "click", "x": 1, "y": 1}, {"action": "click", "element": 3}]})


def test_selected_text_is_not_kept_in_the_memory():
    assert "salary" not in op._compact("1. x -> select -> selected “salary 120k” (accessibility; confirmed)")


# --- audit 1 (10 Dec): flow ----------------------------------------------------------------------------------------

def test_a_verify_inside_a_batch_looks_again_after_the_steps_before_it(monkeypatch):
    fresh = _inv_shot([])
    fresh.inv = {"elements": [{"label": "body", "value": "milk"}]}
    monkeypatch.setattr(op, "capture", lambda **k: fresh)
    monkeypatch.setattr(op, "read_elements", lambda shot, **k: None)
    monkeypatch.setattr(op, "_read_picture", lambda s: [])
    monkeypatch.setattr(op, "act", lambda a, shot: op._verify(a, shot) if a["action"] == "verify" else "typed")
    old = _inv_shot([])
    old.inv = {"elements": [{"label": "body", "value": ""}]}
    said = op._act_steps({"steps": [{"action": "type", "text": "milk"}, {"action": "verify", "text": "milk"}]},
                         old, op.Run("x"), __import__("mint.app.control", fromlist=["generation"]).generation())
    assert "CHECKED: yes" in said and not said.startswith("NOT")


@pytest.mark.parametrize("goal,expected", [("take notes about the meeting in Word", None),
                                           ("In Notes, add a line", 200), ("open the Notes app and add milk", 200),
                                           ("count the numbers in this list", None)])
def test_an_app_counts_as_named_only_when_it_is_said_as_an_app(monkeypatch, goal, expected):
    apps = [types.SimpleNamespace(localizedName=lambda n=n: n, processIdentifier=lambda p=p: p)
            for n, p in (("Notes", 200), ("Numbers", 201), ("Microsoft Word", 202))]
    monkeypatch.setattr(op, "_running_regular_apps", lambda: apps)
    monkeypatch.setattr(op, "app_windows", lambda pid, rows=None: ([1], (0, 0, 10, 10)))
    monkeypatch.setattr(op, "_own_pids", lambda: set())
    assert op._named_app(goal) == expected


def test_select_text_finds_the_text_where_lower_case_changes_length(monkeypatch):
    from mint.screen import axkit, effect
    field = _Field("İstanbul Ankara")
    monkeypatch.setattr(axkit, "attr", lambda el, name: {"AXValue": el.value, "AXFocused": True}.get(name))

    class _Ax:
        @staticmethod
        def set(el, name, value):
            el.range = value if name == "AXSelectedTextRange" else el.range
            return 0

        @staticmethod
        def text_range(start, length):
            return (start, length)
    monkeypatch.setattr(effect, "LIVE", _Ax)
    hands.select_text(field, "ankara")
    assert field.range == (9, 6)


def test_mint_never_takes_the_front_while_the_user_keeps_typing(world):
    world.idle = 0.1                                   # still typing after the whole wait
    clock = iter(range(0, 10_000, 1))
    with hands.Front(200, sleep=lambda s: None, clock=lambda: next(clock)) as front:
        pass
    assert not front.ok and world.front == 100 and "typing" in front.why("to click it")


def test_verify_matches_whole_words():
    shot = _inv_shot([])
    shot.inv = {"elements": [{"label": "status", "value": "Invoice unpaid"}]}
    import unittest.mock
    with unittest.mock.patch.object(op, "_read_picture", lambda s: []):
        assert op._verify({"text": "paid"}, shot).startswith("CHECKED: no")


# --- audit 2 (10 Dec) ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("goal", ["go to Home in chrome", "play music from my phone", "with photos of the trip"])
def test_everyday_words_are_not_app_names(monkeypatch, goal):
    apps = [types.SimpleNamespace(localizedName=lambda n=n: n, processIdentifier=lambda p=p: p)
            for n, p in (("Home", 300), ("Music", 301), ("Photos", 302))]
    monkeypatch.setattr(op, "_running_regular_apps", lambda: apps)
    monkeypatch.setattr(op, "app_windows", lambda pid, rows=None: ([1], (0, 0, 10, 10)))
    monkeypatch.setattr(op, "_own_pids", lambda: set())
    assert op._named_app(goal) is None


def test_typing_a_list_item_with_return_is_not_risky_but_a_terminal_command_is():
    shot = _inv_shot([])
    shot.app = "Reminders"
    assert not op._risk_words({"action": "type", "text": "buy stamps", "enter": True}, shot)
    shot.app = "Terminal"
    assert op._risk_words({"action": "type", "text": "rm -rf ~", "enter": True}, shot)


def test_a_look_for_a_verify_in_a_batch_doesnt_renumber_the_steps_after_it(monkeypatch):
    fresh = _inv_shot([])
    fresh.inv = {"elements": []}
    monkeypatch.setattr(op, "capture", lambda **k: fresh)
    monkeypatch.setattr(op, "read_elements", lambda shot, **k: None)
    used = []
    monkeypatch.setattr(op, "act", lambda a, shot: used.append(shot) or "ok")
    old = _inv_shot([])
    op._act_steps({"steps": [{"action": "type", "text": "a"}, {"action": "verify", "text": "a"},
                             {"action": "click", "element": 2}]}, old, op.Run("x"),
                  __import__("mint.app.control", fromlist=["generation"]).generation())
    assert used == [old, fresh, old]


# --- audit 4 (10 Dec) ----------------------------------------------------------------------------------------------

def test_a_later_click_on_an_old_unseen_spot_is_no_retry(world, monkeypatch):
    from mint.screen import bg_pointer
    marked = []
    monkeypatch.setattr(bg_pointer, "mark_no_reach", lambda pid, why="": marked.append(pid))
    world.bg = _Sent(landed=False)
    world.bg.sent = True
    hands.reset()
    hands.click(10, 10, pid=200)                   # into a field: nothing visible
    hands.new_step(200)                            # the operator went on to other steps
    hands.click(10, 10, pid=200)                   # the same spot, for a new reason
    assert marked == []


def test_a_new_job_gives_mints_pointer_back_to_apps_these_hands_set_aside(world, monkeypatch):
    from mint.screen import bg_pointer
    monkeypatch.setattr(bg_pointer, "_no_reach", {})
    world.bg = _Sent(landed=False)
    world.bg.sent = True
    hands.reset()
    hands.click(10, 10, pid=200)
    hands.click(10, 10, pid=200)                   # the same step again: set aside
    assert not bg_pointer.reaches(200)
    hands.reset()
    assert bg_pointer.reaches(200)


# --- audit 5 (10 Dec) ----------------------------------------------------------------------------------------------

def test_the_new_job_cleanup_keeps_marks_mints_pointer_made_itself(world, monkeypatch):
    from mint.screen import bg_pointer
    monkeypatch.setattr(bg_pointer, "_no_reach", {200: "it brought the app to the front"})
    hands.reset()
    hands._unseen_at[200] = (10, 10)
    hands._retry_spot(200, 10, 10)
    hands.reset()
    assert not bg_pointer.reaches(200)


# --- audit 7 (10 Dec) ----------------------------------------------------------------------------------------------

def test_a_click_that_worked_in_between_ends_the_unseen_spot(world, monkeypatch):
    from mint.screen import bg_pointer
    marked = []
    monkeypatch.setattr(bg_pointer, "mark_no_reach", lambda pid, why="": marked.append(pid))
    hands.reset()
    world.bg = _Sent(landed=False)
    world.bg.sent = True
    hands.click(500, 300, pid=7)                    # sent, nothing visible
    world.bg = _Sent(landed=True)
    hands.click(100, 100, pid=7)                    # another click lands
    world.bg = _Sent(landed=False)
    world.bg.sent = True
    hands.click(500, 300, pid=7)                    # a new click at the old spot: no retry
    assert marked == []


def test_an_accessibility_press_that_worked_ends_the_unseen_spot(world, monkeypatch):
    from mint.screen import bg_pointer
    marked = []
    monkeypatch.setattr(bg_pointer, "mark_no_reach", lambda pid, why="": marked.append(pid))
    hands.reset()
    world.bg = _Sent(landed=False)
    world.bg.sent = True
    hands.click(500, 300, pid=7)
    world.ax = hands.Result(hands.ACCESSIBILITY, hands.CONFIRMED, "pressed")
    hands.click(500, 300, pid=7, element={"ref": object()}, inv={})     # the retry, by element, worked
    assert marked == [7] and 7 not in hands._unseen_at
    world.ax = None
    hands.click(500, 300, pid=7)
    assert marked == [7]                            # nothing pending any more


def test_a_scroll_over_an_unseen_click_is_no_retry_of_it(world, monkeypatch):
    from mint.screen import bg_pointer
    marked = []
    monkeypatch.setattr(bg_pointer, "mark_no_reach", lambda pid, why="": marked.append(pid))
    monkeypatch.setattr(bg_pointer, "scroll", lambda *a, **k: _Sent(landed=True))
    hands.reset()
    world.bg = _Sent(landed=False)
    world.bg.sent = True
    hands.click(500, 300, pid=7)
    hands.scroll(500, 300, "down", 3, pid=7)
    assert marked == []


def test_scrolling_again_where_nothing_moved_keeps_mints_pointer(world, monkeypatch):
    from mint.screen import bg_pointer
    marked = []
    monkeypatch.setattr(bg_pointer, "mark_no_reach", lambda pid, why="": marked.append(pid))
    unseen = _Sent(landed=False)
    unseen.sent = True
    monkeypatch.setattr(bg_pointer, "scroll", lambda *a, **k: unseen)
    hands.reset()
    hands.scroll(500, 300, "down", 3, pid=7)          # the end of a list: nothing moves
    hands.scroll(500, 300, "down", 3, pid=7)
    assert marked == []


# --- T8: Mint's cursor shows where the user can see; Escape stops only when Mint has the front ----------------------

def test_the_cursor_shows_only_over_an_app_the_user_can_see(monkeypatch):
    from mint.ui import effects
    shown = []
    monkeypatch.setattr(effects.fx, "click", lambda x, y, label="", box=None: shown.append((x, y, box)) or 0.0)
    monkeypatch.setattr(hands, "visible", lambda x, y, pid: False)
    hands._spark("click", 10, 20, label="Send", pid=7, box=(0, 0, 40, 20))
    assert shown == []                                     # working behind the user's window: no flying cursor
    monkeypatch.setattr(hands, "visible", lambda x, y, pid: True)
    hands._spark("click", 10, 20, label="Send", pid=7, box=(0, 0, 40, 20))
    assert shown == [(10, 20, (0, 0, 40, 20))]             # the ring fits the control


def test_bringing_an_app_forward_says_so_on_the_notch(world):
    hands.front_note.update(text="", until=0.0)
    world.idle = 30.0
    with hands.Front(200):
        pass
    assert "Esc stops" in hands.front_note["text"] and hands.front_note["until"] > hands.time.monotonic()


def test_escape_stops_the_run_while_its_app_is_in_front(monkeypatch):
    stopped = []
    monkeypatch.setattr(op, "stop", lambda: stopped.append(1) or "Stopping.")
    monkeypatch.setattr(op, "_own_escape_at", [-1e9])           # (another test's Escape, a moment ago)
    monkeypatch.setattr(op, "_escape_at", [-1e9])
    r = op.Run("x")
    r.target_pid = 200
    monkeypatch.setattr(op, "_run", r)
    esc = types.SimpleNamespace(keyCode=lambda: 53)
    monkeypatch.setattr(hands, "front_pid", lambda: 300)          # the user's other app in front: their Escape
    op._on_key(esc)
    assert stopped == []
    monkeypatch.setattr(hands, "front_pid", lambda: 200)          # its app in front
    op._on_key(types.SimpleNamespace(keyCode=lambda: 36))         # Return: nothing
    op._on_key(esc)
    assert stopped == [1]


def test_only_a_guided_steps_box_waits_for_the_user(monkeypatch):
    from mint.ui import effects
    waits = []
    monkeypatch.setattr(effects.AppHelper, "callAfter", lambda f, *a: waits.append(a[-1]))
    monkeypatch.setattr(effects, "_glow", lambda **k: None)
    monkeypatch.setattr(effects, "focused_frame", lambda: (10, 10, 80, 20))
    e = effects.Effects.__new__(effects.Effects)
    e.built = True
    assert e.highlight(10, 10, 80, 20, always=True)                    # "where is it?": the overlay sleeps again after
    assert e.highlight(10, 10, 80, 20, always=True, waits=True) and e.highlight_focused(always=True, waits=True)
    assert waits == [False, True, True]


def test_a_guide_box_keeps_the_overlay_windows_up_while_mint_waits(monkeypatch):
    from mint.ui import effects
    later = []
    monkeypatch.setattr(effects.AppHelper, "callLater", lambda delay, f, *a: later.append(delay))
    stowed = []
    monkeypatch.setattr(effects.gfx, "stow", lambda w: stowed.append(w))
    e = effects.Effects.__new__(effects.Effects)
    e._overlays = [(None, "window", None, 1.0)]
    e._shown = True
    e._used_at = effects.time.monotonic() - effects.IDLE_HIDE - 5      # nothing drawn for a while
    e._guide_layers = ["box"]                                          # a guided step's box still showing
    e._maybe_hide()
    assert stowed == [] and e._shown and later
    e._guide_layers = []
    e._maybe_hide()
    assert stowed == ["window"]
