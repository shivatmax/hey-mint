// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The pictures of the windows that show, taken anew each time. macOS drops the picture of a window on a desktop that wasn't
// visited for a while; for those a small one stays from when the window was last in use. In memory only, and few.

import AppKit
import ImageIO
import UniformTypeIdentifiers

@MainActor
final class Pictures {
    private var kept: [CGWindowID: CGImage] = [:]          // what shows now, and for a moment after
    private var before: [CGWindowID: Data] = [:]           // the small ones (JPEG, some 20 KB each)
    private var order: [CGWindowID] = []                   // the oldest of them first
    private var users = 0
    private var round = 0
    private static let most = 40
    nonisolated private static let small = CGSize(width: 640, height: 400)
    private static let queue = DispatchQueue(label: "pictures", qos: .userInitiated)

    subscript(_ id: CGWindowID) -> CGImage? { kept[id] ?? before[id].flatMap(Pictures.open) }

    func begin() { users += 1 }

    /// Nothing shows them any more: they go after a few seconds, so that the next look has them at once.
    func end() {
        users = max(0, users - 1)
        round += 1
        let now = round
        DispatchQueue.main.asyncAfter(deadline: .now() + 8) { [weak self] in
            guard let self, self.users == 0, self.round == now else { return }
            self.kept = [:]
        }
    }

    /// Take new ones of these windows and hand each to its card. `still`: the panel shows the same cards.
    func take(for cards: [Card], still: @escaping @MainActor () -> Bool) {
        let scale = NSScreen.main?.backingScaleFactor ?? 2
        for card in cards {
            let id = card.shows.id
            let size = CGSize(width: card.frame.width * scale, height: (card.frame.height - Card.text) * scale)
            Pictures.queue.async { [weak self, weak card] in
                let image = autoreleasepool { Windows.picture(id, size) }
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        guard let self, let image, self.users > 0 else { return }
                        self.kept[id] = image
                        if still() { card?.show(image) }
                    }
                }
            }
        }
    }

    /// The user leaves this window: a small picture stays, for when macOS has none.
    func remember(_ id: CGWindowID) {
        guard id != 0 else { return }
        let now = era
        Pictures.queue.async { [weak self] in
            guard let data = autoreleasepool(invoking: { Windows.picture(id, Pictures.small).flatMap(Pictures.pack) }) else { return }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, self.era == now else { return }
                    self.before[id] = data
                    self.order.removeAll { $0 == id }
                    self.order.append(id)
                    while self.order.count > Pictures.most { self.before[self.order.removeFirst()] = nil }
                }
            }
        }
    }

    func forget() { before = [:]; order = []; era += 1 }
    private var era = 0

    nonisolated private static func pack(_ image: CGImage) -> Data? {
        let data = NSMutableData()
        guard let out = CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(out, image, [kCGImageDestinationLossyCompressionQuality: 0.6] as CFDictionary)
        return CGImageDestinationFinalize(out) ? data as Data : nil
    }

    nonisolated private static func open(_ data: Data) -> CGImage? {
        CGImageSourceCreateWithData(data as CFData, nil).flatMap { CGImageSourceCreateImageAtIndex($0, 0, nil) }
    }
}
