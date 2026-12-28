# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""core/download.py: big files are resumed, checked, cancelled; a damaged one never counts."""
import hashlib
import http.server
import threading
import time

import pytest

from mint.core import download

BODY = bytes(range(256)) * 9000
SHA = hashlib.sha256(BODY).hexdigest()


@pytest.fixture
def server():
    state = {"cut": 0, "ranges": [], "body": BODY, "slow": 0.0, "code": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked = self.headers.get("Range")
            state["ranges"].append(asked)
            if state["code"]:
                self.send_error(state["code"])
                return
            start = int(asked[6:-1]) if asked else 0
            self.send_response(206 if asked else 200)
            self.end_headers()
            rest = state["body"][start:]
            if state["cut"]:
                rest, state["cut"] = rest[:state["cut"]], 0
            try:
                for at in range(0, len(rest), 1 << 16):
                    self.wfile.write(rest[at:at + (1 << 16)])
                    time.sleep(state["slow"])
            except OSError:
                pass

        def log_message(self, *_a):
            pass
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/x", state
    httpd.shutdown()
    httpd.server_close()


def _until(job, *states):
    for _ in range(400):
        if job().get("state") in states:
            return job()
        time.sleep(0.02)
    raise AssertionError(job())


def test_a_broken_connection_goes_on_where_it_stopped(server, tmp_path):
    url, state = server
    state["cut"] = 700_000
    download.fetch(url, tmp_path / "a" / "file", len(BODY), SHA, {}, pause=lambda _s: None)
    assert (tmp_path / "a" / "file").read_bytes() == BODY
    assert state["ranges"][0] is None and state["ranges"][1].startswith("bytes=") and len(state["ranges"]) == 2
    assert not list(tmp_path.glob("a/*.part"))


def test_a_damaged_file_never_counts(server, tmp_path):
    url, state = server
    state["body"] = BODY[:-1] + b"x"
    with pytest.raises(OSError, match="damaged"):
        download.fetch(url, tmp_path / "file", len(BODY), SHA, {}, pause=lambda _s: None)
    assert list(tmp_path.iterdir()) == []


def test_a_file_that_is_gone_is_not_asked_for_again_and_again(server, tmp_path):
    url, state = server
    state["code"] = 404
    with pytest.raises(OSError):
        download.fetch(url, tmp_path / "file", len(BODY), SHA, {}, pause=lambda _s: None)
    assert len(state["ranges"]) == 1


def test_a_job_shows_how_far_it_is_and_can_be_stopped(server, tmp_path):
    url, state = server
    jobs, after = download.Jobs(), []
    files = [(url, tmp_path / "one", len(BODY), SHA), (url, tmp_path / "two", len(BODY), SHA)]
    assert jobs.start("m", files, after=lambda: after.append(1))
    done = _until(lambda: jobs.get("m"), "done", "failed")
    assert done["state"] == "done" and done["done"] == done["total"] == 2 * len(BODY) and after == [1]
    state["slow"] = 0.05
    assert jobs.start("n", [(url, tmp_path / "three", len(BODY), SHA)])
    assert not jobs.start("n", [(url, tmp_path / "three", len(BODY), SHA)])       # on its way already
    assert jobs.settle("n") and jobs.get("n") == {} and not (tmp_path / "three").exists()


def test_a_full_disk_is_said_before_anything_is_fetched(server, tmp_path, monkeypatch):
    url, state = server
    monkeypatch.setattr(download.shutil, "disk_usage", lambda _p: type("U", (), {"free": 1000})())
    jobs = download.Jobs()
    jobs.start("m", [(url, tmp_path / "file", len(BODY), SHA)])
    assert "free space" in _until(lambda: jobs.get("m"), "failed", "done")["error"] and state["ranges"] == []


def test_two_jobs_that_need_the_same_file_take_turns(server, tmp_path):
    url, state = server
    state["slow"] = 0.01
    jobs = download.Jobs()
    for name in ("one", "two"):
        jobs.start(name, [(url, tmp_path / "engine", len(BODY), SHA)])
    assert [_until(lambda n=name: jobs.get(n), "done", "failed")["state"] for name in ("one", "two")] == ["done", "done"]
    assert (tmp_path / "engine").read_bytes() == BODY and len(state["ranges"]) == 1


def test_what_is_here_already_needs_no_room(tmp_path, monkeypatch):
    (tmp_path / "file.part").write_bytes(b"x" * 900)
    files = [("u", tmp_path / "file", 1000, "")]
    monkeypatch.setattr(download.shutil, "disk_usage", lambda _p: type("U", (), {"free": download.SPARE + 200}))
    download._room(files)
    (tmp_path / "file.part").unlink()
    with pytest.raises(OSError, match="free space"):
        download._room(files)
