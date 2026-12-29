# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors
"""The keyboard: shortcuts on any layout, line breaks that don't send half a message, the browser's address bar,
and a terminal waiting for a password. Every system call is faked: nothing is read from this Mac or typed."""
import types

import pytest

from mint.screen import axkit, browser_page, effect, hands, operator, terminals
from mint.tools import everyday, fastinput, keyboard_layout as kl

# --- layouts: (key code -> character) as macOS answers for each held-modifier state -------------------------------

US = {code: ch for ch, code in fastinput.KEYS.items() if len(ch) == 1}
US.update({24: "=", 27: "-", 39: "'", 41: ";", 42: "\\", 43: ",", 44: "/", 47: ".", 50: "`"})
US_SHIFT = {code: ch.upper() for code, ch in US.items() if ch.isalpha()}
US_SHIFT.update(dict(zip([18, 19, 20, 21, 23, 22, 26, 28, 25, 29, 24, 44], "!@#$%^&*()+?")))


def layout(plain, shift=None, cmd=None, cmd_shift=None, option=None):
    states = {0: plain, kl.SHIFT: shift or {}, kl.OPTION: option or {}, kl.SHIFT | kl.OPTION: {}}
    command = plain if cmd is None else cmd
    states.update({kl.CMD: command, kl.CMD | kl.SHIFT: cmd_shift if cmd_shift is not None else (shift or {}),
                   kl.CMD | kl.OPTION: option or {}, kl.CMD | kl.SHIFT | kl.OPTION: {}})
    return states


def swapped(table, *pairs):
    out = dict(table)
    for code, ch in pairs:
        out[code] = ch
    return out


QWERTY = layout(US, US_SHIFT)
_NUMBERS = [(18, "&"), (19, "é"), (20, '"'), (21, "'"), (23, "("), (22, "§"), (26, "è"), (28, "!"), (25, "ç"), (29, "à")]
_AZ = swapped(US, (0, "q"), (12, "a"), (13, "z"), (6, "w"), (46, ","), (41, "m"), *_NUMBERS)
AZERTY = layout(_AZ, dict(zip([18, 19, 20, 21, 23, 22, 26, 28, 25, 29], "1234567890")))
QWERTZ = layout(swapped(US, (16, "z"), (6, "y"), (33, "ü"), (44, "-")), swapped(US_SHIFT, (26, "/")), option={23: "["})
_DV = dict(zip([12, 13, 14, 15, 17, 16, 32, 34, 31, 35, 0, 1, 2, 3, 5, 4, 38, 40, 37, 41, 6, 7, 8, 9, 11, 45, 46],
               "',.pyfgcrlaoeuidhtns;qjkxbm"))
DVORAK_QWERTY_CMD = layout(swapped(US, *_DV.items()), cmd=US)
RUSSIAN = layout({0: "ф", 8: "с", 9: "м", 33: "х"}, cmd={0: "a", 8: "c", 9: "v"})


@pytest.fixture
def keys(monkeypatch):
    """Which key codes and flags press_key sends; `keys.layout(t)` sets the fake keyboard."""
    sent = types.SimpleNamespace(down=[], text="")

    class Quartz:
        def CGEventCreateKeyboardEvent(self, source, code, down):
            return {"code": code, "down": down, "flags": 0, "text": ""}

        def CGEventKeyboardSetUnicodeString(self, event, n, ch):
            event["text"] = ch

        def CGEventSetFlags(self, event, flags):
            event["flags"] = flags

    def post(event, pid=None, even_if_stopped=False):
        if event["down"]:
            sent.down.append((event["code"], event["flags"]))
            sent.text += event["text"]

    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(fastinput, "Quartz", Quartz())
    monkeypatch.setattr(fastinput, "_post", post)
    monkeypatch.setattr(fastinput, "time", types.SimpleNamespace(monotonic=lambda: 0.0, sleep=lambda s: None))

    def use(tables, ascii_tables=None):
        monkeypatch.setattr(kl, "_read", lambda: (tables, ascii_tables or QWERTY))

    sent.layout = use
    return sent


CMD = fastinput.MODIFIERS["command"]
SHIFT = fastinput.MODIFIERS["shift"]
CTRL = fastinput.MODIFIERS["control"]
ALT = fastinput.MODIFIERS["option"]


@pytest.mark.parametrize("tables, key, code", [
    (AZERTY, "a", 12), (AZERTY, "q", 0), (AZERTY, "w", 6), (AZERTY, "z", 13), (AZERTY, "m", 41),
    (QWERTZ, "z", 16), (QWERTZ, "y", 6), (QWERTY, "a", 0), (QWERTY, "comma", 43),
    (DVORAK_QWERTY_CMD, "v", 9),                       # "Dvorak - QWERTY Command": shortcuts stay where QWERTY has them
])
def test_a_shortcut_uses_the_key_of_the_current_layout(keys, tables, key, code):
    keys.layout(tables)
    assert fastinput.press_key(key, ["command"]).startswith("Pressed")
    assert keys.down == [(code, CMD)]


def test_control_uses_the_plain_position_and_ascii_for_other_scripts(keys):
    keys.layout(DVORAK_QWERTY_CMD)
    fastinput.press_key("c", ["control"])
    assert keys.down == [(34, CTRL)]                   # Dvorak's "c" key
    keys.down.clear()
    keys.layout(RUSSIAN)
    fastinput.press_key("c", ["control"])
    assert keys.down == [(8, CTRL)]


def test_a_digit_shortcut_on_azerty_is_the_number_key_without_shift(keys):
    keys.layout(AZERTY)
    fastinput.press_key("3", ["command"])
    assert keys.down == [(20, CMD)]                    # never Cmd+Shift+3 (a screenshot)
    keys.down.clear()
    fastinput.press_key("3")                           # alone, the digit needs Shift there
    assert keys.down == [(20, SHIFT)]


def test_a_shift_character_adds_shift_and_an_option_one_is_refused_in_a_shortcut(keys):
    keys.layout(QWERTZ)
    fastinput.press_key("/", ["command"])
    assert keys.down == [(26, CMD | SHIFT)]
    keys.down.clear()
    said = fastinput.press_key("[", ["command"])
    assert said.startswith("Cannot press") and keys.down == []
    fastinput.press_key("[")                           # alone it is just the character: Option is fine
    assert keys.down == [(23, ALT)]


def test_a_character_the_layout_lacks_is_refused_never_another_letter(keys):
    keys.layout(layout({0: "q", 1: "a"}))              # a Latin layout without it: no other layout is asked
    assert fastinput.press_key("b", ["command"]).startswith("Cannot press")
    assert keys.down == []


def test_named_keys_stay_and_a_layout_that_cant_be_read_uses_the_table(keys, monkeypatch):
    keys.layout(AZERTY)
    fastinput.press_key("return")
    fastinput.press_key("left", ["command"])
    assert keys.down == [(36, 0), (123, CMD)]
    keys.down.clear()
    monkeypatch.setattr(kl, "_read", lambda: None)
    fastinput.press_key("a", ["command"])
    assert keys.down == [(0, CMD)]


def test_off_the_main_thread_without_a_main_loop_the_keyboard_is_never_asked(monkeypatch):
    import threading
    asked, got = [], []
    monkeypatch.setattr(kl, "_read", lambda: asked.append(1) or (AZERTY, QWERTY))
    monkeypatch.setattr(kl, "_main_loop_running", lambda: False)
    worker = threading.Thread(target=lambda: got.append(kl.find("a", command=True, held=True)))
    worker.start()
    worker.join(2)
    assert got == [None] and asked == []


def test_a_busy_main_thread_is_not_waited_for_long_and_the_last_layout_is_used(monkeypatch):
    import threading

    from PyObjCTools import AppHelper
    monkeypatch.setattr(kl, "_main_loop_running", lambda: True)
    monkeypatch.setattr(kl, "MAIN_WAIT", 0.05)
    monkeypatch.setattr(kl, "FIRST_WAIT", 0.05)
    monkeypatch.setattr(kl, "no_answer", False)
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn: None)          # it never runs
    got = []

    def ask():
        got.append(kl.find("a", command=True, held=True))
        monkeypatch.setattr(kl, "_last", (AZERTY, QWERTY))
        got.append(kl.find("a", command=True, held=True))

    worker = threading.Thread(target=ask)
    worker.start()
    worker.join(2)
    assert got == [None, (12, ())]


def test_the_name_of_a_pressed_key_follows_the_layout(monkeypatch):
    monkeypatch.setattr(kl, "_read", lambda: (AZERTY, QWERTY))
    assert kl.char_for(12, command=True) == "a"        # teach mode records what the user meant


# --- line breaks ----------------------------------------------------------------------------------------------

MESSAGE = "Running late.\nSee you at 5."


@pytest.fixture
def app(keys, monkeypatch):
    """App 200: what kind of thing it is, what was pasted, and which keys went."""
    w = types.SimpleNamespace(bundle="com.example.editor", name="Editor", chromium=False, web=False, pasted=[],
                              secure=False, owner=None, pref={}, value="", field="text", role="AXTextArea", keys=keys)

    class Board:
        def clearContents(self):
            pass

        def setString_forType_(self, text, kind):
            w.pasted.append(text)

    class Clip:
        def __enter__(self):
            return types.SimpleNamespace(board=Board())

        def __exit__(self, *exc):
            pass

    monkeypatch.setattr(everyday, "_Clipboard", Clip)
    monkeypatch.setattr(fastinput, "_front_pid", lambda: 200)
    monkeypatch.setattr(fastinput, "_focused", lambda pid: "field")
    monkeypatch.setattr(fastinput, "_window_of", lambda element: "window")
    monkeypatch.setattr(fastinput, "_is_password", lambda element: False)
    monkeypatch.setattr(hands, "app_of", lambda pid: types.SimpleNamespace(
        bundleIdentifier=lambda: w.bundle, localizedName=lambda: w.name))
    monkeypatch.setattr(effect.LIVE, "chromium", lambda pid: w.chromium)
    monkeypatch.setattr(effect, "in_web_area", lambda element, *a, **k: w.web)
    monkeypatch.setattr(effect, "ax_insert", lambda *a, **k: ("skipped", 0, ""))
    monkeypatch.setattr(hands, "password_focused", lambda pid=None: False)
    monkeypatch.setattr(hands, "front_pid", lambda: 200)
    monkeypatch.setattr(operator, "on_current_space", lambda pid: True)
    monkeypatch.setattr(axkit, "focused_element", lambda pid=None: "field")
    monkeypatch.setattr(axkit, "attr", lambda el, name: {"AXRole": w.role, "AXValue": w.value}.get(name))
    monkeypatch.setattr(browser_page, "browser_of", lambda pid: object() if w.bundle == "com.google.Chrome" else None)
    monkeypatch.setattr(browser_page, "focused_field", lambda pid: (w.field, ""))
    monkeypatch.setattr(terminals, "secure_input_on", lambda: w.secure)
    monkeypatch.setattr(terminals, "secure_input_pid", lambda: w.owner)
    monkeypatch.setattr(terminals, "_pref", lambda domain, key: w.pref.get((domain, key)))
    return w


def returns(app):
    return [flags for code, flags in app.keys.down if code == 36]


@pytest.mark.parametrize("kind", [{"web": True}, {"chromium": True}, {"bundle": "com.apple.MobileSMS"},
                                  {"bundle": "net.whatsapp.WhatsApp"}])
def test_two_lines_into_a_chat_or_web_page_are_pasted_not_sent(app, kind):
    app.__dict__.update(kind)
    assert fastinput.type_unicode(MESSAGE, pid=200) == len(MESSAGE)
    assert app.pasted == [MESSAGE] and returns(app) == []


def test_with_enter_only_the_last_return_is_pressed(app):
    app.web = True
    assert hands.type_text(MESSAGE, pid=200, enter=True).done
    assert app.pasted == [MESSAGE] and returns(app) == [0] and app.keys.down[-1] == (36, 0)


@pytest.mark.parametrize("kind", [{}, {"bundle": "com.apple.Terminal", "name": "Terminal"},
                                  {"bundle": "co.zeit.hyper", "name": "Hyper", "chromium": True},
                                  {"bundle": "com.apple.TextEdit"}])
def test_terminals_and_native_documents_keep_plain_return(app, kind):
    app.__dict__.update(kind)
    fastinput.type_unicode(MESSAGE, pid=200)
    assert app.pasted == [] and returns(app) == [0] and app.keys.text == MESSAGE.replace("\n", "")


def test_one_line_in_a_web_page_is_still_typed_and_leaves_the_clipboard_alone(app):
    app.web = True
    fastinput.type_unicode("Alex\tHello", pid=200)
    assert app.pasted == []


def test_a_line_break_at_the_end_is_a_return_as_ever(app):
    app.web = True
    fastinput.type_unicode("weather\n", pid=200)
    assert app.pasted == [] and returns(app) == [0] and app.keys.text == "weather"


def test_nothing_is_pasted_after_stop(app, monkeypatch):
    app.web = True
    monkeypatch.setattr(fastinput, "stop_asked", lambda: True)
    assert fastinput.type_unicode(MESSAGE, pid=200) == 0 and app.pasted == []


# --- the address bar ------------------------------------------------------------------------------------------

def test_the_address_bar_gets_real_keys_after_select_all(app, monkeypatch):
    app.bundle, app.field, app.role = "com.google.Chrome", "address", "AXTextField"
    monkeypatch.setattr(effect, "ax_insert", lambda *a, **k: pytest.fail("written through accessibility"))
    app.keys.layout(AZERTY)
    assert hands.type_text("example.com", pid=200, enter=True).done
    assert app.keys.down[0] == (12, CMD) and app.keys.text == "example.com" and app.keys.down[-1] == (36, 0)


@pytest.mark.parametrize("bundle, field", [("com.google.Chrome", "text"), ("com.example.editor", "address")])
def test_other_fields_still_take_accessibility(app, monkeypatch, bundle, field):
    app.bundle, app.field, app.role = bundle, field, "AXTextField"
    monkeypatch.setattr(effect, "ax_insert", lambda el, text, at="caret": ("complete", len(text), ""))
    if bundle != "com.google.Chrome":
        monkeypatch.setattr(browser_page, "focused_field", lambda pid: pytest.fail("walked a non-browser"))
    assert hands.type_text("Alex", pid=200).route == hands.ACCESSIBILITY and app.keys.down == []


# --- a terminal asking for a password -------------------------------------------------------------------------

def terminal(app, value="[sudo] password for alex:", bundle="com.apple.Terminal", name="Terminal", pref=None):
    app.bundle, app.name, app.secure, app.value = bundle, name, True, value
    if pref is not None:
        app.pref[(bundle, "SecureKeyboardEntry" if "apple" in bundle else "Secure Input")] = pref


@pytest.mark.parametrize("enter", [False, True])
def test_nothing_is_typed_into_a_password_prompt(app, enter):
    terminal(app)
    done = hands.type_text("hunter2", pid=200, enter=enter)
    assert done.effect == hands.REFUSED and "password" in done.detail and app.keys.down == []


@pytest.mark.parametrize("key, mods", [("a", []), ("7", []), ("space", []), ("a", ["shift"]), ("v", ["command"])])
def test_printable_keys_and_paste_are_refused_there(app, key, mods):
    terminal(app)
    assert hands.keys(key, mods, pid=200).effect == hands.REFUSED and app.keys.down == []


@pytest.mark.parametrize("key, mods", [("escape", []), ("c", ["control"]), ("d", ["control"]), ("return", []),
                                       ("w", ["command"])])
def test_escape_control_c_and_commands_still_work(app, key, mods):
    terminal(app)
    assert hands.keys(key, mods, pid=200).done and len(app.keys.down) == 1


def test_secure_input_elsewhere_does_not_block_other_apps(app):
    app.secure = True
    assert hands.type_text("hello", pid=200).done and hands.keys("a", pid=200).done


def test_secure_keyboard_entry_left_on_blocks_only_a_real_prompt(app):
    terminal(app, value="alex@mac ~ % ", pref=True)
    assert hands.type_text("ls", pid=200).done
    terminal(app, value="$ ssh alex@example.com\nalex@example.com's password: \n\n", pref=True)
    assert hands.type_text("ls", pid=200).effect == hands.REFUSED


def test_setting_off_means_secure_input_is_a_password(app):
    terminal(app, value="PIN>", pref=False)
    assert hands.type_text("1", pid=200).effect == hands.REFUSED


@pytest.mark.parametrize("value, refused", [("alex@mac ~ % ", False), ("Enter passphrase for key 'id':", True),
                                            (None, True)])
def test_other_terminals_go_by_what_is_on_screen(app, value, refused):
    terminal(app, value=value, bundle="com.mitchellh.ghostty", name="Ghostty")
    assert (hands.type_text("ls", pid=200).effect == hands.REFUSED) is refused


def test_another_apps_secure_input_does_not_block_the_terminal(app):
    terminal(app, value="alex@mac ~ % ", pref=False)
    app.owner = 555
    assert hands.type_text("ls", pid=200).done


def test_the_voices_own_typing_stops_at_a_password_prompt_too(monkeypatch):
    from mint.screen import terminals
    from mint.tools import registry
    monkeypatch.setattr(hands, "front_pid", lambda: 200)
    monkeypatch.setattr(terminals, "asking_password", lambda pid: pid == 200)
    monkeypatch.setattr(registry.skills, "type_text", lambda *a: pytest.fail("typed"))
    assert registry._SYNC["type_text"]({"text": "hunter2"}).startswith("NOT TYPED")
    assert registry._SYNC["press_key"]({"key": "v", "modifiers": ["command"]}).startswith("NOT TYPED")
    assert not registry._password_prompt("escape") and not registry._password_prompt("c", "control")


def test_a_click_and_type_stops_at_a_password_prompt_too(monkeypatch):
    from mint.screen import ground, terminals
    monkeypatch.setattr(terminals, "asking_password", lambda pid: pid == 200)
    said = ground._act_type({"role": "AXTextArea", "label": "shell", "value": "", "box": (0, 0, 9, 9), "ref": None}, "shell", "exact", "hunter2",
                            True, False, {"pid": 200}, None, None, False, None, 0.0, [], 0.0)
    assert "password" in said


def test_a_terminal_brought_forward_for_typing_is_asked_again(monkeypatch):
    from mint.screen import axkit, effect, ground, terminals
    front = types.SimpleNamespace(raised=False)

    def need():
        front.raised = True                                        # only now has it Secure Input on
        return True
    front.need = need
    monkeypatch.setattr(terminals, "asking_password", lambda pid: front.raised)
    monkeypatch.setattr(axkit, "attr", lambda el, name: "")
    monkeypatch.setattr(effect, "in_web_area", lambda ref: False)
    monkeypatch.setattr(effect, "ax_insert", lambda *a, **k: ("rejected", 0, ""))
    monkeypatch.setattr(ground, "ensure_on_top", lambda *a: "")
    monkeypatch.setattr(ground.time, "sleep", lambda s: None)
    for name in ("press_key", "type_unicode"):
        monkeypatch.setattr(fastinput, name, lambda *a, **k: pytest.fail("typed"))
    monkeypatch.setattr(ground, "mouse_click", lambda *a, **k: pytest.fail("clicked"))
    said = ground._act_type({"role": "AXTextArea", "label": "shell", "value": "", "box": (0, 0, 9, 9), "ref": object()}, "shell", "exact",
                            "hunter2", True, False, {"pid": 200, "app": "Ghostty"}, None, None, False, front, 0.0, [], 0.0)
    assert front.raised and "password" in said


def test_words_found_only_on_the_picture_get_nothing_at_a_password_prompt(monkeypatch):
    from mint.screen import ground, ocr, terminals
    from mint.tools import everyday
    item = {"text": "shell", "box": (0, 0, 9, 9)}
    monkeypatch.setattr(ocr, "read_screen", lambda: ([item], ""))
    monkeypatch.setattr(ocr, "_front_window", lambda: None)
    monkeypatch.setattr(ocr, "click_text", lambda *a, **k: "Clicked")
    monkeypatch.setattr(terminals, "asking_password", lambda pid: True)
    monkeypatch.setattr(everyday, "type_text", lambda *a, **k: pytest.fail("typed"))
    assert "password" in ground._by_screen_text("type", "shell", "hunter2", True, {})


def test_a_layout_that_is_not_known_yet_is_no_us_keyboard(monkeypatch):
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(fastinput, "_post", lambda *a, **k: pytest.fail("posted"))
    monkeypatch.setattr(kl, "find", lambda *a, **k: None)
    monkeypatch.setattr(kl, "no_answer", True)
    assert fastinput.press_key("a", ["command"], pid=7).startswith("Cannot press")


def test_the_rest_of_an_address_goes_on_after_the_first_part(app, monkeypatch):
    app.bundle, app.field, app.role = "com.google.Chrome", "address", "AXTextField"
    app.keys.layout(QWERTY)
    seen = {"AXRole": "AXTextField", "AXValue": "old.example.com"}
    from mint.screen import axkit
    monkeypatch.setattr(axkit, "attr", lambda el, name: seen.get(name))
    monkeypatch.setattr(hands, "_address_text", [None, "", 0.0])

    def selected_all():
        return [k for k in app.keys.down if k == (0, CMD)]
    hands.type_text("example.com", pid=200)
    assert len(selected_all()) == 1
    seen["AXValue"] = "example.com"
    hands.type_text("/docs", pid=200)
    assert len(selected_all()) == 1 and app.keys.text == "example.com/docs"
    seen["AXValue"] = "somewhere-else.example.org"                 # the user went on: a new address again
    hands.type_text("example.net", pid=200)
    assert len(selected_all()) == 2
    seen["AXValue"] = "example.net"
    hands.type_text("example.net", pid=200)                         # tried once more: not "example.netexample.net"
    assert len(selected_all()) == 3
    seen["AXValue"] = "example.net/start"                           # filled in by the browser, still marked
    seen["AXSelectedText"] = "/start"
    hands.type_text("/docs", pid=200)
    assert len(selected_all()) == 3
    seen.update(AXValue="https://example.net/docs/today", AXSelectedText="")       # it has loaded
    hands.type_text("example.org", pid=200)
    assert len(selected_all()) == 4
    seen["AXValue"] = "example.org"
    hands.keys("return", pid=200)                                   # sent: what comes next is a new one
    hands.type_text("example.com", pid=200)
    assert len(selected_all()) == 5


def _bar(app, monkeypatch):
    """A browser whose address bar holds what is typed; Command-A marks it all."""
    app.bundle, app.field, app.role = "com.google.Chrome", "address", "AXTextField"
    app.keys.layout(QWERTY)
    monkeypatch.setattr(hands, "_address_text", [None, "", 0.0])

    def value(el, name):
        if name == "AXValue":
            marked = [n for n, k in enumerate(app.keys.down) if k == (0, CMD)]
            fresh, app.marked = marked[getattr(app, "seen", 0):], len(marked)
            if fresh:
                app.seen, app.start = len(marked), app.at
            app.at = len(app.keys.text)
            return app.keys.text[getattr(app, "start", 0):]
        return "AXTextField" if name == "AXRole" else ""
    app.at = 0
    monkeypatch.setattr(axkit, "attr", value)
    return lambda: value(None, "AXValue")


@pytest.mark.parametrize("parts, bar", [
    (("example.com", "/docs", "/intro"), "example.com/docs/intro"), (("https://", "example.com", "/docs"), "https://example.com/docs"),
    (("example.com", "<right>", "/docs"), "example.com/docs"), (("example.com", "<return>", "example.org"), "example.org"),
    (("gogle.com", "google.com"), "google.com"), (("https://example.com/", "https://example.com/"), "https://example.com/"),
    (("example.com/", "example.org"), "example.org"), (("example.com/", "index.html"), "example.com/index.html"),
    (("example.com/", "localhost:3000"), "localhost:3000")])
def test_an_address_in_parts(app, monkeypatch, parts, bar):
    there = _bar(app, monkeypatch)
    for part in parts:
        if part[0] == "<":
            hands.keys(part[1:-1], pid=200)
        else:
            hands.type_text(part, pid=200)
        there()
    assert there() == bar
