# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Tidying a folder, with a preview and an undo: "clean up my Downloads", "sort my
Desktop by project", "put the invoices in Downloads into folders by month".

1. plan - reads the folder's files (name, kind, size, date, and the first lines of each
   document's text), finds exact duplicates, and Gemini Flash Lite proposes where each
   file goes (sub-folders of that folder) and a better name only when the current one
   says nothing ("document (3).pdf"). Nothing moves yet: the plan is summarised for
   the user, who can change it ("keep the screenshots where they are").
2. apply - moves the files as planned. Never overwrites (a clash gets " 2"), never
   deletes (duplicates go to a Duplicates folder), skips anything changed since the
   plan. Every move is written to a journal.
3. undo - moves everything from the last tidy-up back where it was.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("mint.tools.tidy")

JOURNALS = Path.home() / "Library" / "Application Support" / "Mint" / "tidy"
MAX_FILES = 400
DOCS = {".pdf", ".doc", ".docx", ".rtf", ".txt", ".md", ".pages", ".odt", ".csv"}
_plan: dict = {}


def _folder(text: str) -> Path | None:
    from mint.tools import harness as harness_tools
    text = str(text or "").strip() or "~/Downloads"
    path = Path(os.path.expanduser(text))
    if not path.is_absolute():
        found, _why = harness_tools._resolve(text, must_exist=True)
        path = found or path
    return path if path.is_dir() else None


def _digest(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _snippet(path: Path) -> str:
    if path.suffix.lower() not in DOCS or path.stat().st_size > 30_000_000:
        return ""
    try:
        from mint.tools import harness as harness_tools
        text, _ = harness_tools._text_of(path)
        return " ".join(text.split())[:240]
    except Exception:
        return ""


def _scan(folder: Path) -> list[dict]:
    now = time.time()
    items, fresh = [], []
    for entry in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_file() or entry.name.startswith(".") or entry.suffix.lower() in {".part", ".crdownload",
                                                                                          ".download", ".tmp"}:
            continue
        st = entry.stat()
        item = {"path": entry, "name": entry.name, "size": st.st_size, "mtime": st.st_mtime}
        items.append(item)
        if now - st.st_mtime < 120:
            fresh.append(item)
        if len(items) >= MAX_FILES:
            break
    if fresh:
        # A file still being written (a download, an export) keeps growing: leave only those out. Skipping
        # everything under two minutes old left a folder of just-made files "with no loose files" (bench).
        time.sleep(0.6)
        for item in fresh:
            try:
                st = item["path"].stat()
            except OSError:
                items.remove(item)
                continue
            if st.st_size != item["size"] or st.st_mtime != item["mtime"]:
                items.remove(item)
    with ThreadPoolExecutor(6) as pool:
        for item, snippet in zip(items, pool.map(lambda i: _snippet(i["path"]), items)):
            item["snippet"] = snippet
    # Exact duplicates: same size first, then the same bytes.
    by_size: dict[int, list[dict]] = {}
    for item in items:
        if not item["path"].is_symlink():       # a link is not a second copy of what it points to
            by_size.setdefault(item["size"], []).append(item)
    for group in by_size.values():
        if len(group) > 1 and group[0]["size"] > 0:
            seen: dict[str, dict] = {}
            copyish = re.compile(r"\(\d+\)|\bcopy\b| \d+$", re.I)
            # Keep the one with a real name ("report.pdf", not "report (2).pdf"), then the oldest.
            for item in sorted(group, key=lambda i: (bool(copyish.search(Path(i["name"]).stem)), i["mtime"])):
                key = _digest(item["path"])
                if key in seen:
                    item["duplicate_of"] = seen[key]["name"]
                else:
                    seen[key] = item
    return items


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def plan(folder_text: str, how: str = "") -> str:
    from mint.core import llm
    folder = _folder(folder_text)
    if folder is None:
        return f"FAILED: no folder '{folder_text}'."
    folder = folder.resolve()
    home = Path.home().resolve()
    if folder in (home, Path("/")) or str(folder).startswith(("/System", "/Library", "/Applications", "/usr",
                                                               "/private/var", "/private/etc", "/bin", "/sbin", "/opt")) \
            or folder == home / "Library" or home / "Library" in folder.parents:
        return "Refused: tidy a folder of documents (Downloads, Desktop, a project folder), not the home or a system folder."
    items = _scan(folder)
    if not items:
        return f"{folder.name} has no loose files to tidy."
    existing = [p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")][:60]
    listing = "\n".join(
        f"{i}: {it['name']} | {_size(it['size'])} | {time.strftime('%Y-%m-%d', time.localtime(it['mtime']))}"
        + (f" | text: {it['snippet']}" if it.get("snippet") else "")
        for i, it in enumerate(items) if not it.get("duplicate_of"))
    prompt = (f"Organise the loose files of the folder '{folder.name}' into sub-folders. The user's wish: "
              f"{how or 'sort them sensibly by what they are'}.\n"
              f"Sub-folders that already exist (reuse them when they fit): {', '.join(existing) or 'none'}.\n"
              "Default groups when the user has no wish: Documents, PDFs by topic when clear (Invoices & Receipts, "
              "Statements, Tickets & Travel, Contracts), Images, Screenshots, Videos, Audio, Installers (.dmg .pkg), "
              "Archives (.zip), Code, Spreadsheets, Presentations. At most two levels ('Invoices/2026-09'). "
              "Suggest a new name ONLY when the current one says nothing ('document (3).pdf', 'download.pdf', "
              "'Untitled.png'), from the file's text; keep the extension; otherwise rename null. A file that should "
              "stay where it is: to = \"\".\n"
              'Return JSON: {"moves": [{"i": <number>, "to": "<sub-folder>", "rename": null}]}\n\nFILES:\n' + listing)
    answer = llm.think(prompt, json=True, kind="file plan")
    if not isinstance(answer, dict):
        return "FAILED: could not work out a plan (no answer from Gemini). Try again in a moment."
    moves = []
    for m in answer.get("moves") or []:
        try:
            item = items[int(m.get("i"))]
        except (TypeError, ValueError, IndexError):
            continue
        to = re.sub(r"[^\w &().,'/-]", "", str(m.get("to") or "")).strip("/ ").replace("..", "")
        rename = str(m.get("rename") or "").strip()
        if rename:
            rename = re.sub(r'[/:\\\\]', "-", rename)
            if Path(rename).suffix.lower() != item["path"].suffix.lower():
                rename += item["path"].suffix
            if rename == item["name"]:
                rename = ""                      # "renamed" to the same name: no rename
        if to or rename:
            moves.append({"from": str(item["path"]), "to": to, "rename": rename or None,
                          "mtime": item["mtime"]})
    dupes = [{"from": str(it["path"]), "to": "Duplicates", "rename": None, "mtime": it["mtime"],
              "duplicate_of": it["duplicate_of"]} for it in items if it.get("duplicate_of")]
    _plan.clear()
    _plan.update(folder=str(folder), moves=moves + dupes, made=time.time(), how=how)
    counts = Counter(m["to"] or "(stays, renamed)" for m in _plan["moves"])
    renames = [f"{Path(m['from']).name} → {m['rename']}" for m in moves if m["rename"]][:5]
    lines = ", ".join(f"{folder_name} {n}" for folder_name, n in counts.most_common(12))
    return (f"Plan for {folder} ({len(items)} files; nothing moved yet): {len(_plan['moves'])} to move - {lines}."
            + (f" Renames: {'; '.join(renames)}." if renames else "")
            + (f" {len(dupes)} exact duplicate(s) go to Duplicates (not deleted)." if dupes else "")
            + " Tell the user this in a sentence or two and ask whether to go ahead (tidy action=apply), or what "
              "to change (tidy action=plan again with their wish in `how`).")


def _unique(target: Path) -> Path:
    if not target.exists():
        return target
    for n in range(2, 1000):
        candidate = target.with_name(f"{target.stem} {n}{target.suffix}")
        if not candidate.exists():
            return candidate
    raise OSError(f"too many files called {target.name}")


def apply() -> str:
    if not _plan.get("moves"):
        return "There is no tidy-up plan to apply. Make one first (tidy action=plan)."
    if time.time() - _plan["made"] > 3600:
        return "That plan is over an hour old; make a fresh one (tidy action=plan)."
    folder = Path(_plan["folder"])
    journal, skipped, failed = [], 0, []
    JOURNALS.mkdir(parents=True, exist_ok=True)
    path = JOURNALS / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    from mint.tools import undo as undo_log

    def save() -> None:
        """Before each move, so a Mint that is ended midway can still put back what it moved."""
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"folder": str(folder), "moves": journal}, indent=1, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        tmp.replace(path)

    def note(what: str) -> None:
        undo_log.record("tidy", what, {"kind": "tidy", "journal": str(path)}, once=str(path))

    try:
        for m in _plan["moves"]:
            source = Path(m["from"])
            try:
                if not source.exists() or abs(source.stat().st_mtime - m["mtime"]) > 1:
                    skipped += 1                 # gone or changed since the plan
                    continue
                target_dir = folder / m["to"] if m["to"] else source.parent
                target = _unique(target_dir / (m["rename"] or source.name))
                if folder.resolve() not in target.resolve().parents:
                    skipped += 1
                    continue
                target_dir.mkdir(parents=True, exist_ok=True)
                journal.append({"from": str(source), "to": str(target)})
                try:
                    save()
                    if len(journal) == 1:
                        note(f"tidying {folder.name}")
                    os.rename(source, target)
                except OSError:
                    journal.pop()
                    raise
            except OSError as error:             # one file that cannot move does not stop the rest
                failed.append(f"{source.name} ({error.strerror or error})")
    finally:
        if path.exists():
            if journal:
                save()                           # without a move that was noted and then failed
            else:
                path.unlink(missing_ok=True)
                undo_log.drop(str(path))
        _plan.clear()
    if journal:
        note(f"tidying {folder.name} ({len(journal)} files moved)")
    folders = Counter(Path(j["to"]).parent.name for j in journal)
    return (f"Tidied {folder.name}: moved {len(journal)} file(s) into "
            + ", ".join(f"{k} ({v})" for k, v in folders.most_common(8))
            + (f"; skipped {skipped} that changed since the plan" if skipped else "")
            + (f"; could not move {', '.join(failed[:5])}" if failed else "")
            + ". Nothing was deleted. \"Undo that\" puts everything back (tidy action=undo).")


def undo(journal: str = "") -> str:
    """Put the last tidy-up back - or the one in `journal` (the undo tool names it)."""
    if journal and Path(journal).parent == _snap_dir():
        return restore_desktop(journal)           # the undo log names a Desktop icon snapshot
    if not journal and _icons_are_the_latest():
        return restore_desktop()
    journals = sorted(JOURNALS.glob("*.json")) if JOURNALS.exists() else []
    if journal and not Path(journal).exists():
        return "FAILED: that tidy-up has already been put back."
    if not journals and not journal:
        return "There is no tidy-up to undo."
    last = Path(journal) if journal else journals[-1]
    data = json.loads(last.read_text())
    back, missing = 0, 0
    for move in reversed(data["moves"]):
        now, was = Path(move["to"]), Path(move["from"])
        if now.exists() and not was.exists():
            was.parent.mkdir(parents=True, exist_ok=True)
            os.rename(now, was)
            back += 1
        elif not was.exists() or now.exists():   # (else: noted, but Mint was ended before it moved)
            missing += 1
    for move in data["moves"]:                  # remove folders the tidy-up made and left empty
        parent = Path(move["to"]).parent
        try:
            if parent != Path(data["folder"]) and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass
    last.rename(last.with_suffix(".undone"))
    from mint.tools import undo as undo_log
    undo_log.settled("tidy")
    return (f"Put {back} file(s) back where they were in {Path(data['folder']).name}"
            + (f"; {missing} had been moved or renamed since and were left alone" if missing else "") + ".")


def duplicates(folder_text: str, remove: bool = False) -> str:
    """Exact duplicates in a folder - the same bytes, never just a similar name ("photo (1).jpg" can be a different
    photo). remove=True moves the extra copies to the Trash (undoable), keeping the one with the real name."""
    folder = _folder(folder_text)
    if folder is None:
        return f"FAILED: no folder '{folder_text}'."
    items = _scan(folder.resolve())
    extra = [it for it in items if it.get("duplicate_of")]
    if not extra:
        similar = [it["name"] for it in items if re.search(r"\(\d+\)|\bcopy\b", Path(it["name"]).stem, re.I)]
        return (f"No exact duplicates in {folder.name}." + (f" {', '.join(similar[:6])} only look like copies by "
                "name; their contents differ, so they are different files - keep them." if similar else ""))
    listing = "; ".join(f"{it['name']} = {it['duplicate_of']}" for it in extra)
    if not remove:
        return f"{len(extra)} exact duplicate(s) in {folder.name} (same contents): {listing}."
    from mint.tools import harness as harness_tools
    if harness_tools._risky("delete"):
        return f"{len(extra)} exact duplicate(s): {listing}. The user did not ask to delete; ask them first."
    import AppKit
    manager = AppKit.NSFileManager.defaultManager()
    gone = []
    from mint.tools import undo as undo_log
    with undo_log.together("file", f"removing {len(extra)} duplicate(s) from {folder.name}"):
        for it in extra:
            ok, trashed, _error = manager.trashItemAtURL_resultingItemURL_error_(
                AppKit.NSURL.fileURLWithPath_(str(it["path"])), None, None)
            if ok:
                gone.append(it["name"])
                if trashed is not None:
                    undo_log.record("file", f"moving {it['name']} to the Trash",
                                    {"kind": "file_untrash", "trashed": str(trashed.path()), "to": str(it["path"])})
    kept = sorted({it["duplicate_of"] for it in extra})
    return (f"Moved {len(gone)} exact duplicate(s) to the Trash: {', '.join(gone)}. Kept {', '.join(kept)}. Files "
            "that only have similar names but different contents were left alone.")


# Only these work through Finder's scripting (tested 5 Dec on macOS 27: size, label and date added fail with -1703).
ARRANGE_BY = {"kind": "kind", "name": "name", "date": "modification date", "modified": "modification date",
              "created": "creation date"}


def _scpt(text: str) -> str:
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def arrange(folder: str = "", by: str = "kind", keep: bool = False) -> str:
    """Lines up the icons of the Desktop (or a folder's Finder window) in a neat grid, grouped by `by`; keep=True
    also keeps them sorted that way from now on (Finder's Sort By). Nothing is moved between folders.
    (4 Dec: "arrange my desktop properly" became run_applescript 'clean up desktop', which Finder rejects
    (-1708), and Mint told the user to do it by hand.)"""
    import subprocess
    key = str(by or "kind").lower().strip()
    order = ARRANGE_BY.get(key) or ("creation date" if "creat" in key else "name" if "name" in key
                                     else "modification date" if re.search(r"date|modif|recent|time", key)
                                     else "kind")
    where = str(folder or "").strip()             # inner spaces are part of the name ("a  b" is not "a b")
    path = Path(os.path.expanduser(where)) if where else Path.home() / "Desktop"
    if not path.is_absolute():
        path = Path.home() / path
    named = where.lower().removeprefix("~/").removeprefix("the ").removeprefix("my ").strip() in ("desktop", "")
    desktop = named or path.resolve() == (Path.home() / "Desktop").resolve()
    saved = ""
    if desktop:
        saved, refused = _snapshot_before("lining up the icons")
        if refused:
            return refused
        body = f"clean up window of desktop by {order}"
        if keep:
            body += f"\nset arrangement of icon view options of window of desktop to arranged by {order}"
        script = f'tell application "Finder"\n{body}\nend tell'
        label = "your Desktop"
    else:
        if not path.is_dir():
            return f"FAILED: there is no folder {where}. Give its path, or say Desktop."
        label = path.name
        # Its own window, closed again whatever happens: the user's windows stay as they were. Clean Up needs the
        # icon view; the folder's own view comes back unless they asked for it to stay sorted.
        keep_line = f"\n    set arrangement of icon view options of w to arranged by {order}" if keep else ""
        restore = "" if keep else "\n    set current view of w to was"
        script = (f'tell application "Finder"\n'
                  f"set w to make new Finder window to (POSIX file {_scpt(str(path))} as alias)\n"
                  "set was to current view of w\n"
                  "try\n"
                  "    set current view of w to icon view\n"
                  f"    clean up w by {order}{keep_line}{restore}\n"
                  "on error problem number code\n"
                  "    close w\n"
                  "    error problem number code\n"
                  "end try\n"
                  "close w\n"
                  "end tell")
    try:
        done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        _drop(saved)
        return f"FAILED: Finder did not answer ({error}). Nothing was changed."
    if done.returncode != 0:
        _drop(saved)
        problem = (done.stderr or done.stdout).strip()[:200]
        if "-1743" in problem or "not authorized" in problem.lower():
            return ("NEEDS PERMISSION: Mint may not control Finder yet - System Settings ▸ Privacy & Security ▸ "
                    "Automation ▸ Mint ▸ Finder. Nothing was changed.")
        return f"FAILED: Finder said: {problem}. Nothing was changed."
    shown = {"modification date": "date modified", "creation date": "date created"}.get(order, order)
    return (f"DONE: lined up the icons on {label} in a neat grid, by {shown}"
            + (" - and they stay sorted that way" if keep else "")
            + ". No file was moved to another folder."
            + (" Their old places were saved: \"put them back\" restores them exactly (tidy action=undo)."
               if saved else "")
            + " To also sort the loose files into folders, use tidy action=plan.")

# --- Desktop icons: exact places, saved first, put back exactly ---------------------------------------------------
# Moving Desktop icons is Finder's own `desktop position`, not the screen operator and never Cmd-Z (7 Dec: six icons
# moved by dragging, "put it back" was Cmd-Z ten times, which cannot undo Finder icon moves, and Finder kept
# snapping the icons to its grid). Every change first saves where each icon is; "put them back" restores that.

ARRANGEMENTS = ("not arranged", "snap to grid", "arranged by name", "arranged by kind",
                "arranged by modification date", "arranged by creation date", "arranged by size",
                "arranged by label")
SNAP_TOLERANCE = 12          # points: a read-back this close to the asked place counts as placed
GRID_TOLERANCE = 70          # points: with snap to grid back on, an icon sits on the nearest grid spot
KEEP_SNAPS = 12
_SPACING = (100, 112)        # a free icon cell, wide x high (Finder's default icon view plus its label)


def _osa(script: str, timeout: float = 30) -> tuple[bool, str]:
    """Run AppleScript -> (ok, output or the problem). The one place tests replace with a fake Finder."""
    import subprocess
    try:
        done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"Finder did not answer ({error})"
    if done.returncode != 0:
        return False, (done.stderr or done.stdout).strip()[:200]
    return True, done.stdout


def _snap_dir() -> Path:
    return JOURNALS / "desktop"


def _permission_words(problem: str) -> str:
    if "-1743" in problem or "not authorized" in problem.lower():
        return ("NEEDS PERMISSION: Mint may not control Finder yet - System Settings > Privacy & Security > "
                "Automation > Mint > Finder. Nothing was changed.")
    return f"FAILED: Finder said: {problem}. Nothing was changed."


_READ = """tell application "Finder"
set out to ""
try
    set out to out & "ARR" & tab & ((arrangement of icon view options of window of desktop) as text) & linefeed
end try
try
    set b to bounds of window of desktop
    set out to out & "BOUNDS" & tab & (item 1 of b) & tab & (item 2 of b) & tab & (item 3 of b) & tab & (item 4 of b) & linefeed
end try
repeat with i in (every item of desktop)
    try
        set p to desktop position of i
        set out to out & "ICON" & tab & (name of i) & tab & (item 1 of p) & tab & (item 2 of p) & linefeed
    end try
end repeat
return out
end tell"""


def read_desktop() -> tuple[dict | None, str]:
    """-> ({"arrangement", "bounds", "icons": {name: [x, y]}}, "") or (None, the problem)."""
    ok, out = _osa(_READ)
    if not ok:
        return None, out
    state: dict = {"arrangement": "", "bounds": [0, 0, 1440, 900], "icons": {}}
    for line in out.splitlines():
        part = line.split("\t")
        try:
            if part[0] == "ARR" and len(part) > 1:
                state["arrangement"] = part[1].strip().lower()
            elif part[0] == "BOUNDS" and len(part) >= 5:
                state["bounds"] = [int(float(v)) for v in part[1:5]]
            elif part[0] == "ICON" and len(part) >= 4:
                state["icons"][part[1]] = [int(float(part[2])), int(float(part[3]))]
        except ValueError:
            continue
    return state, ""


def _snapshot_before(what: str) -> tuple[str, str]:
    """Save every Desktop icon's place -> (the snapshot file, "") or ("", the refusal to give: nothing changed)."""
    state, problem = read_desktop()
    if state is None:
        return "", _permission_words(problem)
    folder = _snap_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09d}.json"
        path.write_text(json.dumps({"what": what, "at": time.time(), **state}, ensure_ascii=False, indent=1))
        os.chmod(path, 0o600)
        for stale in sorted(folder.glob("*.json"))[:-KEEP_SNAPS] + sorted(folder.glob("*.undone"))[:-KEEP_SNAPS]:
            stale.unlink(missing_ok=True)
    except OSError as error:
        return "", f"NOT DONE: could not save the icons' places first ({error}), so nothing was changed."
    from mint.tools import undo as undo_log
    undo_log.record("tidy", f"{what} on the Desktop ({len(state['icons'])} icons)",
                    {"kind": "tidy", "journal": str(path)})
    return str(path), ""


def _drop(saved: str) -> None:
    """A change that did not happen needs no snapshot to put back (nor its undo entry)."""
    if saved:
        Path(saved).unlink(missing_ok=True)
        from mint.tools import undo as undo_log
        undo_log.settled("tidy")


def _set_script(icons: dict, arrangement: str, reapply: bool = False) -> str:
    """Set each icon's place. Snap to grid (or any automatic arrangement) is switched off first, or Finder moves the
    icons straight back to its grid; "snap to grid" is switched on again afterwards, the others are not."""
    off = "try\n    set arrangement of icon view options of window of desktop to not arranged\nend try"
    lines = ['tell application "Finder"', off]
    for name, (x, y) in icons.items():
        lines.append(f"try\n    set desktop position of item {_scpt(name)} of desktop to {{{int(x)}, {int(y)}}}\nend try")
    if arrangement == "snap to grid":
        lines.append("try\n    set arrangement of icon view options of window of desktop to snap to grid\nend try")
    elif reapply and arrangement in ARRANGEMENTS and arrangement != "not arranged":
        # Putting back means putting the Desktop's own sort back too (those places came from it).
        lines.append(f"try\n    set arrangement of icon view options of window of desktop to {arrangement}\nend try")
    lines.append("end tell")
    return "\n".join(lines)


def _verify(want: dict, arrangement: str) -> tuple[list[str], str]:
    """Read the Desktop back -> (names that are not where they were asked to be, the problem if unreadable)."""
    now, problem = read_desktop()
    if now is None:
        return [], problem
    slack = GRID_TOLERANCE if arrangement == "snap to grid" else SNAP_TOLERANCE
    off = []
    for name, (x, y) in want.items():
        at = now["icons"].get(name)
        if at is None or abs(at[0] - x) > slack or abs(at[1] - y) > slack:
            off.append(name)
    return off, ""


def _match(names: list[str], icons: dict) -> tuple[list[str], list[str]]:
    """Which of the Desktop's icons the user's words mean (case and ".app" ignored) -> (found, not found)."""
    def key(text: str) -> str:
        return re.sub(r"\.(app|webloc|alias)$", "", str(text).strip().lower())
    by_key = {key(n): n for n in icons}
    found, lost = [], []
    for wanted in names:
        k = key(wanted)
        close = [n for kk, n in by_key.items() if k and (k in kk or kk in k)]
        hit = by_key.get(k) or (close[0] if len(close) == 1 else None)      # "Mail" must not pick Gmail or Mailchimp
        if hit and hit not in found:
            found.append(hit)
        elif not hit:
            lost.append(wanted)
    return found, lost


def list_icons() -> str:
    state, problem = read_desktop()
    if state is None:
        return _permission_words(problem).replace(" Nothing was changed.", "")
    if not state["icons"]:
        return "The Desktop has no icons."
    rows = "; ".join(f"{n} ({x},{y})" for n, (x, y) in sorted(state["icons"].items(), key=lambda i: (i[1][0], i[1][1])))
    snap = " Snap to grid is on." if state["arrangement"] == "snap to grid" else (
        f" Arrangement: {state['arrangement']}." if state["arrangement"].startswith("arranged") else "")
    return f"{len(state['icons'])} icons on the Desktop, name (x,y): {rows}.{snap}"


def _free_spots(count: int, edge: str, bounds: list, taken: list) -> list[list[int]]:
    left, top, right, bottom = bounds
    width, height = _SPACING
    margin = 60
    spots: list[list[int]] = []
    cells_x = max(1, (right - left - 2 * margin) // width)
    cells_y = max(1, (bottom - top - 2 * margin - 40) // height)

    def free(x: int, y: int) -> bool:
        return all(abs(x - tx) >= width - 20 or abs(y - ty) >= height - 20 for tx, ty in taken + spots)
    for step in range(cells_x * cells_y):
        if len(spots) >= count:
            break
        if edge in ("left", "right"):
            col, row = divmod(step, cells_y)
            x = left + margin + col * width if edge == "left" else right - margin - col * width
            y = top + margin + 20 + row * height
        else:
            row, col = divmod(step, cells_x)
            x = left + margin + col * width
            y = top + margin + 20 + row * height if edge == "top" else bottom - margin - row * height
        if free(x, y):
            spots.append([x, y])
    return spots


def _grid_note(arrangement: str) -> str:
    if arrangement == "snap to grid":
        return (" Finder's snap to grid was switched off while moving and is back on, so each icon sits on the "
                "nearest grid spot.")
    if arrangement.startswith("arranged"):
        return (f" The Desktop was set to keep icons sorted ({arrangement}), which stops icons staying where they "
                "are put, so that is off now.")
    return ""


def move_icons(names: str = "", where: str = "right", leave: str = "") -> str:
    """Put Desktop icons at exact places: `names` (comma list; empty or "all" = every icon except `leave`) go to an
    edge (left, right, top, bottom) or to "x,y" for the first. The places they had are saved first."""
    state, problem = read_desktop()
    if state is None:
        return _permission_words(problem)
    icons = state["icons"]
    if not icons:
        return "The Desktop has no icons to move."
    wanted = [n.strip() for n in re.split(r"[,;\n]| and ", str(names or "")) if n.strip()]
    keep, _ = _match([n.strip() for n in re.split(r"[,;\n]", str(leave or "")) if n.strip()], icons)
    if not wanted or [w.lower() for w in wanted] in (["all"], ["everything"]):
        movers = [n for n in icons if n not in keep]
        lost: list[str] = []
    else:
        movers, lost = _match(wanted, icons)
        movers = [n for n in movers if n not in keep]
    if lost and not movers:
        return (f"NOT DONE: no icon called {', '.join(lost)} on the Desktop. It has: {', '.join(sorted(icons)[:30])}. "
                "Nothing was changed.")
    if not movers:
        return "Nothing to move: every icon asked for is one to leave. Nothing was changed."
    place = str(where or "right").strip().lower()
    point = re.fullmatch(r"\(?\s*(\d{1,5})\s*[, ]\s*(\d{1,5})\s*\)?", place)
    stay = [pos for n, pos in icons.items() if n not in movers]
    if point:
        spots = _free_spots(len(movers), "left", [int(point[1]) - 60, int(point[2]) - 80, 10 ** 5, 10 ** 5], stay)
        label = f"({point[1]},{point[2]})"
    else:
        edge = next((e for e in ("left", "right", "top", "bottom") if e in place), "right")
        spots = _free_spots(len(movers), edge, state["bounds"], stay)
        label = f"the {edge} edge"
    if len(spots) < len(movers):
        return "NOT DONE: there is no room for that many icons there. Nothing was changed."
    saved, refused = _snapshot_before(f"moving {len(movers)} icons")
    if refused:
        return refused
    target = dict(zip(movers, spots))
    ok, out = _osa(_set_script(target, state["arrangement"]))
    if not ok:
        _drop(saved)
        return _permission_words(out)
    off, problem = _verify(target, state["arrangement"])
    summary = (f"moved {len(movers) - len(off)} icon(s) to {label}"
               + (f", left {len(icons) - len(movers)} where they were" if len(icons) > len(movers) else "")
               + (f"; no icon called {', '.join(lost)}" if lost else ""))
    tail = (" Their old places are saved: \"put them back\" restores them exactly (tidy action=undo)."
            + _grid_note(state["arrangement"]))
    if problem:
        return f"PARTIAL: {summary}, but could not read the Desktop back to check ({problem}).{tail}"
    if off:
        return f"PARTIAL: {summary}; {', '.join(off[:6])} did not land where asked (Finder moved or refused them).{tail}"
    return f"DONE: {summary}.{tail}"


def restore_desktop(path: str = "") -> str:
    """Put the Desktop icons back exactly where a saved snapshot (the last one, or `path`) had them."""
    folder = _snap_dir()
    snaps = sorted(folder.glob("*.json")) if folder.exists() else []
    last = Path(path) if path else (snaps[-1] if snaps else None)
    if last is None:
        return "There are no saved icon places to put back. Mint saves them before it moves Desktop icons."
    if not last.exists():
        return "FAILED: those icons were already put back."
    try:
        data = json.loads(last.read_text())
        wanted = {str(k): [int(v[0]), int(v[1])] for k, v in dict(data["icons"]).items()}
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return "FAILED: the saved icon places could not be read."
    now, problem = read_desktop()
    if now is None:
        return _permission_words(problem)
    present = {n: pos for n, pos in wanted.items() if n in now["icons"]}
    gone = [n for n in wanted if n not in now["icons"]]
    arrangement = str(data.get("arrangement") or "")
    ok, out = _osa(_set_script(present, arrangement, reapply=True))
    if not ok:
        return _permission_words(out)
    off, problem = _verify(present, arrangement)
    if problem:
        return f"PARTIAL: sent the old places, but could not read the Desktop back to check ({problem})."
    new = [n for n in now["icons"] if n not in wanted]
    extra = ((f" {len(gone)} icon(s) that were there then are gone now ({', '.join(gone[:4])})." if gone else "")
             + (f" {len(new)} newer icon(s) were left where they are." if new else ""))
    if off:
        return (f"PARTIAL: put {len(present) - len(off)} of {len(present)} icons back; {', '.join(off[:6])} would "
                f"not stay in place.{extra}")
    last.rename(last.with_suffix(".undone"))
    from mint.tools import undo as undo_log
    undo_log.settled("tidy")
    return (f"DONE: put {len(present)} Desktop icons back exactly where they were."
            f"{_grid_note(arrangement) if arrangement == 'snap to grid' else ''}{extra}")


def _icons_are_the_latest() -> bool:
    """Is the newest saved Desktop snapshot newer than the newest folder tidy-up? ("undo that" means that one.)"""
    folder = _snap_dir()
    snaps = sorted(folder.glob("*.json")) if folder.exists() else []
    if not snaps:
        return False
    journals = sorted(JOURNALS.glob("*.json")) if JOURNALS.exists() else []
    return not journals or snaps[-1].stat().st_mtime >= journals[-1].stat().st_mtime


PROMPT = """Tidying folders: "clean up / organise / sort my Downloads (Desktop, a folder)" -> tidy action=plan \
(with the user's wish in `how`), tell them the plan briefly and ASK before moving anything; "yes / go ahead" -> \
tidy action=apply; "undo that" -> tidy action=undo. It never deletes: duplicates go to a Duplicates folder. \
"Delete / remove the duplicates (keep one of each)" -> tidy action=remove_duplicates (exact same contents only; \
action=duplicates just lists them). Never decide duplicates by file name: "photo (1).jpg" may be a different photo. \
"Arrange / line up / neaten my desktop (icons)", "make my desktop look organised" -> tidy action=arrange \
(folder=Desktop by default; by=kind/name/date/created; keep=true when they want it to stay sorted) - it only lines the \
icons up, nothing moves; offer action=plan afterwards if they also want files put into folders. Particular \
Desktop icons ("move six icons right, leave three") -> action=list_icons, then action=move_icons (names=, \
where=left/right/top/bottom, leave=); places are saved first; "put them back" -> action=undo, exact. Never Cmd-Z, \
never operate for icons. Never write AppleScript for this. When the user names the exact sub-folders ("Images for pictures, Documents for PDFs"), don't use tidy: list the folder \
and move each file with file_action move, making the folders first."""


def declarations():
    from google.genai import types
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="tidy",
        description=("Organise a folder's loose files into sub-folders (by kind, topic, project or month) with a "
                     "preview: plan (nothing moves), apply (after the user agrees), undo (put the last tidy-up "
                     "back). Never deletes; duplicates go to a Duplicates folder; unhelpful names can be improved. "
                     "duplicates: list exact duplicates (same contents); remove_duplicates: move the extra copies to "
                     "the Trash when the user asked to delete them. arrange: line up the icons of the Desktop (or a "
                     "folder's window) in a neat grid by kind/name/date - \"arrange / neaten my desktop\". list_icons / move_icons: "
                     "exact Desktop icon places, undoable."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["plan", "apply", "undo", "cancel", "duplicates",
                                                  "remove_duplicates", "arrange", "list_icons", "move_icons"]),
            "names": types.Schema(type=S, description="move_icons: icon names, comma list"),
            "where": types.Schema(type=S, description="move_icons: left, right, top, bottom, x,y"),
            "leave": types.Schema(type=S, description="move_icons: names to leave"),
            "by": types.Schema(type=S, description="arrange: kind (default), name, date (modified) or created"),
            "keep": types.Schema(type=types.Type.BOOLEAN,
                                 description="arrange: keep the icons sorted this way from now on"),
            "folder": types.Schema(type=S, description="plan: which folder (default ~/Downloads)"),
            "how": types.Schema(type=S, description="plan: the user's wish, e.g. 'by project', 'invoices by month', "
                                                    "'leave the screenshots'")},
            required=["action"]))]


def tool(args: dict) -> str:
    action = str(args.get("action") or "plan").lower()
    if action == "apply":
        return apply()
    if action == "undo":
        return undo()
    if action in ("duplicates", "remove_duplicates"):
        return duplicates(str(args.get("folder") or "~/Downloads"), remove=action == "remove_duplicates")
    if action == "arrange":
        return arrange(str(args.get("folder") or ""), str(args.get("by") or "kind"), bool(args.get("keep")))
    if action == "list_icons":
        return list_icons()
    if action == "move_icons":
        return move_icons(str(args.get("names") or ""), str(args.get("where") or "right"),
                          str(args.get("leave") or ""))
    if action == "cancel":
        _plan.clear()
        return "Dropped the plan; nothing was moved."
    return plan(str(args.get("folder") or ""), str(args.get("how") or ""))


HANDLERS = {"tidy": tool}
