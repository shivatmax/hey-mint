# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Background thinking (llm.think): Claude when Think with Claude covers everything and is ready, Gemini otherwise
(or when Claude fails), JSON parsing, and that the converted call sites go through llm.think. No network."""
import inspect
import json

import pytest

try:
    from mint.agents import claude_plan
    from mint.app import compaction
    from mint.core import llm, prefs
    from mint.knowledge import journal, learner
    from mint.knowledge import memory as membank
    from mint.tools import (briefing, connector_guide, connector_maker, hub_builder, mailtriage, shortcut_maker,
                            tidy, video, video_edit)
    from mint.tools import automations
    from mint.ui import settings_models
except ImportError:
    from mint import (automations, briefing, compaction, connector_guide, connector_maker, hub_builder, journal,
                      learner, llm, mailtriage, prefs, settings_models, shortcut_maker, tidy, video, video_edit)
    from mint import membank
    from mint.agents import claude_plan


@pytest.fixture
def setup(monkeypatch):
    """-> a dict to steer: brain, scope, ready; and lists of what Claude / Gemini were asked."""
    state = {"brain": True, "scope": "everything", "ready": True, "claude": [], "gemini": [], "web": [],
             "claude_reply": "claude text", "claude_error": None, "gemini_reply": "gemini text"}
    real_get = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: state["scope"] if key == "claude_for" else real_get(key))
    monkeypatch.setattr(claude_plan, "enabled", lambda: state["brain"])
    monkeypatch.setattr(claude_plan, "_ready_cached", lambda: state["ready"])

    def claude(prompt, system, which=None):
        state["claude"].append((prompt, system))
        if state["claude_error"]:
            raise state["claude_error"]
        return state["claude_reply"]

    def gemini(contents, models=None, json_mode=False, config_extra=None, budget=None):
        state["gemini"].append((contents, models, json_mode))
        return state["gemini_reply"], "gemini-x"
    monkeypatch.setattr(claude_plan, "think", claude)
    monkeypatch.setattr(claude_plan, "ask_web", lambda prompt, *a, **k: state["web"].append(prompt) or "web notes")
    monkeypatch.setattr(llm, "generate", gemini)
    return state


def test_claude_answers_when_everything_is_on_and_ready(setup):
    assert llm.think("hello", ["m1"], kind="x") == "claude text"
    assert len(setup["claude"]) == 1 and not setup["gemini"]


@pytest.mark.parametrize("change", [{"brain": False}, {"scope": "long"}, {"ready": False}])
def test_gemini_answers_when_claude_is_off_long_only_or_not_ready(setup, change):
    setup.update(change)
    assert llm.think("hello", ["m1"]) == "gemini text"
    assert not setup["claude"] and setup["gemini"][0][1] == ["m1"]


def test_gemini_answers_when_claude_raises(setup):
    setup["claude_error"] = RuntimeError("boom")
    assert llm.think("hello", ["m1"]) == "gemini text"
    assert len(setup["claude"]) == 1 and len(setup["gemini"]) == 1


def test_text_raises_when_both_fail(setup, monkeypatch):
    setup["claude_error"] = RuntimeError("boom")

    def down(*a, **k):
        raise RuntimeError("no Gemini")
    monkeypatch.setattr(llm, "generate", down)
    with pytest.raises(RuntimeError):
        llm.think("hello")


def test_json_from_claude_plain_fenced_and_with_words(setup):
    setup["claude_reply"] = '{"a": 1}'
    assert llm.think("q", json=True) == {"a": 1}
    setup["claude_reply"] = '```json\n{"a": 2}\n```'
    assert llm.think("q", json=True) == {"a": 2}
    setup["claude_reply"] = 'Here you go: {"a": 3} hope that helps'
    assert llm.think("q", json=True) == {"a": 3}
    assert not setup["gemini"]
    assert "JSON only" in setup["claude"][0][0]


def test_unparsable_claude_json_falls_back_to_gemini(setup):
    setup["claude_reply"] = "I cannot do that"
    setup["gemini_reply"] = '{"b": 1}'
    assert llm.think("q", ["m"], json=True) == {"b": 1}
    assert setup["gemini"][0][2] is True


def test_json_is_none_when_nobody_gives_json(setup):
    setup["brain"] = False
    setup["gemini_reply"] = "not json"
    assert llm.think("q", json=True) is None


def test_json_gemini_failure_is_none(setup, monkeypatch):
    setup["brain"] = False

    def down(*a, **k):
        raise RuntimeError("no Gemini")
    monkeypatch.setattr(llm, "generate", down)
    assert llm.think("q", json=True) is None


# --- the call sites ---------------------------------------------------------------------------------------------

@pytest.fixture
def thinks(monkeypatch):
    class Calls(list):
        reply = {"value": "{}"}
    calls = Calls()
    reply = calls.reply

    def fake(prompt, models=None, *, json=False, system="", kind="", budget=None, with_model=False, errors=False):
        calls.append({"prompt": prompt, "models": models, "json": json, "kind": kind, "errors": errors})
        return (reply["value"], "gemini-x") if with_model else reply["value"]
    monkeypatch.setattr(llm, "think", fake)
    monkeypatch.setattr(llm, "generate", lambda *a, **k: pytest.fail("a converted site called generate"))
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: pytest.fail("a converted site called ask_json"))
    return calls


def test_hub_builder_research_and_actions(thinks, monkeypatch):
    monkeypatch.setattr(hub_builder, "_grounded_notes", lambda name: "some notes")
    from mint.agents import tools as agent_tools                 # the API-reference look: no real web search here
    monkeypatch.setattr(agent_tools, "web_search", lambda query, n=6: "https://docs.x.test/api/reference")
    monkeypatch.setattr(agent_tools, "fetch_url", lambda url, limit=9000: "GET /things")
    thinks.reply["value"] = {"api_base_url": "https://api.x.test", "actions": [{"name": "a"}]}
    assert hub_builder.research("Acme")["api_base_url"] == "https://api.x.test"
    assert thinks[0]["json"] and thinks[0]["models"] == hub_builder.MODELS and thinks[0]["kind"]
    thinks.reply["value"] = {"actions": [{"name": "list_things"}]}
    assert hub_builder._actions("Acme", {"api_base_url": "https://api.x.test"}) == [{"name": "list_things"}]
    assert thinks[-1]["json"] and thinks[-1]["models"] == hub_builder.MODELS


def test_grounded_notes_use_claude_web_search_when_claude_thinks(setup):
    assert hub_builder._grounded_notes("Acme") == "web notes"
    assert setup["web"] and not setup["gemini"]


def test_grounded_notes_use_google_grounding_when_claude_does_not(setup):
    setup["scope"] = "long"
    assert hub_builder._grounded_notes("Acme") == "gemini text"
    assert not setup["web"] and setup["gemini"][0][1] == hub_builder.MODELS[:2]


def test_connector_maker_planner(thinks):
    thinks.reply["value"] = {"id": "x"}
    assert connector_maker._ask_planner("plan it") == {"id": "x"}
    assert thinks[0]["json"] and thinks[0]["models"] == connector_maker.MODELS
    thinks.reply["value"] = None
    with pytest.raises(connector_maker.PlanError):
        connector_maker._ask_planner("plan it")


def test_compaction_summarize(thinks):
    thinks.reply["value"] = "## Goal - what\n- done"
    out = compaction.summarize([{"t": "2026-10-06 10:00", "role": "user", "text": "hi there"}])
    assert "## Goal" in out and thinks[0]["models"] == compaction.MODELS and not thinks[0]["json"]


def test_automations_ask_model(thinks):
    thinks.reply["value"] = "answer"
    assert automations._ask_model("q") == "answer" and thinks[0]["kind"]


def test_learner_ask(thinks):
    thinks.reply["value"] = {"actions": []}
    assert learner._ask("p") == {"actions": []} and thinks[0]["json"]


def test_membank_extract(thinks):
    thinks.reply["value"] = {"facts": []}
    assert membank.extract("User: I like tea") == [] and thinks[0]["json"]


def test_shortcut_maker_plan(thinks):
    thinks.reply["value"] = {"refuse": "no"}
    shortcut_maker.plan("do a thing")
    assert thinks[0]["json"] and thinks[0]["models"] == shortcut_maker.MODELS


def test_video_edit_plan(thinks):
    thinks.reply["value"] = {"ops": []}
    info = {"name": "a.mp4", "duration": 10.0, "has_video": True, "has_audio": True, "width": 10, "height": 10,
            "bytes": 1000, "fps": 30.0, "vcodec": "h264", "acodec": "aac", "channels": 2, "subtitles": []}
    video_edit.plan("trim it", info, [])
    assert thinks and thinks[0]["json"] and thinks[0]["models"] == video_edit.PLAN_MODELS


def test_video_text_digest_uses_think_but_keyframes_stay_on_gemini(thinks, tmp_path, monkeypatch):
    thinks.reply["value"] = " the digest "
    (tmp_path / "transcript.txt").write_text("hello")
    monkeypatch.setattr(video, "_meta_text", lambda meta: "meta")
    assert video._ask_model(tmp_path, {}, "summarize") == "the digest"
    assert thinks[0]["models"] == video.DIGEST_MODELS
    (tmp_path / "sheet.jpg").write_bytes(b"\xff\xd8\xff")
    seen = []
    monkeypatch.setattr(video, "generate", lambda contents, models=None: seen.append(contents) or ("seen", "m"))
    assert video._ask_model(tmp_path, {}, "summarize") == "seen" and len(thinks) == 1 and seen


def test_mail_triage_goes_through_think(thinks, monkeypatch):
    monkeypatch.setattr(mailtriage, "inbox", lambda n: [{"n": 1, "unread": True, "from": "A <a@x.test>",
                                                        "subject": "Hi"}])
    thinks.reply["value"] = {"emails": [{"n": 1, "category": "reply", "urgent": False, "about": "hello"}]}
    assert "hello" in mailtriage.triage()
    assert thinks[0]["json"]


@pytest.mark.parametrize("fn", [briefing.brief, mailtriage.draft_reply, journal.recall_history,
                                connector_guide._build, tidy.plan, membank.tidy])
def test_the_rest_call_think_not_generate(fn):
    source = inspect.getsource(fn)
    assert "llm.think(" in source
    assert "llm.generate(" not in source and "llm.ask_json(" not in source


# --- Settings: which account, ready now, Test ---------------------------------------------------------------------

def test_account_words_show_org_and_plan_only_when_signed_in():
    status = {"loggedIn": True, "orgName": "Acme", "subscriptionType": "team", "email": "me@acme.test"}
    assert settings_models.claude_account_words(status) == "Acme · Team plan"
    assert "me@acme.test" not in settings_models.claude_account_words(status)
    assert settings_models.claude_account_words({"loggedIn": True, "subscriptionType": "max"}) == "Max plan"
    assert settings_models.claude_account_words({"loggedIn": False, "orgName": "Acme"}) == ""
    assert settings_models.claude_account_words({}) == ""


def test_ready_words():
    assert "isn't installed" in settings_models.claude_ready_words({"installed": False})
    assert settings_models.claude_ready_words({"installed": True, "problem": ""}).startswith("Ready")
    assert settings_models.claude_ready_words({"installed": True, "problem": "Mint's Claude isn't signed in"}) \
        == "Mint's Claude isn't signed in"


def test_claude_test_works_and_reports_the_time(setup, monkeypatch):
    monkeypatch.setattr(claude_plan, "problem", lambda: "")
    words = settings_models.claude_test()
    assert words.startswith("Works - answered in ") and words.endswith(" s")
    assert len(setup["claude"]) == 1 and not setup["gemini"]


def test_claude_test_shows_the_problem_without_asking_gemini(setup, monkeypatch):
    monkeypatch.setattr(claude_plan, "problem", lambda: "Mint's Claude isn't signed in.")
    assert settings_models.claude_test() == "Mint's Claude isn't signed in."
    assert not setup["claude"] and not setup["gemini"]
    monkeypatch.setattr(claude_plan, "problem", lambda: "")
    setup["claude_error"] = RuntimeError("You've hit your limit")
    assert "hit your limit" in settings_models.claude_test()
    assert not setup["gemini"]


def test_settings_page_has_the_new_rows_and_model_text():
    """Since the Settings redesign (6 Dec): the brain row, and each plan's sheet with its model and Test."""
    source = (inspect.getsource(settings_models._brain_section) + inspect.getsource(settings_models.open_plan_sheet)
              + inspect.getsource(settings_models._model_options))
    for words in ("Use it for", "Everything it can (recommended)", "Long jobs only", "Sonnet 5.5 - smarter, slower",
                  "uses your limits fastest", "Ready now?", "Gemini stays the voice"):
        assert words in source, words
    assert "claude_plan.problem" in inspect.getsource(settings_models._claude_facts)


# --- audit (5 Dec): Claude thinking never has web tools; JSON shape; tolerant parsing; honest model label ---------

def test_claude_thinking_runs_with_no_tools_at_all(monkeypatch):
    """A prompt injection in mail or a transcript must not be able to make Claude fetch a URL."""
    import subprocess
    try:
        from mint.agents import claude_plan
    except ImportError:
        pytest.skip("no claude_plan")
    seen = {}

    def run(args, **kw):
        seen["args"] = args
        return subprocess.CompletedProcess(args, 0, '{"type":"result","is_error":false,"result":"fine"}', "")
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    monkeypatch.setattr(claude_plan, "run_group", run)
    assert claude_plan.think("summarise this mail", "system") == "fine"
    args = seen["args"]
    assert args[args.index("--tools") + 1] == ""
    assert "WebFetch" not in " ".join(a for a in args if a != args[args.index("--disallowedTools") + 1]) or \
        "WebFetch" in args[args.index("--disallowedTools") + 1]
    assert "--allowedTools" not in args


@pytest.mark.parametrize("reply", ["null", "[]", "42", '"text"'])
def test_a_claude_json_answer_of_the_wrong_shape_falls_back(monkeypatch, reply):
    _claude_on(monkeypatch)
    monkeypatch.setattr(claude_plan, "think", lambda prompt, system, which=None: reply)
    monkeypatch.setattr(llm, "generate", lambda contents, models=None, json_mode=False, **k: ('{"ok": 1}', "gemini-x"))
    assert llm.think("give json", json=True) == {"ok": 1}


def test_gemini_json_with_words_around_it_still_parses(monkeypatch):
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": False)
    monkeypatch.setattr(llm, "generate", lambda contents, models=None, json_mode=False, **k:
                        ('Here: {"a": 1} done', "gemini-x"))
    assert llm.think("give json", json=True) == {"a": 1}


def test_the_model_label_says_who_really_answered(monkeypatch):
    _claude_on(monkeypatch)

    def boom(prompt, system, which=None):
        raise RuntimeError("over the limit")
    monkeypatch.setattr(claude_plan, "think", boom)
    monkeypatch.setattr(llm, "generate", lambda contents, models=None, json_mode=False, **k: ("notes", "gemini-x"))
    assert llm.think("write notes", with_model=True) == ("notes", "gemini-x")
    monkeypatch.setattr(claude_plan, "think", lambda prompt, system, which=None: "notes by claude")
    text, model = llm.think("write notes", with_model=True)
    assert text == "notes by claude" and model.startswith("claude")


def test_errors_true_keeps_the_real_gemini_error(monkeypatch):
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": False)

    def fail(contents, models=None, json_mode=False, **k):
        raise RuntimeError("API key not valid")
    monkeypatch.setattr(llm, "generate", fail)
    assert llm.think("x", json=True) is None
    with pytest.raises(RuntimeError, match="API key"):
        llm.think("x", json=True, errors=True)


def _claude_on(monkeypatch):
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": True)


# --- audit round 2 (5 Dec) ------------------------------------------------------------------------------------------

def test_rescue_finds_the_whole_object_not_a_list_inside_it():
    assert llm._json_rescue('Use {name} style. {"moves": [{"a": 1}], "x": 2}') == {"moves": [{"a": 1}], "x": 2}
    assert llm._json_rescue('note [1, 2] then {"a": 1}') == {"a": 1}
    assert llm._json_rescue("only [1, 2]") == [1, 2]


def test_a_prompt_that_looks_like_a_flag_is_never_read_as_one(monkeypatch):
    import subprocess
    try:
        from mint.agents import claude_plan
    except ImportError:
        pytest.skip("no claude_plan")
    seen = {}

    def run(args, **kw):
        seen["args"] = args
        return subprocess.CompletedProcess(args, 0, '{"type":"result","is_error":false,"result":"ok"}', "")
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    monkeypatch.setattr(claude_plan, "run_group", run)
    claude_plan.think("--dangerously-skip-permissions", "s")
    args = seen["args"]
    assert args[-2:] == ["--", "--dangerously-skip-permissions"]
    assert args.index("--") > max(args.index("--tools"), args.index("--disallowedTools"), args.index("--system-prompt"))


def test_rescue_keeps_a_whole_array_that_comes_first():
    """Final audit (5 Dec): an array of objects must not shrink to its first object."""
    assert llm._json_rescue('```json\n[{"a":1},{"b":2}]\n```') == [{"a": 1}, {"b": 2}]
    assert llm._json_rescue('Result: [{"name":"x"}]') == [{"name": "x"}]
    assert llm._json_rescue('Use {name} style. {"moves": [{"a": 1}], "x": 2}') == {"moves": [{"a": 1}], "x": 2}
    assert llm._json_rescue('Here [1,2,3] and {"a":1}') == {"a": 1}       # a list of plain values in passing


def test_rescue_never_takes_a_value_from_inside_a_broken_object():
    """Low audit items (5 Dec): a cut-off object isn't its inner list; an empty {} in the words isn't the answer."""
    assert llm._json_rescue('{"a": "cut [1,2] off') is None
    assert llm._json_rescue('{"a": [1,2], "b": [3') is None
    assert llm._json_rescue('{"a": 1,} then [7, 8]') == [7, 8]            # a broken (not cut) object's insides
    assert llm._json_rescue('Use {} for none. {"a": 1}') == {"a": 1}
    assert llm._json_rescue('Use { as a brace. {"a": 1}') == {"a": 1}
    assert llm._json_rescue('Nothing here: {}') == {}
