// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit

let words = Array(CommandLine.arguments.dropFirst())
if words.first == "--job" { Job.run(Array(words.dropFirst())) }
Mint.run { Shots() }
