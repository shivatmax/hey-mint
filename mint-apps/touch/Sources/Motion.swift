// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The motion sensor of a MacBook with Apple silicon: how it turns and how it is pushed, 800 times a second. It is only on while a tap on
// the frame can do something. The readings wait in macOS's own buffer and are fetched 30 times a second: 1,600 small wake-ups less.
//
// Where the sensor is and what it says follow apple-silicon-accelerometer by olvvier (MIT) and Tapify by versacecrispies (MIT).

import Foundation
import IOKit
import IOKit.hid

final class Motion: @unchecked Sendable {
    /// On the sensor's thread, in the order of time.
    private let heard: ([Reading]) -> Void
    private let lock = NSLock()
    private var thread: Thread?, ends = false, heardOnce = false
    /// It is on and has said something.
    var speaks: Bool { lock.withLock { thread != nil && heardOnce } }

    init(_ heard: @escaping ([Reading]) -> Void) { self.heard = heard }

    private static let page = 0xFF00, push = 3, turn = 9
    private static let every = 1250                                 // microseconds

    private static func each(_ kind: String, _ job: (io_service_t, Int) -> Void) {
        var found: io_iterator_t = 0
        guard IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching(kind), &found) == KERN_SUCCESS else { return }
        defer { IOObjectRelease(found) }
        while case let one = IOIteratorNext(found), one != 0 {
            defer { IOObjectRelease(one) }
            func number(_ key: String) -> Int? { IORegistryEntryCreateCFProperty(one, key as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue() as? Int }
            if number("PrimaryUsagePage") == page, let usage = number("PrimaryUsage"), usage == push || usage == turn { job(one, usage) }
        }
    }

    /// This Mac has one: MacBooks with an M2 or later, and the first MacBook Pro 14 and 16.
    static let isHere: Bool = {
        var kinds: Set<Int> = []
        each("AppleSPUHIDDevice") { kinds.insert($1) }
        return kinds.count == 2
    }()

    var isOn: Bool { lock.withLock { thread != nil } }

    func start() {
        lock.lock()
        defer { lock.unlock() }
        ends = false                                                // (one that is just ending goes on, or starts again)
        guard thread == nil, Self.isHere else { return }
        heardOnce = false
        let made = Thread { [weak self] in self?.run() }
        made.name = "motion"
        made.qualityOfService = .userInitiated
        thread = made
        made.start()
    }

    /// Off when it returns, or a moment later.
    func stop(wait: Bool = false) {
        lock.withLock { ends = true }
        guard wait else { return }
        for _ in 0..<20 { if !isOn { return }; usleep(10_000) }
    }

    private final class Box {
        let turn: Bool, buffer = UnsafeMutablePointer<UInt8>.allocate(capacity: 64)
        var got: [Reading] = [], last = 0.0
        init(turn: Bool) { self.turn = turn }
        deinit { buffer.deallocate() }
    }

    private static let tick: Double = {
        var base = mach_timebase_info_data_t()
        mach_timebase_info(&base)
        return Double(base.numer) / Double(base.denom) / 1e9
    }()
    /// The clock of the readings.
    static func now() -> Double { Double(mach_absolute_time()) * tick }

    private func run() {
        let mode = CFRunLoopMode("app.heymint.touch" as CFString)
        var devices: [IOHIDDevice] = [], boxes: [Box] = [], before: [(io_service_t, Int)] = []
        Self.each("AppleSPUHIDDevice") { service, usage in
            guard let device = IOHIDDeviceCreate(kCFAllocatorDefault, service), IOHIDDeviceOpen(device, 0) == kIOReturnSuccess else { return }
            let box = Box(turn: usage == Self.turn)
            IOHIDDeviceSetProperty(device, "ReportBufferEntryCount" as CFString, 256 as CFNumber)
            IOHIDDeviceRegisterInputReportWithTimeStampCallback(device, box.buffer, 64, { me, result, _, _, _, bytes, length, time in
                guard result == kIOReturnSuccess, length >= 18, let me else { return }
                let box = Unmanaged<Box>.fromOpaque(me).takeUnretainedValue(), raw = UnsafeRawPointer(bytes)
                func part(_ at: Int) -> Double { Double(raw.loadUnaligned(fromByteOffset: at, as: Int32.self)) / 65536 }
                box.last = Double(time) * Motion.tick
                box.got.append(Reading(at: box.last, turn: box.turn, v: Move(part(6), part(10), part(14))))
            }, Unmanaged.passUnretained(box).toOpaque())
            IOHIDDeviceScheduleWithRunLoop(device, CFRunLoopGetCurrent(), mode.rawValue)
            devices.append(device)
            boxes.append(box)
        }
        Self.each("AppleSPUHIDDriver") { service, _ in
            let was = IORegistryEntryCreateCFProperty(service, "ReportInterval" as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue() as? Int ?? 0
            IOObjectRetain(service)
            before.append((service, was == Self.every ? 0 : was))                   // (ours: this app was cut off before it could put it back)
            for (key, value) in [("SensorPropertyReportingState", 1), ("SensorPropertyPowerState", 1), ("ReportInterval", Self.every)] {
                IORegistryEntrySetCFProperty(service, key as CFString, value as CFNumber)
            }
        }
        if boxes.count == 2 {
            while !lock.withLock({ ends }) {
                autoreleasepool {
                    Thread.sleep(forTimeInterval: 0.03)
                    while CFRunLoopRunInMode(mode, 0, true) == .handledSource {}
                    // both have come this far: the two sensors are fetched one after the other
                    let until = min(boxes[0].last, boxes[1].last)
                    var ready: [Reading] = []
                    for box in boxes {
                        let many = box.got.firstIndex { $0.at > until } ?? box.got.count
                        ready += box.got.prefix(many)
                        box.got.removeFirst(many)
                        if box.got.count > 4000 { box.got.removeAll() }             // (the other one went silent)
                    }
                    if !ready.isEmpty { lock.withLock { heardOnce = true }; heard(ready.sorted { $0.at < $1.at }) }
                }
            }
        }
        for (service, was) in before {                                              // as it was: another program may read it too
            IORegistryEntrySetCFProperty(service, "ReportInterval" as CFString, was as CFNumber)
            if was == 0 {
                for key in ["SensorPropertyReportingState", "SensorPropertyPowerState"] { IORegistryEntrySetCFProperty(service, key as CFString, 0 as CFNumber) }
            }
            IOObjectRelease(service)
        }
        for device in devices {
            IOHIDDeviceUnscheduleFromRunLoop(device, CFRunLoopGetCurrent(), mode.rawValue)
            IOHIDDeviceClose(device, 0)
        }
        withExtendedLifetime(boxes) {}
        let again = lock.withLock { () -> Bool in
            thread = nil
            return !ends
        }
        if again, boxes.count == 2 { start() }
    }
}
