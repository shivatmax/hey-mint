// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Takes the pictures: every screen as it is at that moment, or one window by itself.

import AppKit
@preconcurrency import ScreenCaptureKit

/// A window as the window server lists it, the front one first. `frame` counts from the main screen's top left corner.
struct Seen: Equatable { let id: CGWindowID, frame: CGRect, layer: Int }

struct Still { let screen: NSScreen, display: CGDirectDisplayID, image: CGImage }

enum Grab {
    static var allowed: Bool { CGPreflightScreenCaptureAccess() }

    /// Mint Shots' own cards and lines: never in a picture. (Pinned pictures and the window for marking up are.)
    @MainActor static var ours: [Int] { NSApp.windows.filter { $0 is GlassPanel || $0 is Outline || $0 is Veil }.map(\.windowNumber).filter { $0 > 0 } }

    private static func config(_ size: CGSize, _ scale: Double) -> SCStreamConfiguration {
        let config = SCStreamConfiguration()
        (config.width, config.height) = (max(1, Int((size.width * scale).rounded())), max(1, Int((size.height * scale).rounded())))
        (config.showsCursor, config.captureResolution, config.colorSpaceName) = (false, .best, CGColorSpace.sRGB)
        return config
    }

    /// The screens, one after the other, the one with the pointer first.
    @MainActor
    static func stills(only: NSScreen? = nil) async throws -> [Still] {
        let hiding = Set(ours), first = NSScreen.under
        var screens: [NSScreen] = NSScreen.screens.filter { $0 == first }
        screens += NSScreen.screens.filter { $0 != first }
        if let only { screens = [only] }
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        var stills: [Still] = []
        for screen in screens {
            guard let display = content.displays.first(where: { $0.displayID == screen.display }) else { continue }
            let filter = SCContentFilter(display: display, excludingWindows: content.windows.filter { hiding.contains(Int($0.windowID)) })
            let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config(filter.contentRect.size, Double(filter.pointPixelScale)))
            stills.append(Still(screen: screen, display: display.displayID, image: image))
        }
        guard !stills.isEmpty else { throw CocoaError(.featureUnsupported) }
        return stills
    }

    /// One window, whole even where others are over it, with clear corners.
    static func window(_ id: CGWindowID) async -> CGImage? {
        guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true), let window = content.windows.first(where: { $0.windowID == id }) else { return nil }
        let filter = SCContentFilter(desktopIndependentWindow: window)
        let config = config(filter.contentRect.size, Double(filter.pointPixelScale))
        (config.ignoreShadowsSingleWindow, config.shouldBeOpaque) = (true, false)
        return try? await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
    }

    static func windows() -> [Seen] {
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return pick(list, own: getpid(), screens: NSScreen.screens.map { CGDisplayBounds($0.display) })
    }

    /// Those a person would call a window: normal ones, panels, menus. Not the menu bar, the Dock, or clear sheets some apps lay over everything.
    static func pick(_ list: [[String: Any]], own: pid_t, screens: [CGRect]) -> [Seen] {
        let kinds: Set<Int> = [0, 3, 8, 19, 23, 101]
        return list.compactMap { one in
            guard let layer = one[kCGWindowLayer as String] as? Int, kinds.contains(layer), let id = one[kCGWindowNumber as String] as? CGWindowID, (one[kCGWindowAlpha as String] as? Double ?? 1) > 0.05,
                  let box = one[kCGWindowBounds as String] as? NSDictionary, let frame = CGRect(dictionaryRepresentation: box), frame.width >= 40, frame.height >= 24 else { return nil }
            if layer != 0, screens.contains(where: { frame.width >= $0.width * 0.95 && frame.height >= $0.height * 0.9 }) { return nil }
            if one[kCGWindowOwnerPID as String] as? pid_t == own, layer != 0, layer != 3 { return nil }
            return Seen(id: id, frame: frame, layer: layer)
        }
    }

    /// A part of a still. `area` in the screen's points from its top left corner.
    static func cut(_ still: Still, _ area: CGRect) -> CGImage? {
        let x = CGFloat(still.image.width) / still.screen.frame.width, y = CGFloat(still.image.height) / still.screen.frame.height
        let part = CGRect(x: (area.minX * x).rounded(), y: (area.minY * y).rounded(), width: max(1, (area.width * x).rounded()), height: max(1, (area.height * y).rounded()))
            .intersection(CGRect(x: 0, y: 0, width: still.image.width, height: still.image.height))
        guard !part.isEmpty, let piece = still.image.cropping(to: part) else { return nil }
        // A copy of its own: a small piece would keep the picture of the whole screen in memory.
        guard let context = Bits.context(piece.width, piece.height) else { return piece }
        context.interpolationQuality = .none
        context.draw(piece, in: CGRect(x: 0, y: 0, width: piece.width, height: piece.height))
        return context.makeImage()
    }
}
