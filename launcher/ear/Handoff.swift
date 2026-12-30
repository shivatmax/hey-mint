// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// The socket over which the listener (Listener.swift) hands what it hears to the Mint that is starting (mint/app/ear.py).

import Foundation

final class Handoff {
    let path: String
    private let queue: DispatchQueue
    private var listener: Int32 = -1
    private var client: Int32 = -1
    private var header = ""
    private var backlog: [Data] = []
    private var backlogBytes = 0
    private(set) var armed = false
    private let known = NSCondition()
    private var mint: pid_t = 0                              // the Mint the Ear started; 0: none yet
    private var strangers = 0                                // connections held until the Ear says which Mint it started
    static let patience: TimeInterval = 10
    var onLine: ((String) -> Void)?

    enum Failure: Error { case socket(String) }

    init(path: String, queue: DispatchQueue) {
        self.path = path
        self.queue = queue
    }

    func listen() throws {
        unlink(path)
        listener = socket(AF_UNIX, SOCK_STREAM, 0)
        guard listener >= 0 else { throw Failure.socket("socket: \(errno)") }
        var address = sockaddr_un()
        address.sun_family = sa_family_t(AF_UNIX)
        _ = withUnsafeMutableBytes(of: &address.sun_path) { raw in
            path.utf8CString.withUnsafeBytes { raw.copyMemory(from: UnsafeRawBufferPointer(rebasing: $0.prefix(raw.count - 1))) }
        }
        let bound = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(listener, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) }
        }
        guard bound == 0, Darwin.listen(listener, 16) == 0 else { throw Failure.socket("bind \(path): \(errno)") }
        chmod(path, 0o600)
        Thread.detachNewThread { [weak self] in self?.acceptLoop() }
    }

    /// The Ear started this Mint: it, and nobody else, gets the audio.
    func expect(_ pid: pid_t) {
        known.lock()
        mint = pid
        known.broadcast()
        known.unlock()
    }

    /// The microphone is Mint's permission: any other process that connects gets nothing. (Before the Ear has said which Mint
    /// it started, a connection waits a moment: the first may be Mint's.)
    private func isMint(_ fd: Int32) -> Bool {
        let peer = peerProcess(fd)
        known.lock()
        defer { known.unlock() }
        if mint == 0, strangers < 8 {
            strangers += 1
            let until = Date().addingTimeInterval(Self.patience)
            while mint == 0, known.wait(until: until) {}
            strangers -= 1
        }
        return peer > 0 && peer == mint
    }

    private func acceptLoop() {
        while true {
            let fd = accept(listener, nil, nil)
            guard fd >= 0 else { continue }
            var big: Int32 = 4 << 20                          // ~2 minutes of audio before a write could block
            setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &big, socklen_t(MemoryLayout<Int32>.size))
            var one: Int32 = 1
            setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
            Thread.detachNewThread { [weak self] in          // (one that waits or stays never keeps Mint out)
                guard let self else { close(fd); return }
                guard self.isMint(fd) else { close(fd); return }
                self.queue.async { self.attach(fd) }
                self.readLoop(fd)
            }
        }
    }

    private func attach(_ fd: Int32) {
        if client >= 0 { shutdown(client, SHUT_RDWR) }          // (its own readLoop closes it)
        client = fd
        guard armed else {
            send(Data("START reason=none lag=-1 pre=0\n".utf8))
            return
        }
        send(Data(header.utf8))
        for chunk in backlog { send(chunk) }
        backlog = []
        backlogBytes = 0
    }

    private func readLoop(_ fd: Int32) {
        var buffer = [UInt8](repeating: 0, count: 256)
        var line = ""
        while true {
            let count = read(fd, &buffer, buffer.count)
            if count <= 0 { break }
            line += String(decoding: buffer[0..<count], as: UTF8.self)
            while let newline = line.firstIndex(of: "\n") {
                let message = String(line[..<newline]).trimmingCharacters(in: .whitespaces)
                line = String(line[line.index(after: newline)...])
                if !message.isEmpty { onLine?(message) }
            }
        }
        queue.async { [weak self] in
            if self?.client == fd { self?.client = -1 }
            close(fd)
        }
    }

    /// On `queue`.
    func arm(reason: String, lag: Int?, preroll: Data) {
        armed = true
        header = "START reason=\(reason) lag=\(lag ?? -1) pre=\(preroll.count)\n"
        backlog = preroll.isEmpty ? [] : [preroll]
        backlogBytes = preroll.count
    }

    /// On `queue`: live audio while Mint starts.
    func push(_ chunk: Data) {
        guard armed else { return }
        if client >= 0 {
            send(chunk)
        } else if backlogBytes < 16000 * 2 * 60 {
            backlog.append(chunk)
            backlogBytes += chunk.count
        }
    }

    /// On `queue`.
    func disarm() {
        armed = false
        backlog = []
        backlogBytes = 0
    }

    private func send(_ data: Data) {
        guard client >= 0 else { return }
        data.withUnsafeBytes { raw in
            var offset = 0
            while offset < raw.count {
                let written = write(client, raw.baseAddress! + offset, raw.count - offset)
                if written <= 0 { break }
                offset += written
            }
        }
    }
}
