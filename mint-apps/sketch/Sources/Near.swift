// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What is in another app's window, as far as it is needed to put the button on a picture and to exchange that picture: where things are, what
// they are, what its buttons are called, what the picture is called, and the window's title. No message is read, and nothing is kept.
//
// All of it may take a moment (the other app has to answer), so none of it runs on the main thread.

import AppKit
import ApplicationServices

/// One thing in another app's window.
struct Part {
    var element: AXUIElement?
    var role = "", kind = "", name = "", frame = CGRect.zero     // `name`: only of buttons
    var isPicture: Bool { role == "AXImage" || kind == "AXVideo" }
}

enum Near {
    /// A picture that was just put in, and the field that had the keyboard then.
    struct Spot: @unchecked Sendable {
        var pid: pid_t = 0, picture: AXUIElement?, field: AXUIElement?, frame: CGRect?, isSure = false
        /// How wide for its height. nil: a video, which apps show in any shape.
        var shape: CGFloat?
        /// What the picture and its button are called, and which chat it is, by the window's title: only to see that they are still the same.
        var label = Label(), chat = ""
        /// Where it is in the field, if it is a part of its text, and how long that text was then.
        var at: Int?, count: Int?
        /// `isGuess`: it is likely this one, but nothing proves it, so it isn't taken out. `isOpen`: a drop, and the app may still be putting it in somewhere else.
        var isGuess = false, isOpen = false
    }

    struct Label: Equatable {
        var picture = "", button = ""
        /// (some buttons only come under the pointer)
        func isLike(_ other: Label) -> Bool { picture == other.picture && (button.isEmpty || other.button.isEmpty || button == other.button) }
    }

    // --- reading

    /// From the place with the keyboard outwards: what belongs to it comes first, and a huge page is not read to its end.
    static func read(_ app: AXUIElement, at point: CGPoint? = nil, within seconds: Double = 0.45, most: Int = 3000) -> [Part] {
        var from: AXUIElement?
        if let point { AXUIElementCopyElementAtPosition(app, Float(point.x), Float(point.y), &from) }
        var way: [AXUIElement] = [], next = from ?? app.element(kAXFocusedUIElementAttribute)
        while let here = next, way.count < 60, let role = here.text(kAXRoleAttribute), role != "AXApplication" {
            way.append(here)
            next = role == "AXWindow" ? nil : here.element(kAXParentAttribute)
        }
        if way.last?.text(kAXRoleAttribute) != "AXWindow", let window = window(app) { way.append(window) }
        let end = Date().addingTimeInterval(seconds)
        var seen: Set<AXUIElement> = [], out: [Part] = []
        for top in way {
            var line = [top], n = 0
            while n < line.count, out.count < most, Date() < end {
                let here = line[n]
                n += 1
                guard seen.insert(here).inserted, let (part, inside) = about(here) else { continue }
                out.append(part)
                line += inside
            }
        }
        return out
    }

    static func window(_ app: AXUIElement) -> AXUIElement? {
        app.element(kAXFocusedWindowAttribute) ?? app.element(kAXMainWindowAttribute) ?? app.list(kAXWindowsAttribute).first
    }

    private static func about(_ element: AXUIElement) -> (Part, [AXUIElement])? {
        let names = [kAXRoleAttribute, kAXSubroleAttribute, kAXPositionAttribute, kAXSizeAttribute, kAXChildrenAttribute]
        var raw: CFArray?
        guard AXUIElementCopyMultipleAttributeValues(element, names as CFArray, [], &raw) == .success, let all = raw as? [AnyObject], all.count == names.count,
              let role = all[0] as? String else { return nil }
        var part = Part(element: element, role: role, kind: all[1] as? String ?? "")
        var at = CGPoint.zero, size = CGSize.zero
        if CFGetTypeID(all[2]) == AXValueGetTypeID(), CFGetTypeID(all[3]) == AXValueGetTypeID(),
           AXValueGetValue(all[2] as! AXValue, .cgPoint, &at), AXValueGetValue(all[3] as! AXValue, .cgSize, &size) { part.frame = CGRect(origin: at, size: size) }
        if role == "AXButton" { part.name = name(element) }
        return (part, all[4] as? [AXUIElement] ?? [])
    }

    private static func name(_ button: AXUIElement) -> String { [kAXDescriptionAttribute, kAXTitleAttribute, kAXHelpAttribute].compactMap { button.text($0) }.joined(separator: " ") }

    // --- which picture, and what takes it out

    static let least: CGFloat = 24

    /// The picture that was put in. A new one must also have the shape of what was put in, or a button to take it out. One that was there already when Mint
    /// first looked needs both, and must be the only such one. `isSure`: it is new, and no other fits as well.
    /// `before` is nil for an app that has only just begun to say what is in its windows. There a small square will do too, as many apps show a piece of the picture,
    /// if it is the only one that can be taken out, and right at the field: a message may have a picture with such a button as well.
    static func best(_ parts: [Part], before: Set<AXUIElement>?, shape: CGFloat?, field: CGRect? = nil) -> (part: Part, isSure: Bool)? {
        let all = parts.filter { $0.isPicture && min($0.frame.width, $0.frame.height) >= least }.map { part in
            (part, isNew: before != nil && part.element.map { !before!.contains($0) } ?? true, points: (fits(part.frame, shape) ? 1 : 0) + (remover(of: part.frame, parts) == nil ? 0 : 1))
        }
        for points in [2, 1] {
            let new = all.filter { $0.isNew && $0.points == points }
            if let one = new.max(by: { $0.0.frame.maxY < $1.0.frame.maxY }) { return (one.0, new.count == 1) }
        }
        let old = all.filter { !$0.isNew && $0.points == 2 }
        if old.isEmpty, before == nil {
            let some = all.filter { remover(of: $0.0.frame, parts) != nil }
            guard some.count == 1, let field, isBy(field, some[0].0.frame), shape == nil || fits(some[0].0.frame, 1) && some[0].0.frame.width <= 200 else { return nil }
            return (some[0].0, false)
        }
        return old.count == 1 ? (old[0].0, false) : nil
    }
    private static func fits(_ frame: CGRect?, _ shape: CGFloat?) -> Bool { frame.map { fits($0, shape) } ?? false }
    private static func fits(_ frame: CGRect, _ shape: CGFloat?) -> Bool { shape.map { abs(log(frame.width / frame.height) - log($0)) < 0.07 } ?? false }

    private static func isBy(_ field: CGRect, _ frame: CGRect) -> Bool { field.insetBy(dx: -40, dy: -100).intersects(frame) }

    /// The small button on a picture, or at its edge, that takes it out again. Never one of the window's own.
    static func remover(of frame: CGRect, _ parts: [Part]) -> Part? {
        let around = frame.insetBy(dx: -14, dy: -14), corner = CGPoint(x: frame.maxX, y: frame.minY)
        let others = parts.filter { $0.isPicture && $0.frame != frame && min($0.frame.width, $0.frame.height) >= least && !$0.frame.contains(frame) && !frame.contains($0.frame) }
        let good = parts.filter { part in
            let middle = CGPoint(x: part.frame.midX, y: part.frame.midY)
            return part.role == "AXButton" && part.kind != "AXCloseButton" && part.frame.width > 0 && max(part.frame.width, part.frame.height) <= 64
                && around.contains(middle) && takesOut(part.name) && (frame.contains(middle) || !others.contains { $0.frame.contains(middle) })
        }
        func far(_ part: Part) -> CGFloat { hypot(part.frame.midX - corner.x, part.frame.midY - corner.y) }
        return good.min { far($0) < far($1) }
    }

    private static let words: Set<String> = ["remove", "delete", "discard", "dismiss", "close", "cancel", "clear", "x", "×", "✕", "✖",
        "entfernen", "löschen", "schließen", "supprimer", "retirer", "fermer", "eliminar", "quitar", "borrar", "cerrar", "remover", "excluir", "apagar", "fechar",
        "rimuovi", "elimina", "chiudi", "verwijderen", "sluiten", "usuń", "zamknij", "kaldır", "sil", "kapat", "удалить", "убрать", "закрыть", "hapus", "tutup",
        "हटाएं", "हटाएँ", "मिटाएं"]
    private static let pieces = ["删除", "移除", "刪除", "关闭", "關閉", "削除", "閉じる", "삭제", "제거", "닫기", "إزالة", "حذف", "إغلاق"]
    static func takesOut(_ name: String) -> Bool {
        let name = name.lowercased()
        return !words.isDisjoint(with: name.split { !$0.isLetter && !"×✕✖".contains($0) || $0.isWhitespace }.map(String.init)) || pieces.contains { name.contains($0) }
    }

    // --- taking it out

    /// What became of the old picture. `lost`: it isn't there any more. `moved`: this may be another chat by now, so nothing is touched.
    enum Old { case out, stays, lost, moved }

    /// Takes the picture out again, so that the new one doesn't come beside it. In a text it is picked: the paste replaces it.
    /// Whenever it isn't certain which picture is meant, nothing is taken out.
    static func takeOut(_ spot: Spot) -> Old {
        let app = AXUIElement.app(spot.pid)
        let now = chat(app)
        guard now == spot.chat || spot.at != nil && isEdited(now, spot.chat) else { return .moved }
        if let at = spot.at {
            guard let field = spot.field else { return .lost }
            if spot.isGuess { return .stays }
            if !spot.isSure {                                 // (a slow app may have put the new one in only later: then this is the one from before)
                let grown = count(field).flatMap { now in spot.count.map { now - $0 } } ?? 1
                if grown > 0, spot.isOpen || isPicture(field, in: at + 1 ..< at + 1 + min(grown, 8), spot.shape) { return .stays }
            }
            return select(field, at, spot.frame?.size) ? .out : .lost
        }
        guard let was = spot.frame else { return spot.field.map { frame($0) == nil } == true ? .moved : .stays }     // (it was never found, so it can't be exchanged)
        var parts = read(app), picture = spot.picture
        // The same size, at the same place or a little beside it.
        func isThere(_ frame: CGRect) -> Bool {
            abs(frame.width - was.width) < 8 && abs(frame.height - was.height) < 8 && abs(frame.midX - was.midX) < was.width / 2 && abs(frame.midY - was.midY) < was.height / 2 + 40
        }
        let any = !fits(was, spot.shape)                       // (it was taken for the only one, not for its shape)
        let like = parts.filter { $0.isPicture && $0.frame.width >= least && (any || isThere($0.frame) || fits($0.frame, spot.shape)) && remover(of: $0.frame, parts) != nil }
        if frame(picture) == nil {                            // (many apps make their windows anew all the time, so it may be another element by now)
            guard like.count < 2 else { return .stays }
            guard let one = like.first, isThere(one.frame) else { return .lost }
            guard label(one, parts).isLike(spot.label) else { return .stays }
            picture = one.element
        } else if !spot.isSure && like.count > 1 { return .stays
        } else if let picture, let here = frame(picture), !label(Part(element: picture, frame: here), parts).isLike(spot.label) { return .moved }
        guard let here = frame(picture) else { return .lost }
        var button = remover(of: here, parts)
        if button == nil {                                    // some show it only under the pointer
            hover(here) { parts = read(app); button = remover(of: frame(picture) ?? here, parts) }
        }
        return button?.element?.press() == true && gone(picture) ? .out : .stays
    }

    static func label(_ picture: Part, _ parts: [Part]) -> Label { label(picture.element, remover(of: picture.frame, parts)?.element) }
    static func label(_ picture: AXUIElement?, _ button: AXUIElement?) -> Label { Label(picture: picture?.text(kAXDescriptionAttribute) ?? "", button: button.map(name) ?? "") }

    /// The window's title without what only says how much is new: "(3) Alex | Acme - 2 new items" is still "Alex | Acme". All the rest counts, as some apps
    /// have their own name first, and "2025 plan" isn't "2026 plan". If it changes for another reason, the sketch is only copied.
    static func chat(_ title: String) -> String {
        let plain = title.replacingOccurrences(of: "^[\\s*•●!]*([(\\[][0-9]{1,3}\\+?[)\\]])?[\\s*•●!]*", with: "", options: .regularExpression)
        let one = "(?:(?!\\s[-|—–•·]\\s).)"                     // (no further than the next part of the title)
        let count = "\\s[-|—–•·]\\s+[0-9]{1,3}\\+?\\s+(?![-|—–•·]\\s)(?:\(one)*?\\s)?(?:\(unread))(?![\\p{L}])\(one)*?(?=\\s[-|—–•·]\\s|$)"
        return plain.replacingOccurrences(of: count, with: "", options: [.regularExpression, .caseInsensitive])
            .trimmingCharacters(in: .whitespaces)
    }
    /// macOS writes "Plan" and "Plan — Edited" over the same text.
    static func isEdited(_ one: String, _ two: String) -> Bool {
        let (short, long) = one.count < two.count ? (one, two) : (two, one)
        return !short.isEmpty && long.hasPrefix(short + " — ") && edited.contains(String(long.dropFirst(short.count + 3)))
    }
    /// As macOS says it.
    private static let edited: Set<String> = ["Edited", "Bearbeitet", "Bewerkt", "Diedit", "Düzenlendi", "Editado", "Editat", "Edytowany", "Modificado", "Modificato",
        "Modifié", "Muokattu", "Redigerad", "Redigeret", "Redigert", "Szerkesztve", "Upraveno", "Upravené", "Urejeno", "Uređeno", "Đã sửa", "Έχει υποστεί επεξεργασία",
        "Відредаговано", "Изменено", "נערך", "تم التعديل", "संपादित", "แก้ไขอยู่", "已編輯", "已编辑", "編集済み", "편집됨"]
    private static let unread = "new|unread|notifications?|neue?|ungelesene?|nouveaux?|nouvelles?|non lus?|nuev[oa]s?|no leídos?|nov[oa]s?|não lid[oa]s?|nuov[iaoe]|non lett[io]|nieuwe?|ongelezen|yeni|okunmamış|новых|новые|непрочитанных"
    static func chat(_ app: AXUIElement) -> String { chat(window(app)?.text(kAXTitleAttribute) ?? "") }

    static func frame(_ element: AXUIElement?) -> CGRect? { element?.frame.flatMap { $0.width >= 1 && $0.height >= 1 ? $0 : nil } }

    private static func gone(_ picture: AXUIElement?) -> Bool {
        for _ in 0..<20 {
            Thread.sleep(forTimeInterval: 0.06)
            if frame(picture) == nil { return true }
        }
        return false
    }

    /// The pointer rests on it for a moment, and goes back.
    private static func hover(_ frame: CGRect, _ then: () -> Void) {
        guard !Studio.unseen, let was = CGEvent(source: nil)?.location else { return }
        func move(_ to: CGPoint) { CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: to, mouseButton: .left)?.post(tap: .cghidEventTap) }
        move(CGPoint(x: frame.midX, y: frame.midY))
        Thread.sleep(forTimeInterval: 0.25)
        then()
        move(was)
    }

    // --- a picture in a text, as in a mail or a note: there it is one character

    /// The picture just before the cursor, if it has this shape. Only this one character is looked at.
    static func inText(_ field: AXUIElement?, shape: CGFloat?) -> (at: Int, frame: CGRect)? {
        guard let field, shape != nil, let range = field.get(kAXSelectedTextRangeAttribute), CFGetTypeID(range) == AXValueGetTypeID() else { return nil }
        var now = CFRange()
        guard AXValueGetValue(range as! AXValue, .cfRange, &now), now.length == 0, now.location > 0, let frame = frame(field, now.location - 1) else { return nil }
        return fits(frame, shape) ? (now.location - 1, frame) : nil
    }
    /// Where the picture at a place in a text is. nil: there is none.
    static func frame(_ field: AXUIElement, _ at: Int) -> CGRect? {
        guard ask(field, kAXStringForRangeParameterizedAttribute, at) as? String == "\u{FFFC}", let value = ask(field, kAXBoundsForRangeParameterizedAttribute, at),
              CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
        var frame = CGRect.zero
        return AXValueGetValue(value as! AXValue, .cgRect, &frame) && min(frame.width, frame.height) >= least ? frame : nil
    }
    private static func ask(_ field: AXUIElement, _ what: String, _ at: Int) -> CFTypeRef? {
        var range = CFRange(location: at, length: 1), value: CFTypeRef?
        guard let one = AXValueCreate(.cfRange, &range) else { return nil }
        return AXUIElementCopyParameterizedAttributeValue(field, what as CFString, one, &value) == .success ? value : nil
    }
    private static func isPicture(_ field: AXUIElement, in places: Range<Int>, _ shape: CGFloat?) -> Bool { places.contains { fits(frame(field, $0), shape) } }
    /// Only words were written since then, right after the picture at `at`.
    static func isWriting(_ field: AXUIElement, after at: Int, grown: Int, shape: CGFloat?) -> Bool {
        var now = CFRange()
        guard grown > 0, grown <= 40, let range = field.get(kAXSelectedTextRangeAttribute), CFGetTypeID(range) == AXValueGetTypeID(), AXValueGetValue(range as! AXValue, .cfRange, &now) else { return false }
        return now.length == 0 && now.location == at + 1 + grown && !isPicture(field, in: at + 1 ..< now.location, shape)
    }
    static func count(_ field: AXUIElement?) -> Int? { field?.get(kAXNumberOfCharactersAttribute) as? Int }
    /// What is pasted next takes its place.
    private static func select(_ field: AXUIElement, _ at: Int, _ size: CGSize?) -> Bool {
        var range = CFRange(location: at, length: 1), now = CFRange()
        guard let there = frame(field, at)?.size, let size, abs(there.width - size.width) < 3, abs(there.height - size.height) < 3, let one = AXValueCreate(.cfRange, &range) else { return false }
        field.set(kAXFocusedAttribute, kCFBooleanTrue)
        guard field.set(kAXSelectedTextRangeAttribute, one), let value = field.get(kAXSelectedTextRangeAttribute), CFGetTypeID(value) == AXValueGetTypeID() else { return false }
        return AXValueGetValue(value as! AXValue, .cfRange, &now) && now.location == at && now.length == 1
    }

    /// The keyboard goes back to the field it was in, if the app has lost it.
    static func focus(_ spot: Spot) {
        if !isField(AXUIElement.app(spot.pid).element(kAXFocusedUIElementAttribute)) { spot.field?.set(kAXFocusedAttribute, kCFBooleanTrue) }
    }
    /// The field with the keyboard. Some apps open a new one for the words under a picture.
    static func field(_ app: AXUIElement, _ was: AXUIElement?) -> AXUIElement? {
        let now = app.element(kAXFocusedUIElementAttribute)
        return isField(now) || frame(was) == nil ? now : was
    }
    private static func isField(_ element: AXUIElement?) -> Bool { ["AXTextArea", "AXTextField", "AXComboBox"].contains(element?.text(kAXRoleAttribute) ?? "") }

    /// Apps made with Electron only say what is in their windows when they are asked to, which costs them something. So it is turned off again, but only when this
    /// program ends: until then the picture that was found must stay the same one. -> it wasn't on before
    static func ask(_ pid: pid_t) -> Bool {
        let app = AXUIElement.app(pid)
        guard !app.flag("AXManualAccessibility"), app.set("AXManualAccessibility", kCFBooleanTrue) else { return false }
        lock.withLock { _ = asked.insert(pid) }
        return true
    }
    static func leave() {
        lock.withLock {
            for pid in asked { AXUIElement.app(pid).set("AXManualAccessibility", kCFBooleanFalse) }
            asked = []
        }
    }
    private static let lock = NSLock()
    nonisolated(unsafe) private static var asked: Set<pid_t> = []

    /// The app whose window is on top at a point (from the top left of the main display). Floating panels, such as the button itself, don't count.
    static func top(at point: CGPoint) -> pid_t? {
        let all = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        for window in all where window[kCGWindowLayer as String] as? Int == 0 && window[kCGWindowAlpha as String] as? Double ?? 1 > 0.05 {
            guard let raw = window[kCGWindowBounds as String] as? NSDictionary, let frame = CGRect(dictionaryRepresentation: raw), frame.contains(point) else { continue }
            return (window[kCGWindowOwnerPID as String] as? Int).map(pid_t.init)
        }
        return nil
    }
}

/// The window in which an app lets the user choose a file. macOS makes it, so it is the same in every app.
struct Chooser: @unchecked Sendable {
    let panel: AXUIElement

    static func open(in pid: pid_t) -> Chooser? {
        let app = AXUIElement.app(pid)
        guard let window = Near.window(app) else { return nil }
        for one in [window] + window.list(kAXChildrenAttribute).filter({ $0.text(kAXRoleAttribute) == "AXSheet" }) where isOne(one) { return Chooser(panel: one) }
        return nil
    }
    private static func isOne(_ element: AXUIElement) -> Bool { element.text(kAXIdentifierAttribute) == "open-panel" }
    var frame: CGRect? { Chooser.isOne(panel) ? Near.frame(panel) : nil }

    /// Its lists: rows, icons, or columns.
    private func lists() -> [(list: AXUIElement, picks: String)] {
        var line = [(panel, 0)], out: [(AXUIElement, String)] = [], n = 0
        while n < line.count, n < 600 {
            let (here, deep) = line[n]
            n += 1
            switch here.text(kAXRoleAttribute) {
            case "AXOutline", "AXTable": out.append((here, kAXSelectedRowsAttribute))
            case "AXList", "AXCollection", "AXGrid":
                out.append((here, kAXSelectedChildrenAttribute))
                let inside = here.list(kAXChildrenAttribute)   // (icons in groups are lists in a list)
                if deep < 12, inside.prefix(3).contains(where: { $0.text(kAXRoleAttribute) == "AXList" }) { line += inside.map { ($0, deep + 1) } }
            case "AXToolbar", "AXMenu", "AXPopUpButton", "AXButton", "AXScrollBar", "AXStaticText", "AXImage": break
            default: if deep < 12 { line += here.list(kAXChildrenAttribute).map { ($0, deep + 1) } }
            }
        }
        return out
    }
    private static func file(_ item: AXUIElement) -> URL? {
        var line = [item], n = 0
        while n < line.count, n < 40 {
            let here = line[n]
            n += 1
            if let url = here.get(kAXURLAttribute) as? NSURL { return url.filePathURL ?? url as URL }
            line += here.list(kAXChildrenAttribute)
        }
        return nil
    }
    private static func path(_ file: URL) -> String { file.resolvingSymlinksInPath().path }

    /// The files that are picked in it. With columns, those of the last one that has any.
    func picked() -> [URL] { lists().map { $0.list.list($0.picks).compactMap(Chooser.file) }.last { !$0.isEmpty } ?? [] }

    /// Picks another file, which must be in a list that is open. -> it is picked now
    func pick(_ file: URL, within seconds: Double = 5) -> Bool {
        let end = Date().addingTimeInterval(seconds), path = Chooser.path(file), folder = Chooser.path(file.deletingLastPathComponent())
        repeat {
            for (list, picks) in lists().reversed() {
                let items = list.list(picks == kAXSelectedRowsAttribute ? kAXRowsAttribute : kAXChildrenAttribute)
                // (another folder's column may have hundreds)
                if list.text(kAXRoleAttribute) == "AXList", let first = items.lazy.compactMap(Chooser.file).first, Chooser.path(first.deletingLastPathComponent()) != folder { continue }
                guard let item = items.first(where: { Chooser.file($0).map(Chooser.path) == path }) else { continue }
                list.set(picks, [item] as CFArray)
                for _ in 0..<10 {
                    if picked().map(Chooser.path) == [path] { return true }
                    Thread.sleep(forTimeInterval: 0.05)
                }
            }
            Thread.sleep(forTimeInterval: 0.2)
        } while Date() < end && frame != nil
        return false
    }
}
