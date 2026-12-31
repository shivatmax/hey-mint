# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""scripts/cla_check.py: who has to sign CLA.md, what counts as signing, and that no signature is ever lost."""
import base64
import importlib.util
import json
import re
import urllib.error
from io import BytesIO
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cla_check", ROOT / "scripts" / "cla_check.py")
cla = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cla)

ALEX = {"login": "alex", "id": 11, "type": "User"}
SAM = {"login": "sam", "id": 12, "type": "User"}
OWNER = {"login": "shivatmax", "id": 1, "type": "User"}
DEPENDABOT = {"login": "dependabot[bot]", "id": 2, "type": "Bot"}
FORK = {"id": 70, "owner": {"login": "alex"}}


class GitHub:
    """The part of GitHub's API the script uses, for pull request 5."""

    def __init__(self, opener=ALEX, authors=(ALEX,), signed=(), state="open", file=True):
        self.commits = [{"sha": f"{n:040x}", "author": a} for n, a in enumerate(authors, 1)]
        self.pull = {"number": 5, "state": state, "user": opener, "commits": len(authors),
                     "base": {"repo": {"id": 9}},
                     "head": {"sha": self.commits[-1]["sha"], "repo": FORK}}
        self.file = json.dumps({"signedContributors": [{"name": u["login"], "id": u["id"]} for u in signed]}) if file else None
        self.version, self.comments, self.statuses, self.before_write = 1, [], [], []
        self.asked = []

    def __call__(self, path, method="GET", body=None):
        self.asked.append((method, path))
        assert path.startswith("repos/o/r/")
        path, _, query = path[len("repos/o/r/"):].partition("?")
        page = int((re.search(r"\bpage=(\d+)", query) or [0, 1])[1])
        paged = slice((page - 1) * 100, page * 100)
        if method == "GET" and path == "pulls/5":
            return json.loads(json.dumps(self.pull))
        if method == "GET" and path == "pulls/5/commits":
            return self.commits[:250][paged]
        if method == "GET" and path == "pulls":
            return [self.pull][paged]
        if path == "issues/5/comments":
            if method == "GET":
                return self.comments[paged]
            self.comments.append({"id": len(self.comments) + 1, "user": {"login": cla.BOT, "id": 3, "type": "Bot"}, **body})
            return {}
        if method == "PATCH" and path.startswith("issues/comments/"):
            self.comments[int(path.rsplit("/", 1)[1]) - 1].update(body)
            return {}
        if method == "GET" and path.startswith("commits/") and path.endswith("/statuses"):
            mine = [{"context": "CLA", "state": state} for sha, state, _ in self.statuses if sha == path.split("/")[1]]
            return [{"context": "other", "state": "success"}, *reversed(mine)][paged]            # the newest first
        if method == "POST" and path.startswith("statuses/"):
            self.statuses.append((path.split("/")[1], body["state"], body["description"]))
            assert body["context"] == "CLA" and len(body["description"]) <= 140
            return {}
        assert path == f"contents/{cla.PATH}"
        if method == "GET":
            assert query == "ref=cla-signatures"
            if self.file is None:
                raise cla.ApiError(404, "Not Found")
            return {"content": base64.encodebytes(self.file.encode()).decode(), "sha": f"v{self.version}"}
        assert method == "PUT" and body["branch"] == "cla-signatures"
        if self.before_write:
            self.before_write.pop()()
        if self.file is not None and body.get("sha") != f"v{self.version}":
            raise cla.ApiError(409 if "sha" in body else 422, "does not match")
        self.file, self.version = base64.b64decode(body["content"]).decode(), self.version + 1
        return {}

    def signed(self):
        return [s["name"] for s in json.loads(self.file)["signedContributors"]]


def ci_run(github):
    event = {"workflow_run": {"head_branch": "fix/a&b", "head_repository": FORK}}
    return cla.handle("workflow_run", event, "o/r", github, lambda s: None)


def comment(github, user, body=cla.SENTENCE):
    event = {"issue": {"number": 5}, "repository": {"id": 9},
             "comment": {"id": 77, "body": body, "user": user, "created_at": "2026-12-31T00:00:00Z"}}
    return cla.handle("issue_comment", event, "o/r", github, lambda s: None)


def test_a_new_contributor_is_asked_once_signs_and_is_done():
    github = GitHub()
    ci_run(github)
    ci_run(github)
    assert [s[1] for s in github.statuses] == ["failure"] * 2 and github.statuses[0][0] == github.pull["head"]["sha"]
    assert len(github.comments) == 1 and "@alex" in github.comments[0]["body"] and cla.SENTENCE in github.comments[0]["body"]
    comment(github, ALEX)
    assert json.loads(github.file)["signedContributors"] == [{
        "name": "alex", "id": 11, "comment_id": 77, "created_at": "2026-12-31T00:00:00Z", "repoId": 9, "pullRequestNo": 5}]
    assert github.statuses[-1][1] == "success"
    assert len(github.comments) == 1 and "Everyone here has signed" in github.comments[0]["body"]
    comment(github, ALEX)
    assert github.signed() == ["alex"]


@pytest.mark.parametrize("opener, authors, signed, waiting", [
    (OWNER, [OWNER], [], ""),
    (DEPENDABOT, [DEPENDABOT], [], ""),
    (ALEX, [ALEX, OWNER], [ALEX], ""),
    (ALEX, [OWNER], [], "alex"),                     # a commit can carry anyone's email: the opener signs in any case
    (ALEX, [ALEX, SAM], [ALEX], "sam"),
    (OWNER, [SAM], [], "sam"),
    ({**SAM, "login": "alex"}, [OWNER], [ALEX], "alex"),       # another account that took the name later
    ({**ALEX, "login": "alex-new"}, [OWNER], [ALEX], ""),      # the same account under a new name
])
def test_who_has_to_sign(opener, authors, signed, waiting):
    github = GitHub(opener, authors, signed)
    ci_run(github)
    assert github.statuses == [(github.pull["head"]["sha"], "failure" if waiting else "success",
                                f"Not signed yet: {waiting}" if waiting else "Signed by everyone who has to")]
    assert bool(github.comments) == bool(waiting)


@pytest.mark.parametrize("body, counts", [
    (cla.SENTENCE, True),
    (f"  {cla.SENTENCE.lower()}.\r\n", True),
    (f"```\n{cla.SENTENCE}\n```", True),
    (f"> {cla.SENTENCE}", False),
    (f"> {cla.SENTENCE}\n\nWhat does this mean?", False),
    (f"I do not say: {cla.SENTENCE}", False),
    ("I hereby sign the CLA", False),
])
def test_only_the_sentence_signs(body, counts):
    github = GitHub()
    comment(github, ALEX, body)
    assert github.signed() == (["alex"] if counts else [])


def posted(user, body=cla.SENTENCE, edited=False):
    return {"id": 50, "user": user, "body": body, "created_at": "2026-12-30T00:00:00Z",
            "updated_at": "2026-12-31T00:00:00Z" if edited else "2026-12-30T00:00:00Z"}


@pytest.mark.parametrize("comment_there, counts", [
    (posted(ALEX), True),
    (posted(ALEX, edited=True), False),              # a maintainer can edit someone else's comment
    (posted(SAM), False),
    (posted(ALEX, "> " + cla.SENTENCE), False),
    ({**posted(ALEX), "user": None}, False),         # the account is gone
])
def test_recheck_finds_a_sentence_that_was_not_stored_when_it_was_posted(comment_there, counts):
    github = GitHub()
    github.comments = [comment_there]
    comment(github, OWNER, "recheck")
    assert github.signed() == (["alex"] if counts else [])
    assert github.statuses[-1][1] == ("success" if counts else "failure")


def test_a_ci_run_that_overlaps_a_signature_does_not_hide_it():
    github = GitHub()
    waiting = [1]

    def slow(path, method="GET", body=None):
        if "/statuses/" in path and waiting.pop():
            waiting.append(0)
            comment(github, ALEX)                                 # signs, and posts its success first
        return github(path, method, body)

    ci_run(slow)
    assert [s[1] for s in github.statuses] == ["success", "failure", "success"]
    assert "Everyone here has signed" in github.comments[-1]["body"]


@pytest.mark.parametrize("name", ["schedule", "workflow_dispatch"])
def test_the_daily_look_asks_where_ci_never_ran_and_leaves_green_ones_alone(name):
    github = GitHub()
    for _ in range(2):
        cla.handle(name, {}, "o/r", github, lambda s: None)
    assert github.statuses[-1][1] == "failure" and len(github.comments) == 1
    comment(github, ALEX)
    looked = len(github.statuses)
    assert cla.handle(name, {}, "o/r", github, lambda s: None) == [] and len(github.statuses) == looked


def test_one_signature_turns_the_other_pull_requests_of_that_person_green():
    first, second = GitHub(), GitHub()
    second.pull["head"]["sha"] = second.commits[0]["sha"] = "b" * 40

    def api(path, method="GET", body=None):
        if "/pulls?" in path:
            return [first.pull, {**second.pull, "number": 6}]
        if cla.PATH in path or "b" * 40 not in path and "s/6" not in path and method != "PATCH":
            return first(path, method, body)                      # (the signatures are the same file for both)
        return second(path.replace("s/6", "s/5"), method, body)

    cla.check(api, "repos/o/r", 6, lambda s: None)
    assert second.statuses[-1][1] == "failure"
    comment(api, ALEX)
    assert first.statuses[-1][1] == second.statuses[-1][1] == "success" and len(first.statuses) == 1


def test_a_pull_request_that_cannot_be_read_does_not_hide_the_others():
    github = GitHub()

    def api(path, method="GET", body=None):
        if "/pulls?" in path:
            return [{**github.pull, "number": 4}, github.pull]
        if path.endswith("/pulls/4"):
            raise cla.ApiError(500, "broken")
        return github(path, method, body)

    with pytest.raises(RuntimeError, match="broken"):
        cla.handle("schedule", {}, "o/r", api, lambda s: None)
    assert len(github.statuses) == 1


def test_only_people_who_have_to_sign_can():
    github = GitHub()
    comment(github, SAM)
    comment(github, {**ALEX, "type": "Bot"})
    assert github.signed() == [] and github.statuses[-1][1] == "failure"


def test_two_people_who_sign_at_the_same_moment_are_both_kept():
    github = GitHub(authors=[ALEX, SAM])
    github.before_write = [lambda: comment(github, SAM)]
    comment(github, ALEX)
    assert github.signed() == ["sam", "alex"] and github.statuses[-1][1] == "success"


def test_the_first_signature_makes_the_file():
    github = GitHub(file=False)
    comment(github, ALEX)
    assert github.signed() == ["alex"]


@pytest.mark.parametrize("text", ["", "{", "{}", '{"signedContributors": {}}'])
def test_a_file_that_cannot_be_read_is_never_written_over(text):
    github = GitHub()
    github.file = text
    with pytest.raises((ValueError, KeyError)):
        comment(github, ALEX)
    assert github.file == text and not github.statuses


def test_a_signature_counts_at_once_even_if_a_read_is_behind():
    github = GitHub()
    old = github("repos/o/r/contents/" + cla.PATH + "?ref=cla-signatures")

    def behind(path, method="GET", body=None):
        got = github(path, method, body)
        return old if method == "GET" and "/contents/" in path else got

    comment(behind, ALEX)
    assert github.signed() == ["alex"] and github.statuses[-1][1] == "success"


def test_a_commit_without_an_account_and_too_many_commits_are_not_passed():
    github = GitHub(authors=[ALEX, {"login": "some-app[bot]", "id": 8, "type": "Bot"}], signed=[ALEX])    # cannot sign
    ci_run(github)
    assert github.statuses[-1][1] == "failure" and github.commits[1]["sha"][:8] in github.comments[0]["body"]
    github = GitHub(authors=[ALEX, None], signed=[ALEX])
    ci_run(github)
    assert github.statuses[-1][1] == "failure" and github.commits[1]["sha"][:8] in github.comments[0]["body"]
    github = GitHub(authors=[ALEX] * 251, signed=[ALEX])
    ci_run(github)
    assert github.statuses[-1][1] == "failure" and "250" in github.comments[0]["body"]


def test_every_page_of_commits_is_read():
    github = GitHub(authors=[ALEX] * 150 + [SAM], signed=[ALEX])
    ci_run(github)
    assert github.statuses[-1][2] == "Not signed yet: sam"


def test_a_push_in_between_is_looked_at_again():
    github = GitHub(authors=[ALEX, SAM], signed=[ALEX])
    pushed = []

    def api(path, method="GET", body=None):
        got = github(path, method, body)
        if "/commits?" in path and not pushed:
            pushed.append(1)
            return [{"sha": "e" * 40, "author": ALEX}]        # (the list is not of the head that was read)
        return got

    ci_run(api)
    assert github.statuses == [(github.pull["head"]["sha"], "failure", "Not signed yet: sam")]


def test_a_signature_after_the_merge_is_kept_and_nothing_else_is_posted():
    github = GitHub(state="closed")
    comment(github, ALEX)
    assert github.signed() == ["alex"] and not github.statuses and not github.comments


def test_a_pull_request_is_found_by_its_fork_and_branch():
    github = GitHub()
    ci_run(github)
    assert "head=alex%3Afix%2Fa%26b&" in github.asked[0][1]
    github.pull["head"]["repo"] = {"id": 71}                   # a branch of the same name in another repository
    assert ci_run(github) == []
    assert cla.pulls_of(github, "repos/o/r", {"head_repository": None, "head_branch": "x"}) == []


@pytest.mark.parametrize("code, method, calls", [(502, "GET", 3), (404, "GET", 1), (502, "PUT", 1)])
def test_only_reads_are_tried_again(monkeypatch, code, method, calls):
    made = []

    def fail(request, timeout):
        made.append(request)
        raise urllib.error.HTTPError(request.full_url, code, "no", {}, BytesIO(b"no"))

    monkeypatch.setenv("GH_TOKEN", "test")
    monkeypatch.setattr(cla.urllib.request, "urlopen", fail)
    monkeypatch.setattr(cla.time, "sleep", lambda s: None)
    with pytest.raises(cla.ApiError) as e:
        cla.github("repos/o/r", method, None if method == "GET" else {})
    assert e.value.code == code and len(made) == calls


def test_the_workflow_starts_and_never_runs_code_from_the_pull_request():
    text = (ROOT / ".github/workflows/cla.yml").read_text()
    code = re.sub(r"(^|\s)#.*", "", text)
    assert "workflow_run:" in code and "workflows: [CI]" in code and "\npermissions: {}\n" in code
    assert "schedule:" in code and "contains(github.event.comment.body, 'recheck')" in code
    assert "\nname: CI\n" in "\n" + (ROOT / ".github/workflows/ci.yml").read_text()
    assert re.findall(r"ref: (\w+)", code) == ["main"]
    assert re.findall(r"run: (.*)", code) == ["python3 scripts/cla_check.py"]     # nothing of the event in a shell line


def test_no_workflow_waits_for_an_event_that_github_blocks():
    """Since 2 December 2026 a public repository's pull_request_target runs end in startup_failure."""
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        assert "pull_request_target" not in re.sub(r"(^|\s)#.*", "", path.read_text()), path.name
