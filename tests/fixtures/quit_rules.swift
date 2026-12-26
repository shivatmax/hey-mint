// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Quit's rules, tried without a screen: compiled with mint-apps/quit/Sources/Rules.swift by tests/test_mint_apps.py.

import Foundation

typealias Told = Glance.Told
typealias Drawn = Glance.Drawn

@main
struct Try {
    static var wrong = 0

    static func left(_ what: String, _ told: [Told], _ drawn: [UInt32: Drawn], unseen: Bool = false, aside: Bool = false, is expected: Left) {
        let found = Glance(told: told, drawn: drawn, unseen: unseen, aside: aside).left(closing: 1)
        if found != expected { wrong += 1; print("\(what): \(found), not \(expected)") }
    }

    /// Looks as Quit does, at what `windows` says for each second, until something is decided.
    static func ends(_ what: String, wait: Double = 0, sure: Bool = true, sound: @escaping (Double) -> Bool = { _ in false }, _ windows: (Double) -> Left,
                     is expected: Closed.Next, at when: ClosedRange<Double>) {
        let start = Date(timeIntervalSince1970: 0)
        var closed = Closed(at: start, wait: wait, sure: sure), time = 0.35
        while true {
            let next = closed.next(windows(time), at: start + time, sound: { sound(time) })
            guard case .look(let after) = next else {
                if next != expected || !when.contains(time) { wrong += 1; print("\(what): \(next) after \(time) s, not \(expected) in \(when)") }
                return
            }
            time += after
            if after <= 0 || time > 1000 { wrong += 1; return print("\(what): never ends") }
        }
    }

    static func main() {
        let shown = Drawn(), gone = Drawn(onScreen: false), away = Drawn(onScreen: false, elsewhere: true)
        left("the last one has gone", [], [:], is: .none)
        left("an app that keeps its closed window", [Told(id: 1)], [1: gone], is: .none)
        left("closed ones, kept for later", [Told(id: 1), Told(id: 2)], [1: gone, 2: gone], is: .none)
        left("windows only macOS knows, not shown", [], [7: gone, 8: gone], is: .none)
        left("it is still there", [Told(id: 1)], [1: shown], is: .closing)
        left("still there, the app says nothing of it", [], [1: shown], is: .closing)
        left("still there, and the user went to another desktop", [], [1: away], is: .closing)
        left("another one", [Told(id: 2)], [2: shown], is: .others)
        left("another one, minimised", [Told(id: 2, dialog: true, minimised: true)], [2: gone], is: .others)
        left("minimised, not closed", [Told(id: 1, minimised: true)], [1: gone], is: .closing)
        left("another one on another desktop", [], [2: away], is: .others)
        left("another one in full screen, as the app tells", [Told(id: 2)], [2: away], is: .others)
        left("a window the app doesn't tell of", [], [9: shown], is: .others)
        left("a film that floats", [Told(id: 3)], [3: shown], is: .others)
        left("its panels, not shown", [Told(id: 3)], [3: gone], is: .none)
        left("save? on the window", [Told(id: 1, sheet: true)], [1: shown, 5: shown], is: .asks)
        left("save? on the window, and another one", [Told(id: 1, sheet: true), Told(id: 2)], [1: shown, 2: shown, 5: shown], is: .others)
        left("save? by itself", [Told(id: 1), Told(id: 4, dialog: true)], [1: shown, 4: shown], is: .asks)
        left("a question that has gone", [Told(id: 4, dialog: true)], [4: gone], is: .none)
        left("a dialog was closed", [Told(id: 1, dialog: true)], [1: gone], is: .none)
        left("hidden, with another one", [Told(id: 1, dialog: true), Told(id: 2, dialog: true)], [1: gone, 2: gone], unseen: true, is: .others)
        left("hidden, without", [Told(id: 1)], [1: gone], unseen: true, aside: true, is: .closing)
        left("hidden, and the window is no more", [], [:], unseen: true, aside: true, is: .none)
        left("closed, with Stage Manager", [Told(id: 1)], [1: gone], unseen: true, is: .none)
        left("another one set aside by Stage Manager", [Told(id: 1), Told(id: 2)], [1: gone, 2: gone], unseen: true, is: .others)

        ends("the last window", { _ in .none }, is: .quit, at: 0.6...0.8)
        ends("perhaps its button, the next window takes a second", sure: false, { $0 < 1.8 ? .none : .others }, is: .stay, at: 1.8...3)
        ends("perhaps its button", sure: false, { _ in .none }, is: .quit, at: 2.3...2.8)
        ends("slow to go", { $0 < 2 ? .closing : .none }, is: .quit, at: 2...3)
        ends("gone for a blink, then a new one", { $0 < 0.4 ? .none : .others }, is: .stay, at: 2...3)
        ends("another one", { _ in .others }, is: .stay, at: 2...3)
        ends("in full screen, whose bar goes a moment later", { $0 < 1 ? .others : .none }, is: .quit, at: 1...2)
        ends("it was another button", { _ in .closing }, is: .stay, at: 4...5)
        ends("no answer", { _ in .unclear }, is: .stay, at: 15...16)
        ends("busy for ten seconds", { $0 < 10 ? .unclear : .none }, is: .quit, at: 10...11)
        ends("no answer at first", { $0 < 1 ? .unclear : .none }, is: .quit, at: 1...2)
        ends("saved after a minute", { $0 < 60 ? .asks : .none }, is: .quit, at: 60...61.5)
        ends("save? cancelled", { $0 < 10 ? .asks : .closing }, is: .stay, at: 10...15)
        ends("save? never answered", { _ in .asks }, is: .stay, at: 179...182)
        ends("after 5 seconds", wait: 5, { _ in .none }, is: .quit, at: 5.3...5.6)
        ends("after a minute", wait: 60, { _ in .none }, is: .quit, at: 60.3...61)
        ends("after a minute, one look without an answer", wait: 60, { $0 > 18 && $0 < 21 ? .unclear : .none }, is: .quit, at: 60.3...66)
        ends("after a minute, no answer any more", wait: 60, { $0 > 18 ? .unclear : .none }, is: .stay, at: 30...40)
        ends("open again within the minute", wait: 60, { $0 < 30 ? .none : .others }, is: .stay, at: 30...36)
        ends("open again for a moment within the minute", wait: 60, { $0 > 11 && $0 < 13 ? .others : .none }, is: .stay, at: 11...13)
        ends("a question for a while, meanwhile", wait: 60, { $0 > 10 && $0 < 20 ? .asks : .none }, is: .quit, at: 79...86)
        ends("music", sound: { _ in true }, { _ in .none }, is: .stayForSound, at: 3...5)
        ends("a film that was closed", sound: { $0 < 1 }, { _ in .none }, is: .quit, at: 1...2)
        ends("music, after a minute", wait: 60, sound: { _ in true }, { _ in .none }, is: .stayForSound, at: 63...66)
        ends("there, no answer, there, no answer", { Int($0 * 2) % 2 == 0 ? .closing : .unclear }, is: .stay, at: 4...20)
        ends("asks, no answer, asks, no answer", { Int($0 * 2) % 2 == 0 ? .asks : .unclear }, is: .stay, at: 179...200)

        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let inside = folder.appendingPathComponent("Outer.app/Contents/MacOS/Inner.app")
        for (app, name) in [(folder.appendingPathComponent("Outer.app"), "test.outer"), (inside, "test.inner")] {
            try! FileManager.default.createDirectory(at: app.appendingPathComponent("Contents"), withIntermediateDirectories: true)
            try! PropertyListSerialization.data(fromPropertyList: ["CFBundleIdentifier": name], format: .xml, options: 0)
                .write(to: app.appendingPathComponent("Contents/Info.plist"))
        }
        if appsAround(inside) != ["test.outer"] || !appsAround(folder.appendingPathComponent("Outer.app")).isEmpty {
            wrong += 1
            print("an app inside another: \(appsAround(inside))")
        }
        try? FileManager.default.removeItem(at: folder)
        if wrong > 0 { exit(1) }
        print("ok")
    }
}
