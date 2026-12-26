// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// Which microphone a meeting is recorded with. A Bluetooth headset's own microphone turns everything the headset plays
// into thin call sound while it is open, so it is used only when the call has it open anyway (it is then also the one
// closest to the mouth), or when nothing else can hear the user.

import Foundation

struct MicFacts<Device: Equatable> {
    var fallback: Device?               // the Mac's default microphone
    var fallbackIsBluetooth = false
    var fallbackInUse = false           // by somebody else: the call
    var chosen: Device?                 // the one picked in Mint's Settings, when it is connected
    var builtIn: Device?                // the Mac's own
    var lidClosed = false               // the Mac's own hears nothing then
    var bluetoothAllowed = false        // Settings: "Listen with AirPods' mic"
}

extension MicFacts {
    /// Without the microphones that would not open or gave nothing.
    func without(_ refused: (Device) -> Bool) -> MicFacts {
        var left = self
        if let device = fallback, refused(device) { (left.fallback, left.fallbackIsBluetooth) = (nil, false) }
        if let device = chosen, refused(device) { left.chosen = nil }
        if let device = builtIn, refused(device) { left.builtIn = nil }
        return left
    }
}

func chooseMic<Device: Equatable>(_ facts: MicFacts<Device>) -> Device? {
    let own = facts.lidClosed ? nil : facts.builtIn
    if facts.fallbackIsBluetooth, facts.fallbackInUse, let fallback = facts.fallback { return fallback }
    if let chosen = facts.chosen, chosen != facts.builtIn || own != nil { return chosen }
    if facts.fallbackIsBluetooth, !facts.bluetoothAllowed, let own { return own }
    return facts.fallback ?? own
}
