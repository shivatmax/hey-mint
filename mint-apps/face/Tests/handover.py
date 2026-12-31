# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The other half of the key (Sources/Half.swift) with real signatures and a real keychain: three versions, and programs that aren't ours.

    python mint-apps/face/Tests/handover.py        by hand, after a change in Half.swift: it takes a minute and asks nothing

It makes a certificate and two keychains of its own and removes them again. One has to be in ~/Library/Keychains: only there does macOS tie
an item to the very build that made it. Your own keychain is not touched; the new ones are on the list of keychains while it runs.
"""
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FACE, IDENT = ROOT / "mint-apps" / "face" / "Sources", "io.github.shivatmax.heymint.app.face"

MAIN = """
import CryptoKit
import Foundation
import Security
var keychain: SecKeychain?
SecKeychainOpen("@KEYCHAIN@", &keychain)
let keeper = Keeper(URL(fileURLWithPath: "@DATA@"), rule: "identifier \\"@IDENT@\\" and certificate root = H\\"@SHA@\\"", keychain: keychain), kept = Kept(keeper)
let words = CommandLine.arguments
func show(_ half: () throws -> Data?) { do { print(try half().map { $0.map { String(format: "%02x", $0) }.joined() } ?? "none") } catch { print(error) } }
switch words[1] {
case "--hand-over": exit(keeper.handOver(words[2]))
case "--forget": exit(keeper.dismissed() ? 0 : 1)
case "make": show { try kept.make(asking: false) }
case "look": show { try kept.find(asking: false, not: []) }
case "find": show { let half = try kept.find(asking: false, not: []); if let half, kept.keep(half) { kept.tidy() }; return half }
default:                    // someone else asks the copy at words[2]; "become": and is our program (words[3]) by the time the copy looks. What it says goes to words[4]
    let name = "ask.\\(UUID().uuidString)", out = Pipe(), copy = Process()
    (copy.executableURL, copy.arguments, copy.standardOutput) = (URL(fileURLWithPath: words[2]), ["--hand-over", name], out)
    if words[1] == "become" { FileManager.default.createFile(atPath: words[4], contents: nil); copy.standardOutput = FileHandle(forWritingAtPath: words[4])! }
    try! copy.run()
    usleep(600_000)
    if words[1] == "become" { kill(copy.processIdentifier, SIGSTOP) }
    let sent = Post.send(P256.KeyAgreement.PrivateKey().publicKey.x963Representation, to: name)
    if words[1] == "ask" { copy.waitUntilExit(); print(sent, copy.terminationStatus, out.fileHandleForReading.readDataToEndOfFile().count); exit(0) }
    print(sent, copy.processIdentifier)
    fflush(stdout)
    var how: posix_spawnattr_t?, pid: pid_t = 0
    posix_spawnattr_init(&how)
    posix_spawnattr_setflags(&how, Int16(POSIX_SPAWN_SETEXEC | POSIX_SPAWN_START_SUSPENDED))
    var all: [UnsafeMutablePointer<CChar>?] = [strdup(words[3]), strdup("find"), nil]
    posix_spawn(&pid, words[3], nil, &how, &all, environ)
}
"""


def run(*words, **more) -> str:
    return subprocess.run([str(w) for w in words], check=True, capture_output=True, text=True, **more).stdout.strip()


def main() -> int:
    place = Path(tempfile.mkdtemp(prefix="mint-handover-", dir="/private/tmp"))
    items = Path.home() / "Library" / "Keychains" / f"mint-handover-{os.getpid()}.keychain-db"
    keychains, failed = [items], 0

    def check(right, words) -> None:
        nonlocal failed
        failed += not right
        print("ok  " if right else "FAIL", words)

    def signer(name: str) -> tuple[str, Path]:
        key, cert, both, keychain = (place / f"{name}{end}" for end in (".key", ".pem", ".p12", ".keychain-db"))
        run("/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "2", "-keyout", key, "-out", cert, "-subj", "/CN=Handover check/",
            "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "keyUsage=critical,digitalSignature", "-addext", "extendedKeyUsage=critical,codeSigning")
        run("/usr/bin/openssl", "pkcs12", "-export", "-inkey", key, "-in", cert, "-out", both, "-passout", "pass:check")
        keychains.append(keychain)
        for words in (("create-keychain", "-p", "check", keychain), ("set-keychain-settings", keychain), ("unlock-keychain", "-p", "check", keychain),
                      ("import", both, "-k", keychain, "-P", "check", "-T", "/usr/bin/codesign"),
                      ("set-key-partition-list", "-S", "apple-tool:,apple:", "-s", "-k", "check", keychain)):
            run("security", *words)
        return run("/usr/bin/openssl", "x509", "-in", cert, "-noout", "-fingerprint", "-sha1").split("=")[1].replace(":", ""), keychain

    def app(name: str, version: str, by, ident: str = IDENT) -> Path:
        bundle = place / name / "MintFace.app"
        (bundle / "Contents" / "MacOS").mkdir(parents=True)
        shutil.copy(place / "program", bundle / "Contents" / "MacOS" / "MintFace")
        (bundle / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": ident, "CFBundleExecutable": "MintFace", "CFBundlePackageType": "APPL",
                                                                         "CFBundleShortVersionString": version}))
        run("codesign", "--force", "--sign", *([by[0], "--keychain", by[1], "--options", "runtime", "--timestamp=none"] if by else ["-"]), bundle)
        return bundle / "Contents" / "MacOS" / "MintFace"

    def copies() -> list[Path]:
        return sorted((place / "data" / "keeper").glob("*/MintFace.app/Contents/MacOS/MintFace"))

    try:
        ours, theirs = signer("ours"), signer("theirs")
        run("security", "create-keychain", "-p", "check", items)
        run("security", "set-keychain-settings", items)
        run("security", "unlock-keychain", "-p", "check", items)
        code = MAIN
        for name, value in (("KEYCHAIN", items), ("DATA", place / "data"), ("IDENT", IDENT), ("SHA", ours[0])):
            code = code.replace(f"@{name}@", str(value))
        (place / "main.swift").write_text(code)
        sources = [*sorted((ROOT / "mint-apps" / "kit").glob("*.swift")), *sorted(p for p in FACE.glob("*.swift") if p.name != "main.swift"), place / "main.swift"]
        run("xcrun", "swiftc", "-swift-version", "5", "-suppress-warnings", "-target", "arm64-apple-macos14.2", *sources, "-module-name", "MintFace", "-o", place / "program")
        one, two, three = (app(f"v{n}", f"{n}.0", ours) for n in (1, 2, 3))

        half = run(one, "make")
        check(re.fullmatch("[0-9a-f]{64}", half) and run(one, "find") == half, "the first version makes it and finds it again")
        check(run(two, "find") == half and run(three, "find") == half, "each update has it handed over")
        check(len(copies()) == 1, "one copy is left")
        check(run("security", "dump-keychain", items).count('"svce"<blob>="Mint Face ID"') == 1, "and one item")
        for name in (".new-99999999", "again"):          # (a start that was cut short, and the same build under another name)
            shutil.copytree(three.parents[2], place / "data" / "keeper" / name / "MintFace.app")
            check(run(three, "find") == half and run(three, "find") == half and len(copies()) == 1, f"a second copy of the same build takes nothing away ({name})")
        for name, by, ident, want in (("no certificate", None, IDENT, "unsure"), ("another certificate", theirs, IDENT, "unsure"), ("another app of ours", ours, IDENT[:-4] + "peek", "unsure")):
            check(run(app(name.replace(" ", "-"), "9", by, ident), "find") == want, f"{name} gets nothing")
        stranger = app("stranger", "1", None, "com.example.stranger")
        check(run(stranger, "ask", copies()[0]) == "true 1 0", "a program that asks the copy itself gets nothing")
        asking = subprocess.Popen([stranger, "become", copies()[0], three, place / "said"], stdout=subprocess.PIPE, text=True)
        sent, copy = asking.stdout.readline().split()
        subprocess.run(["sleep", "1"], check=True)
        now = run("ps", "-o", "comm=", "-p", asking.pid)
        os.kill(int(copy), signal.SIGCONT)
        subprocess.run(["sleep", "2"], check=True)
        state = subprocess.run(["ps", "-o", "stat=", "-p", copy], capture_output=True, text=True).stdout.strip()
        check((sent, now, state[:1], (place / "said").read_bytes()) == ("true", str(three), "Z", b""), f"nor one that asks and is our program when the copy looks: {sent} {now} {state}")
        asking.kill()
        fake, mark = place / "data" / "keeper" / "fake" / "MintFace.app" / "Contents", place / "ran"
        (fake / "MacOS").mkdir(parents=True)
        shutil.copy(three.parents[1] / "Info.plist", fake / "Info.plist")
        (fake / "MacOS" / "MintFace").write_text(f"#!/bin/sh\ntouch '{mark}'\n")
        (fake / "MacOS" / "MintFace").chmod(0o755)
        check(run(one, "find") == half and not mark.exists(), "a copy that isn't ours is never started")
        other = place / "data" / "keeper" / "older" / "MintFace.app"             # (a version of ours that never had it)
        shutil.copytree(app("v0", "0.9", ours).parents[2], other)
        check(run(two, "look") == half, "one that has nothing to hand over says so, and the next is asked")
        shutil.rmtree(other.parent)
        run("security", "lock-keychain", items)
        check(run(one, "find") == "locked", "a locked keychain is not a lost one")
        run("security", "unlock-keychain", "-p", "check", items)
        shutil.rmtree(place / "data")
        check(run(two, "look") == "none", "without the copy there is none")
    finally:
        for keychain in keychains:
            subprocess.run(["security", "delete-keychain", str(keychain)], capture_output=True)
        shutil.rmtree(place, ignore_errors=True)
    print("all right" if not failed else f"{failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
