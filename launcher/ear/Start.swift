// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

/// What to start. With "Notch and chat" off (settings "assistant_on") Mint itself never loads: only its Settings window does, in a
/// process of its own that ends with the window; whatever else would have started Mint starts nothing. Pure, for checking.
enum Start: Equatable {
    case mint, settings, nothing

    static func plan(talk: Bool, reason: String) -> Start {
        if talk { return .mint }
        return ["settings", "console", "talk"].contains(reason) ? .settings : .nothing      // (somebody clicked something: never a dead click)
    }
}
