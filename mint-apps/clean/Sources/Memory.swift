// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What holds the memory: how much of it is in use, and which apps have it, each with its helpers.
//
// macOS has no button that makes memory free, and programs that fill it up to push others out make a Mac slower. What does help is to
// quit apps nobody is using. So that is what "Free up memory" offers: the ones that weren't in front for a while.

import AppKit
import CoreAudio
import Darwin

@_silgen_name("responsibility_get_pid_responsible_for_pid") private func responsible(_ pid: pid_t) -> pid_t

struct Memory: Equatable {
    var all: Int64 = 0, used: Int64 = 0, files: Int64 = 0, swap: Int64 = 0, level = 1
    var part: Double { all > 0 ? min(1, Double(used) / Double(all)) : 0 }
    /// As macOS sees it: how hard it has to work to find room, which says more than how full it is.
    var words: String { level >= 4 ? "Full: your Mac slows down" : level >= 2 ? "Tight" : "Enough room" }

    static func now() -> Memory {
        var memory = Memory(all: Int64(ProcessInfo.processInfo.physicalMemory))
        var about = vm_statistics64(), count = mach_msg_type_number_t(MemoryLayout<vm_statistics64>.size / MemoryLayout<integer_t>.size)
        let host = mach_host_self()
        defer { mach_port_deallocate(mach_task_self_, host) }
        let ok = withUnsafeMutablePointer(to: &about) { $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { host_statistics64(host, HOST_VM_INFO64, $0, &count) } }
        if ok == KERN_SUCCESS {
            let page = Int64(getpagesize()), apps = max(0, Int64(about.internal_page_count) - Int64(about.purgeable_count))
            memory.used = (apps + Int64(about.wire_count) + Int64(about.compressor_page_count)) * page
            memory.files = (Int64(about.external_page_count) + Int64(about.purgeable_count)) * page
        }
        var swap = xsw_usage(), size = MemoryLayout<xsw_usage>.size
        if sysctlbyname("vm.swapusage", &swap, &size, nil, 0) == 0 { memory.swap = Int64(swap.xsu_used) }
        var level: Int32 = 1
        size = MemoryLayout<Int32>.size
        if sysctlbyname("kern.memorystatus_vm_pressure_level", &level, &size, nil, 0) == 0 { memory.level = Int(level) }
        return memory
    }
}

struct Eater: Identifiable, Equatable {
    var pid: pid_t, bundle: String, name: String, size: Int64, parts = 1
    var used: Date?, isApp = true, front = false, sounds = false
    var id: pid_t { pid }

    static func size(_ pid: pid_t) -> Int64 {
        var about = rusage_info_v4()
        let ok = withUnsafeMutablePointer(to: &about) { $0.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) { proc_pid_rusage(pid, RUSAGE_INFO_V4, $0) } }
        return ok == 0 ? Int64(about.ri_phys_footprint) : 0
    }

    /// Every app that runs, the biggest first. `used`: when each was last in front, by bundle identifier.
    @MainActor static func all(used: [String: Date] = [:]) -> [Eater] { measure(heads(used)) }
    /// How much each holds. Any thread: it takes a moment.
    static func measure(_ heads: [pid_t: Eater]) -> [Eater] {
        var all = heads
        let sounds = Set(Sound.playing())
        var pids = [pid_t](repeating: 0, count: Int(proc_listallpids(nil, 0)) + 64)
        let found = Int(max(0, proc_listallpids(&pids, Int32(pids.count * MemoryLayout<pid_t>.size))))
        pids.removeLast(pids.count - min(found, pids.count))
        for pid in pids where pid > 0 {
            let head = all[pid] != nil ? pid : responsible(pid)
            guard all[head] != nil else { continue }
            all[head]?.size += size(pid)
            all[head]?.parts += 1
            if sounds.contains(pid) { all[head]?.sounds = true }
        }
        return all.values.filter { $0.size > 0 }.sorted { $0.size > $1.size }
    }
    /// The apps that are open, not measured yet.
    @MainActor static func heads(_ used: [String: Date] = [:]) -> [pid_t: Eater] {
        let mine = getppid(), own = responsible(getpid()), front = NSWorkspace.shared.frontmostApplication?.processIdentifier
        var all: [pid_t: Eater] = [:]
        for app in NSWorkspace.shared.runningApplications where app.activationPolicy != .prohibited {
            let pid = app.processIdentifier, bundle = app.bundleIdentifier ?? ""
            if pid <= 0 || pid == getpid() || pid == mine || pid == own { continue }
            guard responsible(pid) == pid || app.activationPolicy == .regular else { continue }
            all[pid] = Eater(pid: pid, bundle: bundle, name: app.localizedName ?? bundle, size: 0, parts: 0, used: used[bundle], isApp: app.activationPolicy == .regular, front: pid == front)
        }
        return all
    }

    /// Which of them nobody would miss: not in front for `hours`, no sound, and big enough to matter.
    static func idle(_ all: [Eater], hours: Double, keep: Set<String>, now: Date = Date(), least: Int64 = 80_000_000) -> [Eater] {
        all.filter { one in
            guard one.isApp, !one.front, !one.sounds, one.size >= least, !keep.contains(one.bundle), !never.contains(one.bundle), let used = one.used else { return false }
            return now.timeIntervalSince(used) >= hours * 3600
        }
    }
    /// Not the parts of macOS itself: they would only start again.
    var mayQuit: Bool { !Eater.never.contains(bundle) && (isApp || !bundle.hasPrefix("com.apple.")) }
    static let never: Set<String> = ["com.apple.finder", "com.apple.systempreferences", "io.github.shivatmax.heymint", ""]

    /// The way ⌘Q does: an app that has something unsaved asks, and stays if the user wants it to.
    @MainActor static func quit(_ some: [Eater]) {
        for one in some { if let app = NSRunningApplication(processIdentifier: one.pid), app.bundleIdentifier ?? "" == one.bundle { app.terminate() } }
    }
    @MainActor static func runs(_ one: Eater) -> Bool { NSRunningApplication(processIdentifier: one.pid).map { !$0.isTerminated } ?? false }
}

/// Which programs play something or listen. macOS knows; nothing is heard.
enum Sound {
    static func playing() -> [pid_t] {
        let programs: [AudioObjectID] = list(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyProcessObjectList)
        return programs.compactMap { program in
            guard list(program, kAudioProcessPropertyIsRunningOutput).first == 1 || list(program, kAudioProcessPropertyIsRunningInput).first == 1 else { return nil }
            return list(program, kAudioProcessPropertyPID).first.map { pid_t(bitPattern: $0) }
        }
    }
    private static func list(_ object: AudioObjectID, _ what: AudioObjectPropertySelector) -> [UInt32] {
        var address = AudioObjectPropertyAddress(mSelector: what, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain), size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(object, &address, 0, nil, &size) == noErr, size > 0 else { return [] }
        var values = [UInt32](repeating: 0, count: Int(size) / MemoryLayout<UInt32>.size)
        guard AudioObjectGetPropertyData(object, &address, 0, nil, &size, &values) == noErr else { return [] }
        return Array(values.prefix(Int(size) / MemoryLayout<UInt32>.size))
    }
}
