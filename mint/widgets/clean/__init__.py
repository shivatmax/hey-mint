# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How much room the disk and the memory have, and Mint Clean's two quick things beside it. Only with Mint Clean installed."""

from mint.widgets import kit

NAME, DISK = "Mint Clean", "/System/Volumes/Data"
FULL = 0.92


def room() -> tuple[int, int] | None:
    """(free, all) in bytes, as Finder counts it: with what macOS gives back by itself."""
    import Foundation
    keys = [Foundation.NSURLVolumeAvailableCapacityForImportantUsageKey, Foundation.NSURLVolumeAvailableCapacityKey,
            Foundation.NSURLVolumeTotalCapacityKey]
    found, _ = Foundation.NSURL.fileURLWithPath_(DISK).resourceValuesForKeys_error_(keys, None)
    if not found or not found.get(keys[2]):
        return None
    return max(int(found.get(keys[0]) or 0), int(found.get(keys[1]) or 0)), int(found[keys[2]])


def size(count: float) -> str:
    """1000 bytes to the KB, as Finder has it: "236 GB", "8.4 GB"."""
    for unit, one in (("TB", 1e12), ("GB", 1e9)):
        if count >= one * 0.9995:
            return f"{count / one:.1f} {unit}" if count < 10 * one else f"{count / one:.0f} {unit}"
    return f"{count / 1e6:.0f} MB"


class Clean(kit.Widget):
    id, title, symbol, tint = "clean", "Room on your Mac", "bubbles.and.sparkles.fill", "mint"
    about = "Free storage and memory, with quick clean-up buttons."
    group = "Mac"
    sizes = ("2x1", "1x1", "2x2", "3x1")
    every = 10.0

    def available(self):
        from mint.tools import mint_apps
        return mint_apps.get("clean") is not None

    def read(self, chosen):
        from mint.widgets.system import load
        now = room()
        return {"free": now[0] if now else None, "disk": 1 - now[0] / now[1] if now else None, "memory": load.memory()}

    def sample(self):
        return {"free": 236e9, "disk": 0.68, "memory": 0.52}

    def card(self, state, size_, chosen):
        def ring(key: str, symbol: str, usual: str) -> dict:
            much = state.get(key) or 0
            return kit.ring(much, "", "red" if much > FULL else usual, symbol)
        free, memory = state.get("free"), state.get("memory")
        disk = kit.row(ring("disk", "internaldrive.fill", "mint"), kit.column(
            kit.text("…" if free is None else size(free), bold=True), kit.text("free", "s", dim=True), gap=0), gap=8)
        held = kit.row(ring("memory", "memorychip.fill", "blue"), kit.column(
            kit.text("…" if memory is None else f"{memory:.0%}", bold=True), kit.text("memory", "s", dim=True), gap=0), gap=8)
        clean = kit.button("quick", "Clean up", self.symbol, tint="mint", soft=True, tip="Clean up quickly")
        lighter = kit.button("free", "Free memory", "memorychip.fill", tint="blue", soft=True, tip="Free up memory")
        if size_ == (1, 1):
            return kit.wash(kit.row(disk), "mint")
        if size_ == (2, 1):
            return kit.wash(kit.row(disk, held, kit.space(), kit.column(
                kit.button("quick", symbol=self.symbol, tint="mint", soft=True, tip="Clean up quickly"),
                kit.button("free", symbol="memorychip.fill", tint="blue", soft=True, tip="Free up memory"), gap=5), gap=10), "mint")
        if size_.h == 1:
            return kit.wash(kit.row(disk, held, kit.space(), kit.grid(clean, lighter, cols=2), gap=14), "mint")
        return kit.wash(kit.column(kit.grid(disk, held, cols=2), kit.grid(clean, lighter, cols=2), gap=10), "mint")

    def do(self, action, value, chosen):
        from mint.tools import mint_apps
        return kit.went_wrong(mint_apps.control(str(action), NAME))


WIDGET = Clean()
