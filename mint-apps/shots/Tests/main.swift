// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// `python scripts/mint_apps.py test shots`: takes no picture of the screen, shows nothing, and uses clipboards and folders of its own.

import AppKit

nonisolated(unsafe) var failed = 0, passed = 0
func check(_ right: Bool, _ words: String, line: Int = #line) {
    if right { passed += 1 } else { failed += 1; print("FAILED line \(line): \(words)") }
}

let words = Array(CommandLine.arguments.dropFirst())
if words.first == "--job" { Job.run(Array(words.dropFirst())) }              // (reading is done by a program of its own: here this one)

MainActor.assumeIsolated {
    NSApplication.shared.setActivationPolicy(.prohibited)
    markTests()
    canvasTests()
    editorTests()
    pickTests()
    if let folder = ProcessInfo.processInfo.environment["SHOTS_LOOK"] { look(URL(fileURLWithPath: folder)) }
}
Task { @MainActor in
    await keepTests()
    await cardTests()
    await readTests()
    await keyTests()
    await hurryTests()
    await lateTests()
    await brokenTests()
    await gifTests()
    pageTests()
    oddTests()
    walkTests()
    privateTests()
    try? FileManager.default.removeItem(at: place("x").deletingLastPathComponent())
    print("Mint Shots: \(passed) checks passed" + (failed > 0 ? ", \(failed) FAILED" : ""))
    exit(failed > 0 ? 1 : 0)
}
RunLoop.main.run()
