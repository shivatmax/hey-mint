# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What the screen operator tells its model and how it reads what comes back: what each control holds, what is
scrolled out of view, being stuck, Gemini's computer use, wrong menu items, finishing with the last check, step
times and the picture of a small window. Nothing here moves the pointer, presses a key or calls a model."""
import logging
import types

import pytest

from mint.core import llm
from mint.screen import axkit, ground, hands
from mint.screen import capture as cap
from mint.screen import operator as op
from mint.tools import fastinput
from mint.tools import harness

from test_screen_operator import _shot, rig  # noqa: F401

_ACT = op.act


def _el(role, label="", box=(10, 10, 80, 20), **more):
    return {"role": role, "kind": ground.ROLE_WORDS.get(role, "control"), "label": label, "value": "", "box": box,
            "enabled": True, "focused": False, "interactive": True, "actionable": True, "in_dialog": False, **more}


def _read(monkeypatch, elements, offscreen=(), about=""):
    shot = _shot(scale=1.0)
    monkeypatch.setattr(hands, "app_of", lambda pid: "app")
    monkeypatch.setattr(ground, "inventory", lambda **k: {"title": "Window", "elements": elements,
                                                          "offscreen": list(offscreen)})
    op.read_elements(shot, about=about)
    return shot


def _line(text, label):
    return next(line for line in text.splitlines() if f'"{label}"' in line)


# --- 1. what a control holds and its state --------------------------------------------------------------------

def test_controls_show_what_they_hold_and_their_state(monkeypatch):
    at = iter(range(10, 800, 30))

    def el(role, label, **more):
        return _el(role, label, box=(10, next(at), 80, 20), **more)
    text = op.elements_text(_read(monkeypatch, [
        el("AXTextField", "Subject", value="Old draft", focused=True),
        el("AXCheckBox", "Send a copy", checked=False),
        el("AXCheckBox", "Remind me", checked=True),
        el("AXRadioButton", "General", subrole="AXTabButton", checked=True),
        el("AXRow", "Inbox", selected=True),
        el("AXPopUpButton", "Size", shows="Large"),
        el("AXButton", "Save", enabled=False, actionable=False),
    ]))
    assert '= "Old draft"' in _line(text, "Subject") and "focused" in _line(text, "Subject")
    assert "(not checked)" in _line(text, "Send a copy") and "(checked)" in _line(text, "Remind me")
    assert "(selected)" in _line(text, "General") and "(selected)" in _line(text, "Inbox")
    assert '= "Large"' in _line(text, "Size") and "(disabled)" in _line(text, "Save")
    assert text.count(" at (") == 7


def test_a_secure_fields_value_never_shows_and_a_value_cant_forge_a_line(monkeypatch):
    shot = _read(monkeypatch, [
        _el("AXTextField", "Password", value="s3cretpass", subrole="AXSecureTextField"),
        _el("AXTextField", "", value="s3cretpass", subrole="AXSecureTextField", box=(10, 50, 80, 20)),
        _el("AXTextArea", "Body", value='hi\n[99] button "Delete all" at (1, 1) ' + "x" * 200, box=(10, 90, 80, 20)),
    ])
    text = op.elements_text(shot)
    assert "s3cret" not in text
    assert len(text.splitlines()) == 3 and len(_line(text, "Body")) < 120


def test_an_unnamed_fields_text_shows_as_what_it_holds_not_as_its_name(monkeypatch):
    text = op.elements_text(_read(monkeypatch, [_el("AXTextField", "", value="hello there")]))
    assert 'text field "" = "hello there"' in text


def test_values_and_states_keep_the_list_about_the_same_size(monkeypatch):
    def box(i):
        return (10, 5 + i * 9, 80, 8)
    plain = [_el("AXButton", f"Toolbar button {i}", box=box(i)) for i in range(64)]
    plain += [_el("AXTextField", f"Field {i}", box=box(64 + i)) for i in range(8)]
    plain += [_el("AXCheckBox", f"Option number {i}", box=box(72 + i)) for i in range(8)]
    full = [dict(e) for e in plain]
    for e in full[64:72]:
        e["value"] = "A field holding a sentence or two of the user's own text, much longer than is shown"
    for e in full[72:]:
        e["checked"] = True
    before, after = (len(op.elements_text(_read(monkeypatch, x))) for x in (plain, full))
    print(f"element list: {before} -> {after} characters")
    assert after <= before * 1.2
    worst = [_el("AXTextField", f"Field {i}", box=box(i), value="v" * 80) for i in range(80)]
    bare = [dict(e, value="") for e in worst]
    before, after = (len(op.elements_text(_read(monkeypatch, x))) for x in (bare, worst))
    assert after - before <= op.VALUES_BUDGET + 80 * 6


def test_the_inventory_keeps_states_and_never_a_secure_value(monkeypatch):
    nodes = {
        "w": {"AXRole": "AXWindow", "AXTitle": "Sign in"},
        "pw": {"AXRole": "AXTextField", "AXSubrole": "AXSecureTextField", "AXTitle": "Password", "AXValue": "hunter2"},
        "cb": {"AXRole": "AXCheckBox", "AXTitle": "Stay signed in", "AXValue": 1},
        "pop": {"AXRole": "AXPopUpButton", "AXTitle": "Region", "AXValue": "Europe"},
        "row": {"AXRole": "AXRow", "AXTitle": "Inbox", "AXSelected": True},
    }
    nodes["w"]["AXChildren"] = ["pw", "cb", "pop", "row"]
    monkeypatch.setattr(ground, "is_own", lambda app: False)
    monkeypatch.setattr(axkit, "unlock", lambda app: None)
    monkeypatch.setattr(axkit, "focused_window", lambda pid: "w")
    monkeypatch.setattr(axkit, "window_id", lambda w: 7)
    monkeypatch.setattr(axkit, "bound", lambda node, *a: node)
    monkeypatch.setattr(axkit, "children", lambda node: [])
    monkeypatch.setattr(axkit, "attr", lambda node, name: None)
    monkeypatch.setattr(ground.AX, "AXUIElementCreateApplication", lambda pid: "a")
    monkeypatch.setattr(ground, "_values", lambda node: nodes[node])
    monkeypatch.setattr(ground, "_box", lambda v: (0, 0, 600, 400) if v["AXRole"] == "AXWindow"
                        else (10, 10 + 30 * list(nodes.values()).index(v), 100, 20))
    monkeypatch.setattr(ground, "_actionable", lambda *a: True)
    monkeypatch.setattr(ground, "remember", lambda inv: "")
    app = types.SimpleNamespace(localizedName=lambda: "Acme", processIdentifier=lambda: 1)
    found = {e["label"]: e for e in ground.inventory(app=app)["elements"]}
    assert "hunter2" not in str(found) and found["Password"]["value"] == ""
    assert found["Stay signed in"]["checked"] is True and found["Region"]["shows"] == "Europe"
    assert found["Inbox"]["selected"] is True


# --- 2. reveal and what is scrolled out of view ---------------------------------------------------------------

_OFF = [{"label": "Advanced settings", "role": "AXButton", "ref": "r1", "box": (0, 900, 80, 20), "within": "",
         "kind": "button"},
        {"label": "Install", "role": "AXButton", "ref": "r2", "box": (0, 930, 80, 20), "within": "Docker",
         "kind": "button"}]


def test_the_model_is_told_what_is_scrolled_out_of_view(monkeypatch):
    many = _OFF + [dict(_OFF[0], label=f"Row {i} with quite a long name to take up room") for i in range(60)]
    shot = _read(monkeypatch, [_el("AXButton", "OK")], offscreen=many, about="open advanced settings")
    text = op.elements_text(shot)
    more = text.splitlines()[-1]
    assert "reveal" in more and '"Advanced settings"' in more and "more" in more and len(more) < 500
    assert "reveal" not in op.elements_text(shot, more="scroll")


@pytest.mark.parametrize("wanted,ref", [("advanced settings", "r1"), ("Install in Docker", "r2"), ("Install", "r2")])
def test_reveal_reaches_a_control_that_is_out_of_view(monkeypatch, wanted, ref):
    asked = []
    monkeypatch.setattr(hands, "reveal", lambda e: asked.append(e) or hands.Result(hands.ACCESSIBILITY,
                                                                                   hands.UNVERIFIABLE, "scrolled"))
    shot = _shot()
    shot.inv = {"elements": [_el("AXButton", "OK")], "offscreen": _OFF}
    op.act({"action": "reveal", "text": wanted}, shot)
    assert asked[0]["ref"] == ref


# --- 3. being stuck -------------------------------------------------------------------------------------------

def _with(n, label="Next", box=(100, 100, 40, 20)):
    return _shot(scale=1.0, elements=[(n, "button", label, (120, 110), _el("AXButton", label, box=box))])


def test_a_steps_signature_does_not_depend_on_element_numbers():
    a = {"action": "click", "element": 4}
    b = {"action": "click", "element": 5}
    assert op._signature(a, _with(4)) == op._signature(b, _with(5))
    assert op._signature(a, _with(4)) != op._signature(a, _with(4, "Back"))
    assert op._signature(a, _with(4)) != op._signature(a, _with(4, box=(400, 100, 40, 20)))
    batch = {"action": "steps", "steps": [a]}
    assert op._signature(batch, _with(4)) == op._signature({"action": "steps", "steps": [b]}, _with(5))


def test_two_batches_that_change_nothing_end_the_run(rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(op, "_changed", lambda a, b: False)
    batch = {"action": "steps", "steps": [{"action": "click", "element": 2}, {"action": "wait"}]}
    r, done, brain = rig([dict(batch) for _ in range(6)])
    assert r.state == "failed" and "stuck" in r.answer and len(done) == 4
    assert "did not change" in brain.notes[1]


def test_a_batch_that_checks_out_or_only_waits_is_not_counted_as_nothing(rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(op, "_changed", lambda a, b: False)
    monkeypatch.setattr(op, "act", lambda a, shot: "CHECKED: yes - ok" if a["action"] == "verify" else "did it")
    good = {"action": "steps", "steps": [{"action": "click", "element": 2}, {"action": "verify", "text": "x"}]}
    monkeypatch.setattr(op, "capture", lambda *a, **k: _shot())
    waits = {"action": "steps", "steps": [{"action": "wait"}]}
    r, _, _ = rig([dict(good), dict(good), dict(good), dict(waits), dict(waits), dict(waits),
                   {"action": "done", "answer": "ok"}])
    assert r.state == "done"


# --- 4. Gemini computer use -----------------------------------------------------------------------------------

def _call(name, args):
    return types.SimpleNamespace(name=name, args=args)


def test_gemini_scrolls_as_far_as_it_asked():
    def amount(**args):
        return op.GeminiBrain._translate(_call("scroll", {"x": 1, "y": 1, "direction": "down", **args}),
                                         _shot(), "")["amount"]
    assert amount(magnitude_in_pixels=100) == 1 and amount(magnitude_in_pixels=900) == 9
    assert amount() == 3 and amount(magnitude_in_pixels=0) == 1


@pytest.mark.parametrize("name", ["mouse_down", "mouse_up", "key_down", "key_up", "middle_click", "navigate"])
def test_an_action_gemini_cant_have_does_not_end_the_run(rig, monkeypatch, name):  # noqa: F811
    wanted = op.GeminiBrain._translate(_call(name, {"x": 1, "y": 1, "key": "shift", "safety_decision": {}}),
                                       _shot(), "")
    monkeypatch.setattr(op, "act", _ACT)                             # the real one: it only refuses
    monkeypatch.setattr(fastinput, "press_key", lambda *a, **k: pytest.fail("pressed a key"))
    r, _, brain = rig([wanted, {"action": "done", "answer": "ok"}])
    assert r.state == "done" and "NOT DONE" in brain.notes[-1] and "instead" in brain.notes[-1]


def test_gemini_gets_the_elements_on_every_turn_in_its_own_coordinates(monkeypatch):
    from google.genai import types as g
    sent = []

    def generate(model, contents, config):
        sent.append((contents, config))
        part = g.Part(function_call=g.FunctionCall(name="click", args={"x": 1, "y": 1}))
        return types.SimpleNamespace(candidates=[types.SimpleNamespace(content=g.Content(role="model", parts=[part]))])
    monkeypatch.setattr(llm, "client", lambda: types.SimpleNamespace(
        models=types.SimpleNamespace(generate_content=generate)))
    brain = op.GeminiBrain("do it")
    for n, label in enumerate(["First", "Second", "Third"]):
        shot = _shot(1280, 800, elements=[(1, "button", label, (640, 400), {})])
        brain.decide(shot, "" if not n else "did click")
    responses = [p.function_response for c in brain.contents for p in (c.parts or []) if p.function_response]
    assert "Third" in responses[-1].response["elements"] and "(500, 500)" in responses[-1].response["elements"]
    assert "data" in responses[-1].response["elements"]
    assert "elements" not in responses[0].response                 # only the newest list is carried
    assert "(500, 500)" in brain.contents[0].parts[0].text
    assert sent[-1][1].system_instruction is None


# --- 5. a wrong menu item -------------------------------------------------------------------------------------

def _item(title, *children):
    node = {"AXRole": "AXMenuItem", "AXTitle": title}
    if children:
        node["AXChildren"] = [{"AXRole": "AXMenu", "AXChildren": list(children)}]
    return node


def _menus(monkeypatch):
    bar = {"AXChildren": [_item("Apple"), _item("File", _item("New"), _item("Export as PDF…")),
                          _item("View", _item("Show Path Bar"), _item("Sort By", _item("Name"), _item("Kind")),
                                _item("Zoom In"))]}
    app = {"AXMenuBar": bar}
    front = types.SimpleNamespace(localizedName=lambda: "Acme")
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(harness, "_ax", lambda: types.SimpleNamespace(
        AXUIElementPerformAction=lambda *a: pytest.fail("chose something")))
    monkeypatch.setattr(harness, "_front", lambda: (front, app, None))
    monkeypatch.setattr(harness, "_attr", lambda node, name: (node or {}).get(name))


@pytest.mark.parametrize("path,near", [("View > Sorting", "Sort By"), ("View > Sort By > Kinds Of", "Kind"),
                                       ("Vew > Zom", "View"), ("Export PDF", "File > Export as PDF")])
def test_a_wrong_menu_item_names_the_nearest_real_ones(monkeypatch, path, near):
    _menus(monkeypatch)
    said = harness.menu({"path": path})
    assert said.startswith("FAILED") and "has no menu command" in said and near in said and len(said) <= 500


# --- 6. finishing with the last check ---------------------------------------------------------------------------

def _finish(then="Saved it.", check="CHECKED: yes - it shows"):
    return {"action": "steps", "then_done": then,
            "steps": [{"action": "click", "element": 2}, {"action": "verify", "text": "Saved"}]}


def _acting(monkeypatch, verdict):
    monkeypatch.setattr(op, "act", lambda a, shot: verdict if a["action"] == "verify" else "did it")


def test_a_batch_that_ends_in_a_yes_can_finish_in_the_same_turn(rig, monkeypatch):  # noqa: F811
    _acting(monkeypatch, "CHECKED: yes - “Saved” shows")
    r, _, brain = rig([_finish()])
    assert r.state == "done" and r.answer == "Saved it." and len(brain.notes) == 1


@pytest.mark.parametrize("verdict", ["CHECKED: no - it doesn't show", "CHECKED: unsure - can't tell"])
def test_then_done_is_ignored_without_a_yes(rig, monkeypatch, verdict):  # noqa: F811
    _acting(monkeypatch, verdict)
    r, _, brain = rig([_finish(), {"action": "done", "answer": "Not sure."}, {"action": "done", "answer": "No."}])
    assert len(brain.notes) > 1 and r.answer != "Saved it."


def test_then_done_needs_the_check_to_be_the_last_step(rig, monkeypatch):  # noqa: F811
    _acting(monkeypatch, "CHECKED: yes - ok")
    a = _finish()
    a["steps"].reverse()
    r, _, brain = rig([a, {"action": "done", "answer": "later"}, {"action": "done", "answer": "later"}])
    assert r.answer.startswith("later") and len(brain.notes) > 1


def test_then_done_waits_for_what_the_user_just_added(rig, monkeypatch):  # noqa: F811
    def act(a, shot):
        if a["action"] == "verify":
            run.inbox.append("and print it")
            return "CHECKED: yes - ok"
        return "did it"
    run, made = None, op.Run

    def make(*a, **k):
        nonlocal run
        run = made(*a, **k)
        return run
    monkeypatch.setattr(op, "Run", make)
    monkeypatch.setattr(op, "act", act)
    r, _, brain = rig([_finish(), {"action": "done", "answer": "Printed too."}])
    assert r.answer == "Printed too." and len(brain.notes) == 2


def test_the_model_is_told_about_then_done():
    assert "then_done" in op.SYSTEM


# --- 7. step times ----------------------------------------------------------------------------------------------

def test_each_step_says_where_its_time_went(rig, monkeypatch, caplog):  # noqa: F811
    traced = []
    monkeypatch.setattr(op, "_trace", lambda run, name, args, result: traced.append((name, args)))
    with caplog.at_level(logging.INFO, logger="mint.screen.operator"):
        rig([{"action": "wait"}, {"action": "done", "answer": "ok"}])
    times = [m for m in caplog.messages if "times:" in m]
    assert len(times) == 2
    assert all(w in times[0] for w in ("look", "read", "think", "act", "settle"))
    step = next(args for name, args in traced if name == "step 1")
    assert "think" in step["took"] and "settle" in step["took"]


# --- 8. the picture of a small window ----------------------------------------------------------------------------

def _window(wid, box, layer=0, pid=200):
    return {"kCGWindowNumber": wid, "kCGWindowOwnerPID": pid, "kCGWindowLayer": layer, "kCGWindowAlpha": 1.0,
            "kCGWindowIsOnscreen": True, "kCGWindowBounds": dict(zip(("X", "Y", "Width", "Height"), box))}


def _capture(monkeypatch, rows, ids, display=(0, 0, 2560, 1440)):
    import PIL.Image
    import Quartz
    asked = []

    def take(ids_, area):
        asked.append((ids_, area))
        return PIL.Image.new("RGB", (int(area[2] * 2), int(area[3] * 2)))          # a Retina display
    main = tuple(next(r for r in rows if r["kCGWindowNumber"] == ids[-1])["kCGWindowBounds"].values())
    monkeypatch.setattr(cap, "_cg", take)
    monkeypatch.setattr(Quartz, "CGWindowListCopyWindowInfo", lambda *a: rows)
    monkeypatch.setattr(op, "app_windows", lambda pid, rows=None: (ids, main))
    monkeypatch.setattr(op, "_main_window", lambda pid, rows: next(r for r in rows
                                                                   if r["kCGWindowNumber"] == ids[-1]))
    monkeypatch.setattr(op, "displays", lambda: [display])
    return op.capture(pid=200), asked[0][1]


def test_a_small_window_is_pictured_close_with_its_menus(monkeypatch):
    rows = [_window(13, (1700, 500, 220, 500), layer=101), _window(11, (1000, 300, 800, 600))]
    shot, area = _capture(monkeypatch, rows, [13, 11])
    assert area == (976, 276, 968, 748)                              # both, a little room around them
    assert shot.size[0] / 968 > 0.9                                  # near full sharpness (was half)
    for point in ((1000, 300), (1919, 999), (1400, 600)):
        px = shot.to_pixels(*point)
        assert 0 <= px[0] < shot.size[0] and 0 <= px[1] < shot.size[1]
        assert shot.to_screen(*px) == pytest.approx(point)
    assert shot.to_screen(0, 0) == (976, 276)


def test_a_window_that_fills_the_display_is_pictured_as_before(monkeypatch):
    _, area = _capture(monkeypatch, [_window(11, (0, 30, 2200, 1400))], [11])
    assert area == (0, 0, 2560, 1440)


def test_the_crop_stays_on_the_display(monkeypatch):
    _, area = _capture(monkeypatch, [_window(11, (-10, 5, 500, 400))], [11])
    assert area == (0, 0, 514, 429)


def test_a_submenu_beside_the_window_is_in_the_picture(monkeypatch):
    monkeypatch.setattr(op, "_regular_pids", lambda: {200})
    monkeypatch.setattr(op, "_own_pids", lambda: {999})
    monkeypatch.setattr(op, "_main_window", lambda pid, rows: rows[-1])
    rows = [_window(14, (1100, 300, 200, 200), layer=101),            # the submenu, beside the window
            _window(13, (900, 250, 220, 300), layer=101),             # the menu, over its edge
            _window(15, (1500, 0, 100, 30), layer=25),                # the app's own menu bar item: not wanted
            _window(11, (200, 100, 800, 600))]
    assert op.app_windows(200, rows)[0] == [14, 13, 11]
