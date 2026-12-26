// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
import AppKit

@MainActor
final class Widgets: MintApp {
    private var board: Board?

    func start(_ mint: Mint) {
        let board = Board(mint.data, settings: mint.settings, openSettings: { mint.openSettings() }, status: { mint.status($0, needs: $1) })
        self.board = board
        if board.open() {                               // the first time: a few to begin with, and all the others to choose from
            for key in ["clock", Battery.now() == nil ? "storage" : "battery", "year"] { Kind.of(key).map { board.add($0) } }
            board.openGallery()
        }
    }

    func changed(_ settings: Settings) { board?.changed(settings) }

    func run(_ command: String, keys: String) {
        switch command {
        case "gallery": board?.openGallery()
        case "theme": board?.openGallery(.theme)
        case "front": board.map { $0.front(!$0.inFront) }
        case "toggle": board?.toggle()
        case "hide": board?.hide(true)
        case "show": board?.hide(false)
        default: break
        }
    }

    func stop() { board?.stop() }
}

Mint.run { Widgets() }
