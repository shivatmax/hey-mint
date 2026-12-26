// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
if CommandLine.arguments.dropFirst().first == "--job" { Worker.run() }
Mint.run { Compress() }
