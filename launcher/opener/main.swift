// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// MintOpener: the program in "Mint Studio.app" and its like, the icons Settings ▸ Mint apps ▸ "Show as a Mac app" puts in
// Applications (mint/tools/mac_apps.py makes them, each with a copy of this). It asks Mint Lite to open that Mint app, over
// Lite's socket, and ends. Mint isn't running: it starts Mint first. What opening means is Lite's to know (lite_apps.py ▸ open),
// so an icon made today still works with the Mint of next year.
//
// Info.plist ▸ MintApp: the id of the Mint app. Nothing else is read, and nothing is written.
//
// Build: xcrun swiftc -O launcher/opener/main.swift -o build/MintOpener

import AppKit

final class Opener: NSObject, NSApplicationDelegate {
    enum Answer { case nobody, silent, no, yes }

    static let mint = "io.github.shivatmax.heymint"
    /// Mint starts in a few seconds; the first time after an update it takes longer.
    static let patience: TimeInterval = 60
    /// Lite answers when the app was told, and gives one that is just starting some seconds.
    static let answerWait = 15

    private let ident = Bundle.main.object(forInfoDictionaryKey: "MintApp") as? String ?? ""
    private let name = Bundle.main.object(forInfoDictionaryKey: "CFBundleName") as? String ?? "This app"
    private let root = NSHomeDirectory() + "/Library/Application Support/Hey Mint"

    func applicationDidFinishLaunching(_ note: Notification) {
        NSApp.hide(nil)                  // the app that was in front stays there: Mint Drops pastes into it, Mint Shots shows it
        Thread.detachNewThread { [self] in work() }
    }

    private func work() {
        Thread.sleep(forTimeInterval: 0.12)
        let until = Date().addingTimeInterval(Self.patience)
        var started = false
        while Date() < until {
            switch ask() {
            case .yes: exit(0)
            case .no: end("Mint couldn't open \(name)", "Settings ▸ Mint apps in Hey Mint says more.")
            case .silent: end("Hey Mint doesn't answer", "Quit Hey Mint, open it again and try once more.")
            case .nobody: break
            }
            if !started {
                started = true
                guard start() else {
                    end("\(name) opens in Hey Mint", "Hey Mint isn't on this Mac any more. You can put this icon in the Trash.")
                }
            }
            Thread.sleep(forTimeInterval: 0.4)
        }
        end("Hey Mint didn't start", "Open Hey Mint yourself, then try once more.")
    }

    /// -> false: there is no Hey Mint on this Mac. One that runs already is only waited for (opening it again shows its Settings).
    private func start() -> Bool {
        guard NSRunningApplication.runningApplications(withBundleIdentifier: Self.mint).isEmpty else { return true }
        guard let app = NSWorkspace.shared.urlForApplication(withBundleIdentifier: Self.mint) else { return false }
        let how = NSWorkspace.OpenConfiguration()
        how.activates = false
        how.addsToRecentItems = false
        NSWorkspace.shared.openApplication(at: app, configuration: how)
        return true
    }

    /// Where Lite's socket is: as it says in lite.pid, else the usual place.
    private func door() -> String {
        if let data = FileManager.default.contents(atPath: root + "/lite.pid"),
           let row = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
           let path = row["sock"] as? String, !path.isEmpty { return path }
        return root + "/lite.sock"
    }

    private func ask() -> Answer {
        guard let words = try? JSONSerialization.data(withJSONObject: ["cmd": "open_app", "id": ident]) else { return .no }
        let line = [UInt8](words) + [10]
        let conn = socket(AF_UNIX, SOCK_STREAM, 0)
        guard conn >= 0 else { return .nobody }
        defer { close(conn) }
        var wait = timeval(tv_sec: Self.answerWait, tv_usec: 0), one: Int32 = 1
        setsockopt(conn, SOL_SOCKET, SO_RCVTIMEO, &wait, socklen_t(MemoryLayout<timeval>.size))
        setsockopt(conn, SOL_SOCKET, SO_SNDTIMEO, &wait, socklen_t(MemoryLayout<timeval>.size))
        setsockopt(conn, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
        var address = sockaddr_un()
        address.sun_family = sa_family_t(AF_UNIX)
        let path = Array(door().utf8CString)
        guard path.count <= MemoryLayout.size(ofValue: address.sun_path) else { return .nobody }
        withUnsafeMutableBytes(of: &address.sun_path) { room in
            for (n, byte) in path.enumerated() { room[n] = UInt8(bitPattern: byte) }
        }
        let connected = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(conn, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) }
        }
        guard connected == 0, send(conn, line, line.count, 0) == line.count else { return .nobody }
        // From here on it was asked: asking again could open it twice, so no answer is the end.
        var heard = Data(), piece = [UInt8](repeating: 0, count: 1024)
        while !heard.contains(10), heard.count < 65536 {
            let got = recv(conn, &piece, piece.count, 0)
            if got < 0 && errno == EINTR { continue }
            guard got > 0 else { break }
            heard.append(contentsOf: piece[0..<got])
        }
        guard let said = (try? JSONSerialization.jsonObject(with: heard)) as? [String: Any] else { return .silent }
        return said["ok"] as? Bool == true ? .yes : .no
    }

    private func end(_ title: String, _ words: String) -> Never {
        DispatchQueue.main.sync {
            let alert = NSAlert()
            alert.messageText = title
            alert.informativeText = words
            NSApp.activate(ignoringOtherApps: true)
            alert.runModal()
        }
        exit(1)
    }
}

let app = NSApplication.shared
let opener = Opener()
app.delegate = opener
app.setActivationPolicy(.accessory)
app.run()
