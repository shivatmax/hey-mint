// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
import Foundation

let words = CommandLine.arguments
switch words.dropFirst().first {
case "--eye": Eye.run()
case "--hand-over" where words.count == 3: exit(Keeper(FileManager.default.temporaryDirectory).handOver(words[2]))       // (the next version asks: Half.swift)
case "--forget": exit(Keeper(FileManager.default.temporaryDirectory).dismissed() ? 0 : 1)
default: Mint.run { FaceID() }
}
