// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Two programs in one. The one that Mint starts (`Sketch`) only waits for a shortcut and takes the picture of the screen; it stays tiny.
// The windows are in a second one (`Studio`), which it starts when there is something to sketch on, and which ends with the last window:
// so none of the memory that pictures need stays behind.
//
// They speak in lines of JSON. To the windows: {"do": "go", "front": pid, …}. From them: {"seen": [keys]}, {"snap": pid}.

import AppKit
import ApplicationServices

@MainActor
final class Sketch: MintApp {
    nonisolated static let flag = "--windows"
    private var mint: Mint?, camera: Process?
    private let windows = Windows(), watch = Watch()

    func start(_ mint: Mint) {
        self.mint = mint
        windows.data = mint.data
        windows.onSnap = { [weak self] in self?.snap($0) }
        windows.onMade = { [weak self] in self?.watch.made = $0 }
        watch.onPaste = { [weak self] pid in self?.windows.send(["do": "offer", "front": Int(pid)]) }
        watch.onDrop = { [weak self] pid, file, at in self?.windows.send(["do": "offer", "front": Int(pid), "file": file.path, "at": [at.x, at.y]]) }
        watch.onChooser = { [weak self] pid in self?.windows.send(["do": "chooser", "front": Int(pid)]) }
        changed(mint.settings)
        tell()
        tidy()
    }
    /// What was made is kept for two days, also when nothing is opened for weeks.
    private func tidy() {
        guard let folder = mint.map({ Sketch.out($0.data) }) else { return }
        DispatchQueue.global(qos: .background).async { Out.tidy(folder) }
        let next = Timer(timeInterval: 6 * 3600, repeats: false) { [weak self] _ in MainActor.assumeIsolated { self?.tidy() } }
        next.tolerance = 3600
        RunLoop.main.add(next, forMode: .common)
    }
    func changed(_ settings: Settings) {
        windows.wishes = ["close": settings.on("close"), "show": settings.on("show"), "save": settings.choice("save")]
        watch.set(settings.on("edit"), without: Set(settings.apps("without")))
        if windows.isOpen { windows.send(["do": settings.on("edit") ? "settings" : "nothing"]) }
    }
    func stop() {
        camera?.terminate()
        watch.set(false, without: [])
        windows.leave()
    }

    private func tell() {
        var misses: [String] = []
        if !CGPreflightScreenCaptureAccess() { misses.append("screen") }
        if !AXIsProcessTrusted() { misses.append("accessibility") }
        mint?.status("Ready", needs: misses)
    }

    /// The app that is in front now gets the result; not the windows themselves, and not Mint.
    private var front: pid_t {
        let front = NSWorkspace.shared.frontmostApplication, name = front?.bundleIdentifier ?? "", ours = name.hasPrefix("io.github.shivatmax.heymint")
        return ours || front?.processIdentifier == windows.pid ? 0 : front?.processIdentifier ?? 0
    }
    /// Dragged to the notch: each in a window of its own.
    func open(_ files: [URL], as key: String) {
        tell()
        if !windows.send(["do": "files", "files": files.map(\.path), "front": Int(front)]) { mint?.log("the windows didn't start") }
    }
    func run(_ command: String, keys: String) {
        let pid = front
        tell()
        if command == "snap" { return snap(pid) }
        if !windows.send(["do": command, "front": Int(pid)]) { mint?.log("the windows didn't start") }
    }

    /// macOS's own way to take a part of the screen or a window.
    private func snap(_ front: pid_t) {
        guard camera == nil, let mint else { return }
        guard CGPreflightScreenCaptureAccess() else {
            CGRequestScreenCaptureAccess()
            windows.send(["do": "refused", "front": Int(front)])
            return
        }
        let file = Sketch.out(mint.data).appendingPathComponent("\(UUID().uuidString).png"), take = Process()
        take.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        take.arguments = ["-i", "-x", file.path]
        (take.standardOutput, take.standardError) = (FileHandle.nullDevice, FileHandle.nullDevice)            // (Mint notices by the closed pipe that this program ended: nobody else may hold it)
        take.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self?.camera = nil
                    if FileManager.default.fileExists(atPath: file.path) { self?.windows.send(["do": "shot", "file": file.path, "front": Int(front)]) }   // (Esc leaves none)
                }
            }
        }
        do { try take.run() } catch { mint.log("screencapture didn't start"); return }
        camera = take
    }

    /// What is made to be pasted or dragged.
    nonisolated static func out(_ data: URL) -> URL {
        let folder = data.appendingPathComponent("made", isDirectory: true)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        return folder
    }
}

/// The second program, as the first one sees it.
@MainActor
final class Windows {
    var data = FileManager.default.temporaryDirectory, wishes: [String: Any] = [:], onSnap: ((pid_t) -> Void)?, onMade: ((Int) -> Void)?
    private(set) var seen: [String] = []                      // what was opened already, the newest last
    private var program: Process?, line: FileHandle?
    var isOpen: Bool { program?.isRunning == true }
    var pid: pid_t? { isOpen ? program?.processIdentifier : nil }

    /// Starts the program when it isn't there. -> did it take the order?
    @discardableResult func send(_ order: [String: Any]) -> Bool {
        let order = order.merging(["settings": wishes, "data": data.path, "seen": seen]) { $1 }
        guard var words = try? JSONSerialization.data(withJSONObject: order) else { return false }
        words.append(0x0A)
        for _ in 0..<2 {                                      // (it may be ending just now)
            if !isOpen { open() }
            if let line, (try? line.write(contentsOf: words)) != nil { return true }
            (program, line) = (nil, nil)
        }
        return false
    }
    /// It closes what is copied or saved, and lets the user finish the rest.
    func leave() {
        try? line?.close()
        line = nil
    }

    private func open() {
        let made = Process(), to = Pipe(), from = Pipe(), rest = Rest()
        made.executableURL = Bundle.main.executableURL
        made.arguments = [Sketch.flag]
        (made.standardInput, made.standardOutput, made.standardError) = (to, from, FileHandle.nullDevice)
        from.fileHandleForReading.readabilityHandler = { [weak self] file in
            let data = file.availableData
            if data.isEmpty { file.readabilityHandler = nil }
            let heard = rest.add(data)
            DispatchQueue.main.async { MainActor.assumeIsolated { heard.forEach { self?.heard($0) } } }
        }
        guard (try? made.run()) != nil else { return }
        (program, line) = (made, to.fileHandleForWriting)
    }
    private func heard(_ message: [String: Any]) {
        if let keys = message["seen"] as? [String] { seen = Array((seen + keys).suffix(40)) }
        if let count = message["made"] as? Int { onMade?(count) }
        if let front = message["snap"] as? Int { onSnap?(pid_t(front)) }
    }

    /// Lines, however they are cut.
    final class Rest: @unchecked Sendable {
        private var kept = Data()
        func add(_ data: Data) -> [[String: Any]] {
            kept.append(data)
            var out: [[String: Any]] = []
            while let end = kept.firstIndex(of: 0x0A) {
                if let message = try? JSONSerialization.jsonObject(with: kept[kept.startIndex..<end]) as? [String: Any] { out.append(message) }
                kept = Data(kept[kept.index(after: end)...])
            }
            return out
        }
    }
}
