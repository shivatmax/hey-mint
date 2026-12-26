// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Notices when a picture goes into another app: ⌘V with a picture copied, a picture file that is dropped, or a window that chooses a file.
//
// macOS tells it of every key and click. It looks at nothing but whether the key is ⌘V, and keeps nothing.

import AppKit
import ApplicationServices

@MainActor
final class Watch {
    /// A picture was pasted in this app; a file was dropped on it there; it may be asking for a file.
    var onPaste: ((pid_t) -> Void)?, onDrop: ((pid_t, URL, CGPoint) -> Void)?, onChooser: ((pid_t) -> Void)?
    /// What was made here isn't offered again: the clipboard with this number.
    var made = -1
    private var monitor: Any?, couldSee = false, without: Set<String> = [], dragged = NSPasteboard(name: .drag).changeCount, asks = 0
    private static let line = DispatchQueue(label: "chooser", qos: .utility)

    /// Where an "Edit" button makes no sense: Finder, and apps that are for editing pictures or for writing commands.
    static func isOut(_ bundle: String, _ also: Set<String>) -> Bool {
        let whole: Set<String> = ["com.apple.finder", "com.apple.dock", "com.apple.Preview", "com.apple.Photos", "com.apple.dt.Xcode", "com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty",
                                  "dev.warp.Warp-Stable", "net.kovidgoyal.kitty", "org.alacritty", "com.figma.Desktop", "com.bohemiancoding.sketch3", "com.apple.iMovieApp", "com.apple.FinalCut", "org.gimp.gimp", "org.inkscape.Inkscape"]
        return whole.contains(bundle) || also.contains(bundle) || ["io.github.shivatmax.heymint", "com.adobe.", "com.pixelmatorteam.", "com.seriflabs."].contains { bundle.hasPrefix($0) }
    }

    func set(_ on: Bool, without: Set<String>) {
        self.without = without
        guard on != (monitor != nil) else { return }
        if let monitor { NSEvent.removeMonitor(monitor); self.monitor = nil; return }
        dragged = NSPasteboard(name: .drag).changeCount
        couldSee = AXIsProcessTrusted()
        monitor = NSEvent.addGlobalMonitorForEvents(matching: [.keyDown, .leftMouseUp]) { [weak self] event in MainActor.assumeIsolated { self?.saw(event) } }
    }

    private func saw(_ event: NSEvent) {
        if event.type == .leftMouseUp {
            // (macOS tells of clicks at once, but of keys only to who asks after the user allowed it)
            if !couldSee, AXIsProcessTrusted() { set(false, without: without); set(true, without: without) }
            drop()
            return chooser()
        }
        let held = event.modifierFlags.intersection([.command, .shift, .option, .control])
        guard held.contains(.command), !event.isARepeat else { return }
        guard held == .command, event.keyCode == Studio.vKey() else { return chooser() }
        let board = NSPasteboard.general
        guard board.changeCount != made, Watch.isPicture(board), let app = NSWorkspace.shared.frontmostApplication, !Watch.isOut(app.bundleIdentifier ?? "", without) else { return }
        onPaste?(app.processIdentifier)
    }

    /// One picture or video is on the clipboard, and no words with it (tables and texts bring a picture of themselves).
    static func isPicture(_ board: NSPasteboard) -> Bool {
        let types = board.types ?? []
        if types.contains(where: { $0.rawValue == "org.nspasteboard.ConcealedType" }) { return false }
        if types.contains(.fileURL) { return file(board) != nil }
        return !types.contains(.string) && types.contains { Found.kinds.contains($0) }
    }
    static func file(_ board: NSPasteboard) -> URL? {
        let files = board.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        return files.count == 1 && Found.can(files[0]) ? files[0] : nil
    }

    private func drop() {
        let board = NSPasteboard(name: .drag)
        guard board.changeCount != dragged else { return }
        dragged = board.changeCount
        guard let file = Watch.file(board), let at = CGEvent(source: nil)?.location, let pid = Near.top(at: at) else { return }
        guard let app = NSRunningApplication(processIdentifier: pid), !Watch.isOut(app.bundleIdentifier ?? "", without) else { return }
        onDrop?(pid, file, at)
    }

    /// A click or a shortcut may have opened a window that chooses a file. One question to the app in front, a moment later.
    private func chooser() {
        guard onChooser != nil else { return }
        asks += 1
        let now = asks
        for wait in [0.4, 1.3] {
            DispatchQueue.main.asyncAfter(deadline: .now() + wait) { [weak self] in
                MainActor.assumeIsolated {
                    guard let self, self.asks == now, let app = NSWorkspace.shared.frontmostApplication, !Watch.isOut(app.bundleIdentifier ?? "", self.without) else { return }
                    let pid = app.processIdentifier
                    Watch.line.async { if Chooser.open(in: pid) != nil { DispatchQueue.main.async { MainActor.assumeIsolated { self.onChooser?(pid) } } } }
                }
            }
        }
    }
}
