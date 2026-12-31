# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Has everyone behind a pull request signed CLA.md? Asks those who have not, and keeps the signatures.

.github/workflows/cla.yml calls this when CI starts or ends for a pull request, when someone comments, and once a day for
pull requests that are not green. Everything comes from GitHub's API; nothing of the pull request is checked out or run. The result is the status "CLA" on the pull
request's last commit, and one comment that is kept up to date.

Who has to sign: the person who opened the pull request and the author of each commit, by their GitHub account. (The
author of a commit is whatever its email says, so the commits alone would prove nothing.) Someone signs by commenting
SENTENCE. The signatures are in PATH on the branch BRANCH, in the format of the action that was used before.

    GITHUB_REPOSITORY=owner/name GITHUB_EVENT_NAME=... GITHUB_EVENT_PATH=event.json GH_TOKEN=... python3 scripts/cla_check.py
"""
import base64
import json
import os
import time
import urllib.error
import urllib.request
from urllib.parse import quote

SENTENCE = "I have read the CLA Document and I hereby sign the CLA"
BRANCH = "cla-signatures"
PATH = "signatures/version1/cla.json"
EXEMPT = ("shivatmax", "dependabot[bot]", "github-actions[bot]")
BOT = "github-actions[bot]"
MARK = "<!-- hey-mint-cla -->"
MOST_COMMITS = 250     # GitHub lists no more of a pull request
TRIES = 5


class ApiError(RuntimeError):
    def __init__(self, code: int, text: str):
        super().__init__(text)
        self.code = code


def github(path: str, method: str = "GET", body: dict | None = None):
    """One GitHub API call. A read is tried three times; a write only once, so nothing is posted twice."""
    request = urllib.request.Request(
        "https://api.github.com/" + path, method=method, data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json"})
    for left in ((2, 1, 0) if method == "GET" else (0,)):
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return json.loads(answer.read() or b"{}")
        except urllib.error.HTTPError as e:
            wrong = ApiError(e.code, f"{method} {path}: {e.code} {e.read()[:300].decode(errors='replace')}")
            if e.code < 500 and e.code != 429:
                raise wrong from None
        except (OSError, ValueError) as e:
            wrong = ApiError(0, f"{method} {path}: {e}")
        if left:
            time.sleep(3)
    raise wrong


def every(api, path: str) -> list:
    """All pages of a list."""
    found, page = [], 1
    while True:
        some = api(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
        found += some
        if len(some) < 100:
            return found
        page += 1


def signatures(api, base: str) -> tuple:
    """-> (the file's content, its sha for writing it back). No file yet is an empty one; anything unreadable raises."""
    try:
        got = api(f"{base}/contents/{PATH}?ref={BRANCH}")
    except ApiError as e:
        if e.code != 404:
            raise
        return {"signedContributors": []}, None
    kept = json.loads(base64.b64decode(got["content"]))
    if not isinstance(kept["signedContributors"], list):
        raise ValueError(f"{PATH} is not a list of signatures")
    return kept, got["sha"]


def sign(api, base: str, user: dict, comment: dict, number: int, repo_id: int, sleep=time.sleep) -> None:
    """Add one signature. Two people may sign at the same moment: GitHub refuses the later write, which then starts over."""
    for left in range(TRIES - 1, -1, -1):
        kept, sha = signatures(api, base)
        if any(s["id"] == user["id"] for s in kept["signedContributors"]):
            return
        kept["signedContributors"].append({"name": user["login"], "id": user["id"], "comment_id": comment["id"],
                                           "created_at": comment["created_at"], "repoId": repo_id,
                                           "pullRequestNo": number})
        body = {"message": f"{user['login']} signed the CLA in #{number}", "branch": BRANCH,
                "content": base64.b64encode((json.dumps(kept, indent=2) + "\n").encode()).decode()}
        try:
            api(f"{base}/contents/{PATH}", "PUT", {**body, "sha": sha} if sha else body)
            return
        except ApiError as e:
            if e.code not in (409, 422) or not left:
                raise
        sleep(2)


def signs(comment: dict) -> bool:
    """Exactly the sentence. Its case, the spaces, and marks such as ` around it do not matter; a quote (>) is no signature."""
    words = " ".join(comment["body"].split()).strip(" *_`\"'.")
    return comment["user"]["type"] == "User" and words.lower() == SENTENCE.lower()


def people(pull: dict, commits: list) -> tuple:
    """-> (the accounts that have to sign, by id; the short names of commits that belong to nobody who could)."""
    ours = [c for c in commits if not (c["author"] and c["author"]["login"] in EXEMPT)]
    unknown = [c["sha"][:8] for c in ours if not c["author"] or c["author"]["type"] == "Bot"]
    accounts = [pull["user"]] + [c["author"] for c in ours if c["sha"][:8] not in unknown]
    return {a["id"]: a["login"] for a in accounts if a["login"] not in EXEMPT}, unknown


def message(missing: list, unknown: list, too_many: bool) -> str:
    """What the comment says; "" when nothing is left to do."""
    parts = []
    if missing:
        parts.append(
            "Thank you for your contribution! Before it can be merged, please read our [Contributor License Agreement]"
            "(https://github.com/shivatmax/hey-mint/blob/main/CLA.md). To sign it, once for all your contributions, post "
            f"this sentence as a comment here:\n\n```\n{SENTENCE}\n```\n\n"
            "Still to sign: " + ", ".join("@" + name for name in missing))
    if unknown:
        parts.append("These commits belong to no person's GitHub account: " + ", ".join(unknown) + ". "
                     "Please [add their email address to your account](https://github.com/settings/emails), or change "
                     "their author, and then comment `recheck`.")
    if too_many:
        parts.append(f"This pull request has more than {MOST_COMMITS} commits, too many to check. Please squash some.")
    return "\n\n".join(parts)


def tell(api, base: str, number: int, comments: list, text: str) -> None:
    """Keep one comment up to date. Someone who has nothing to sign never gets one."""
    mine = [c for c in comments if c["user"] and c["user"]["login"] == BOT and MARK in c["body"]]
    if not mine and not text:
        return
    body = f"{MARK}\n{text or 'Everyone here has signed the Contributor License Agreement. Thank you!'}"
    if not mine:
        api(f"{base}/issues/{number}/comments", "POST", {"body": body})
    for old in mine:
        if old["body"].strip() != body:
            api(f"{base}/issues/comments/{old['id']}", "PATCH", {"body": body})


def check(api, base: str, number: int, sleep=time.sleep, just_signed: tuple = ()) -> str:
    """Look at one pull request, set its status and its comment. -> the result in a few words.

    just_signed: accounts whose signature was written a moment ago; a read may still give the file without them."""
    known = set(just_signed)
    for left in range(TRIES - 1, -1, -1):
        pull = api(f"{base}/pulls/{number}")
        if pull["state"] != "open":
            return "closed"
        commits = every(api, f"{base}/pulls/{number}/commits")
        if len(commits) < MOST_COMMITS and pull["head"]["sha"] not in [c["sha"] for c in commits]:
            if not left:
                raise RuntimeError(f"pull request {number} keeps changing")
            sleep(2)                                         # a push came in between: these are not its commits
            continue
        who, unknown = people(pull, commits)
        known |= {s["id"] for s in signatures(api, base)[0]["signedContributors"]}
        comments = every(api, f"{base}/issues/{number}/comments")
        for c in comments:
            # A sentence that was not stored when it was posted. Not an edited one: others can edit someone's comment.
            if c["user"] and c["user"]["id"] in who.keys() - known and signs(c) and c["updated_at"] == c["created_at"]:
                sign(api, base, c["user"], c, number, pull["base"]["repo"]["id"], sleep)
                known.add(c["user"]["id"])
        missing = sorted((name for i, name in who.items() if i not in known), key=str.lower)
        text = message(missing, unknown, pull["commits"] > MOST_COMMITS)
        if missing:
            short = "Not signed yet: " + ", ".join(missing)
        elif text:
            short = "See the comment: some commits could not be checked"
        else:
            short = "Signed by everyone who has to"
        api(f"{base}/statuses/{pull['head']['sha']}", "POST",
            {"state": "failure" if text else "success", "context": "CLA", "description": short[:140],
             "target_url": "https://github.com/shivatmax/hey-mint/blob/main/CLA.md"})
        tell(api, base, number, comments, text)
        # Someone may have signed while this ran, and this result would hide that one.
        if not missing or not {s["id"] for s in signatures(api, base)[0]["signedContributors"]} & (who.keys() - known):
            break
    return short


def pulls_of(api, base: str, run: dict) -> list:
    """The open pull requests a CI run is for. (GitHub leaves `pull_requests` empty when they come from a fork.)"""
    home = run["head_repository"]
    if not home:
        return []                                            # the fork is gone
    head = quote(f"{home['owner']['login']}:{run['head_branch']}", safe="")
    return [p["number"] for p in every(api, f"{base}/pulls?state=open&head={head}")
            if (p["head"]["repo"] or {}).get("id") == home["id"]]


def sweep(api, base: str, sleep=time.sleep, just_signed: tuple = (), but: int = 0) -> list:
    """The open pull requests that are not green: CI did not run (it does not while there are conflicts), their author
    signed on another one, or an earlier look broke off half way. but: one that was looked at already."""
    lines, wrong = [], []
    for pull in every(api, f"{base}/pulls?state=open"):
        number = pull["number"]
        if number == but:
            continue
        try:
            newest_first = every(api, f"{base}/commits/{pull['head']['sha']}/statuses")
            if next((s["state"] for s in newest_first if s["context"] == "CLA"), "") != "success":
                lines.append(f"#{number}: {check(api, base, number, sleep, just_signed)}")
        except (ApiError, RuntimeError) as e:                # one that cannot be read must not hide the others
            wrong.append(f"#{number}: {e}")
    if wrong:
        raise RuntimeError("\n".join(lines + wrong))
    return lines


def handle(name: str, event: dict, repo: str, api=github, sleep=time.sleep) -> list:
    """One event of the workflow. -> what happened, a line each."""
    base = f"repos/{repo}"
    if name == "workflow_run":
        return [f"#{n}: {check(api, base, n, sleep)}" for n in pulls_of(api, base, event["workflow_run"])]
    if name in ("schedule", "workflow_dispatch"):
        return sweep(api, base, sleep)
    comment, number = event["comment"], event["issue"]["number"]
    lines, just_signed = [], ()
    if signs(comment):
        user = comment["user"]
        if user["id"] in people(api(f"{base}/pulls/{number}"), every(api, f"{base}/pulls/{number}/commits"))[0]:
            sign(api, base, user, comment, number, event["repository"]["id"], sleep)
            just_signed = (user["id"],)
            lines.append(f"#{number}: {user['login']} has signed")
        else:
            lines.append(f"#{number}: {user['login']} has nothing to sign here")
    elif comment["body"].strip().lower() != "recheck":
        return [f"#{number}: neither the sentence nor recheck"]
    lines.append(f"#{number}: {check(api, base, number, sleep, just_signed)}")
    return lines + (sweep(api, base, sleep, just_signed, number) if just_signed else [])


if __name__ == "__main__":
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        done = handle(os.environ["GITHUB_EVENT_NAME"], json.load(f), os.environ["GITHUB_REPOSITORY"])
    print("\n".join(done) or "No open pull request to look at.")
