// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The small "Edit" button: on a picture that was just pasted or dropped into another app, and at a window that chooses a file.

import AppKit
import ApplicationServices

/// The button itself. A click on it doesn't take the keyboard from the app under it.
@MainActor
final class Pill {
    private let panel = GlassPanel(level: .statusBar), key: Key
    static let size = NSSize(width: 74, height: 28)
    private(set) var place: NSRect?

    init(_ words: String, _ job: @escaping () -> Void) {
        key = Key.make("Edit", symbol: "pencil", .main, hint: words, job)
        key.setFrameSize(Pill.size)
        key.layer?.cornerRadius = Pill.size.height / 2
        panel.glass.layer?.cornerRadius = Pill.size.height / 2
        panel.glass.addSubview(key)
        panel.setAccessibilityLabel("Mint Sketch")
    }
    func show(_ frame: NSRect?) {
        guard frame != place else { return }
        place = frame
        guard !Studio.unseen else { return }
        guard let frame else { return panel.hide() }
        if panel.isVisible { panel.setFrame(frame, display: true) } else { panel.show(frame) }
    }
    func click() { key.performClick(nil) }

    // --- where it goes, all from the top left of the main display, as the other app says it

    /// In the top right corner of a picture, beside the button that takes it out. On a small one it would hide too much: there it goes above.
    static func spot(_ picture: CGRect, beside button: CGRect?, in room: CGRect) -> CGRect {
        var at = CGRect(x: picture.maxX - size.width - 6, y: picture.minY + 6, width: size.width, height: size.height)
        if picture.width < 150 || picture.height < 80 {
            at.origin = CGPoint(x: min(picture.maxX - size.width, picture.midX - size.width / 2), y: min(picture.minY, button?.minY ?? .infinity) - size.height - 4)
        } else if let button, button.insetBy(dx: -4, dy: -4).intersects(at) { at.origin.x = button.minX - size.width - 6 }
        return inside(at, room)
    }
    /// Above the top right corner of a window that chooses a file.
    static func over(_ window: CGRect, in room: CGRect) -> CGRect { inside(CGRect(x: window.maxX - size.width - 10, y: window.minY - size.height - 6, width: size.width, height: size.height), room) }
    /// When the picture itself can't be found: in the window's corner, under its title.
    static func corner(_ window: CGRect, in room: CGRect) -> CGRect { inside(CGRect(x: window.maxX - size.width - 16, y: window.minY + 60, width: size.width, height: size.height), room) }

    private static func inside(_ at: CGRect, _ room: CGRect) -> CGRect {
        guard room.width > size.width, room.height > size.height else { return at }
        return CGRect(x: min(max(at.minX, room.minX + 4), room.maxX - size.width - 4).rounded(), y: min(max(at.minY, room.minY + 4), room.maxY - size.height - 4).rounded(), width: size.width, height: size.height)
    }
    static var top: CGFloat { NSScreen.screens.first?.frame.maxY ?? 0 }
    /// From the top left to AppKit's way, and back.
    static func turned(_ frame: CGRect) -> CGRect { CGRect(x: frame.minX, y: top - frame.maxY, width: frame.width, height: frame.height) }
    static func room(_ around: CGRect) -> CGRect {
        let middle = CGPoint(x: around.midX, y: around.midY), rooms = NSScreen.screens.map { turned($0.visibleFrame) }
        return rooms.first { $0.contains(middle) } ?? rooms.first { $0.intersects(around) } ?? rooms.first ?? .zero
    }
}

/// How the result gets back to where it is needed.
enum Way {
    case paste
    /// In the place of the picture that is there already.
    case swap(Near.Spot)
    /// As a new file, picked in the window that asks for one.
    case choose(Chooser)
}

/// It looks for the picture that was put in, and holds the button on it while it is there.
@MainActor
final class Offer {
    enum From { case paste, drop(CGPoint), chooser }
    private let app: NSRunningApplication, from: From, take: (Found, Way) -> Void, over: () -> Void
    private var found: Found?, spot = Near.Spot(), chooser: Chooser?, pill: Pill?, ended = false, until = Date(), start: Int?
    private static let line = DispatchQueue(label: "near", qos: .userInitiated)
    /// Before the program ends: nothing stays turned on in another app.
    static func finish() { line.sync { Near.leave() } }
    /// How long to look for the picture: an app may shrink or send it first.
    static let looks = [0.0, 0.2, 0.35, 0.5, 0.7, 1.0, 1.4], patience = 3, corner = 7.0, longest = 240.0

    init(_ found: Found?, in app: NSRunningApplication, from: From, take: @escaping (Found, Way) -> Void, over: @escaping () -> Void) {
        (self.found, self.app, self.from, self.take, self.over) = (found, app, from, take, over)
        until = Date().addingTimeInterval(Offer.longest)
        spot.pid = app.processIdentifier
        pill = Pill("Edit this before you send it") { [weak self] in self?.taken() }
        if case .chooser = from { watchChooser() } else { search() }
    }
    func isChoosing(in app: NSRunningApplication) -> Bool { if case .chooser = from { return !ended && app.processIdentifier == spot.pid } else { return false } }
    var place: NSRect? { pill?.place }
    func click() { pill?.click() }

    /// It gives way to another one, or the picture is gone.
    func end() {
        guard !ended else { return }
        ended = true
        pill?.show(nil)
        pill = nil
        over()
    }
    private func taken() {
        guard let found, !ended else { return }
        let way: Way = chooser.map { .choose($0) } ?? .swap(spot)
        take(found, way)
        end()
    }
    private func off(_ job: @escaping @Sendable () -> (@MainActor () -> Void)) {
        Offer.line.async { let then = job(); DispatchQueue.main.async { MainActor.assumeIsolated { if !self.ended { then() } } } }
    }
    private func later(_ seconds: Double, _ job: @escaping @MainActor () -> Void) {
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { MainActor.assumeIsolated { if !self.ended { job() } } }
    }

    // --- a picture that was put in

    /// What the other app says at one moment. It is all asked for away from the main thread.
    private struct Look: @unchecked Sendable {
        var field: AXUIElement?, chat = "", inText: (at: Int, frame: CGRect)?, count: Int?, had = false, isSure = false, isGuess = false, window: CGRect?
        var parts: [Part] = [], best: (part: Part, isSure: Bool)?, button: Part?, label = Near.Label()

        /// `start`: how long the text was at the first look, if there was no such picture at the cursor. If it has grown and there is one now, that is it.
        init(_ pid: pid_t, _ was: AXUIElement?, _ shape: CGFloat?, _ point: CGPoint?, start: Int? = nil) {
            let app = AXUIElement.app(pid)
            (field, chat, window) = (Near.field(app, was), Near.chat(app), Near.frame(Near.window(app)))
            inText = Near.inText(field, shape: shape)
            (count, had) = (Near.count(field), inText != nil)
            if inText != nil, let start, let count, field == was { isSure = count > start }
            // What is before the cursor needn't be what was dropped somewhere else in the text: it may still come, or the app may have refused it.
            if !isSure, let point, let one = inText, !one.frame.insetBy(dx: -40, dy: -40).contains(point) {
                isGuess = Near.frame(field)?.contains(point) == true
                if !isGuess { inText = nil }
            }
            if inText == nil { parts = Near.read(app, at: point) }
        }
        mutating func choose(_ before: Set<AXUIElement>?, _ shape: CGFloat?) {
            best = Near.best(parts, before: before, shape: shape, field: Near.frame(field))
            guard let best else { return }
            (button, label) = (Near.remover(of: best.part.frame, parts), Near.label(best.part, parts))
        }
    }

    private func search() {
        guard let found, let size = Offer.shape(found) else { return end() }
        spot.shape = size.shape
        let pid = spot.pid, shape = spot.shape
        var point: CGPoint?
        if case .drop(let at) = from { point = at }
        off { [point] in
            let asked = Near.ask(pid)
            var look = Look(pid, nil, shape, point)
            // (what an app only says since it was asked isn't new because of that)
            let before = asked ? nil : Set(look.parts.compactMap(\.element))
            look.choose(before, shape)
            return { [look] in self.saw(0, look, before: before, point) }
        }
    }
    private func saw(_ n: Int, _ look: Look, before: Set<AXUIElement>?, _ point: CGPoint?) {
        if n == 0 || look.field != spot.field { start = look.had ? nil : look.count }
        (spot.field, spot.chat) = (look.field, look.chat)
        if let inText = look.inText {
            (spot.count, spot.isSure, spot.isGuess, spot.isOpen) = (look.count, look.isSure, look.isGuess, point != nil)
            return holdInText(inText)
        }
        // (one that isn't new may be from before: the new one gets a second to come)
        if let best = look.best, let element = best.part.element, best.isSure || n >= Offer.patience {
            (spot.picture, spot.isSure, spot.label) = (element, best.isSure, look.label)
            let button = look.button?.element
            return hold(best.part.frame, look.button?.frame, called: { Near.label(element, button) }) { Near.frame(element) }
        }
        guard n + 1 < Offer.looks.count else { return nowhere(look.window) }
        let pid = spot.pid, field = spot.field, shape = spot.shape, start = start
        later(Offer.looks[n + 1]) {
            self.off {
                var look = Look(pid, field, shape, point, start: start)
                look.choose(before, shape)
                return { [look] in self.saw(n + 1, look, before: before, point) }
            }
        }
    }
    private func holdInText(_ found: (at: Int, frame: CGRect)) {
        guard let field = spot.field else { return end() }
        let shape = spot.shape, at = found.at, count = spot.count, isDrop = spot.isOpen
        spot.at = at
        // An app that takes its time may have had only the picture from before at the cursor. When something is pasted, the text grows there: the new one is
        // at the cursor then, right after the other or after a new line.
        let fresh = { () -> Fresh in
            guard let count, let now = Near.count(field) else { return Fresh() }
            if !isDrop, now > count, now <= count + 3, let one = Near.inText(field, shape: shape), one.at > at, one.at <= at + now - count { return Fresh(newer: one, count: now) }
            return Fresh(isCalm: now == count || Near.isWriting(field, after: at, grown: now - count, shape: shape))
        }
        hold(found.frame, nil, fresh: spot.isSure || spot.isGuess ? nil : fresh) { Near.frame(field, at) }
    }
    private struct Fresh { var newer: (at: Int, frame: CGRect)?, count = 0, isCalm = false }
    /// For so long what was just put in may still be settling: 2 s.
    nonisolated static let settling = 8
    /// A pasted picture is surely somewhere in the window. What was dropped may have been refused, so then there is no button.
    private func nowhere(_ window: CGRect?) {
        guard case .paste = from, let window, window.width > 200, NSWorkspace.shared.frontmostApplication?.processIdentifier == spot.pid || Studio.unseen else { return end() }
        pill?.show(Pill.turned(Pill.corner(window, in: Pill.room(window))))
        until = min(until, Date().addingTimeInterval(Offer.corner))
        func wait() {
            later(0.25) {
                guard Date() < self.until, Studio.unseen || NSWorkspace.shared.frontmostApplication?.processIdentifier == self.spot.pid else { return self.end() }
                wait()
            }
        }
        wait()
    }
    /// The button moves with the picture, hides while another window covers it, and goes when the picture is sent or taken out.
    /// (What it is called may change while the app sends it to its server: "Cancel" becomes "Remove".)
    private func hold(_ frame: CGRect, _ button: CGRect?, misses: Int = 0, _ n: Int = 0, called: (() -> Near.Label)? = nil, fresh: (() -> Fresh)? = nil, _ whereIs: @escaping () -> CGRect?) {
        guard Date() < until, !app.isTerminated, misses < 3 else { return end() }
        spot.frame = frame
        let pid = spot.pid, beside = button.map { $0.offsetBy(dx: -frame.minX, dy: -frame.minY) }
        if misses == 0 {
            let room = Pill.room(frame), rest = frame.intersection(room), isIn = !rest.isNull && min(rest.width, rest.height) >= 20      // (not scrolled away)
            let isSeen = isIn && (Studio.unseen || Near.top(at: CGPoint(x: frame.midX, y: frame.midY)) == pid)
            pill?.show(isSeen ? Pill.turned(Pill.spot(frame, beside: button, in: room)) : nil)
        }
        later(0.25) {
            self.off {
                let now = whereIs(), place = now ?? frame, label = now == nil ? nil : called?(), new = n < Offer.settling ? fresh?() : nil
                return {
                    if let new, let newer = new.newer {
                        (self.spot.count, self.spot.isSure) = (new.count, true)
                        return self.holdInText(newer)
                    }
                    if n == Offer.settling - 1, new?.isCalm == true { self.spot.isOpen = false }      // (nothing came any more)
                    if let label { self.spot.label = label }
                    self.hold(place, beside?.offsetBy(dx: place.minX, dy: place.minY), misses: now == nil ? misses + 1 : 0, n + 1, called: called, fresh: fresh, whereIs)
                }
            }
        }
    }

    // --- a window that chooses a file

    private func watchChooser(_ misses: Int = 0) {
        let pid = spot.pid, had = chooser
        off {
            let chooser = had ?? Chooser.open(in: pid), frame = chooser?.frame, picked = chooser?.picked() ?? []
            return {
                guard Date() < self.until else { return self.end() }
                guard let chooser, let frame else {               // (it isn't there yet, it is gone, or the app was only too busy to answer)
                    self.pill?.show(nil)
                    return misses < (had == nil ? 6 : 3) ? self.later(0.3) { self.watchChooser(misses + 1) } : self.end()
                }
                self.chooser = chooser
                self.found = picked.count == 1 ? Found(picked[0]) : nil
                let isSeen = Studio.unseen || NSWorkspace.shared.frontmostApplication?.processIdentifier == pid
                self.pill?.show(self.found != nil && isSeen ? Pill.turned(Pill.over(frame, in: Pill.room(frame))) : nil)
                self.later(0.3) { self.watchChooser() }
            }
        }
    }

    /// How wide it is for its height, if that is known. nil: it can't be opened.
    static func shape(_ found: Found) -> (shape: CGFloat?, Void)? {
        var source: CGImageSource?
        switch found.what {
        case .picture(let data): source = CGImageSourceCreateWithData(data as CFData, nil)
        case .file(let url) where Found.isVideo(url): return (nil, ())   // (what an app shows of a video has any shape, but it is new and has its button)
        case .file(let url): source = CGImageSourceCreateWithURL(url as CFURL, nil)
        }
        guard let source, let about = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let wide = about[kCGImagePropertyPixelWidth] as? CGFloat, let high = about[kCGImagePropertyPixelHeight] as? CGFloat, wide > 0, high > 0 else { return nil }
        return (about[kCGImagePropertyOrientation] as? Int ?? 1) > 4 ? (high / wide, ()) : (wide / high, ())
    }
}
