// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Another app, for the checks: a chat with a picture in the field, a text with a pasted picture, and a window that chooses a file.
// It is a program of its own, as the real ones are. Its windows are there for other programs, but nobody can see or click them.

import AppKit

@MainActor
final class StandIn: NSObject {
    nonisolated static let flag = "--stand-in"
    private let window = NSWindow(contentRect: NSRect(x: 200, y: 200, width: 700, height: 500), styleMask: [.titled, .closable], backing: .buffered, defer: false)
    private let field = NSTextView(frame: NSRect(x: 20, y: 20, width: 600, height: 60)), history = NSImageView(frame: NSRect(x: 20, y: 330, width: 210, height: 140))
    private var pictures: [String: (NSImageView, NSButton)] = [:], panel: NSOpenPanel?, keeps = false

    nonisolated static func run() -> Never {
        MainActor.assumeIsolated {
            let app = NSApplication.shared, me = StandIn()
            app.setActivationPolicy(.accessory)
            me.open()
            Thread.detachNewThread {
                while let line = readLine() {
                    let words = line.components(separatedBy: "|")
                    DispatchQueue.main.async { MainActor.assumeIsolated { me.heard(words) } }
                }
                exit(0)
            }
            app.run()
        }
        exit(0)
    }
    private func hide(_ window: NSWindow) {
        (window.alphaValue, window.ignoresMouseEvents, window.hasShadow) = (0, true, false)
        window.orderBack(nil)
    }
    private func open() {
        field.isRichText = true
        field.importsGraphics = true
        history.image = image(300, 200)                       // (a picture from before, with the same shape)
        for view in [field, history] as [NSView] { window.contentView?.addSubview(view) }
        history.setAccessibilityElement(true)
        window.title = "Chat | Alex | Acme"
        hide(window)
        window.makeFirstResponder(field)
        print("open")
        fflush(stdout)
    }
    private func image(_ wide: CGFloat, _ high: CGFloat) -> NSImage {
        NSImage(size: NSSize(width: wide, height: high), flipped: false) { area in NSColor.systemTeal.setFill(); area.fill(); return true }
    }

    private func heard(_ words: [String]) {
        switch words[0] {
        case "attach", "attach-stuck":                         // as a chat does it: small ones over the field, each with a button to take it out
            keeps = words[0] == "attach-stuck"
            let name = words.count > 1 ? words[1] : "a", x: CGFloat = name == "a" ? 20 : 300
            let picture = NSImageView(frame: NSRect(x: x, y: 100, width: 240, height: 160)), remove = NSButton(title: "", target: self, action: #selector(out))
            picture.image = image(300, 200)
            remove.frame = NSRect(x: x + 216, y: 236, width: 20, height: 20)
            remove.identifier = .init(name)
            remove.setAccessibilityLabel("Remove file")
            window.contentView?.addSubview(picture)
            window.contentView?.addSubview(remove)
            pictures[name] = (picture, remove)
        case "out": keeps = false; pictures.filter { words.count < 2 || $0.key == words[1] }.map(\.value.1).forEach(out)
        case "title": window.title = words.dropFirst().joined(separator: "|")
        case "call": pictures[words[1]]?.0.setAccessibilityLabel(words[2])         // (the same element, another picture)
        case "no-field": field.removeFromSuperview()
        case "field": window.contentView?.addSubview(field); window.makeFirstResponder(field)
        case "there": print("there " + pictures.keys.sorted().joined()); fflush(stdout)
        case "paste", "type":                                          // as a text editor does it
            if words[0] == "type" { return field.insertText(words[1], replacementRange: field.selectedRange()) }
            let held = NSTextAttachment()
            held.image = words.count > 1 ? image(150, 100) : image(90, 60)
            field.insertText(NSAttributedString(attachment: held), replacementRange: field.selectedRange())
        case "go": field.setSelectedRange(NSRange(location: Int(words[1])!, length: 0))
        case "busy": Thread.sleep(forTimeInterval: Double(words[1])!)              // (it answers nobody)
        case "empty": field.string = ""
        case "text": print("text \(field.string.replacingOccurrences(of: "\u{FFFC}", with: "*"))"); fflush(stdout)
        case "choose":
            let panel = NSOpenPanel()
            panel.directoryURL = URL(fileURLWithPath: words[1], isDirectory: true)
            panel.begin { _ in }
            hide(panel)
            self.panel = panel
        case "chosen": print("chosen \(panel?.urls.map(\.lastPathComponent).joined(separator: ",") ?? "")"); fflush(stdout)
        case "close": panel?.cancel(nil); panel = nil
        default: break
        }
    }
    @objc private func out(_ button: NSButton) {
        guard !keeps, let name = button.identifier?.rawValue, let (picture, remove) = pictures.removeValue(forKey: name) else { return }
        picture.removeFromSuperview()
        remove.removeFromSuperview()
    }
}
