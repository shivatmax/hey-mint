// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
import Foundation

// (with --window it is the other half: everything that can be seen, in a process that ends with its window)
if CommandLine.arguments.contains("--window") { Mint.run { Studio() } } else { Mint.run { Keeper() } }
