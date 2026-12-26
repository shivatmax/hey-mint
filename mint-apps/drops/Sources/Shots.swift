// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Screenshots that macOS saves as files: it tells when something in their folder changes.

import AppKit

@MainActor
final class Shots: NSObject {
    var onShot: ((Thing) -> Void)?, onMoved: ((Thing) -> Void)?
    private var source: DispatchSourceFileSystemObject?, folder = "", known: [String: UInt64] = [:], due = false
    private let theirs = UserDefaults(suiteName: "com.apple.screencapture")
    private let fixed: String?
    private var listens = false
    nonisolated private static let endings: Set<String> = ["png", "jpg", "jpeg", "heic", "tiff", "gif"]

    /// `folder`: for the tests. Otherwise it is the one macOS saves to.
    init(_ folder: String? = nil) { fixed = folder }

    func start() {
        if !listens, fixed == nil {
            theirs?.addObserver(self, forKeyPath: "location", options: [], context: nil)
            listens = true
        }
        open()
    }

    func stop() {
        if listens { theirs?.removeObserver(self, forKeyPath: "location") }
        listens = false
        source?.cancel()
        source = nil
        (folder, known) = ("", [:])
    }

    nonisolated override func observeValue(forKeyPath path: String?, of object: Any?, change: [NSKeyValueChangeKey: Any]?, context: UnsafeMutableRawPointer?) {
        DispatchQueue.main.async { MainActor.assumeIsolated { if self.listens { self.open() } } }
    }

    private func open() {
        let desktop = NSHomeDirectory() + "/Desktop"
        var place = fixed ?? (theirs?.string(forKey: "location")).map { ($0 as NSString).expandingTildeInPath } ?? desktop
        var isFolder: ObjCBool = false
        if !FileManager.default.fileExists(atPath: place, isDirectory: &isFolder) || !isFolder.boolValue { place = desktop }
        guard place != folder || source == nil else { return }
        source?.cancel()
        source = nil
        let file = Darwin.open(place, O_EVTONLY)
        guard file >= 0 else { return }
        folder = place
        known = list()
        let source = DispatchSource.makeFileSystemObjectSource(fileDescriptor: file, eventMask: [.write, .delete, .rename], queue: .main)
        source.setEventHandler { [weak self] in
            MainActor.assumeIsolated {
                guard let self, let source = self.source else { return }
                if source.data.isDisjoint(with: [.delete, .rename]) { self.soon() } else { self.source?.cancel(); self.source = nil; self.open() }
            }
        }
        source.setCancelHandler { close(file) }
        self.source = source
        source.resume()
    }

    /// Its mark as a screenshot may come a moment after the file.
    private func soon() {
        guard !due else { return }
        due = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in MainActor.assumeIsolated { self?.due = false; self?.look() } }
    }

    /// Picture files: name, number of the file.
    private func list() -> [String: UInt64] {
        var found: [String: UInt64] = [:]
        guard let place = opendir(folder) else { return found }
        defer { closedir(place) }
        while let entry = readdir(place) {
            let name = withUnsafePointer(to: &entry.pointee.d_name) { $0.withMemoryRebound(to: CChar.self, capacity: Int(entry.pointee.d_namlen) + 1) { String(cString: $0) } }
            if !name.hasPrefix("."), Shots.endings.contains((name as NSString).pathExtension.lowercased()) { found[name] = entry.pointee.d_ino }
        }
        return found
    }

    private func look() {
        let now = list(), numbers = Set(known.values)
        for (name, number) in now where known[name] != number {
            let path = folder + "/" + name
            let old = numbers.contains(number) || known[name] != nil && Shots.age(path) > 10          // renamed, or saved again (that keeps its first date)
            guard let size = Picture.size(path), old || Shots.isShot(path, name) else { continue }
            let thing = Thing(kind: .picture, key: Board.hash("shot", "\(number)"), text: name, files: [path], shot: number, size: size)
            old ? onMoved?(thing) : onShot?(thing)
        }
        known = now
    }

    nonisolated private static func age(_ path: String) -> Double {
        var about = stat()
        return stat(path, &about) == 0 ? Date().timeIntervalSince1970 - Double(about.st_birthtimespec.tv_sec) : .infinity
    }

    /// macOS marks its screenshots, whatever they are called in the user's language; other apps' go by their name. Not an old one that was moved here.
    nonisolated static func isShot(_ path: String, _ name: String) -> Bool {
        guard age(path) < 600, getxattr(path, "app.heymint.copied", nil, 0, 0, 0) <= 0 else { return false }          // (Mint Shots put this one on the clipboard too)
        if getxattr(path, "com.apple.metadata:kMDItemIsScreenCapture", nil, 0, 0, 0) > 0 { return true }
        return name.range(of: "^(Screenshot|Screen Shot|CleanShot|Shottr|SCR-)", options: .regularExpression) != nil
    }
}
