// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Where the faces and the Mac's password are kept: one file that only this Mac can open, and only after Touch ID or the password.
//
// The key is made in the Secure Enclave and never leaves it; macOS asks for the person before the chip uses it. To write, its
// public half is enough, so saving asks nothing. A copy of the file is worthless on another Mac.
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
/// unsure: macOS could not check that password just now.
/// cancelled: the person said no. interrupted: nobody did; macOS took its question away (the Mac was locked under it).
enum SafeError: Error, Equatable { case noChip, damaged, refused, cancelled, interrupted, notOurs, noPassword, unsure }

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
    private struct File: Codable { var version = 1; var key: Data; var open: Data; var once: Data; var box: Data }
    private static let use = Data("mint-face-1".utf8)

    private let file: URL
    private let make: () throws -> Lock
    private let find: (Data, LAContext) throws -> Lock
    private let isPassword: (Data) -> Bool?                 // nil: macOS could not say
    /// Only "these credentials are invalid" says that a password is wrong. A locked account, a server that is away or a
    /// directory that does not answer says nothing about it, and must never make anyone throw their faces away.
    static func meansWrong(_ error: NSError) -> Bool? { error.code == Int(kODErrorCredentialsInvalid.rawValue) ? false : nil }
    private var known: (kept: Data, open: P256.KeyAgreement.PublicKey)?         // the key of a file that was opened, or that we made

    init(_ folder: URL, make: @escaping () throws -> Lock = { try Chip() }, find: @escaping (Data, LAContext) throws -> Lock = { try Chip(kept: $0, asking: $1) },
         isPassword: @escaping (Data) -> Bool?) {
        file = folder.appendingPathComponent("safe")
        self.make = make
        self.find = find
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
    func open(_ context: LAContext) throws -> Contents {
        guard let raw = try? Data(contentsOf: file), let saved = try? JSONDecoder().decode(File.self, from: raw), saved.version == 1,
              let once = try? P256.KeyAgreement.PublicKey(x963Representation: saved.once) else { throw SafeError.damaged }
        let secret: SharedSecret
        do { secret = try find(saved.key, context).secret(with: once, asking: context) } catch let error as NSError {
            if error.domain == LAError.errorDomain { throw Self.meaning(LAError.Code(rawValue: error.code)) }
            throw SafeError.damaged
        }
        guard let box = try? AES.GCM.SealedBox(combined: saved.box),
              let plain = try? AES.GCM.open(box, using: Self.key(secret, saved.once), authenticating: Self.use + saved.open),
              let contents = try? JSONDecoder().decode(Contents.self, from: plain),
              let open = try? P256.KeyAgreement.PublicKey(x963Representation: saved.open) else { throw SafeError.damaged }
        guard let password = contents.password else { throw SafeError.notOurs }
        guard let right = isPassword(password) else { throw SafeError.unsure }
        guard right else { throw SafeError.notOurs }
        known = (saved.key, open)
        return contents
    }

    /// Asks nothing. The first time it makes the key.
    func save(_ contents: Contents) throws {
        guard contents.password != nil else { throw SafeError.noPassword }
        if known == nil {
            let lock = try make()
            known = (lock.kept, lock.open)
        }
        let (kept, open) = known!
        let once = P256.KeyAgreement.PrivateKey(), shown = once.publicKey.x963Representation
        let key = Self.key(try once.sharedSecretFromKeyAgreement(with: open), shown)
        let box = try AES.GCM.seal(JSONEncoder().encode(contents), using: key, authenticating: Self.use + open.x963Representation)
        let raw = try JSONEncoder().encode(File(key: kept, open: open.x963Representation, once: shown, box: box.combined!))
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try raw.write(to: file, options: [.atomic])
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        var place = file
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? place.setResourceValues(values)
    }

    func destroy() {
        known = nil
        try? FileManager.default.removeItem(at: file)
    }

    private static func key(_ secret: SharedSecret, _ once: Data) -> SymmetricKey {
        secret.hkdfDerivedSymmetricKey(using: SHA256.self, salt: once, sharedInfo: use, outputByteCount: 32)
    }
}
