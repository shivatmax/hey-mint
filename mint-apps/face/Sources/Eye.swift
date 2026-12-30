// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Two programs in one file. The one Mint starts holds the password and types it, and never sees a picture. For each look it starts
// this same file again as "the eye": that one has the camera, never the password, says yes or no, and ends. So the camera is off and
// nothing of it is in memory whenever nobody is being looked at. macOS asks for the camera in the name of Mint Face ID, not of Mint.

import AppKit
import AVFoundation

/// What the eye is asked, as one line of JSON.
struct Ask: Codable {
    enum Kind: String, Codable { case look, teach, may, allow }       // may: only whether macOS lets it use the camera; allow: and macOS asks for it
    var kind: Kind
    var people: [Person] = []
    var blink = true
    var forWhom = ""                        // teach: the name, to say it
    var cameras: [String] = []              // look: models that may be used besides the Mac's own one
}

/// What it answers, one a line.
struct Answer: Codable, Equatable {
    enum Kind: String, Codable { case seeing, yes, no, taught, cancelled, camera }
    enum Why: String, Codable { case nobody, looking, blink, stranger, flat, time, denied, refused, ask, camera, none }     // refused: just now
    var kind: Kind
    var why: Why?
    var id: String?
    var alike: Float?
    var real: Float?
    var prints: [Print]?
    var camera: String?                     // taught: the model it was learned with
}

@_silgen_name("csops") private func askKernel(_ pid: pid_t, _ what: UInt32, _ into: UnsafeMutableRawPointer, _ size: Int) -> Int32
@_silgen_name("responsibility_spawnattrs_setdisclaim") private func setDisclaim(_ attributes: UnsafeMutablePointer<posix_spawnattr_t?>, _ on: Int32) -> Int32

/// The eye, seen from the program that starts it (main thread).
@MainActor
final class Gaze {
    private var pid: pid_t = 0
    private var input: FileHandle?, output: FileHandle?
    private var rest = Data()
    private let heard: @MainActor (Answer) -> Void
    private var over = false
    private static var ends: [pid_t: FileHandle] = [:]              // of those that still run: each is waited for, also when nobody listens

    /// nil: it could not be started. `heard` is told everything it says; .no(.none) when it ends without a last word.
    init?(_ ask: Ask, heard: @escaping @MainActor (Answer) -> Void) {
        self.heard = heard
        guard let program = Bundle.main.executablePath, var line = try? JSONEncoder().encode(ask) else { return nil }
        line.append(0x0A)
        let toEye = Pipe(), fromEye = Pipe()
        guard let started = Self.start(program, ["--eye"], input: toEye.fileHandleForReading.fileDescriptor, output: fromEye.fileHandleForWriting.fileDescriptor) else { return nil }
        pid = started
        try? toEye.fileHandleForReading.close()
        try? fromEye.fileHandleForWriting.close()
        guard Self.isOurs(pid) else {                   // (it is told nothing, and nothing it says is believed)
            kill(pid, SIGKILL)
            var state: Int32 = 0
            waitpid(pid, &state, 0)
            return nil
        }
        kill(pid, SIGCONT)
        (input, output) = (toEye.fileHandleForWriting, fromEye.fileHandleForReading)
        let eye = pid
        Self.ends[eye] = output
        output?.readabilityHandler = { [weak self] handle in
            let piece = handle.availableData
            if piece.isEmpty {
                handle.readabilityHandler = nil
                var state: Int32 = 0
                waitpid(eye, &state, 0)
            }
            DispatchQueue.main.async { MainActor.assumeIsolated {
                if piece.isEmpty { Self.ends[eye] = nil }
                self?.took(piece)
            } }
        }
        let sending = toEye.fileHandleForWriting
        DispatchQueue.global(qos: .userInteractive).async { try? sending.write(contentsOf: line) }       // (many faces are more than a pipe holds)
    }

    /// A program of ours as itself, not as a part of Mint. It does nothing before SIGCONT: first we look who it is.
    nonisolated static func start(_ program: String, _ words: [String], input: Int32?, output: Int32) -> pid_t? {
        var actions: posix_spawn_file_actions_t?, attributes: posix_spawnattr_t?, pid: pid_t = 0
        posix_spawn_file_actions_init(&actions)
        posix_spawnattr_init(&attributes)
        defer { posix_spawn_file_actions_destroy(&actions); posix_spawnattr_destroy(&attributes) }
        if let input { posix_spawn_file_actions_adddup2(&actions, input, 0) } else { posix_spawn_file_actions_addopen(&actions, 0, "/dev/null", O_RDONLY, 0) }
        posix_spawn_file_actions_adddup2(&actions, output, 1)
        posix_spawn_file_actions_addinherit_np(&actions, 2)
        posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_START_SUSPENDED))
        guard setDisclaim(&attributes, 1) == 0 else { return nil }           // (else macOS would ask in Mint's name)
        var all: [UnsafeMutablePointer<CChar>?] = ([program] + words).map { strdup($0) } + [nil]
        defer { all.forEach { free($0) } }
        return posix_spawn(&pid, program, &actions, &attributes, &all, environ) == 0 ? pid : nil
    }

    /// The very program this one is, and not another one that was put in its place meanwhile: the kernel knows the hash of what it started.
    static func isOurs(_ pid: pid_t) -> Bool {
        guard let mine = hash(getpid()) else { return false }
        return hash(pid) == mine
    }

    nonisolated static func hash(_ pid: pid_t) -> [UInt8]? {
        var bytes = [UInt8](repeating: 0, count: 20)
        return askKernel(pid, 5, &bytes, bytes.count) == 0 && bytes.contains { $0 != 0 } ? bytes : nil      // CS_OPS_CDHASH
    }

    private func took(_ piece: Data) {
        guard !over else { return }
        if piece.isEmpty {
            over = true
            heard(Answer(kind: .no, why: Answer.Why.none))
            return
        }
        rest.append(piece)
        while !over, let end = rest.firstIndex(of: 0x0A) {
            let line = rest[rest.startIndex..<end]
            rest = Data(rest[rest.index(after: end)...])
            guard let answer = try? JSONDecoder().decode(Answer.self, from: line) else { continue }
            if [.yes, .no, .taught, .cancelled].contains(answer.kind) { over = true }
            heard(answer)
        }
    }

    /// Enough: the camera goes off now. Nothing more is heard.
    func stop() {
        over = true
        try? input?.close()                 // it ends when its input does
        input = nil
        let eye = pid
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {             // (one that hangs with the camera on)
            MainActor.assumeIsolated { if Self.ends[eye]?.readabilityHandler != nil { kill(eye, SIGKILL) } }
        }
    }
}

/// The program that has the camera.
enum Eye {
    static let nobodyFor = 4.0, atMost = 12.0             // s

    static func run() -> Never {
        signal(SIGPIPE, SIG_IGN)
        guard let line = readLine(), let ask = try? JSONDecoder().decode(Ask.self, from: Data(line.utf8)) else { exit(2) }
        Thread.detachNewThread {            // whoever asked is gone, or has seen enough
            while readLine() != nil {}
            exit(0)
        }
        switch ask.kind {
        case .may:
            say(may)
            exit(0)
        case .allow:
            guard Camera.allowed == .notDetermined else { say(may); exit(0) }       // (macOS asks only once)
            let application = MainActor.assumeIsolated { NSApplication.shared }     // (an app, as when a face is added: macOS puts its question in front)
            MainActor.assumeIsolated { _ = application.setActivationPolicy(.accessory) }
            AVCaptureDevice.requestAccess(for: .video) { _ in
                var answer = may
                if answer.why == .denied { answer.why = .refused }
                say(answer)
                exit(0)
            }
            MainActor.assumeIsolated { application.run() }
            exit(0)
        case .look: look(ask)
        case .teach: MainActor.assumeIsolated { TeachWindow.run(ask) }
        }
    }

    private static var may: Answer {
        switch Camera.allowed {
        case .authorized: return Camera.best(nil) == nil ? Answer(kind: .no, why: .camera) : Answer(kind: .yes)
        case .notDetermined: return Answer(kind: .no, why: .ask)
        default: return Answer(kind: .no, why: .denied)
        }
    }

    /// The networks beside this program are the ones it, as it runs, was signed with. (Others could say yes to every picture.)
    static func isWhole(_ app: URL) -> Bool {
        var file: SecStaticCode?, rule: SecRequirement?
        guard let mine = Gaze.hash(getpid()), SecStaticCodeCreateWithPath(app as CFURL, [], &file) == errSecSuccess, let file,
              SecRequirementCreateWithString("cdhash H\"\(mine.map { String(format: "%02x", $0) }.joined())\"" as CFString, [], &rule) == errSecSuccess else { return false }
        return SecStaticCodeCheckValidity(file, SecCSFlags(rawValue: kSecCSStrictValidate), rule) == errSecSuccess
    }

    static func eyes() -> Eyes? {
        let app = Above.whole(Bundle.main.bundleURL)
        return try? Eyes(Above.whole(Eyes.models), app: app, right: { isWhole(app) })
    }

    private static let writing = NSLock()
    static func say(_ answer: Answer) {
        guard var line = try? JSONEncoder().encode(answer) else { return }
        line.append(0x0A)
        writing.lock()
        defer { writing.unlock() }
        line.withUnsafeBytes { bytes in
            var from = 0
            while from < bytes.count {
                let wrote = write(1, bytes.baseAddress! + from, bytes.count - from)
                if wrote <= 0 { break }
                from += wrote
            }
        }
    }

    private static func look(_ ask: Ask) -> Never {
        guard Camera.allowed == .authorized else {
            say(Answer(kind: .no, why: Camera.allowed == .notDetermined ? .ask : .denied))
            exit(0)
        }
        let camera = Camera()
        var eyes: Eyes?
        let ready = DispatchSemaphore(value: 0)
        DispatchQueue.global(qos: .userInteractive).async { eyes = Eye.eyes(); ready.signal() }     // while the camera wakes up
        var judge = Judge(people: ask.people, wantsBlink: ask.blink)
        var loaded = false, began: Double?, seen = 0.0, told: Answer.Why?
        func end(_ answer: Answer) -> Never {
            say(answer)
            camera.stop()
            exit(0)
        }
        camera.broke = { _ in end(Answer(kind: .no, why: Answer.Why.none)) }
        camera.each = { at, picture in
            if !loaded { ready.wait(); loaded = true }
            guard let eyes else { end(Answer(kind: .no, why: Answer.Why.none)) }
            let start = began ?? at
            if began == nil { (began, seen) = (at, at) }
            let glimpse = eyes.look(at, picture).glimpse
            let verdict = judge.see(glimpse)
            if verdict != .nobody { seen = at }
            switch verdict {
            case .yes where !eyes.isSame: end(Answer(kind: .no, why: Answer.Why.none))
            case .yes(let id): end(Answer(kind: .yes, id: id, alike: judge.best, real: judge.real))
            case .stranger: end(Answer(kind: .no, why: .stranger, alike: judge.best, real: judge.real))
            case .flat: end(Answer(kind: .no, why: .flat, alike: judge.best, real: judge.real))
            case .nobody, .looking, .blink:
                let why: Answer.Why = verdict == .nobody ? .nobody : verdict == .blink ? .blink : .looking
                if why != told { told = why; say(Answer(kind: .seeing, why: why)) }
                if at - seen > nobodyFor { end(Answer(kind: .no, why: judge.best >= Judge.perhaps ? .time : .nobody)) }       // (someone we may know was there)
                if at - start > atMost { end(Answer(kind: .no, why: .time, alike: judge.best, real: judge.real)) }
            }
        }
        DispatchQueue.global(qos: .userInteractive).async {
            if !camera.start(ask.cameras) { end(Answer(kind: .no, why: .camera)) }
            say(Answer(kind: .camera))
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + atMost + 6) { end(Answer(kind: .no, why: .time)) }      // (no pictures come at all)
        dispatchMain()
    }
}
