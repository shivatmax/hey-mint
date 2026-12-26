// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The fingers on every trackpad, from macOS's own MultitouchSupport. It speaks only while somebody touches one: at rest this costs nothing.
// It is not a public framework, so it is looked up while running: without it there is no trackpad here, and nothing breaks.
//
// The layout of a touch and the watch for new trackpads follow TocaPad by GuruHat (MIT) and OpenMultitouchSupport by Kyome22 (MIT).

import Foundation
import IOKit

final class Pad: @unchecked Sendable {
    struct Sheet: Equatable { var width: Double, height: Double }
    /// On macOS's own thread. `sheet`: the size of that trackpad in millimetres.
    typealias Heard = (_ pad: UnsafeMutableRawPointer, _ sheet: Sheet, _ fingers: [Finger], _ at: Double) -> Void

    private typealias Device = UnsafeMutableRawPointer
    private typealias Frame = @convention(c) (UnsafeMutableRawPointer?, UnsafeMutableRawPointer?, Int32, Double, Int32) -> Int32
    private static let library = dlopen("/System/Library/PrivateFrameworks/MultitouchSupport.framework/MultitouchSupport", RTLD_NOW)
    private static func find<T>(_ name: String, _ type: T.Type) -> T? { library.flatMap { dlsym($0, name) }.map { unsafeBitCast($0, to: type) } }
    private static let list = find("MTDeviceCreateList", (@convention(c) () -> Unmanaged<CFArray>?).self)
    private static let register = find("MTRegisterContactFrameCallback", (@convention(c) (Device, Frame) -> Void).self)
    private static let unregister = find("MTUnregisterContactFrameCallback", (@convention(c) (Device, Frame) -> Void).self)
    private static let begin = find("MTDeviceStart", (@convention(c) (Device, Int32) -> Int32).self)
    private static let end = find("MTDeviceStop", (@convention(c) (Device) -> Int32).self)
    private static let builtIn = find("MTDeviceIsBuiltIn", (@convention(c) (Device) -> Bool).self)
    private static let family = find("MTDeviceGetFamilyID", (@convention(c) (Device, UnsafeMutablePointer<Int32>) -> Int32).self)
    private static let surface = find("MTDeviceGetSensorSurfaceDimensions", (@convention(c) (Device, UnsafeMutablePointer<Int32>, UnsafeMutablePointer<Int32>) -> Int32).self)

    // The callback can't bring anything along, so what it needs is here. One app has one `Pad`.
    private static let lock = NSLock()
    nonisolated(unsafe) private static var heard: Heard?
    nonisolated(unsafe) private static var sheets: [Device: Sheet] = [:]

    private var devices: [Device] = [], kept: CFArray?
    private(set) var sheet = Sheet(width: 142, height: 85)          // of the one in the Mac, for the drawing
    private var port: IONotificationPortRef?, watches: [io_iterator_t] = [], soon: DispatchWorkItem?
    var count: Int { devices.count }
    /// No trackpad is listened to now: what was under way is over.
    var closed: @MainActor () -> Void = {}

    private static let frame: Frame = { device, data, count, time, _ in
        guard let device else { return 0 }
        lock.lock()
        let (heard, sheet) = (heard, sheets[device])
        lock.unlock()
        guard let heard, let sheet else { return 0 }
        var fingers: [Finger] = []
        if let data, count > 0 {
            for n in 0..<Int(count) {
                let one = data.advanced(by: n * 96)                 // 96 bytes each: 16 number, 20 state, 32 and 36 place, 60 and 64 size
                let state = one.load(fromByteOffset: 20, as: Int32.self)
                guard state == 3 || state == 4 else { continue }    // touching; the others hover, come or go
                fingers.append(Finger(id: Int(one.load(fromByteOffset: 16, as: Int32.self)),
                                      x: Double(one.load(fromByteOffset: 32, as: Float.self)) * sheet.width,
                                      y: Double(one.load(fromByteOffset: 36, as: Float.self)) * sheet.height,
                                      wide: Double(one.load(fromByteOffset: 64, as: Float.self)),
                                      long: Double(one.load(fromByteOffset: 60, as: Float.self))))
            }
        }
        heard(device, sheet, fingers, time)
        return 0
    }

    /// Listen to every trackpad there is, and to the ones that come later. -> there is one
    @MainActor @discardableResult
    func start(_ heard: @escaping Heard) -> Bool {
        Self.lock.withLock { Self.heard = heard }
        open()
        watch()
        return count > 0
    }

    @MainActor func stop() {
        soon?.cancel()
        watches.forEach { IOObjectRelease($0) }
        watches = []
        if let port { IONotificationPortDestroy(port) }
        port = nil
        close()
        Self.lock.withLock { Self.heard = nil }
    }

    /// After the Mac slept, or when a trackpad came or went.
    @MainActor func again() { if port != nil { close(); open() } }

    private func open() {
        guard let list = Self.list, let register = Self.register, let begin = Self.begin, let all = list()?.takeRetainedValue() else { return }
        kept = all
        for n in 0..<CFArrayGetCount(all) {
            guard let raw = CFArrayGetValueAtIndex(all, n) else { continue }
            let device = Device(mutating: raw), inside = Self.builtIn?(device) ?? false
            var kind: Int32 = 0, wide: Int32 = 0, high: Int32 = 0
            _ = Self.family?(device, &kind)
            if !inside, kind == 112 || kind == 113 { continue }                                     // a Magic Mouse has no edges
            _ = Self.surface?(device, &wide, &high)
            var size = Sheet(width: Double(wide) / 100, height: Double(high) / 100)
            if !(60...300).contains(size.width) || !(40...200).contains(size.height) { size = inside ? Sheet(width: 135, height: 85) : Sheet(width: 160, height: 115) }
            if inside { sheet = size }
            Self.lock.withLock { Self.sheets[device] = size }
            register(device, Self.frame)
            _ = begin(device, 0)
            devices.append(device)
        }
    }

    @MainActor private func close() {
        for device in devices {
            Self.unregister?(device, Self.frame)
            _ = Self.end?(device)
        }
        Self.lock.withLock { Self.sheets = [:] }
        devices = []
        kept = nil
        closed()
    }

    @MainActor private func watch() {
        guard port == nil else { return }
        let port = IONotificationPortCreate(kIOMainPortDefault)
        self.port = port
        IONotificationPortSetDispatchQueue(port, .main)
        let changed: IOServiceMatchingCallback = { me, found in
            while case let one = IOIteratorNext(found), one != 0 { IOObjectRelease(one) }           // (emptied, it tells again)
            guard let me else { return }
            let pad = Unmanaged<Pad>.fromOpaque(me).takeUnretainedValue()
            MainActor.assumeIsolated { pad.settle() }
        }
        for kind in [kIOFirstMatchNotification, kIOTerminatedNotification] {
            var found: io_iterator_t = 0
            guard IOServiceAddMatchingNotification(port, kind, IOServiceMatching("AppleMultitouchDevice"), changed, Unmanaged.passUnretained(self).toOpaque(), &found) == KERN_SUCCESS else { continue }
            while case let one = IOIteratorNext(found), one != 0 { IOObjectRelease(one) }
            watches.append(found)
        }
    }

    /// They come and go in bursts.
    @MainActor private func settle() {
        soon?.cancel()
        let work = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.again() } }
        soon = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5, execute: work)
    }
}
