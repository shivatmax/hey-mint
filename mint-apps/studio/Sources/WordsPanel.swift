// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Everything that was said, as text. Click a word to go there. Pick some and press Delete: they are cut out of the video.

import AppKit
import SwiftUI

struct WordsPanel: View {
    @ObservedObject var editor: Editor
    @StateObject private var tongues = Tongues()

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !Hearing.can {
                Part(title: "Captions need macOS 26", note: "The part of macOS that writes down what is said, on your Mac, is new there.") { EmptyView() }.padding(16)
            } else if editor.project.words.values.allSatisfy(\.isEmpty) {
                Part(title: "Captions", note: "It listens on your Mac; nothing is sent anywhere. Then you can also cut the video by its words.") {
                    language
                    Button { editor.hear(tongues.picked) } label: { Label("Make captions", systemImage: "captions.bubble") }.buttonStyle(Soften(kind: .main, wide: true)).disabled(editor.isBusy)
                }
                .padding(16)
            } else { made }
            Spacer(minLength: 0)
        }
        .onAppear { tongues.load() }
    }

    private var language: some View {
        HStack {
            Text("Language").font(.system(size: 12)).foregroundColor(Ink.text)
            Spacer()
            Picker("", selection: Binding(get: { tongues.picked }, set: { tongues.picked = $0 })) { ForEach(tongues.all, id: \.0) { Text($0.1).tag($0.0) } }.labelsHidden().controlSize(.small).frame(maxWidth: 190).accessibilityLabel("Language")
        }
    }

    private var made: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 12) {
                Flip(title: "Show captions", on: editor.binding(\.lines.show, ""))
                if editor.project.lines.show {
                    Choose(options: [("card", "Card"), ("bold", "Bold"), ("plain", "Plain")], value: editor.binding(\.lines.style, ""))
                    Slide(title: "Size", value: editor.binding(\.lines.size, "lines-size"), range: 0.5...2.2, usual: 1)
                    HStack {
                        Flip(title: "Light up each word", on: editor.binding(\.lines.lit, ""))
                        Flip(title: "CAPITALS", on: editor.binding(\.lines.upper, ""))
                    }
                    if editor.project.lines.lit { Dots(value: editor.binding(\.lines.color, "lines-color")) }
                }
                HStack(spacing: 8) {
                    Button("Cut every “um”") { editor.cutFillers() }.buttonStyle(Soften(wide: true, small: true))
                    Menu { ForEach(tongues.all, id: \.0) { tongue in Button(tongue.1) { tongues.picked = tongue.0; editor.hear(tongue.0, show: false) } } } label: { Text("Listen again") }.menuStyle(.borderlessButton).controlSize(.small).frame(width: 108)
                }
            }
            .padding(16)
            Rectangle().fill(Ink.line).frame(height: 1)
            Text("Pick words and press ⌫ to cut them out. Double-click one to correct it.").font(.system(size: 10.5)).foregroundColor(Ink.soft).padding(.horizontal, 16).padding(.vertical, 8)
            Script(editor: editor).frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}

@MainActor
final class Tongues: ObservableObject {
    @Published var all: [(String, String)] = []
    @Published var picked = "en_US"
    private var asked = false
    func load() {
        guard !asked else { return }
        asked = true
        Task { let (known, usual) = (await Hearing.languages(), await Hearing.usual()); (all, picked) = (known, usual) }
    }
}

/// The text itself.
struct Script: NSViewRepresentable {
    @ObservedObject var editor: Editor

    func makeCoordinator() -> Keeper { Keeper(editor) }
    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSScrollView(), text = ScriptText(frame: NSRect(x: 0, y: 0, width: 260, height: 100))
        text.keeper = context.coordinator
        text.isEditable = false
        text.isSelectable = true
        text.drawsBackground = false
        text.isVerticallyResizable = true
        text.autoresizingMask = .width
        text.textContainer?.widthTracksTextView = true
        text.textContainerInset = NSSize(width: 12, height: 6)
        text.selectedTextAttributes = [.backgroundColor: Look.mint.withAlphaComponent(0.32)]
        text.delegate = context.coordinator
        text.setAccessibilityLabel("What was said")
        scroll.documentView = text
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        context.coordinator.text = text
        context.coordinator.draw()
        return scroll
    }
    func updateNSView(_ view: NSScrollView, context: Context) { context.coordinator.draw() }

    @MainActor
    final class Keeper: NSObject, NSTextViewDelegate {
        let editor: Editor
        weak var text: ScriptText?
        private(set) var spots: [(range: NSRange, source: String, n: Int, word: Word)] = []
        private var drawn = "", listening: Any?, lit = -1

        init(_ editor: Editor) {
            self.editor = editor
            super.init()
            listening = editor.head.objectWillChange.sink { [weak self] _ in DispatchQueue.main.async { MainActor.assumeIsolated { self?.follow() } } }
        }

        func draw() {
            let project = editor.project, key = "\(project.words.hashOf)|\(project.clips.map { "\($0.from),\($0.to),\($0.source)" })"
            guard key != drawn, let text else { return }
            drawn = key
            lit = -1
            spots = []
            let out = NSMutableAttributedString(), lines = NSMutableParagraphStyle()
            lines.lineSpacing = 5
            lines.paragraphSpacing = 7
            let plain: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 13), .foregroundColor: NSColor.white.withAlphaComponent(0.92), .paragraphStyle: lines]
            var gone = plain
            gone[.foregroundColor] = NSColor.white.withAlphaComponent(0.28)
            gone[.strikethroughStyle] = NSUnderlineStyle.single.rawValue
            var seen = Set<String>(), was = 0.0
            for clip in project.clips where seen.insert(clip.source).inserted {
                was = 0
                for (n, word) in (project.words[clip.source] ?? []).enumerated() {
                    if out.length > 0 { out.append(NSAttributedString(string: word.from - was > 1.2 ? "\n" : " ", attributes: plain)) }
                    was = word.to
                    let isThere = project.time(of: (word.from + word.to) / 2, in: clip.source) != nil
                    spots.append((NSRange(location: out.length, length: (word.text as NSString).length), clip.source, n, word))
                    out.append(NSAttributedString(string: word.text, attributes: isThere ? plain : gone))
                }
            }
            text.textStorage?.setAttributedString(out)
            follow()
        }

        func word(at place: Int) -> Int? {
            var low = 0, high = spots.count
            while low < high { let mid = (low + high) / 2; if spots[mid].range.location <= place { low = mid + 1 } else { high = mid } }
            return low > 0 && place <= NSMaxRange(spots[low - 1].range) ? low - 1 : nil
        }

        /// The word that is being said is green.
        private func follow() {
            guard let text, let now = editor.now else { return }
            let n = spots.firstIndex { $0.source == now.source && now.time >= $0.word.from && now.time < $0.word.to } ?? -1
            guard n != lit, let store = text.textStorage else { return }
            if spots.indices.contains(lit) { store.addAttribute(.foregroundColor, value: NSColor.white.withAlphaComponent(0.92), range: spots[lit].range) }
            lit = n
            if spots.indices.contains(n) {
                store.addAttribute(.foregroundColor, value: Look.mint, range: spots[n].range)
                if editor.plays { text.scrollRangeToVisible(spots[n].range) }
            }
        }

        func clicked(_ place: Int) {
            guard let n = word(at: place), let at = editor.project.time(of: spots[n].word.from + 0.01, in: spots[n].source) else { return }
            editor.pause()
            editor.go(at)
        }

        /// The picked words go, from the first one's beginning to the next one's.
        func cut(_ range: NSRange) {
            let picked = spots.indices.filter { NSIntersectionRange(spots[$0].range, range).length > 0 }
            guard picked.contains(where: { editor.project.time(of: (spots[$0].word.from + spots[$0].word.to) / 2, in: spots[$0].source) != nil }) else { return editor.say(picked.isEmpty ? "Pick some words first" : "This is cut out already") }
            guard let first = picked.first, let last = picked.last else { return }
            var moments: [String: [Stretch]] = [:], from = first
            for n in first...last where n == last || spots[n + 1].source != spots[n].source {
                let next = n + 1 < spots.count && spots[n + 1].source == spots[n].source ? spots[n + 1].word.from : spots[n].word.to + 0.15
                moments[spots[n].source, default: []].append(spots[from].word.from...max(spots[from].word.from, min(next, spots[n].word.to + 0.4)))
                from = n + 1
            }
            let before = editor.project.long
            editor.change("") { project in for (id, parts) in moments { project.cut(parts, in: id) } }
            if editor.project.long == before { editor.say("This is all there is: something has to stay") }
        }

        func correct(_ n: Int, in view: NSView, at box: NSRect) {
            let spot = spots[n], ask = NSPopover(), field = NSTextField(string: spot.word.text), room = NSView(frame: NSRect(x: 0, y: 0, width: 220, height: 44))
            field.frame = NSRect(x: 10, y: 10, width: 200, height: 24)
            field.setAccessibilityLabel("The right word")
            room.addSubview(field)
            let hold = NSViewController()
            hold.view = room
            ask.contentViewController = hold
            ask.behavior = .transient
            let end = Ending { [weak self, weak ask] in
                let new = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
                if !new.isEmpty, new != spot.word.text { self?.editor.change("") { project in if project.words[spot.source]?.indices.contains(spot.n) == true { project.words[spot.source]?[spot.n].text = new } } }
                ask?.close()
            }
            field.target = end
            field.cell?.sendsActionOnEndEditing = false              // (Esc, or a click elsewhere, changes nothing)
            field.action = #selector(Ending.go)
            objc_setAssociatedObject(field, "end", end, .OBJC_ASSOCIATION_RETAIN)
            ask.show(relativeTo: box, of: view, preferredEdge: .maxY)
            field.window?.makeFirstResponder(field)
        }
    }

    final class Ending: NSObject {
        private let job: () -> Void
        init(_ job: @escaping () -> Void) { self.job = job }
        @objc func go() { job() }
    }
}

private extension Dictionary where Key == String, Value == [Word] {
    var hashOf: Int { var h = Hasher(); for key in keys.sorted() { h.combine(key); for word in self[key]! { h.combine(word.text); h.combine(word.from) } }; return h.finalize() }
}

@MainActor
final class ScriptText: NSTextView {
    weak var keeper: Script.Keeper?
    override func mouseDown(with event: NSEvent) {
        super.mouseDown(with: event)                    // (it comes back when the button is up)
        let place = characterIndexForInsertion(at: convert(event.locationInWindow, from: nil))
        if event.clickCount == 2, let n = keeper?.word(at: place), let keeper {
            keeper.correct(n, in: self, at: firstRect(keeper.spots[n].range))
        } else if selectedRange().length == 0 { keeper?.clicked(place) }
    }
    private func firstRect(_ range: NSRange) -> NSRect {
        guard let layoutManager, let textContainer else { return bounds }
        return layoutManager.boundingRect(forGlyphRange: layoutManager.glyphRange(forCharacterRange: range, actualCharacterRange: nil), in: textContainer).offsetBy(dx: textContainerOrigin.x, dy: textContainerOrigin.y)
    }
    override func keyDown(with event: NSEvent) {
        if [51, 117].contains(event.keyCode), selectedRange().length > 0 { keeper?.cut(selectedRange()); return }
        if event.keyCode == 49 { keeper?.editor.toggle(); return }
        super.keyDown(with: event)
    }
}
