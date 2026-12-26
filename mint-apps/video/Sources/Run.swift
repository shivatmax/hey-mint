// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One run of the engine: a look into a file, or making a new one. It says what it does as JSON, block by block.

import Foundation

/// Cuts what the engine writes into its blocks: `Name: {` … `}`.
struct Blocks {
    private var rest = Data(), name = "", lines: [Substring] = []

    mutating func add(_ piece: Data) -> [(String, [String: Any])] {
        rest.append(piece)
        var out: [(String, [String: Any])] = []
        while let cut = rest.firstIndex(of: 0x0A) {
            let line = String(decoding: rest[rest.startIndex..<cut], as: UTF8.self)
            rest = Data(rest[(cut + 1)...])
            if name.isEmpty {
                guard line.hasSuffix(": {"), !line.hasPrefix(" ") else { continue }
                name = String(line.dropLast(3))
                lines = ["{"]
            } else {
                lines.append(Substring(line))
                guard line == "}" else { continue }
                let body = lines.joined(separator: "\n").data(using: .utf8) ?? Data()
                if let block = try? JSONSerialization.jsonObject(with: body) as? [String: Any] { out.append((name, block)) }
                (name, lines) = ("", [])
            }
        }
        return out
    }
}

/// How far a video is.
struct Far: Equatable {
    var part = 0.0, left: Int?, pictures = 0.0

    /// Several passes are one bar.
    init?(_ block: [String: Any]) {
        switch block["State"] as? String {
        case "WORKING":
            guard let work = block["Working"] as? [String: Any] else { return nil }
            let pass = Double(max(1, work["Pass"] as? Int ?? 1)), all = Double(max(1, work["PassCount"] as? Int ?? 1))
            part = min(1, max(0, (pass - 1 + (work["Progress"] as? Double ?? 0)) / all))
            pictures = work["RateAvg"] as? Double ?? 0
            if let seconds = work["ETASeconds"] as? Int, seconds > 0, all == 1 { left = seconds }
        case "MUXING": part = 1
        default: return nil
        }
    }
    init(part: Double) { self.part = part }
}

@MainActor
final class Run {
    private let process = Process(), output = Pipe(), wrong = Pipe()
    private(set) var over = false, paused = false
    private(set) var pid: Int32 = 0
    private var error: Int?, said: [String] = []

    /// `block`: each thing it says. `done`: true when all went well, and the last lines of its log.
    init(_ words: [String], quiet: Bool = false, block: @escaping (String, [String: Any]) -> Void, done: @escaping (Bool, [String]) -> Void) {
        process.executableURL = Engine.program
        process.arguments = ["--json", "--no-stdin"] + words
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = output
        process.standardError = wrong
        process.qualityOfService = quiet ? .utility : .userInitiated
        do { try process.run() } catch {
            over = true
            DispatchQueue.main.async { MainActor.assumeIsolated { done(false, []) } }
            return
        }
        pid = process.processIdentifier
        let out = output.fileHandleForReading, log = wrong.fileHandleForReading, process = process
        let logged = DispatchSemaphore(value: 0), tail = Tail()
        Thread.detachNewThread {
            while case let piece = log.availableData, !piece.isEmpty { tail.add(piece) }
            logged.signal()
        }
        Thread.detachNewThread {
            var blocks = Blocks()
            while case let piece = out.availableData, !piece.isEmpty {
                let new = blocks.add(piece)
                if new.isEmpty { continue }
                DispatchQueue.main.async { MainActor.assumeIsolated {
                    guard !self.over else { return }
                    for (name, body) in new {
                        if body["State"] as? String == "WORKDONE" { self.error = (body["WorkDone"] as? [String: Any])?["Error"] as? Int }
                        block(name, body)
                    }
                } }
            }
            process.waitUntilExit()
            logged.wait()
            let well = process.terminationReason == .exit && process.terminationStatus == 0, lines = tail.lines
            DispatchQueue.main.async { MainActor.assumeIsolated {
                guard !self.over else { return }
                self.over = true
                done(well && (self.error ?? 0) == 0, lines)
            } }
        }
    }

    func pause(_ on: Bool) {
        guard !over, pid > 0, on != paused else { return }
        paused = on
        kill(pid, on ? SIGSTOP : SIGCONT)
    }

    /// At once. What it was making is not whole: who started it throws it away.
    func cancel() {
        guard !over else { return }
        over = true
        if pid > 0 { kill(pid, SIGKILL) }
    }
}

/// The end of the engine's log, for the page that says what went wrong.
final class Tail: @unchecked Sendable {
    private var data = Data(), lock = NSLock()
    func add(_ piece: Data) {
        lock.lock()
        data.append(piece)
        if data.count > 400_000 { data = Data(data.suffix(200_000)) }
        lock.unlock()
    }
    var lines: [String] {
        lock.lock()
        defer { lock.unlock() }
        return String(decoding: data, as: UTF8.self).split(whereSeparator: \.isNewline).map(String.init)
    }
}
