// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import Foundation

/// Where `mint --say` leaves a request (mint/core/say_box.py): small files in a folder only this user can open. The Ear never
/// reads the words. It looks whether something waits, to start Mint for it; Mint reads it once it is up.
enum SayBox {
    static let maxAge: TimeInterval = 180         // say_box.MAX_AGE

    static let folder: String = {
        // The user's own temporary folder from the system, not $TMPDIR (a terminal may have changed that).
        var buffer = [CChar](repeating: 0, count: Int(PATH_MAX))
        let length = confstr(_CS_DARWIN_USER_TEMP_DIR, &buffer, buffer.count)
        return (length > 0 && length <= buffer.count ? String(cString: buffer) : "/tmp/") + "/hey-mint-say-\(getuid())"
    }()

    private static func requests(in folder: String) -> [String] {
        var info = stat()
        guard lstat(folder, &info) == 0, info.st_mode & S_IFMT == S_IFDIR, info.st_uid == getuid(), info.st_mode & 0o077 == 0 else { return [] }
        return ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? [])
            .filter { $0.hasSuffix(".txt") && !$0.hasPrefix(".") }.map { folder + "/" + $0 }
    }

    /// Does a request wait that is still worth starting Mint for?
    static func waiting(in folder: String = folder) -> Bool {
        requests(in: folder).contains { path in
            var info = stat()
            guard lstat(path, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_uid == getuid() else { return false }
            return Date().timeIntervalSince1970 - Double(info.st_mtimespec.tv_sec) <= maxAge
        }
    }

    /// Nobody will answer them ("Notch and chat" is off): not kept for later.
    static func clear(in folder: String = folder) {
        for path in requests(in: folder) { unlink(path) }
    }
}
