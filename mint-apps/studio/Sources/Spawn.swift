// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Three programs in one file. Mint starts the first one: it is tiny, waits for a shortcut or a word, and starts the second one, the
// studio itself, which ends when its last window closes. So at rest nothing of the studio is in memory. The third has the camera while
// somebody films themselves: macOS asks for the camera in the name of Mint Studio, not of Mint. They talk in lines of JSON.

import Foundation

@_silgen_name("responsibility_spawnattrs_setdisclaim") private func setDisclaim(_ attributes: UnsafeMutablePointer<posix_spawnattr_t?>, _ on: Int32) -> Int32

/// This same file, started again. (Main thread.)
@MainActor
final class Other {
    private(set) var pid: pid_t = 0
    private var input: FileHandle?, output: FileHandle?, rest = Data()
    private let heard: @MainActor ([String: Any]) -> Void, ended: @MainActor () -> Void
    private var over = false, isLeft = false

    /// `own`: it answers for itself, so macOS asks for permissions in its own name.
    init?(_ words: [String], own: Bool = false, heard: @escaping @MainActor ([String: Any]) -> Void, ended: @escaping @MainActor () -> Void) {
        (self.heard, self.ended) = (heard, ended)
        guard let program = Bundle.main.executablePath else { return nil }
        let to = Pipe(), from = Pipe()
        var actions: posix_spawn_file_actions_t?, attributes: posix_spawnattr_t?
        posix_spawn_file_actions_init(&actions)
        posix_spawnattr_init(&attributes)
        defer { posix_spawn_file_actions_destroy(&actions); posix_spawnattr_destroy(&attributes) }
        posix_spawn_file_actions_adddup2(&actions, to.fileHandleForReading.fileDescriptor, 0)
        posix_spawn_file_actions_adddup2(&actions, from.fileHandleForWriting.fileDescriptor, 1)
        posix_spawn_file_actions_addinherit_np(&actions, 2)
        posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_CLOEXEC_DEFAULT))
        if own, setDisclaim(&attributes, 1) != 0 { return nil }
        var list: [UnsafeMutablePointer<CChar>?] = ([program] + words).map { strdup($0) } + [nil]
        defer { list.forEach { free($0) } }
        guard posix_spawn(&pid, program, &actions, &attributes, &list, environ) == 0 else { return nil }
        try? to.fileHandleForReading.close()
        try? from.fileHandleForWriting.close()
        (input, output) = (to.fileHandleForWriting, from.fileHandleForReading)
        _ = fcntl(to.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        let child = pid
        // (it holds on to itself until the other one has ended: somebody has to see that, or a dead process stays in the list)
        output?.readabilityHandler = { handle in
            let piece = handle.availableData
            if piece.isEmpty { handle.readabilityHandler = nil; var state: Int32 = 0; waitpid(child, &state, 0) }
            DispatchQueue.main.async { MainActor.assumeIsolated { self.took(piece) } }
        }
    }

    private func took(_ piece: Data) {
        if piece.isEmpty { if !over { over = true; input = nil; if !isLeft { ended() } }; return }
        guard !isLeft else { return }
        rest.append(piece)
        while let end = rest.firstIndex(of: 0x0A) {
            let line = rest[rest.startIndex..<end]
            rest = Data(rest[rest.index(after: end)...])
            if let said = try? JSONSerialization.jsonObject(with: line) as? [String: Any] { heard(said) }
        }
    }

    @discardableResult
    func say(_ message: [String: Any]) -> Bool {
        guard !over, let input, var line = try? JSONSerialization.data(withJSONObject: message) else { return false }
        line.append(0x0A)
        return (try? input.write(contentsOf: line)) != nil
    }

    /// It ends when its input does. Nothing is heard of it any more.
    func hangUp() { isLeft = true; try? input?.close(); input = nil }
}

/// The other end: what the one that started this program says, and back.
enum Line {
    private static let lock = NSLock()

    static func say(_ message: [String: Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: message) else { return }
        line.append(0x0A)
        lock.lock()
        defer { lock.unlock() }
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
