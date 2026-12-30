// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import Foundation

/// Mint and Mint Lite run with the permissions given to this app. Whoever opens the app chooses its environment
/// (`open --env`, `launchctl setenv`), and these variables make Python or the system's loader run code from somewhere else:
/// they are never passed on. The downloaded app (`packaged`) passes on only what a login gives, and keys and proxies: PATH, HOME,
/// MINT_ENGINE, NODE_OPTIONS and many more decide which program a child runs. Mint's own settings are in settings.json and .env.
func pythonEnvironment(_ inherited: [String: String] = ProcessInfo.processInfo.environment, packaged: Bool = false) -> [String: String] {
    let safe = inherited.filter { name, _ in
        !name.hasPrefix("PYTHON") && !name.hasPrefix("DYLD_") && !name.hasPrefix("__PYVENV") && !name.hasPrefix("__XPC_DYLD_")
    }
    guard packaged else { return safe }
    let kept: Set<String> = ["USER", "LOGNAME", "LANG", "TZ", "SSH_AUTH_SOCK", "COMMAND_MODE", "XPC_FLAGS", "XPC_SERVICE_NAME",
                             "__CFBundleIdentifier", "__CF_USER_TEXT_ENCODING", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS"]
    var clean = safe.filter { name, _ in
        kept.contains(name) || name.hasPrefix("LC_") || name.hasSuffix("_API_KEY") || name.lowercased().hasSuffix("_proxy")
    }
    clean["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    if let user = getpwuid(getuid()) {
        clean["HOME"] = String(cString: user.pointee.pw_dir)
        clean["SHELL"] = String(cString: user.pointee.pw_shell)
    }
    var folder = [CChar](repeating: 0, count: Int(PATH_MAX))
    if confstr(_CS_DARWIN_USER_TEMP_DIR, &folder, folder.count) > 0 { clean["TMPDIR"] = String(cString: folder) }
    return clean
}

/// What Mint gets of `open --args …`: test aids (`--tool`, `--script`, `--allow-shell`) run with this app's permissions, so the
/// downloaded app takes none.
func mintArguments(_ given: [String], packaged: Bool) -> [String] {
    packaged ? [] : Array(given.dropFirst())
}

/// A variable that only tests set; the downloaded app doesn't look.
func testSetting(_ name: String, packaged: Bool) -> String? {
    packaged ? nil : ProcessInfo.processInfo.environment[name]
}

/// Was this process started by another one of the same program (the Ear starting its listener), and not by `open`?
func startedByItself() -> Bool {
    var mine = [CChar](repeating: 0, count: 4096), parent = mine
    guard proc_pidpath(getpid(), &mine, UInt32(mine.count)) > 0, proc_pidpath(getppid(), &parent, UInt32(parent.count)) > 0 else { return false }
    return String(cString: mine) == String(cString: parent)
}

/// The process at the other end of a Unix socket, from the kernel and not from its own word. 0: unknown.
func peerProcess(_ fd: Int32) -> pid_t {
    var pid: pid_t = 0
    var size = socklen_t(MemoryLayout<pid_t>.size)
    return getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &pid, &size) == 0 ? pid : 0
}
