// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// When an app has no window left, and what to do about it. Only rules: nothing here looks at the screen (tests/fixtures/quit_rules.swift tries them).
//
// They are those of CloseQuit (https://github.com/MehbubRashid/CloseQuit, Copyright (c) 2026 MehbubRashid, MIT): act only on a window
// the user closed, look twice, and leave the app alone when anything is unclear. The code is Mint's own.

import Foundation

enum Left {
    /// No window: not on the screen, not minimised, not on another desktop.
    case none
    /// The app asks something ("Do you want to save?").
    case asks
    /// The window is still there.
    case closing
    /// The app has others.
    case others
    /// The app didn't answer.
    case unclear
}

/// One look at an app's windows.
struct Glance {
    /// A window as the app tells of it.
    struct Told {
        let id: UInt32
        var dialog = false, minimised = false, sheet = false
    }
    /// A window as macOS has it.
    struct Drawn {
        var onScreen = true, elsewhere = false
    }

    let told: [Told]
    let drawn: [UInt32: Drawn]
    /// The app is hidden, or Stage Manager sets windows aside: windows that are open don't show either.
    var unseen = false
    /// The same for the window that was closed: it may be open after all (⌘W closed a tab, then ⌘H).
    var aside = false

    func left(closing: UInt32) -> Left {
        var open = Set<UInt32>(), asks = false
        for window in told {
            let server = drawn[window.id]
            // (macOS calls every window a dialog while it is minimised or hidden.) Some apps keep a closed window in their list: it is open only if it shows, or if there is a reason why it doesn't.
            guard window.minimised || server?.onScreen == true || server?.elsewhere == true || (window.id == closing ? aside : unseen) else { continue }
            if window.dialog, server?.onScreen == true, window.id != closing { asks = true } else { open.insert(window.id) }
            if window.sheet, window.id == closing { asks = true }
        }
        if !open.isSubset(of: [closing]) { return .others }
        if asks { return .asks }                              // (its question is a window of its own, which the app may not tell of)
        // Those the app doesn't tell of: on another desktop, or something of its own that shows.
        let known = Set(told.map(\.id))
        if drawn.contains(where: { !known.contains($0.key) && $0.key != closing && ($0.value.onScreen || $0.value.elsewhere) }) { return .others }
        // (An app doesn't tell of windows on another desktop: after ⌘W on a tab the user may have gone to one.)
        let there = drawn[closing].map { $0.onScreen || $0.elsewhere } ?? false
        return open.isEmpty && !there ? .none : .closing
    }
}

/// From the moment a window was closed to the end of it.
struct Closed {
    enum Next: Equatable { case look(after: Double), stay, stayForSound, quit }

    private static let grace = 4.0, busy = 15.0, asking = 180.0, again = 0.3, perhaps = 2.0, others = 2.0, sound = 3.0
    private let began: Date
    /// How long the user wants the app to stay without a window.
    private let wait: Double
    /// Until when it is waited for the window to go: longer while the app is busy or asks whether to save.
    private var until: Date
    /// Since when there is none left.
    private var none: Date?
    /// When the app last said that the window has gone, or asked something.
    private var heard: Date

    /// `sure`: it was the window's own button or ⌘W. If not, a click made it go perhaps, and the app's next window is on its way.
    init(at now: Date, wait: Double, sure: Bool) {
        began = now
        heard = now
        self.wait = max(sure ? Closed.again : Closed.perhaps, wait)
        until = now + Closed.grace
    }

    mutating func next(_ left: Left, at now: Date, sound: () -> Bool) -> Next {
        if left == .none || (left == .asks && now < began + Closed.asking) { heard = now }
        if left != .none, left != .unclear { none = nil }
        switch left {
        case .others:                                        // (in full screen the window's bar goes a moment after the window)
            return now < began + Closed.others ? .look(after: 0.5) : .stay
        case .closing:
            break
        case .unclear:                                       // (busy: an app may take a while to put its things away)
            until = max(until, min(now + Closed.grace, heard + Closed.busy))
        case .asks:
            until = max(until, min(now + Closed.grace, began + Closed.asking))
        case .none:
            let since = none ?? now, so = now.timeIntervalSince(since)
            none = since
            until = now + Closed.grace
            if so + 0.01 < wait { return .look(after: min(wait - so, 1)) }
            guard sound() else { return .quit }
            return so < wait + Closed.sound ? .look(after: 0.7) : .stayForSound       // (a video that was closed is silent a moment later)
        }
        return now < until ? .look(after: 0.5) : .stay
    }
}

/// The apps an app is part of: Docker's window belongs to an app inside Docker.
func appsAround(_ app: URL) -> [String] {
    var found: [String] = [], here = app.deletingLastPathComponent()
    while here.path.count > 1 {
        if here.pathExtension == "app", let bundle = Bundle(url: here)?.bundleIdentifier { found.append(bundle) }
        here = here.deletingLastPathComponent()
    }
    return found
}
