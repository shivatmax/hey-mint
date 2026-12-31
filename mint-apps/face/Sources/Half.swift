// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The other half of the safe's key: 32 random bytes in the keychain that only this program can read.
//
// The chip asks for the person, but not which program is asking: any program of this user could show macOS's question in its own words and
// open the safe with the finger it gets. So the chip's half alone opens nothing.
//
// macOS gives a keychain item back only to the very build that made it (its code hash), unless the app has a team at Apple, and ours has
// none. So the next version can't read it either, and macOS would ask for the password after every update. Instead each version leaves a
// copy of itself beside the safe. The next one starts that copy, which reads its own item and hands it over. It gives it to nobody but a
// Mint Face ID signed by who signs Hey Mint: the kernel writes on a Mach message who sent it, and what comes back is locked with the key in
// that message. (A process number would not do: another program could be ours by the time it is looked at.)
//
// A build without a certificate ("make try-app") changes with every build and can't be told from any other: it goes without this half.

import CryptoKit
import Darwin
import Foundation
import Security

/// What the safe needs of its other half: so that Tests/ can use one without a keychain.
protocol Halves {
    /// One that the file could be locked with, but none of `not`: those didn't open it. nil: there is none (or this build goes without).
    /// Throws .unsure (an older version should have it and didn't answer, or this build can't have it: it is not lost) or .locked (the keychain).
    /// `asking`: the user is there and may open the keychain.
    func find(asking: Bool, not: [Data]) throws -> Data?
    /// This one opened the file: from now on it is ours. -> is it? Then what older versions left may go.
    func keep(_ half: Data) -> Bool
    /// ... and there it goes. It starts them once more, so it can take long.
    func tidy()
    func make(asking: Bool) throws -> Data?
    /// Opens the keychain if it is locked, and waits for the person if `asking`.
    func unlock(asking: Bool) throws
    func forget()
}

struct NoHalves: Halves {
    func find(asking: Bool, not: [Data]) throws -> Data? { nil }
    func keep(_ half: Data) -> Bool { false }
    func tidy() {}
    func make(asking: Bool) throws -> Data? { nil }
    func unlock(asking: Bool) throws {}
    func forget() {}
}

/// A copy of another version, and what it said when it was asked. gone: it can't have it (any more). silent: it was slow or didn't start.
struct Older { let name: String, app: URL }
enum Said: Equatable { case half(Data), gone, silent }

/// Where it is kept: so that Tests/ can do without a keychain and without starting anything.
protocol Place {
    /// This build's code hash. nil: it goes without this half.
    func me() throws -> String?
    func open(asking: Bool) throws
    func read(_ name: String) -> Said
    func write(_ half: Data, _ name: String) -> Bool
    func others(_ me: String) -> [Older]
    func ask(_ older: Older) -> Said
    /// The copy of this version that the next one will ask.
    func leaveCopy(_ me: String) -> Bool
    func drop(_ older: Older)
    func forget()
}

/// Nothing here is thrown away before the file was really opened with what is kept instead, and nothing new is locked with a half that the
/// next version couldn't get.
struct Kept: Halves {
    let place: Place
    init(_ place: Place) { self.place = place }
    init(_ data: URL) { place = Keeper(data) }

    func find(asking: Bool, not: [Data]) throws -> Data? {
        guard let me = try place.me() else { throw SafeError.unsure }          // (a build to try out, and a file of the real one: that one still opens it)
        try place.open(asking: asking)
        var silent = false
        for said in [{ place.read(me) }] + place.others(me).map({ older in { place.ask(older) } }) {
            switch said() {
            case .half(let half) where !not.contains(half): return half
            case .silent: silent = true
            default: break
            }
        }
        if silent { throw SafeError.unsure }
        return nil
    }

    func keep(_ half: Data) -> Bool {
        guard let me = try? place.me() else { return false }
        return (place.read(me) == .half(half) || place.write(half, me)) && place.leaveCopy(me)
    }

    func tidy() {
        guard let me = try? place.me() else { return }
        place.others(me).forEach(place.drop)
    }

    func make(asking: Bool) throws -> Data? {
        guard let me = try place.me() else { return nil }
        try place.open(asking: asking)
        let half = SymmetricKey(size: .bits256).withUnsafeBytes { Data($0) }
        guard place.leaveCopy(me), place.write(half, me) else { throw SafeError.unsure }
        return half
    }

    func unlock(asking: Bool) throws {
        if try place.me() != nil { try place.open(asking: asking) }
    }

    func forget() { place.forget() }
}

final class Keeper: Place, @unchecked Sendable {
    /// Who may have it. This is compiled in: what a signature on the disk says about itself can be changed while we look.
    /// (Whoever publishes their own Mint puts the SHA-1 of their certificate here: scripts/mint_apps.py builds no signed app that this is not true of.)
    static let ours = "identifier \"io.github.shivatmax.heymint.app.face\" and certificate root = H\"504c163bab857534fd470c7674d8343f5a28c404\""
    static let service = "Mint Face ID"
    static let gone: Int32 = 3                                          // how --hand-over ends when there is nothing to hand over

    private let folder: URL, rule: String, keychain: SecKeychain?       // nil: there is none, and nothing is kept
    init(_ data: URL, rule: String = Keeper.ours, keychain: SecKeychain? = Keeper.login()) {
        (folder, self.rule, self.keychain) = (data.appendingPathComponent("keeper"), rule, keychain)
    }

    /// The keychain that opens with the user's password. Not "the default one": any program can make another one that, also for a single program
    /// it starts with another HOME, and would know its password. So the home folder is the one in the account.
    static func login() -> SecKeychain? {
        guard let home = getpwuid(getuid())?.pointee.pw_dir else { return nil }
        var found: SecKeychain?
        return SecKeychainOpen(String(cString: home) + "/Library/Keychains/login.keychain-db", &found) == errSecSuccess ? found : nil
    }

    func others(_ me: String) -> [Older] {
        let all = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        return all.compactMap { place in
            guard place.lastPathComponent != me, !place.lastPathComponent.hasPrefix("."), let app = (try? FileManager.default.contentsOfDirectory(at: place, includingPropertiesForKeys: nil))?.first(where: { $0.pathExtension == "app" }) else { return nil }
            return Older(name: place.lastPathComponent, app: app)
        }
    }

    /// (A copy of this very build, under whatever name, would forget what is ours now.)
    func drop(_ older: Older) {
        if let it = Self.code(older.app, rule)?.hash, let me = Gaze.hash(getpid()), it != me { _ = Self.run(older.app, rule, ["--forget"]) }
        try? FileManager.default.removeItem(at: older.app.deletingLastPathComponent())
    }

    func forget() {
        dismissed()
        try? FileManager.default.removeItem(at: folder)
    }

    /// (--forget: the next version has it now.) While macOS asks for the keychain's password it can't be done, and "Forget everything" must not
    /// wait for that: then the item stays. It opens nothing without the file, and the next one we write takes its place.
    @discardableResult
    func dismissed() -> Bool {
        guard keychain != nil, let me = Gaze.hash(getpid()).map(Self.words) else { return false }
        guard Self.switching.lock(before: Date().addingTimeInterval(0.5)) else { return false }
        return Self.switched(true) { SecItemDelete(item(me) as CFDictionary) == errSecSuccess }
    }

    /// nil: this build has no certificate. Throws when it has one, but the app on the disk isn't this one, whole and ours: then nothing is kept
    /// at all, rather than less safely.
    func me() throws -> String? {
        guard let me = Gaze.hash(getpid()).map(Self.words), let found = Self.code(Bundle.main.bundleURL, "cdhash H\"\(me)\"") else { throw SafeError.unsure }
        if found.flags & SecCodeSignatureFlags.adhoc.rawValue != 0 { return nil }          // (the hash is of these flags too: nobody can change them)
        guard Self.code(Bundle.main.bundleURL, "\(rule) and cdhash H\"\(me)\"") != nil else { throw SafeError.unsure }
        return me
    }

    // --- the keychain

    private func item(_ name: String) -> [CFString: Any] {
        [kSecClass: kSecClassGenericPassword, kSecAttrService: Self.service, kSecAttrAccount: name, kSecMatchSearchList: keychain.map { [$0] } ?? []]
    }

    /// Without a question from macOS: it would only come when the item is not ours to read. The switch is for the whole program, so it goes back.
    private static let switching = NSRecursiveLock()
    private static func quietly<T>(_ isQuiet: Bool = true, _ work: () -> T) -> T {
        switching.lock()
        return switched(isQuiet, work)
    }

    /// (with `switching` locked)
    private static func switched<T>(_ isQuiet: Bool, _ work: () -> T) -> T {
        defer { switching.unlock() }
        var was: DarwinBoolean = true
        SecKeychainGetUserInteractionAllowed(&was)
        SecKeychainSetUserInteractionAllowed(!isQuiet)
        defer { SecKeychainSetUserInteractionAllowed(was.boolValue) }
        return work()
    }

    func read(_ name: String) -> Said {
        guard keychain != nil else { return .silent }
        return Self.quietly {
            var found: CFTypeRef?
            switch SecItemCopyMatching(item(name).merging([kSecReturnData: true]) { $1 } as CFDictionary, &found) {
            case errSecSuccess: return (found as? Data).map { $0.count == 32 ? .half($0) : .gone } ?? .gone
            case errSecItemNotFound: return .gone
            default: return .silent
            }
        }
    }

    func write(_ half: Data, _ name: String) -> Bool {
        guard let keychain else { return false }
        return Self.quietly {
            SecItemDelete(item(name) as CFDictionary)
            var new = item(name)
            new[kSecMatchSearchList] = nil
            new[kSecUseKeychain] = keychain
            return SecItemAdd(new.merging([kSecAttrLabel: Self.service, kSecValueData: half]) { $1 } as CFDictionary, nil) == errSecSuccess && read(name) == .half(half)
        }
    }

    /// It is open from logging in on, unless the user wants it otherwise.
    func open(asking: Bool) throws {
        var state: SecKeychainStatus = 0
        guard let keychain, SecKeychainGetStatus(keychain, &state) == errSecSuccess else { throw SafeError.locked }
        if state & kSecUnlockStateStatus != 0 { return }
        guard asking, Self.quietly(false, { SecKeychainUnlock(keychain, 0, nil, false) }) == errSecSuccess else { throw SafeError.locked }
    }

    // --- the copy that the next version will ask: keeper/<code hash>/MintFace.app

    /// Copies that were not finished, by a program that has ended since.
    func sweep() {
        for name in (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? [] where name.hasPrefix(".new-") {
            if let pid = pid_t(name.dropFirst(5)), pid != getpid(), kill(pid, 0) != 0, errno == ESRCH { try? FileManager.default.removeItem(at: folder.appendingPathComponent(name)) }
        }
    }

    func leaveCopy(_ me: String) -> Bool {
        let files = FileManager.default, from = Bundle.main.bundleURL, place = folder.appendingPathComponent(me), app = place.appendingPathComponent(from.lastPathComponent)
        let whole = "\(rule) and cdhash H\"\(me)\""
        sweep()
        if files.fileExists(atPath: app.path), Self.code(app, whole) != nil { return true }
        let new = folder.appendingPathComponent(".new-\(getpid())")
        defer { try? files.removeItem(at: new) }
        do {
            try? files.removeItem(at: new)
            try files.createDirectory(at: new, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            try files.copyItem(at: from, to: new.appendingPathComponent(from.lastPathComponent))
            guard Self.code(new.appendingPathComponent(from.lastPathComponent), whole) != nil else { return false }     // (an update went in meanwhile)
            try? files.removeItem(at: place)
            try files.moveItem(at: new, to: place)
        } catch { return false }
        return true
    }

    // --- asking the copy

    private static func words(_ hash: [UInt8]) -> String { hash.map { String(format: "%02x", $0) }.joined() }

    /// The code hash of the program there and the flags it was signed with, when it is whole and `rule` is true of it.
    private static func code(_ app: URL, _ rule: String) -> (hash: [UInt8], flags: UInt32)? {
        var file: SecStaticCode?, wanted: SecRequirement?, about: CFDictionary?
        guard SecStaticCodeCreateWithPath(app as CFURL, [], &file) == errSecSuccess, let file, SecRequirementCreateWithString(rule as CFString, [], &wanted) == errSecSuccess,
              SecStaticCodeCheckValidity(file, SecCSFlags(rawValue: kSecCSStrictValidate), wanted) == errSecSuccess,
              SecCodeCopySigningInformation(file, [], &about) == errSecSuccess, let about = about as? [CFString: Any],
              let hash = about[kSecCodeInfoUnique] as? Data, let flags = about[kSecCodeInfoFlags] as? UInt32 else { return nil }
        return ([UInt8](hash), flags)
    }

    /// Starts a copy that is really one of ours. (As itself, not as a part of Mint: it gets none of Mint's permissions.) -> what it said, and how it
    /// ended; nil: it was stopped, or never began. The first start of a program can take long, while macOS looks through it.
    private static func run(_ app: URL, _ rule: String, _ words: [String], _ meanwhile: @escaping @Sendable () -> Void = {}) -> (said: Data, end: Int32)? {
        guard let hash = code(app, rule)?.hash, let program = Bundle(url: app)?.executablePath else { return nil }
        let said = Pipe()
        guard let pid = Gaze.start(program, words, input: nil, output: said.fileHandleForWriting.fileDescriptor) else { return nil }
        try? said.fileHandleForWriting.close()
        guard Gaze.hash(pid) == hash else {
            kill(pid, SIGKILL)
            var state: Int32 = 0
            waitpid(pid, &state, 0)
            return nil
        }
        kill(pid, SIGCONT)
        let late = DispatchWorkItem { kill(pid, SIGKILL) }
        DispatchQueue.global().asyncAfter(deadline: .now() + 45, execute: late)
        DispatchQueue.global(qos: .userInitiated).async(execute: meanwhile)
        let data = said.fileHandleForReading.readDataToEndOfFile()
        late.cancel()
        var state: Int32 = 0
        waitpid(pid, &state, 0)
        return state & 0x7F == 0 ? (data, (state >> 8) & 0xFF) : nil
    }

    func ask(_ older: Older) -> Said {
        guard Self.code(older.app, rule) != nil else { return .gone }           // (not ours, or not whole: it never will)
        let mine = P256.KeyAgreement.PrivateKey(), name = "\(Self.service).\(UUID().uuidString)".replacingOccurrences(of: " ", with: "-")
        let shown = mine.publicKey.x963Representation
        guard let (sealed, end) = Self.run(older.app, rule, ["--hand-over", name], { Post.send(shown, to: name, seconds: 30) }) else { return .silent }
        if end == Self.gone { return .gone }
        guard end == 0, sealed.count > 65,
              let theirs = try? P256.KeyAgreement.PublicKey(x963Representation: sealed.prefix(65)), let secret = try? mine.sharedSecretFromKeyAgreement(with: theirs),
              let box = try? AES.GCM.SealedBox(combined: sealed.dropFirst(65)), let half = try? AES.GCM.open(box, using: Self.key(secret, name)), half.count == 32 else { return .silent }
        return .half(half)
    }

    private static func key(_ secret: SharedSecret, _ name: String) -> SymmetricKey {
        secret.hkdfDerivedSymmetricKey(using: SHA256.self, salt: Data(name.utf8), sharedInfo: Data("mint-face-hand-over".utf8), outputByteCount: 32)
    }

    // --- and as that copy (main.swift)

    /// Whoever starts this gets something only if a Mint Face ID of ours asked for it, and only that one can read it. -> how to end
    func handOver(_ name: String) -> Int32 {
        var none = rlimit(rlim_cur: 0, rlim_max: 0)
        setrlimit(RLIMIT_CORE, &none)
        guard let me = Gaze.hash(getpid()).map(Self.words) else { return 1 }
        guard case .half(let half) = read(me) else { return read(me) == .gone ? Self.gone : 1 }
        guard let asked = Post.wait(name, seconds: 10), Self.isOurs(asked.sender, rule),
              let theirs = try? P256.KeyAgreement.PublicKey(x963Representation: asked.words) else { return 1 }
        let mine = P256.KeyAgreement.PrivateKey()
        guard let secret = try? mine.sharedSecretFromKeyAgreement(with: theirs), let box = try? AES.GCM.seal(half, using: Self.key(secret, name)) else { return 1 }
        return (try? FileHandle.standardOutput.write(contentsOf: mine.publicKey.x963Representation + box.combined!)) != nil ? 0 : 1
    }

    /// The process that sent it, as it was then: a program that has become another one since is not found.
    static func isOurs(_ sender: audit_token_t, _ rule: String) -> Bool {
        var who: SecCode?, wanted: SecRequirement?
        let token = withUnsafeBytes(of: sender) { Data($0) }
        return SecCodeCopyGuestWithAttributes(nil, [kSecGuestAttributeAudit: token] as CFDictionary, [], &who) == errSecSuccess && who != nil
            && SecRequirementCreateWithString(rule as CFString, [], &wanted) == errSecSuccess && SecCodeCheckValidity(who!, [], wanted) == errSecSuccess
    }
}

@_silgen_name("bootstrap_register") private func register(_ bootstrap: mach_port_t, _ name: UnsafePointer<CChar>, _ port: mach_port_t) -> kern_return_t
@_silgen_name("bootstrap_look_up") private func lookUp(_ bootstrap: mach_port_t, _ name: UnsafePointer<CChar>, _ port: UnsafeMutablePointer<mach_port_t>) -> kern_return_t

/// One Mach message: 65 bytes, and who sent them.
enum Post {
    private static let head = MemoryLayout<mach_msg_header_t>.size, room = 68, about = MemoryLayout<mach_msg_audit_trailer_t>.size

    /// Where macOS keeps the names of ports.
    private static var names: mach_port_t {
        var port = mach_port_t(MACH_PORT_NULL)
        task_get_special_port(mach_task_self_, TASK_BOOTSTRAP_PORT, &port)
        return port
    }

    /// Waits for the port to be there: the other program has only just been started.
    @discardableResult
    static func send(_ words: Data, to name: String, seconds: Double = 8) -> Bool {
        guard words.count == 65 else { return false }
        var port = mach_port_t(MACH_PORT_NULL)
        let end = Date().addingTimeInterval(seconds)
        while lookUp(names, name, &port) != KERN_SUCCESS {
            guard Date() < end else { return false }
            usleep(10_000)
        }
        defer { mach_port_deallocate(mach_task_self_, port) }
        let message = UnsafeMutableRawPointer.allocate(byteCount: head + room, alignment: 8)
        defer { message.deallocate() }
        message.initializeMemory(as: UInt8.self, repeating: 0, count: head + room)
        let header = message.assumingMemoryBound(to: mach_msg_header_t.self)
        header.pointee.msgh_bits = mach_msg_bits_t(MACH_MSG_TYPE_COPY_SEND)
        header.pointee.msgh_size = mach_msg_size_t(head + room)
        header.pointee.msgh_remote_port = port
        header.pointee.msgh_id = 1
        words.withUnsafeBytes { (message + head).copyMemory(from: $0.baseAddress!, byteCount: 65) }
        return mach_msg(header, MACH_SEND_MSG | MACH_SEND_TIMEOUT, mach_msg_size_t(head + room), 0, 0, 2000, 0) == KERN_SUCCESS
    }

    static func wait(_ name: String, seconds: Double) -> (words: Data, sender: audit_token_t)? {
        var port = mach_port_t(MACH_PORT_NULL)
        guard mach_port_allocate(mach_task_self_, MACH_PORT_RIGHT_RECEIVE, &port) == KERN_SUCCESS,
              mach_port_insert_right(mach_task_self_, port, port, mach_msg_type_name_t(MACH_MSG_TYPE_MAKE_SEND)) == KERN_SUCCESS,
              register(names, name, port) == KERN_SUCCESS else { return nil }
        let size = head + room + about, message = UnsafeMutableRawPointer.allocate(byteCount: size, alignment: 8)
        defer { message.deallocate() }
        let header = message.assumingMemoryBound(to: mach_msg_header_t.self)
        let options = MACH_RCV_MSG | MACH_RCV_TIMEOUT | (3 << 24)           // (a trailer with the sender's audit token)
        guard mach_msg(header, options, 0, mach_msg_size_t(size), port, mach_msg_timeout_t(seconds * 1000), 0) == KERN_SUCCESS,
              header.pointee.msgh_size == mach_msg_size_t(head + room), header.pointee.msgh_bits & 0x8000_0000 == 0 else { return nil }     // (not a complex one)
        let trailer = (message + head + room).loadUnaligned(as: mach_msg_audit_trailer_t.self)
        guard trailer.msgh_trailer_type == 0, trailer.msgh_trailer_size >= about else { return nil }
        return (Data(bytes: message + head, count: 65), trailer.msgh_audit)
    }
}
