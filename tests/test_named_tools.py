# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The hidden tools asked for most are named with their arguments, so they run without a search first."""

import re

from mint.tools import diet, registry


def test_the_often_used_hidden_tools_can_be_called_without_find_tools():
    diet.remember(registry.tools())
    line = diet.prompt_line()
    for name in ("music", "ask_apps", "draw_card", "set_timer", "find_files"):
        signature = re.search(rf"\b{name}\(([^()]*)\)", line)
        assert signature, name
        first = re.match(r"\w+", signature.group(1)).group(0)
        assert first in diet._all()[name].parameters.properties, (name, first)
        assert name not in diet.CORE                    # named, not declared: the session grows by a line only
    assert len(line) < 500
