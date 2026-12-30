// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Two programs in one file, as in Mint Studio: Mint starts the small one, which hears the keys and plays them. The window is the second
// one; it ends when it is closed, so at rest nothing of it is in memory. They talk in lines of JSON.

import Foundation

/// This same file, started again. (Main thread.)
@MainActor
final class Other {
    private let job = Process(), input = Pipe(), output = Pipe()
    private var rest = Data(), over = false
    private let heard: @MainActor ([String: Any]) -> Void, ended: @MainActor () -> Void

    init?(_ words: [String], heard: @escaping @MainActor ([String: Any]) -> Void, ended: @escaping @MainActor () -> Void) {
        (self.heard, self.ended) = (heard, ended)
        guard let program = Bundle.main.executableURL else { return nil }
        (job.executableURL, job.arguments, job.standardInput, job.standardOutput) = (program, words, input, output)
        guard (try? job.run()) != nil else { return nil }
        _ = fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        output.fileHandleForReading.readabilityHandler = { handle in        // (it holds on to itself until the other one has ended)
            let piece = handle.availableData
            if piece.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { MainActor.assumeIsolated { self.took(piece) } }
        }
    }
    private func took(_ piece: Data) {
        if piece.isEmpty { if !over { over = true; ended() }; return }
        rest.append(piece)
        while let end = rest.firstIndex(of: 0x0A) {
            let line = rest[rest.startIndex..<end]
            rest = Data(rest[rest.index(after: end)...])
            if let said = try? JSONSerialization.jsonObject(with: line) as? [String: Any] { heard(said) }
        }
    }
    func say(_ message: [String: Any]) {
        guard !over, var line = try? JSONSerialization.data(withJSONObject: message) else { return }
        line.append(0x0A)
        try? input.fileHandleForWriting.write(contentsOf: line)
    }
    /// It ends when its input does.
    func hangUp() { try? input.fileHandleForWriting.close() }
}

/// The window's end of it.
enum Line {
    static func say(_ message: [String: Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: message) else { return }
        line.append(0x0A)
        line.withUnsafeBytes { _ = write(1, $0.baseAddress, $0.count) }
    }
    static func listen(_ heard: @escaping @MainActor ([String: Any]) -> Void, gone: @escaping @MainActor () -> Void) {
        signal(SIGPIPE, SIG_IGN)
        Thread.detachNewThread {
            while let line = readLine() {
                guard let said = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any] else { continue }
                DispatchQueue.main.async { MainActor.assumeIsolated { heard(said) } }
            }
            DispatchQueue.main.async { MainActor.assumeIsolated { gone() } }
        }
    }
}

extension State {
    var said: String { (try? JSONEncoder().encode(self)).map { String(decoding: $0, as: UTF8.self) } ?? "{}" }
    init?(said: Any?) {
        guard let text = said as? String, let state = try? JSONDecoder().decode(State.self, from: Data(text.utf8)) else { return nil }
        self = state
    }
}
