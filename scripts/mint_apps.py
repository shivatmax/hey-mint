# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Mint apps in mint-apps/: check them, build them, try one in your own Mint, and make what GitHub publishes.

    python scripts/mint_apps.py check [ID ...]          app.json and the folder are as mint-apps/README.md says
    python scripts/mint_apps.py build [ID ...]          build/mint-apps/<Name>.app
    python scripts/mint_apps.py test [ID ...]           run the checks of the apps that have some (mint-apps/<id>/Tests)
    python scripts/mint_apps.py try ID                  build it and put it in the Hey Mint on this Mac, switched on
    python scripts/mint_apps.py publish [--old FILE]    dist/mint-apps: a .zip per app and index.json (the workflow does this).
                                                        FILE: the index.json that is out; an app with the same version keeps its zip

SIGN_IDENTITY (and SIGN_KEYCHAIN) as in packaging/build_app.sh; without them the apps are signed ad hoc, which is enough to try.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import types
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _bare_python() -> None:
    """Checking, building and publishing need no library: where pyobjc isn't installed (the machine that has the release
    certificate installs nothing, see .github/workflows/mint-apps.yml), the numbers a shortcut's name stands for are enough."""
    if importlib.util.find_spec("Quartz") is not None:
        return
    quartz = types.ModuleType("Quartz")
    for key, bit in (("Shift", 17), ("Control", 18), ("Alternate", 19), ("Command", 20), ("SecondaryFn", 23)):
        setattr(quartz, f"kCGEventFlagMask{key}", 1 << bit)
    sys.modules.update(Quartz=quartz, ApplicationServices=types.ModuleType("ApplicationServices"))


_bare_python()
from mint.tools import mint_apps  # noqa: E402

APPS, BUILD, DIST = ROOT / "mint-apps", ROOT / "build" / "mint-apps", ROOT / "dist" / "mint-apps"
KIT = "kit"
STORE = APPS / "store.json"                              # what Settings ▸ Mint apps puts first, and since when there was an app (see shelf())
FOR_LIST = ("file", "sha256", "size", "added")
ONLY_FOR_LIST = ("kind", "mac_app")
RUNTIME = Path.home() / "Library" / "Application Support" / "Hey Mint"


def every() -> list[str]:
    return sorted(p.name for p in APPS.iterdir() if p.is_dir() and p.name != KIT and not p.name.startswith("."))


def manifest(ident: str) -> dict:
    return json.loads((APPS / ident / "app.json").read_text(encoding="utf-8"))


def shelf() -> dict:
    """mint-apps/store.json: {"featured": [id, ...], "added": {id: day}}. `added` is only for the apps that were out before the list
    said it: a new one gets its day when it is published."""
    from mint.core import own_apps
    data = json.loads(STORE.read_text(encoding="utf-8"))
    chosen, added, known = data.get("featured"), data.get("added"), {*every(), *own_apps.APPS}
    if not isinstance(chosen, list) or len(chosen) > mint_apps.FEATURED_MOST or len({*map(str, chosen)}) != len(chosen) \
            or any(ident not in known for ident in chosen):
        raise ValueError(f"store.json: featured is a list of ids, {mint_apps.FEATURED_MOST} at most, each once and each one of the apps")
    try:
        right = all(ident in known and mint_apps._DAY.fullmatch(day) and date.fromisoformat(day) for ident, day in added.items())
    except (AttributeError, TypeError, ValueError):
        right = False
    if not right:
        raise ValueError("store.json: added has the day of an app, such as 2026-12-30")
    return data


def problems(ident: str) -> list[str]:
    """What is wrong with an app's folder, in words."""
    place, found = APPS / ident, []
    try:
        data = manifest(ident)
        app = mint_apps.parse(data)
    except (OSError, ValueError) as error:
        return [f"app.json: {error}"]
    if app.id != ident:
        found.append(f"app.json: id is {app.id}, but the folder is {ident}")
    if app.api != mint_apps.API:
        found.append(f"app.json: api is {app.api}; this Mint speaks {mint_apps.API}")
    if any(key in data for key in FOR_LIST):
        found.append(f"app.json: {', '.join(FOR_LIST)} are filled in when it is published")
    uses, asks = data.get("uses", []), data.get("asks", {})
    if not isinstance(uses, list) or any(use != "microphone" for use in uses):
        found.append('app.json: uses is a list, and can only have "microphone" in it')
    if not isinstance(asks, dict) or set(asks) - {"camera"} or any(not isinstance(words, str) or not 0 < len(words) <= 120 for words in asks.values()):
        found.append("app.json: asks can only have the words for the camera, 120 letters at most")
    if not app.features or not app.text or not app.words:
        found.append("app.json: text, features and words are needed (its page and search show them)")
    if data.get("kind") not in tuple(mint_apps.KINDS):
        found.append(f"app.json: kind is one of {', '.join(mint_apps.KINDS)}")
    if "mac_app" not in data:
        found.append('app.json: mac_app is missing: the command its icon in Applications gives, "settings" for its page, or false for no icon')
    sources = sorted(p for part in ("Sources", "Tests") for p in place.glob(f"{part}/**/*.swift"))
    if not (place / "Sources" / "main.swift").is_file():
        found.append("Sources/main.swift is missing")
    found += [f"{path.relative_to(ROOT)}: no licence header" for path in sources
              if "SPDX-License-Identifier: GPL-3.0-or-later" not in path.read_text(encoding="utf-8")[:400]]
    if app.files and not any(re.search(r"func open\(_ \w+: \[URL\], as ", path.read_text(encoding="utf-8")) for path in sources):
        found.append("app.json: files are named, but nothing in Sources takes them: func open(_ files: [URL], as key: String)")
    extra = [p for p in place.rglob("*") if p.is_file() and p.suffix in (".dylib", ".a", ".framework", ".o", ".zip", ".so")]
    found += [f"{path.relative_to(ROOT)}: only sources, no built files" for path in extra]
    models = [p.name for p in place.glob("Models/*") if p.suffix not in (".mlpackage", ".net") and p.name not in ("README.md", "LICENSES.txt", "convert.py", "plain.py")]
    found += [f"Models/{name}: only .mlpackage, .net, README.md, LICENSES.txt, convert.py and plain.py" for name in models]
    found += [f"Pictures/{p.name}: only .svg, 20 KB at most" for p in place.glob("Pictures/*") if p.suffix != ".svg" or p.stat().st_size > 20_000]
    if (place / "Models").is_dir() and not (place / "Models" / "README.md").is_file():
        found.append("Models/README.md is missing: where they are from, their licences and how they were made")
    return found


COMPILE_MODELS = """
import CoreML
let made = CommandLine.arguments[1]
for path in CommandLine.arguments.dropFirst(2) {
    let from = URL(fileURLWithPath: path), name = from.deletingPathExtension().lastPathComponent
    try FileManager.default.moveItem(at: try MLModel.compileModel(at: from), to: URL(fileURLWithPath: made).appendingPathComponent(name + ".mlmodelc"))
}
"""


def models(ident: str, into: Path) -> None:
    """Its Models/*.net as they are; its Models/*.mlpackage as the .mlmodelc macOS runs (the Command Line Tools have no coremlcompiler)."""
    packages, plain = (sorted((APPS / ident / "Models").glob(f"*.{kind}")) for kind in ("mlpackage", "net"))
    for network in plain:
        shutil.copy(network, into / network.name)
    if packages:
        compiled(packages, into)
    for name, to in (("README.md", "MODELS.md"), ("LICENSES.txt", "LICENSES.txt")) if packages or plain else ():
        if (APPS / ident / "Models" / name).is_file():
            shutil.copy(APPS / ident / "Models" / name, into / to)


def compiled(packages: list[Path], into: Path) -> None:
    with tempfile.TemporaryDirectory() as place:
        code = Path(place) / "main.swift"
        code.write_text(COMPILE_MODELS, encoding="utf-8")
        subprocess.run(["xcrun", "swiftc", "-swift-version", "5", str(code), "-o", str(Path(place) / "compile")], check=True)
        subprocess.run([str(Path(place) / "compile"), str(into), *map(str, packages)], check=True)


def pictures(ident: str, into: Path) -> None:
    """Its Pictures/*.svg: `Bundle.main.resourceURL` has them."""
    for picture in sorted((APPS / ident / "Pictures").glob("*.svg")):
        shutil.copy(picture, into / picture.name)


def signed_by(ident: str) -> list[str]:
    """The certificate an app wants to be signed with, where its sources name one (Mint Face ID: its versions know each other by it)."""
    return [json.loads(f'"{rule}"') for path in sorted((APPS / ident / "Sources").glob("*.swift"))
            for rule in re.findall(r'static let ours = "((?:[^"\\]|\\.)*)"', path.read_text(encoding="utf-8"))]


def build(ident: str) -> Path:
    """-> build/mint-apps/<Program>.app, signed."""
    app = mint_apps.parse(manifest(ident))
    bundle = BUILD / f"{app.run}.app"
    shutil.rmtree(bundle, ignore_errors=True)
    contents = bundle / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    sources = [str(p) for folder in (APPS / KIT, APPS / ident / "Sources") for p in sorted(folder.rglob("*.swift"))]
    subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-O", "-target", f"arm64-apple-macos{app.macos}", *sources,
                    "-module-name", app.run, "-o", str(contents / "MacOS" / app.run)], check=True, cwd=ROOT)
    subprocess.run(["strip", "-x", str(contents / "MacOS" / app.run)], check=True, capture_output=True)
    shutil.copy(APPS / ident / "app.json", contents / "Resources" / "app.json")
    shutil.copy(ROOT / "LICENSE", contents / "Resources" / "LICENSE")
    models(ident, contents / "Resources")
    pictures(ident, contents / "Resources")
    asks, rights = {}, {}                        # (without its right macOS never asks for a program with a hardened runtime)
    data = manifest(ident)
    if "camera" in app.needs:
        asks["NSCameraUsageDescription"] = data.get("asks", {}).get("camera") or f"{app.name}: {app.about}. Nothing the camera sees is kept or sent."
        rights["com.apple.security.device.camera"] = True
    if "microphone" in data.get("uses", []):    # (Mint has the permission; the program that listens still needs the right)
        rights["com.apple.security.device.audio-input"] = True
    if "calendar" in app.needs:
        asks["NSCalendarsFullAccessUsageDescription"] = f"{app.name} shows your next events and birthdays."
        rights["com.apple.security.personal-information.calendars"] = True
    if any("sendEvent(options:" in Path(path).read_text(encoding="utf-8") for path in sources):      # (Apple events: it asks another app)
        rights["com.apple.security.automation.apple-events"] = True
    with open(contents / "Info.plist", "wb") as out:
        plistlib.dump({**asks, "CFBundleIdentifier": mint_apps.SIGNED_AS + app.id, "CFBundleName": app.name, "CFBundleExecutable": app.run,
                       "CFBundlePackageType": "APPL", "CFBundleShortVersionString": app.version, "CFBundleVersion": app.version,
                       "LSMinimumSystemVersion": app.macos, "LSUIElement": True, "NSHighResolutionCapable": True,
                       "NSHumanReadableCopyright": f"{app.author}. GPL-3.0-or-later, source: github.com/shivatmax/hey-mint"}, out)
    identity = os.environ.get("SIGN_IDENTITY") or "-"
    sign = ["codesign", "--force", "--sign", identity]
    if identity != "-":
        sign += ["--options", "runtime", "--timestamp=none" if os.environ.get("SIGN_TIMESTAMP") == "0" else "--timestamp"]
        if rights:
            (BUILD / f"{app.run}.entitlements").write_bytes(plistlib.dumps(rights))
            sign += ["--entitlements", str(BUILD / f"{app.run}.entitlements")]
        sign += ["--keychain", os.environ["SIGN_KEYCHAIN"]] if os.environ.get("SIGN_KEYCHAIN") else []
    subprocess.run([*sign, str(bundle)], check=True, capture_output=True)
    subprocess.run(["codesign", "--verify", "--strict", str(bundle)], check=True)
    for rule in signed_by(ident) if identity != "-" else []:
        if subprocess.run(["codesign", "--verify", f"-R={rule}", str(bundle)], capture_output=True).returncode:
            raise SystemExit(f"{ident}: it is signed with another certificate than its sources name, so it could keep nothing safe.\n"
                             f"Put yours in mint-apps/{ident}/Sources (static let ours), or build without SIGN_IDENTITY to try it.\n  {rule}")
    return bundle


HEAVY = {"shots", "keyboard"}            # checks that count millions of picture points, or make hundreds of sounds: minutes, unless they are built with -O, as the app is (others only build slower)


def test(ident: str) -> int:
    """The app's own checks: mint-apps/<id>/Tests, compiled with its sources instead of its main.swift."""
    app = mint_apps.parse(manifest(ident))
    BUILD.mkdir(parents=True, exist_ok=True)
    sources = [str(p) for folder in (APPS / KIT, APPS / ident / "Sources", APPS / ident / "Tests") for p in sorted(folder.rglob("*.swift"))
               if p != APPS / ident / "Sources" / "main.swift"]
    # -wmo: one compiler for all files; without it one after another starts for each file and reads all the others again (up to twice the work)
    with tempfile.TemporaryDirectory(dir=BUILD) as place:                    # (several test runs may be at it side by side)
        program = Path(place) / f"{app.run}Tests"
        subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-wmo", *(["-O"] if ident in HEAVY else []), "-target", f"arm64-apple-macos{app.macos}", *sources,
                        "-module-name", f"{app.run}Tests", "-o", str(program)], check=True, cwd=ROOT)
        models(ident, Path(place))
        pictures(ident, Path(place))
        code = subprocess.run([str(program)], timeout=600, stdin=subprocess.DEVNULL, cwd=place).returncode
        os.replace(program, BUILD / program.name)
    if code < 0:
        print(f"{ident}: its checks crashed (signal {-code}); the report is in ~/Library/Logs/DiagnosticReports", file=sys.stderr)
    return code


def number(version) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", str(version)))


def for_list(data: dict, before: dict) -> dict:
    """What the list says anew about a version that is already out."""
    said = {key: data[key] for key in ONLY_FOR_LIST if key in data}
    if said.get("mac_app") not in (None, False, "settings", *(row["key"] for row in before.get("commands", []) if not row.get("takes"))):
        print(f"{data['id']}: mac_app is a command that {before['version']} hasn't got; it comes with the next version", file=sys.stderr)
        del said["mac_app"]
    return said


def publish(old: dict) -> Path:
    """The zips that are new and the list of all of them."""
    shutil.rmtree(DIST, ignore_errors=True)
    DIST.mkdir(parents=True)
    out = {item["id"]: item for item in old.get("apps", []) if isinstance(item, dict) and item.get("id")}
    rows, store = [], shelf()
    for ident in every():
        data = manifest(ident)
        if data.get("example"):
            continue
        before = out.get(ident)
        day = (before or {}).get("added") or store["added"].get(ident) or ("" if before else date.today().isoformat())
        since = {"added": day} if day else {}
        if before and number(before.get("version")) >= number(data["version"]):      # (higher: an old run, started again)
            same = before.get("version") == data["version"]           # (these are read from the list too: no new version needed)
            rows.append({**before, **for_list(data, before), **since} if same else before)
            continue
        bundle = build(ident)
        file = f"{ident}-{data['version']}.zip"
        subprocess.run(["ditto", "-c", "-k", "--keepParent", "--norsrc", "--noextattr", "--noqtn", str(bundle), str(DIST / file)],
                       check=True)
        raw = (DIST / file).read_bytes()
        rows.append({**data, "file": file, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), **since})
        print(f"{file}: {len(raw) / 1000:.0f} KB")
    index = DIST / "index.json"
    index.write_text(json.dumps({"api": mint_apps.API, "featured": store["featured"], "apps": rows}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if len(mint_apps._parse_index(index.read_bytes())) != len(rows):
        raise SystemExit("Mint can't read the list that was made")
    return index


def try_it(ident: str) -> None:
    """Into the installed Hey Mint, switched on. Its Mint Lite sees the setting change and starts it."""
    if not (RUNTIME / "mint").is_dir():
        raise SystemExit("There is no installed Hey Mint: install the app first.")
    if not (RUNTIME / "mint" / "app" / "lite_apps.py").is_file():
        raise SystemExit("The Hey Mint on this Mac is too old for Mint apps: update it, or run make dev-install.")
    bundle = build(ident)
    wanted = mint_apps.parse(manifest(ident))
    code = ("import sys; from pathlib import Path; from mint.tools import mint_apps as m; ident, bundle = sys.argv[1:]\n"
            "import json, time\n"
            "try: app = m.parse(json.loads((Path(bundle) / 'Contents/Resources/app.json').read_text()), Path(bundle))\n"
            "except ValueError as e: sys.exit(f'The Hey Mint on this Mac is too old for this app ({e}): update it, or run make dev-install.')\n"
            "m.turn(ident, False); time.sleep(2.5)\n"
            "done = m.put(Path(bundle), app); m._change(ident, version=done.version, on=True, trying=True); print(done.name, done.version, 'is in Mint, on')")
    done = subprocess.run([str(RUNTIME / ".venv" / "bin" / "python"), "-c", code, wanted.id, str(bundle)], cwd=RUNTIME)
    if done.returncode:
        raise SystemExit(done.returncode)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("check", "build", "test", "try", "publish"))
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--old", type=Path)
    parser.add_argument("--unsigned", action="store_true", help="publish: without a certificate, to look at the result (Mint refuses it)")
    args = parser.parse_args()
    ids = args.ids or every()
    bad = {ident: found for ident in ids if (found := problems(ident))}
    for ident, found in bad.items():
        print("\n".join(f"{ident}: {line}" for line in found), file=sys.stderr)
    try:
        shelf()
    except (OSError, ValueError) as error:
        bad["store.json"] = [str(error)]
        print(error, file=sys.stderr)
    if bad:
        raise SystemExit(1)
    if args.what == "check":
        print(f"{len(ids)} Mint app(s) checked: {', '.join(ids)}")
    elif args.what == "build":
        for ident in ids:
            print(build(ident))
    elif args.what == "test":
        if any([test(ident) for ident in ids if (APPS / ident / "Tests").is_dir()]):
            raise SystemExit(1)
    elif args.what == "try":
        if len(args.ids) != 1:
            raise SystemExit("try takes one app")
        try_it(args.ids[0])
    else:
        if os.environ.get("SIGN_IDENTITY", "-") in ("", "-") and not args.unsigned:
            raise SystemExit("SIGN_IDENTITY is missing: Mint would refuse apps that its maker didn't sign.")
        old = json.loads(args.old.read_text(encoding="utf-8")) if args.old else {}
        print(publish(old))


if __name__ == "__main__":
    main()
