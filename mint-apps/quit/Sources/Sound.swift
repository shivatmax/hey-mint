// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Does an app play something, or is it in a call? macOS knows which programs use the speakers and the microphone; nothing is heard.

import AppKit
import CoreAudio

@_silgen_name("responsibility_get_pid_responsible_for_pid") private func responsible(_ pid: pid_t) -> pid_t

enum Sound {
    static func plays(_ app: NSRunningApplication) -> Bool {
        guard let programs: [AudioObjectID] = list(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyProcessObjectList) else { return false }
        return programs.contains { program in
            guard number(program, kAudioProcessPropertyIsRunningOutput) == 1 || number(program, kAudioProcessPropertyIsRunningInput) == 1,
                  let pid = number(program, kAudioProcessPropertyPID).map({ pid_t(bitPattern: $0) }) else { return false }
            return pid == app.processIdentifier || responsible(pid) == app.processIdentifier       // (a browser's sound is a helper's)
        }
    }

    private static func number(_ object: AudioObjectID, _ what: AudioObjectPropertySelector) -> UInt32? {
        let all: [UInt32]? = list(object, what)
        return all?.first
    }

    private static func list(_ object: AudioObjectID, _ what: AudioObjectPropertySelector) -> [UInt32]? {
        var address = AudioObjectPropertyAddress(mSelector: what, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(object, &address, 0, nil, &size) == noErr else { return nil }
        var values = [UInt32](repeating: 0, count: Int(size) / MemoryLayout<UInt32>.size)
        guard AudioObjectGetPropertyData(object, &address, 0, nil, &size, &values) == noErr else { return nil }
        return Array(values.prefix(Int(size) / MemoryLayout<UInt32>.size))
    }
}
