# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Stop during a drag or while typing, typing that must not erase or repeat, a recording of the second display, and
pictures that must not stay on disk. Every system call is faked: nothing is clicked, typed or captured."""
import types
from pathlib import Path

import pytest
import Quartz
from PIL import Image

from mint.app import control
from mint.screen import bg_pointer, effect, ground, hands, vision
from mint.screen import operator as op
from mint.tools import fastinput, screenrec, screenshots

DOWN, UP = Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp


@pytest.fixture
def posted(monkeypatch):
    """Real mouse and key events, caught at CGEventPost."""
    seen = []

    def post(tap, event):
        kind = Quartz.CGEventGetType(event)
        p = Quartz.CGEventGetLocation(event)
        key = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
        seen.append((kind, key if kind == Quartz.kCGEventKeyDown else (round(p.x), round(p.y))))
    monkeypatch.setattr(Quartz, "CGEventPost", post)
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(effect, "pointer_at", lambda: (5.0, 5.0))
    monkeypatch.setattr(effect, "give_pointer_back", lambda was, at: False)
    control.resume()
    yield seen
    control.resume()


def stop_after_first_drag(monkeypatch, module_time):
    """The user says stop while the drag is on its way."""
    real = Quartz.CGEventCreateMouseEvent

    def create(source, kind, point, button):
        if kind == Quartz.kCGEventLeftMouseDragged and not control.stopped():
            control.stop()
        return real(source, kind, point, button)
    monkeypatch.setattr(Quartz, "CGEventCreateMouseEvent", create)


def test_a_drag_stopped_half_way_lets_the_button_go_where_it_began(posted, monkeypatch):
    monkeypatch.setattr(bg_pointer, "drag", lambda *a, **k: bg_pointer.Sent())
    stop_after_first_drag(monkeypatch, ground)
    ground.mouse_drag(100, 100, 500, 500, 0.3)
    ups = [where for kind, where in posted if kind == UP]
    assert ups == [(100, 100)]


def test_stopping_a_real_drag_presses_escape_before_letting_go(posted, monkeypatch):
    stop_after_first_drag(monkeypatch, op)
    op.real_drag(100, 100, 500, 500, 0.5)
    kinds = [(kind, what) for kind, what in posted if kind in (UP, Quartz.kCGEventKeyDown)]
    assert kinds[0] == (Quartz.kCGEventKeyDown, fastinput.KEYS["escape"]) and kinds[-1][0] == UP


def test_a_background_drag_stopped_half_way_does_not_drop_at_the_target(monkeypatch):
    sent = []
    target = bg_pointer.Target(42, 7, (0.0, 0.0, 1000.0, 800.0), "App")

    class Gesture:
        def __init__(self, *a):
            self.target, self.result = target, bg_pointer.Sent()

        def open(self):
            return True

        def close(self, end):
            pass

        def verdict(self, look_for):
            return self.result

    def send(event, _target):
        kind, p = Quartz.CGEventGetType(event), Quartz.CGEventGetLocation(event)
        sent.append((kind, (round(p.x), round(p.y))))
        if kind == Quartz.kCGEventLeftMouseDragged:
            control.stop()
    monkeypatch.setattr(bg_pointer, "_Gesture", Gesture)
    monkeypatch.setattr(bg_pointer, "_send", send)
    monkeypatch.setattr(bg_pointer, "_stamp", lambda *a: None)
    control.resume()
    try:
        bg_pointer.drag(100, 100, 500, 500, seconds=0.2)
    finally:
        control.resume()
    assert [where for kind, where in sent if kind == UP] == [(100, 100)]


def test_stopping_the_screen_job_ends_typing_that_is_under_way(monkeypatch):
    """operator.stop() (Escape twice, the notch's Stop) sets the run's flag only, not Mint's stop switch."""
    import threading
    flag, keys = threading.Event(), []

    def post(event, pid=None):
        keys.append(event)
        flag.set()
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(Quartz, "CGEventPostToPid", lambda pid, event: post(event, pid))
    control.resume()
    run = types.SimpleNamespace(stop_flag=flag, turn=0, on_end=object(), started=0.0)
    done = threading.Event()
    typed = []

    def loop(r, brain=None):
        typed.append(fastinput.type_unicode("x" * 50, pid=4242, gap=0,
                                            watch=types.SimpleNamespace(moved=lambda now=True: "",
                                                                        stepped=lambda: None)))
    monkeypatch.setattr(op, "_loop", loop)
    monkeypatch.setattr(op, "_escape_stops", lambda on, r=None: None)
    monkeypatch.setattr(op, "_finish", lambda r: None)
    monkeypatch.setattr(op, "_next", done.set)
    monkeypatch.setattr(op, "_run", None)
    op._launch(run)
    assert done.wait(5)
    assert typed[0] <= 1 and len(keys) <= 2


def test_stop_while_waiting_for_a_pause_does_not_bring_the_app_forward(monkeypatch):
    forwarded = []
    monkeypatch.setattr(hands, "front_pid", lambda: 100)
    monkeypatch.setattr(op, "on_current_space", lambda pid: True)
    monkeypatch.setattr(hands, "_forward", lambda pid: forwarded.append(pid) or True)
    idle = [0.0]
    monkeypatch.setattr(hands, "_hands_idle", lambda: idle[0])

    def sleep(_s):
        control.stop()
        idle[0] = 30.0
    control.resume()
    try:
        with hands.Front(200, sleep=sleep) as front:
            assert not front.ok
        assert forwarded == []
    finally:
        control.resume()


class Field:
    def __init__(self, value):
        self.value = value


def typing(monkeypatch, field, progress, after):
    """type_text into a native text area whose accessibility write comes out as `progress`, leaving `after`."""
    from mint.screen import axkit
    keys = []

    def insert(element, text, at="caret"):
        element.value = after
        return progress, len(text) // 2, ""
    monkeypatch.setattr(hands, "password_focused", lambda pid=None: False)
    monkeypatch.setattr(hands, "front_pid", lambda: 200)
    monkeypatch.setattr(axkit, "focused_element", lambda pid=None: field)
    monkeypatch.setattr(axkit, "attr", lambda el, name: {"AXRole": "AXTextArea", "AXValue": el.value}.get(name))
    monkeypatch.setattr(effect, "ax_insert", insert)
    monkeypatch.setattr(fastinput, "press_key", lambda key, mods=None, pid=None: keys.append((key, mods)) or "ok")
    monkeypatch.setattr(fastinput, "type_unicode", lambda text, pid=None, watch=None: keys.append(("type", text)) or
                        len(text))
    monkeypatch.setattr(fastinput, "TypingWatch", lambda *a, **k: types.SimpleNamespace(moved=lambda now=True: "",
                                                                                         reason=""))
    control.resume()
    return keys


def test_half_typed_text_never_selects_all_over_what_was_already_there(monkeypatch):
    field = Field("Dear Sam, the old notes. ")
    keys = typing(monkeypatch, field, "partial", "Dear Sam, the old notes. See you")
    done = hands.type_text("See you on Monday", pid=200)
    assert keys == []                      # no select all, nothing typed over the old text
    assert done.effect == hands.REFUSED and "only" in done.detail


def test_half_typed_text_into_an_empty_field_is_typed_again(monkeypatch):
    keys = typing(monkeypatch, Field(""), "partial", "See")
    hands.type_text("See you", pid=200)
    assert keys == [("a", ["command"]), ("type", "See you")]


def test_text_that_went_in_but_reads_differently_is_not_typed_twice(monkeypatch):
    keys = typing(monkeypatch, Field(""), "unverifiable", "milk eggs")
    done = hands.type_text("milk\neggs", pid=200, enter=True)
    assert keys == []
    assert done.effect == hands.REFUSED and "Return was not pressed" in done.detail


def test_text_that_left_the_field_unchanged_is_still_typed_with_keys(monkeypatch):
    keys = typing(monkeypatch, Field("a"), "unverifiable", "a")
    hands.type_text("milk\neggs", pid=200)
    assert keys == [("type", "milk\neggs")]


def test_an_area_on_the_second_display_is_not_clipped_into_the_main_one(monkeypatch):
    monkeypatch.setattr(screenrec, "helper_path", lambda: Path("/bin/echo"))
    monkeypatch.setattr(screenrec, "main_display", lambda: (0.0, 0.0, 1440.0, 900.0))
    monkeypatch.setattr(op, "displays", lambda: [(0.0, 0.0, 1440.0, 900.0), (1440.0, 0.0, 1920.0, 1080.0)])
    monkeypatch.setattr(screenrec, "locate", lambda region, point=False: ((1700.0, 200.0, 640.0, 360.0), "video"))
    monkeypatch.setattr(screenrec, "_show", lambda rect, note: None)
    monkeypatch.setattr(screenrec, "_pending", {})
    screenrec.start(target="area", region="the video player")
    assert screenrec._pending["args"] == ["--rect", "1700,200,640,360"]


def test_a_folder_that_cannot_be_made_does_not_leave_recording_stuck(monkeypatch):
    monkeypatch.setattr(screenrec, "helper_path", lambda: Path("/bin/echo"))
    monkeypatch.setattr(screenrec, "check", lambda: {"screen_recording": True})
    monkeypatch.setattr(screenrec, "_rec", {})

    def gone():
        raise PermissionError("the drive is not there")
    monkeypatch.setattr(screenrec, "_new_file", gone)
    said = screenrec._record("the whole screen", [])
    assert "Could not" in said and not screenrec.busy()


def test_looking_at_the_screen_keeps_no_picture_on_disk(monkeypatch):
    picture = Image.new("RGB", (200, 100), "white")
    picture.paste("black", (0, 0, 100, 100))

    class Grabber:
        monitors = [{"left": 0, "top": 0, "width": 200, "height": 100}]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def grab(self, area):
            return types.SimpleNamespace(size=picture.size, bgra=picture.convert("RGBA").tobytes("raw", "BGRA"))
    monkeypatch.setattr(vision, "_MSS", Grabber)
    monkeypatch.setattr(vision, "blind_to_others", lambda image=None, area=None: False)
    old = Path.home() / "Library" / "Logs" / "Mint" / "last_look.jpg"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b"an older picture of the screen")
    assert vision.grab_screen(0)["mime_type"] == "image/jpeg"
    assert not old.exists()


def test_a_screenshot_being_read_in_the_background_is_not_read_a_second_time(tmp_path, monkeypatch):
    older, newer = tmp_path / "Screenshot 1.png", tmp_path / "Screenshot 2.png"
    for path in (older, newer):
        path.write_bytes(b"x")
    read = []
    monkeypatch.setattr(screenshots, "INDEX", tmp_path / "index.json")
    monkeypatch.setattr(screenshots, "_all", lambda: [newer, older])
    monkeypatch.setattr(screenshots, "read_text", lambda p: read.append(p.name) or "text")
    monkeypatch.setattr(screenshots, "_indexing",
                        {"running": True, "done": 0, "total": 1, "paths": {str(older)}})
    _index, waiting = screenshots.update()
    assert read == ["Screenshot 2.png"] and waiting == 1


def _rows_shot(names):
    """A list with a Delete button on each row."""
    elements, listed = [], []
    for n, name in enumerate(names):
        y = 100 + 60 * n
        text = {"role": "AXStaticText", "label": name, "box": (20, y, 200, 20), "interactive": False}
        button = {"role": "AXButton", "label": "Delete", "box": (400, y, 60, 20), "interactive": True}
        elements += [text, button]
        listed.append((n + 1, "button", "Delete", (430, y + 10), button))
    shot = op.Shot(1, Image.new("RGB", (800, 600)), (0.0, 0.0), 1.0, (800, 600), 0, "Reminders", "List")
    shot.elements, shot.inv = listed, {"elements": elements}
    return shot


def test_a_yes_for_one_rows_delete_is_not_a_yes_for_another_rows():
    shot = _rows_shot(["Alex invoice", "Sam invoice"])
    first = op._step_key({"action": "click", "element": 1}, shot)
    second = op._step_key({"action": "click", "element": 2}, shot)
    assert first != second
    # ... and the same row is still the same step when the list was read again, or its window moved down a little
    again = _rows_shot(["Alex invoice", "Sam invoice"])
    assert op._step_key({"action": "click", "element": 1}, again) == first
    for e in again.inv["elements"]:
        x, y, w, h = e["box"]
        e["box"] = (x + 40, y + 25, w, h)
    again.elements = [(i, r, l, (px + 40, py + 25), e) for i, r, l, (px, py), e in again.elements]
    assert op._step_key({"action": "click", "element": 1}, again) == first


def test_stop_ends_the_scroll_and_look_of_show(monkeypatch):
    from mint.screen import ocr, pointer
    reads = []

    def read():
        reads.append(1)
        control.stop()                        # "stop", said while it was reading the screen
        control.resume()
        return [{"text": f"line {len(reads)}", "box": (10, 10, 50, 10)}], None
    monkeypatch.setattr(pointer, "_read", read)
    monkeypatch.setattr(pointer, "match", lambda *a, **k: ([], ""))
    monkeypatch.setattr(pointer, "_look_for", lambda query: None)
    monkeypatch.setattr(pointer.time, "sleep", lambda s: None)
    monkeypatch.setattr(ocr, "_front_window", lambda: None)
    monkeypatch.setattr(fastinput, "scroll", lambda *a, **k: "")
    control.resume()
    out = pointer.show("the refund line")
    assert len(reads) == 1 and out.startswith("STOPPED"), out


def test_chrome_quitting_while_connecting_is_said_plainly(monkeypatch):
    from mint.tools import cdp
    monkeypatch.setattr(cdp, "_refused", (0.0, ""))
    monkeypatch.setattr(cdp, "consent_state", lambda: "ready")
    monkeypatch.setattr(cdp, "_active_port", lambda: None)         # quit between the two looks
    with pytest.raises(cdp.ConsentNeeded) as said:
        cdp._attach_user_chrome()
    assert said.value.step == "closed"


# --- what a stopped action says ---------------------------------------------------------------------------------

def test_a_stopped_drag_is_not_reported_as_done(posted, monkeypatch):
    from mint.ui.effects import fx
    monkeypatch.setattr(bg_pointer, "drag", lambda *a, **k: bg_pointer.Sent())
    monkeypatch.setattr(fx, "drag", lambda *a, **k: 0)
    monkeypatch.setattr(vision, "_last_area", (0, 0, 1000, 1000))
    monkeypatch.setattr(vision, "to_point", lambda x, y, area: (float(x), float(y)))
    stop_after_first_drag(monkeypatch, ground)
    said = vision.drag(from_x=100, from_y=100, to_x=500, to_y=500)
    assert said.startswith("STOPPED") and "Dragged" not in said


@pytest.mark.parametrize("real_drag", [None, "operator"])
def test_a_stopped_drag_of_the_screen_job_is_not_done(posted, monkeypatch, real_drag):
    monkeypatch.setattr(bg_pointer, "drag", lambda *a, **k: bg_pointer.Sent())
    monkeypatch.setattr(hands, "_spark", lambda *a, **k: None)
    monkeypatch.setattr(hands, "Front", lambda pid: __import__("contextlib").nullcontext(
        types.SimpleNamespace(ok=True, note=lambda: "")))
    stop_after_first_drag(monkeypatch, ground)
    done = hands._drag(100, 100, 500, 500, seconds=0.3, real_drag=op.real_drag if real_drag else None)
    assert not done.done and "stop" in done.detail


def test_stop_before_the_paste_says_nothing_was_typed(monkeypatch):
    from mint.screen import axkit
    from mint.ui.effects import fx
    monkeypatch.setattr(fx, "click", lambda *a, **k: 0)
    monkeypatch.setattr(effect, "LIVE", types.SimpleNamespace(chromium=lambda pid: True))
    monkeypatch.setattr(effect, "in_web_area", lambda ref: True)
    monkeypatch.setattr(axkit, "attr", lambda ref, name: "" if name == "AXValue" else True)
    monkeypatch.setattr(ground, "ensure_on_top", lambda *a: "")
    monkeypatch.setattr(ground, "mouse_click", lambda *a, **k: control.stop())
    monkeypatch.setattr(ground, "inventory", lambda app: {"dialog": "", "items": [], "app": "App", "title": ""})
    monkeypatch.setattr(ground, "_changes", lambda *a: "")
    monkeypatch.setattr(effect, "window_changes", lambda *a, **k: [])
    monkeypatch.setattr(effect, "window_snapshot", lambda: [])
    front = types.SimpleNamespace(raised=False, need=lambda: True, give_back=lambda: "", app="App", prior=None)
    chosen = {"ref": object(), "box": (0, 0, 10, 10), "label": "Message", "value": "", "role": "AXTextArea"}
    control.resume()
    try:
        said = ground._act_type(chosen, "field 'Message'", "exact", "hello there", False, False,
                                {"app": "App", "pid": 4242}, {"dialog": ""}, "App", False, front, 0.0, [],
                                control.generation())
    finally:
        control.resume()
    assert "nothing was typed" in said and "Typed" not in said


def test_a_field_that_took_the_text_and_cannot_be_read_is_not_typed_into_twice(monkeypatch):
    keys = typing(monkeypatch, Field(None), "unverifiable", None)
    done = hands.type_text("milk", pid=200)
    assert keys == [] and done.effect == hands.UNVERIFIABLE
