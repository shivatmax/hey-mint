// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Where the faces and the Mac's password are kept: one file that only this Mac can open, and only after Touch ID or the password.
//
// The key is made in the Secure Enclave and never leaves it; macOS asks for the person before the chip uses it. To write, its
// public half is enough, so saving asks nothing. A copy of the file is worthless on another Mac. The chip doesn't ask which program wants
// it, so there is a second secret that only Mint Face ID gets (Half.swift): it takes both. A file of version 1 has only the chip's; it is
// written anew as soon as it was opened.
//
// Anyone who can write files here could make a whole new one, with a key and a face of their own. So a file counts only if the password
// in it is this Mac's (whoever knows that needs no face), nothing is kept before there is one, and the key a file names is used again
// only after that file was opened. What this can't tell: an older file of our own that someone kept and puts back, with a face since removed.

import CryptoKit
import Foundation
@preconcurrency import LocalAuthentication
import OpenDirectory

struct Contents: Codable, Equatable {
    var people: [Person] = []
    var password: Data?
    var cameras: [String] = []              // models of the cameras a face was learned with; the Mac's own one always counts
    var fast = false                        // the owner agreed to unlock without a blink
}

/// notOurs: the password in it is not (or no longer) this Mac's.
/// unsure: macOS could not check that password just now, or the version before this one did not hand over its half of the key.
/// lost: the other half of the key is gone. locked: it is in the keychain, and that is locked.
/// cancelled: the person said no. interrupted: nobody did; macOS took its question away (the Mac was locked under it).
enum SafeError: Error, Equatable { case noChip, damaged, refused, cancelled, interrupted, notOurs, noPassword, unsure, lost, locked }

/// What the safe needs of a key: so that Tests/ can use one that asks nobody.
protocol Lock {
    var kept: Data { get }                  // what is stored of it: useless without the chip
    var open: P256.KeyAgreement.PublicKey { get }
    func secret(with other: P256.KeyAgreement.PublicKey, asking context: LAContext) throws -> SharedSecret
}

struct Chip: Lock {
    private let key: SecureEnclave.P256.KeyAgreement.PrivateKey

    init() throws {
        guard SecureEnclave.isAvailable,
              let rule = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly, [.privateKeyUsage, .userPresence], nil)
        else { throw SafeError.noChip }
        do { key = try SecureEnclave.P256.KeyAgreement.PrivateKey(accessControl: rule) } catch { throw SafeError.noChip }
    }

    init(kept: Data, asking context: LAContext) throws { key = try SecureEnclave.P256.KeyAgreement.PrivateKey(dataRepresentation: kept, authenticationContext: context) }

    var kept: Data { key.dataRepresentation }
    var open: P256.KeyAgreement.PublicKey { key.publicKey }
    func secret(with other: P256.KeyAgreement.PublicKey, asking context: LAContext) throws -> SharedSecret {
        try Chip(kept: kept, asking: context).key.sharedSecretFromKeyAgreement(with: other)
    }
}

final class Safe: @unchecked Sendable {
    private struct File: Codable { var version: Int; var key: Data; var open: Data; var once: Data; var box: Data }
    private static let use = [1: Data("mint-face-1".utf8), 2: Data("mint-face-2".utf8)]

    private let file: URL
    private let make: () throws -> Lock
    private let find: (Data, LAContext) throws -> Lock
    private let halves: Halves
    private let lock = NSRecursiveLock()                    // opening waits for the user on another thread, who may press "Forget everything" meanwhile
    private var forgets = 0
    /// Why a file of version 1 couldn't be written anew when it was opened: the chip alone still opens it.
    private(set) var notMoved: SafeError?
    private var half: Data?                                 // of a file that was opened, or that we made
    private let isPassword: (Data) -> Bool?                 // nil: macOS could not say
    /// Only "these credentials are invalid" says that a password is wrong. A locked account, a server that is away or a
    /// directory that does not answer says nothing about it, and must never make anyone throw their faces away.
    static func meansWrong(_ error: NSError) -> Bool? { error.code == Int(kODErrorCredentialsInvalid.rawValue) ? false : nil }
    private var known: (kept: Data, open: P256.KeyAgreement.PublicKey)?         // the key of a file that was opened, or that we made

    init(_ folder: URL, make: @escaping () throws -> Lock = { try Chip() }, find: @escaping (Data, LAContext) throws -> Lock = { try Chip(kept: $0, asking: $1) },
         halves: Halves = NoHalves(), isPassword: @escaping (Data) -> Bool?) {
        file = folder.appendingPathComponent("safe")
        self.make = make
        self.find = find
        self.halves = halves
        self.isPassword = isPassword
    }

    var exists: Bool { FileManager.default.fileExists(atPath: file.path) }

    static func meaning(_ code: LAError.Code?) -> SafeError {
        switch code {
        case .userCancel: return .cancelled
        case .systemCancel, .appCancel, .notInteractive: return .interrupted
        default: return .refused
        }
    }

    /// Asks for Touch ID or the password (macOS does). Waits for the answer: not on the main thread.
    /// `asking`: the user pressed something, so macOS may also ask to open a locked keychain.
    func open(_ context: LAContext, asking: Bool = false) throws -> Contents {
        let before = lock.withLock { forgets }
        guard let raw = try? Data(contentsOf: file), let saved = try? JSONDecoder().decode(File.self, from: raw), let use = Self.use[saved.version],
              let once = try? P256.KeyAgreement.PublicKey(x963Representation: saved.once) else { throw SafeError.damaged }
        var half = saved.version == 1 ? nil : try halves.find(asking: asking, not: [])          // (before anyone is asked for a finger)
        guard saved.version == 1 || half != nil else { throw SafeError.lost }
        let secret: SharedSecret
        do { secret = try find(saved.key, context).secret(with: once, asking: context) } catch let error as NSError {
            if error.domain == LAError.errorDomain { throw Self.meaning(LAError.Code(rawValue: error.code)) }
            throw SafeError.damaged
        }
        guard let box = try? AES.GCM.SealedBox(combined: saved.box) else { throw SafeError.damaged }
        var plain: Data?, others: [Data] = []
        while true {                                            // (an older version may have left another half than the one that is right)
            plain = try? AES.GCM.open(box, using: Self.key(secret, saved.once, half, use), authenticating: use + saved.open)
            guard plain == nil, let wrong = half else { break }
            others.append(wrong)
            half = try halves.find(asking: false, not: others)
            if half == nil { break }
        }
        guard let plain,
              let contents = try? JSONDecoder().decode(Contents.self, from: plain),
              let open = try? P256.KeyAgreement.PublicKey(x963Representation: saved.open) else { throw SafeError.damaged }
        var isOurs = false
        try lock.withLock {
            guard forgets == before else { throw SafeError.cancelled }
            isOurs = half.map(halves.keep) ?? false             // (only now: it is the right one)
        }
        if saved.version == 1 { try? halves.unlock(asking: asking) }        // (nor this: it may wait for the person)
        if isOurs { halves.tidy() }                             // (not under the lock: "Forget everything" would have to wait for it)
        guard let password = contents.password else { throw SafeError.notOurs }
        guard let right = isPassword(password) else { throw SafeError.unsure }
        guard right else { throw SafeError.notOurs }
        try lock.withLock {
            guard forgets == before else { throw SafeError.cancelled }
            (known, self.half) = ((saved.key, open), half)
            notMoved = nil
            if saved.version == 1 {                                             // (if it can't be now: the next time)
                do { try save(contents, asking: false) } catch { notMoved = error as? SafeError ?? .unsure }
            }
        }
        return contents
    }

    /// Asks for no finger. The first time it makes the key, and then macOS may ask to open a locked keychain (`asking`: the user is there).
    func save(_ contents: Contents, asking: Bool = true) throws {
        guard contents.password != nil else { throw SafeError.noPassword }
        lock.lock()
        defer { lock.unlock() }
        if known == nil {
            let lock = try make()
            known = (lock.kept, lock.open)
        }
        if half == nil { half = try halves.make(asking: asking) }
        let (kept, open) = known!, version = half == nil ? 1 : 2, use = Self.use[version]!
        let once = P256.KeyAgreement.PrivateKey(), shown = once.publicKey.x963Representation
        let key = Self.key(try once.sharedSecretFromKeyAgreement(with: open), shown, half, use)
        let box = try AES.GCM.seal(JSONEncoder().encode(contents), using: key, authenticating: use + open.x963Representation)
        let raw = try JSONEncoder().encode(File(version: version, key: kept, open: open.x963Representation, once: shown, box: box.combined!))
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try raw.write(to: file, options: [.atomic])
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        var place = file
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? place.setResourceValues(values)
        notMoved = nil
    }

    func destroy() {
        lock.lock()
        defer { lock.unlock() }
        forgets += 1
        (known, half, notMoved) = (nil, nil, nil)
        halves.forget()
        try? FileManager.default.removeItem(at: file)
    }

    private static func key(_ secret: SharedSecret, _ once: Data, _ half: Data?, _ use: Data) -> SymmetricKey {
        guard let half else { return secret.hkdfDerivedSymmetricKey(using: SHA256.self, salt: once, sharedInfo: use, outputByteCount: 32) }
        let both = secret.withUnsafeBytes { SymmetricKey(data: Data($0) + half) }
        return HKDF<SHA256>.deriveKey(inputKeyMaterial: both, salt: once, info: use, outputByteCount: 32)
    }
}
