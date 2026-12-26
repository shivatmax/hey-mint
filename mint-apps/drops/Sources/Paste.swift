// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Puts things back on the clipboard, and presses ⌘V.

import AppKit
import Carbon.HIToolbox

enum Paste {
    /// What is pasted at once.
    enum Step: Equatable {
        case thing(Int)                     // as it was copied: its place in the list
        case text(String)                   // several texts, one below the other
        case files([String])

        /// How long the app in front gets to take it in, before the next.
        func pause(_ things: [Thing]) -> Double {
            if case .thing(let n) = self, things[n].kind == .picture { return 0.6 }
            return 0.3
        }
    }

    /// In the user's order: words that follow each other are one paste, and so are files. Pictures go one by one.
    static func steps(_ things: [Thing]) -> [Step] {
        var steps: [Step] = [], n = 0
        while n < things.count {
            var end = n + 1
            while end < things.count, things[n].isText && things[end].isText || things[n].kind == .files && things[end].kind == .files { end += 1 }
            let run = things[n..<end]
            if things[n].kind == .files { steps.append(.files(run.flatMap(\.files))) }
            else if run.count > 1 { steps.append(.text(run.map { $0.text.trimmingCharacters(in: .newlines) }.joined(separator: "\n"))) }
            else { steps.append(.thing(n)) }
            n = end
        }
        return steps
    }

    /// False: it is gone (a file that was moved or deleted).
    @MainActor static func put(_ step: Step, _ things: [Thing], on board: NSPasteboard) -> Bool {
        switch step {
        case .text(let text):
            board.clearContents()
            return board.setString(text, forType: .string)
        case .files(let files):
            let there = files.filter { FileManager.default.fileExists(atPath: $0) }.map { URL(fileURLWithPath: $0) as NSURL }
            guard !there.isEmpty else { return false }
            board.clearContents()
            return board.writeObjects(there)
        case .thing(let n):
            guard let made = items(things[n]), !made.isEmpty else { return false }
            board.clearContents()
            return board.writeObjects(made)
        }
    }

    private static func items(_ thing: Thing) -> [NSPasteboardItem]? {
        var items = thing.items
        if thing.shot != nil {
            guard let path = thing.files.first, let png = Picture.png(path) else { return nil }
            items = [[("public.png", png)]]
        }
        return items.map { kinds in
            let item = NSPasteboardItem()
            for (kind, data) in kinds { item.setData(data, forType: .init(kind)) }
            if thing.kind == .picture, !kinds.contains(where: { $0.0 == "public.tiff" }) { item.setDataProvider(Older.one, forTypes: [.tiff]) }
            return item
        }
    }

    /// All of it at once, for a paste by the user: how much of it an app takes is up to the app.
    @MainActor static func putAll(_ things: [Thing], on board: NSPasteboard) -> Bool {
        let steps = steps(things)
        if steps.count == 1 { return put(steps[0], things, on: board) }
        var all: [NSPasteboardWriting] = []
        for step in steps {
            switch step {
            case .text(let text): all.append(text as NSString)
            case .files(let files): all += files.filter { FileManager.default.fileExists(atPath: $0) }.map { URL(fileURLWithPath: $0) as NSURL }
            case .thing(let n): all += items(things[n]) ?? []
            }
        }
        guard !all.isEmpty else { return false }
        board.clearContents()
        return board.writeObjects(all)
    }

    /// Some apps only take a TIFF: made when one asks.
    private final class Older: NSObject, NSPasteboardItemDataProvider {
        static let one = Older()
        func pasteboard(_ board: NSPasteboard?, item: NSPasteboardItem, provideDataForType kind: NSPasteboard.PasteboardType) {
            for name in Board.pictures.dropLast() {
                guard let data = item.data(forType: .init(name)) else { continue }
                if let tiff = NSBitmapImageRep(data: data)?.tiffRepresentation(using: .lzw, factor: 0) { item.setData(tiff, forType: kind) }
                return
            }
        }
    }

    static func press() {
        for down in [true, false] {
            let event = CGEvent(keyboardEventSource: nil, virtualKey: vKey(), keyDown: down)
            event?.flags = .maskCommand                     // (whatever else is held)
            event?.post(tap: .cghidEventTap)
        }
    }

    /// The key that is V with ⌘ held, on this keyboard layout.
    static func vKey() -> CGKeyCode {
        guard let source = TISCopyCurrentKeyboardLayoutInputSource()?.takeRetainedValue(), let found = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData)
        else { return 9 }
        let layout = Unmanaged<CFData>.fromOpaque(found).takeUnretainedValue() as Data
        return layout.withUnsafeBytes { bytes in
            guard let table = bytes.bindMemory(to: UCKeyboardLayout.self).baseAddress else { return 9 }
            func types(_ key: UInt16) -> String {
                var dead: UInt32 = 0, count = 0, letters = [UniChar](repeating: 0, count: 4)
                UCKeyTranslate(table, key, UInt16(kUCKeyActionDown), UInt32(cmdKey >> 8), UInt32(LMGetKbdType()), OptionBits(kUCKeyTranslateNoDeadKeysMask), &dead, 4, &count, &letters)
                return String(utf16CodeUnits: letters, count: count).lowercased()
            }
            return types(9) == "v" ? 9 : (0..<50).first { types($0) == "v" } ?? 9
        }
    }
}
