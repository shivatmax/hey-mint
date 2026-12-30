// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import Foundation

if CommandLine.arguments.dropFirst().first == "--window" { Room.run(URL(fileURLWithPath: CommandLine.arguments.last!, isDirectory: true)) } else { Mint.run { Keyboard() } }
