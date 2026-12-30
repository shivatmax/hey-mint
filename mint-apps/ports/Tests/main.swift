// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// `python scripts/mint_apps.py test ports`: with servers of its own (this program again, with --serve) and a Docker made up on a socket in
// a temporary folder. Nothing of the user's is stopped or asked, and nothing shows. With PORTS_PICTURES=folder the pages are drawn there.

import AppKit

nonisolated(unsafe) var failed = 0, passed = 0
func check(_ right: Bool, _ words: String, line: Int = #line) {
    if right { passed += 1 } else { failed += 1; print("FAILED line \(line): \(words)") }
}

setvbuf(stdout, nil, _IONBF, 0)
if let at = CommandLine.arguments.firstIndex(of: "--serve") { serve(Array(CommandLine.arguments[(at + 1)...])) }
_ = NSApplication.shared
defer { Pretend.sweep() }
whatTests()
safeTests()
macTests()
stopTests()
dockerTests()
machineTests()
serverTests()
sayTests()
MainActor.assumeIsolated {
    modelTests()
    pictures()
}
Pretend.sweep()
print("Mint Ports: \(passed) checks passed" + (failed > 0 ? ", \(failed) FAILED" : ""))
exit(failed > 0 ? 1 : 0)
