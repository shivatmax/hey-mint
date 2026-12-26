// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import Foundation

/// What is picked in Finder.
enum Finder {
    private static let script = """
    tell application "Finder"
    set out to ""
    repeat with i in (get selection)
    set out to out & POSIX path of (i as alias) & (ASCII character 0)
    end repeat
    return out
    end tell
    """

    /// `refused`: Mint may not ask it.
    static func selected(_ then: @escaping @MainActor ([String], Bool) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let ask = Process(), out = Pipe(), wrong = Pipe()
            ask.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
            ask.arguments = ["-e", script]
            ask.standardOutput = out
            ask.standardError = wrong
            ask.standardInput = FileHandle.nullDevice
            var said = Data(), sorry = Data()
            if (try? ask.run()) != nil {
                DispatchQueue.global().asyncAfter(deadline: .now() + 60) { if ask.isRunning { ask.terminate() } }     // (the first time macOS asks the user)
                said = out.fileHandleForReading.readDataToEndOfFile()
                sorry = wrong.fileHandleForReading.readDataToEndOfFile()
                ask.waitUntilExit()
            }
            var files: [String] = []
            for part in String(decoding: said, as: UTF8.self).split(separator: "\0") where part != "\n" {
                files.append(part.count > 1 && part.hasSuffix("/") ? String(part.dropLast()) : String(part))
            }
            let refused = String(decoding: sorry, as: UTF8.self).contains("-1743")
            DispatchQueue.main.async { MainActor.assumeIsolated { then(files, refused) } }
        }
    }
}
