# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Test helper: the usage meters (settings_art.UsageMeter) on a page, as words ("meter:Week:30% used")."""


def meter_words(view) -> list:
    try:
        from mint.ui import settings_art
    except ImportError:
        from mint import settings_art
    if not isinstance(view, settings_art.UsageMeter):
        return []
    used = getattr(view, "used", None)
    return [f"meter:{getattr(view, 'label', '')}:{'-' if used is None else f'{round(used)}% used'}"]
