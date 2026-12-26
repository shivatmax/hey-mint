# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The sub-agent hub (mint.agents.runtime.hub) is one module-level object. What one test leaves in it
(a report waiting, a message in the outbox, a run) must not reach the next test: the updater, for one, refuses to
restart while a sub-agent report is waiting, so on a CI worker that had run an agent test first, every
test_updater_auto test saw 'a sub-agent's report is waiting' (10 Dec). conftest.py gives each test a clean hub.
The two tests below run in this order in one process: the first dirties the hub, the second must find it clean."""
from mint.agents.runtime import hub


def test_a_leaves_the_hub_dirty():
    hub._finished.append("a report nobody read")
    hub._outbox.append("a message nobody sent")
    hub.runs["leftover"] = object()


def test_b_finds_the_hub_clean():
    assert hub._finished == [] and hub._outbox == [] and "leftover" not in hub.runs
