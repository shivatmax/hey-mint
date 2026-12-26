// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The engine: HandBrake's own command-line program, as its makers publish it (handbrake.fr, GPL-2.0). It is not part of this app and
// nothing of it is copied here: it is fetched once, when the user says so, and run as a program of its own. What is fetched has to be
// exactly the file named below, signed by HandBrake's makers, or it is thrown away.

import CryptoKit
import Foundation
import Security

struct Failed: Error { let words: String; init(_ words: String) { self.words = words } }

enum Engine {
    static let version = "1.12.0", megabytes = 40
    static let from = URL(string: "https://github.com/HandBrake/HandBrake/releases/download/1.12.0/HandBrakeCLI-1.12.0.dmg")!
    static let sum = "bc0a8722a1af428f85c3708f28454f3e9cf3b650a525894aa5a9e86403fd2dd5"
    private static let makers = "identifier \"fr.handbrake.HandBrakeCLI\" and anchor apple generic and certificate leaf[subject.OU] = \"5X9DE89KYV\""

    /// Where it lives: in the app's own folder, so it goes when the app is removed.
    nonisolated(unsafe) static var home = FileManager.default.temporaryDirectory
    static var program: URL { home.appendingPathComponent("engine-\(version)/HandBrakeCLI") }
    static var isHere: Bool { FileManager.default.isExecutableFile(atPath: program.path) }

    static func remove() {
        for name in (try? FileManager.default.contentsOfDirectory(atPath: home.path)) ?? [] where name.hasPrefix("engine-") {
            try? FileManager.default.removeItem(at: home.appendingPathComponent(name))
        }
    }

    /// What is left when the app was ended while it checked the engine: its image may still be open.
    static func sweep() {
        for name in (try? FileManager.default.contentsOfDirectory(atPath: home.path)) ?? [] where name.hasPrefix("engine-new-") {
            let room = home.appendingPathComponent(name)
            if FileManager.default.fileExists(atPath: room.appendingPathComponent("image/HandBrakeCLI").path) {
                _ = tool("/usr/bin/hdiutil", ["detach", "-force", room.appendingPathComponent("image").path])
            }
            try? FileManager.default.removeItem(at: room)
        }
    }

    /// The disk image that was fetched -> the program in its place. Its own thread.
    static func put(_ image: URL) throws {
        guard let data = try? Data(contentsOf: image, options: .mappedIfSafe) else { throw Failed("The download couldn't be read") }
        let found = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        guard found == sum else { throw Failed("What came isn't HandBrake's file, so it was thrown away") }
        let files = FileManager.default, room = home.appendingPathComponent("engine-new-\(UUID().uuidString.prefix(8))")
        let mount = room.appendingPathComponent("image")
        try? files.createDirectory(at: mount, withIntermediateDirectories: true)
        defer { try? files.removeItem(at: room) }
        // (macOS may say no while the image is in use, or open it somewhere else: then once more)
        var open = false
        for turn in 0..<8 where !open {
            if turn > 0 { Thread.sleep(forTimeInterval: 0.5 * Double(turn)) }
            open = tool("/usr/bin/hdiutil", ["attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount.path, image.path])
                && files.fileExists(atPath: mount.appendingPathComponent("HandBrakeCLI").path)
        }
        guard open else { throw Failed("The download couldn't be opened") }
        let made = room.appendingPathComponent("made"), new = made.appendingPathComponent("HandBrakeCLI")
        var wrong: Error?
        do {
            try files.createDirectory(at: made, withIntermediateDirectories: true)
            let both = mount.appendingPathComponent("HandBrakeCLI")
            try check(both)
            try thin(both, to: new)
            for paper in ["COPYING", "LICENSE", "THANKS.markdown"] {
                try? files.copyItem(at: mount.appendingPathComponent("doc/\(paper)"), to: made.appendingPathComponent(paper))
            }
        } catch { wrong = error }
        if !tool("/usr/bin/hdiutil", ["detach", mount.path]) { _ = tool("/usr/bin/hdiutil", ["detach", "-force", mount.path]) }
        if let wrong { throw wrong as? Failed ?? Failed("There isn't enough free space on this disk") }
        try check(new)
        remove(but: room.lastPathComponent)
        do { try files.moveItem(at: made, to: program.deletingLastPathComponent()) } catch { throw Failed("The engine couldn't be saved") }
    }

    private static func remove(but keep: String) {
        for name in (try? FileManager.default.contentsOfDirectory(atPath: home.path)) ?? [] where name.hasPrefix("engine-") && name != keep {
            try? FileManager.default.removeItem(at: home.appendingPathComponent(name))
        }
    }

    /// Signed by HandBrake's makers, and nothing was changed since.
    static func check(_ program: URL) throws {
        var code: SecStaticCode?, rule: SecRequirement?
        let flags = SecCSFlags(rawValue: kSecCSStrictValidate | kSecCSCheckAllArchitectures)
        guard SecStaticCodeCreateWithPath(program as CFURL, [], &code) == errSecSuccess, let code,
              SecRequirementCreateWithString(makers as CFString, [], &rule) == errSecSuccess, let rule,
              SecStaticCodeCheckValidity(code, flags, rule) == errSecSuccess else { throw Failed("The engine isn't signed by HandBrake's makers") }
    }

    /// The program has two halves, for two kinds of Mac. Only this Mac's is kept: it is signed by itself.
    static func thin(_ from: URL, to: URL) throws {
        let data = try Data(contentsOf: from, options: .mappedIfSafe)
        func number(_ at: Int) -> Int { data[at..<(at + 4)].reduce(0) { $0 << 8 | Int($1) } }
        var part = 0..<data.count
        if data.count > 8, number(0) == 0xCAFE_BABE {
            let count = number(4)
            guard count < 10, data.count > 8 + 20 * count else { throw Failed("The engine is damaged") }
            let mine = (0..<count).map { 8 + 20 * $0 }.first { number($0) == 0x0100_000C }        // (arm64)
            guard let mine else { throw Failed("This engine isn't for this Mac") }
            let start = number(mine + 8), size = number(mine + 12)
            guard start + size <= data.count else { throw Failed("The engine is damaged") }
            part = start..<(start + size)
        }
        try data.subdata(in: part).write(to: to)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: to.path)
    }

    private static func tool(_ path: String, _ words: [String]) -> Bool {
        let run = Process()
        run.executableURL = URL(fileURLWithPath: path)
        run.arguments = words
        run.standardInput = FileHandle.nullDevice
        run.standardOutput = FileHandle.nullDevice
        run.standardError = FileHandle.nullDevice
        guard (try? run.run()) != nil else { return false }
        run.waitUntilExit()
        return run.terminationStatus == 0
    }
}

/// Fetches the engine and says how far it is.
@MainActor
final class Fetch: NSObject, URLSessionDownloadDelegate {
    private var session: URLSession?
    private let part: (Double) -> Void
    private var done: ((String?) -> Void)?

    init(part: @escaping (Double) -> Void, done: @escaping (String?) -> Void) {
        self.part = part
        self.done = done
        super.init()
        let setup = URLSessionConfiguration.ephemeral
        setup.timeoutIntervalForRequest = 30
        setup.httpAdditionalHeaders = ["User-Agent": "MintVideo"]
        session = URLSession(configuration: setup, delegate: self, delegateQueue: .main)
        session?.downloadTask(with: Engine.from).resume()
    }

    func cancel() { finish(nil, tell: false) }

    private func finish(_ wrong: String?, tell: Bool = true) {
        session?.invalidateAndCancel()
        session = nil
        let done = done
        self.done = nil
        if tell { done?(wrong) }
    }

    nonisolated func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didWriteData: Int64, totalBytesWritten: Int64,
                                totalBytesExpectedToWrite: Int64) {
        let all = totalBytesExpectedToWrite > 0 ? totalBytesExpectedToWrite : Int64(Engine.megabytes) * 1_000_000
        MainActor.assumeIsolated { self.part(min(1, Double(totalBytesWritten) / Double(all))) }
    }

    nonisolated func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        let status = (downloadTask.response as? HTTPURLResponse)?.statusCode ?? 0
        let kept = FileManager.default.temporaryDirectory.appendingPathComponent("mint-video-\(UUID().uuidString).dmg")
        let moved = status == 200 && (try? FileManager.default.moveItem(at: location, to: kept)) != nil     // (it is gone when this returns)
        MainActor.assumeIsolated {
            guard moved else { return self.finish("HandBrake's page didn't answer. Try again later") }
            self.part(1)
            DispatchQueue.global(qos: .userInitiated).async {
                var wrong: String?
                do { try Engine.put(kept) } catch { wrong = (error as? Failed)?.words ?? "The engine couldn't be saved" }
                try? FileManager.default.removeItem(at: kept)
                DispatchQueue.main.async { MainActor.assumeIsolated { self.finish(wrong) } }
            }
        }
    }

    nonisolated func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard error != nil else { return }
        MainActor.assumeIsolated { self.finish("The download stopped. Is this Mac online?") }
    }
}
