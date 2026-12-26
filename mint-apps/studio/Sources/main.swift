// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

switch CommandLine.arguments.dropFirst().first {
case "--studio": Studio.run()
case "--camera": Lens.run()
default: Mint.run { Agent() }
}
