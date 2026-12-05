# File Actions: Quick wheel, polished panel, clean zip (5 Dec 2026)

User asks:
1. The File Actions panel must look like a professional, polished macOS UI: colours, spacing, animation.
2. Add a quick wheel: a radial menu with only a few smart actions for the selected files, plus a path to the full panel.
3. Zip like Keka: no `__MACOSX`, `._*` or `.DS_Store` junk.
4. Multi-file actions: merge PDFs in an order the user can change, copy all text combined, images into one PDF.

Decisions (made here; don't ask the user):
- **⌃⌥F opens the wheel** at the mouse pointer for the Finder selection. The wheel's centre "All actions" (or a wedge) opens the full panel for the same files. The Finder Quick Action still opens the panel. Settings › Shortcuts: the label "File actions wheel"; the pref key `shortcuts.files` stays the same.
- **No selection:** the wheel shows one wedge, "Choose files…", plus "All actions" (the empty panel to drop files on).

## The wheel (new `mint/ui/file_wheel.py`, mint.ui)
- **Window:** borderless, non-activating, transparent, above all windows, on the screen under the pointer and kept fully on screen. About 300 pt across. NSVisualEffectView (material hudWindow) clipped to a ring, a hairline border, and a soft shadow.
- **Wedges:** 3-6, each with an SF Symbol icon and a short label. Each wedge's icon tint comes from the colour of its group (below). The centre disc shows the file icon (NSWorkspace icon, or a QuickLook thumbnail when cheap), the name or "3 PDFs", and "All actions".
- **Motion:**
  - Open: scale 0.85 to 1 with a spring, a fade in, and wedges staggered by about 15 ms (Core Animation, layer-backed; no Python timers).
  - Hover: the wedge lifts, its fill brightens, and the centre shows the full action name.
  - Click: the wedge pulses and the wheel collapses into a small progress ring at the pointer that shows the job's steps. On finish, a green check morphs in, with a compact toast ("Saved report.docx": Open · Show in Finder) that fades after about 4 s or on hover-out.
  - Errors show orange with the reason.
- **Keys:** 1-6 run a wedge, arrows plus Return, Esc closes, and a click outside closes.
- **Asks:** an action that needs a value ("Under a size…") turns the centre into a small text field with the hint as placeholder; Return runs it.
- **Wedges by selection** (the most useful first, at most 6; skip ops whose tool is missing):

  | Selection | Wedges |
  |---|---|
  | 1 PDF | To Word · Copy text · Smaller · Split pages · Summarise · Zip |
  | 2+ PDFs | Merge… (order sheet) · Copy all text · Smaller · Zip |
  | 1 image | Under a size… · To JPG (to PNG if it is already a JPG) · Remove background · Copy text · Zip |
  | 2+ images | Make one PDF… (order sheet) · Smaller · To JPG · Zip |
  | Video | Smaller · To MP4 (or GIF) · Remove sound · Zip |
  | Audio | To MP3/M4A · Smaller · Zip |
  | Documents | To PDF · Summarise · Zip |
  | Archive | Unzip |
  | Folder or mixed | Zip |

- **Wedge list:** a pure function `wheel_ops(paths) -> list[WheelItem]` in file_ops, tested per row of the table.

## Order sheet (merge PDFs, images into one PDF)
- A small window listing the files in order, each row with a thumbnail, name and page count (PDFs). Drag to reorder, plus "Name A-Z" and "Date" sort buttons and remove (x) per row.
- The primary button is "Merge" or "Make PDF". It is used from the wheel and from the panel's merge button.
- The order is passed to the existing merge op as the path order.

## Copy all text (2+ PDFs/images)
- The existing `text` op works over many files: it joins them in selection order, each preceded by a `── name ──` line, copies the result to the clipboard and saves `Combined text.txt` next to them.
- The toast says "Copied text from 3 files".

## Zip like Keka (file_worker.op_zip)
- Replace ditto and `zip` with Python `zipfile`.
- **Junk skipped at any depth:** `.DS_Store`, `__MACOSX`, AppleDouble `._*`, `.Spotlight-V100`, `.fseventsd`, `.Trashes`, `.TemporaryItems`, `Icon\r`, `.localized`.
- **Entries:** no resource-fork sequestering. Names are UTF-8 (zipfile sets the flag). Unix permissions are kept in `external_attr`. Symlinks are stored as links (`S_IFLNK`, target as data) when they stay inside the selection; otherwise their target is stored.
- **Compression:** files already compressed (jpg, jpeg, png, heic, gif, webp, mp4, mov, m4v, mp3, m4a, aac, zip, gz, 7z, rar, dmg, pdf? No: pdfs often compress) are stored with ZIP_STORED; the rest use ZIP_DEFLATED level 6.
- **Steps and naming:** progress steps go by bytes. Keep the existing naming and `publish` (never overwrite), and the unreadable-file reporting.
- **Unzip:** also skips `__MACOSX` and `._*` entries.
- **Tests:** build a folder with `.DS_Store`, `._x` and `__MACOSX/` content, zip it, and assert they are absent. Also test a non-ASCII name, a symlink inside, an unreadable file, and that zipping a single folder keeps the folder as the top entry.

## Panel polish (file_panel.py)
- **Window:** a borderless-look NSPanel with a full-size content view, hidden title, and the traffic lights kept. NSVisualEffectView background (material `.popover` or `.hudWindow`, following the system appearance; light mode must look right too), 14 pt corner radius, and a subtle shadow.
- **Header:**
  - A 48 pt file icon or thumbnail, name in semibold 15, and secondary "PDF · 3.9 MB".
  - For many files, a stacked-thumbnail look and "3 PDFs · 12 MB".
- **Ask box:** a rounded search-field style with a sparkles icon on the left. "Go" is an accent-coloured pill.
- **Group rows:** the label is in small caps, tertiary colour, with tracking.
- **Action chips:** custom layer-backed buttons, 28 pt high, 8 pt radius, with an icon tinted by group and label text in the primary colour.
  - Chip states: a faint fill (white at 6% in dark, black at 5% in light), hover fill +4%, press scale 0.97, focus ring.
  - Group colours: Convert = systemBlue, Make smaller = systemTeal, Pages = systemOrange, Edit = systemPink, Smart = systemPurple (the Smart ✦ label has a subtle purple-to-blue gradient), Files = systemGray.
- **Running:** an indeterminate-to-determinate progress bar (a thin accent bar) with the step text and a Stop button.
- **Result card:**
  - A rounded inset card with a green check (orange on failure). The message wraps cleanly.
  - Buttons Open · Show in Finder · Use the result as compact secondary pills.
  - The card slides and fades in (about 0.2 s).
- **Layout:** the whole panel animates its height changes (`setFrame:display:animate:`). Keep the 460 width; adjust if needed for balance.
- **Accessibility:** every chip has an accessibility label; Tab order is sensible.

## Constraints
- **Ownership:** Lite owns ⌃⌥F (`file_ops.hotkey` is called from mint.app.lite). The wheel must load in Lite cheaply. Import file_wheel lazily on the first press; no Quartz/QuickLook import at module import (load them inside functions). Lite's import-budget test must stay green. Measure Lite RSS after showing the wheel once (target: still ≤ about 100 MB).
- **Main thread:** all AppKit work is on the main thread. The Finder selection is read off-main, as today.
- **Timers:** none when idle; animations are Core Animation.
- **MAP:** add `file_wheel` (mint.ui.file_wheel) and `file_order` (mint.ui.file_order) to publish/restructure.py. Another builder (Mint Lite) edits the same MAP line, so edit with a precise insert.
- **Tests:** write the tests first:
  - wheel_ops per selection
  - zip junk/UTF-8/symlink cases
  - combined text
  - order sheet reorder producing the merge order
  - wheel keyboard mapping
  - the panel/wheel build without exceptions in light and dark (offscreen)
  The conftest `system_guard` blocks real open/osascript and similar; keep it.
- **Visual proof:** render the panel (1 PDF, 3 PDFs, running, done, failed) and the wheel (each selection type, hover state) offscreen to PNGs in light and dark, in /tmp/mint-x/shots/, and list them in the report for review.

## Addendum (user, 5 Dec): own settings page and a customisable wheel (weapon-wheel style)
File Actions is its own feature, separate from Mint: it runs in Mint Lite. The full Mint is only involved when the
user asks the AI by voice or chat, or picks an AI action, which runs in the worker.

### Prefs (prefs.py defaults; merged for upgraders)
- `file_actions_on` (default true). When off, ⌃⌥F is not registered and the Finder Quick Action shows "File actions are off - turn them on in Settings".
- `file_actions_kinds`: which file kinds the wheel/panel act on. Default: all of pdf, image, video, audio, document, sheet, slides, archive, folder, other. A selection with a disabled kind gets a gentle "Not on for these files" on the wheel.
- `file_wheel`: {selection key: [action keys]}.
  - Selection keys: pdf, pdf+ (2 or more), image, image+, video, audio, document, archive, mixed.
  - Action keys are stable strings: "convert:docx", "convert:jpg", "text", "compress:medium", "compress:strong", "compress:target", "split", "pages", "remove_pages", "rotate", "merge", "summarize", "translate", "tables", "remove_background", "strip", "resize", "trim", "mute", "zip", "unzip".
  - Missing keys fall back to the defaults table. Unknown or unavailable keys are skipped.
- `file_wheel_slots`: 4-8 (default 6). The wheel shows up to this many.
- `shortcuts.files_all`: default ctrl+option+shift+f, opens the full card (panel) directly. ⌃⌥F stays the wheel.

### Wheel editor (new `mint/ui/file_wheel_editor.py`, mint.ui; standalone, light, opens in Lite or Mint)
- **Top:** a segmented control of selection types (PDF, PDFs, Image, Images, Video, Audio, Docs, Archive, Mixed).
- **Live wheel preview:** a big wheel with depth: glass ring, inner shadow, a slight 3D tilt toward the pointer (CATransform3D perspective, small angle), and a glow on the focused wedge. It shows that type's actions, and empty slots appear as dashed outlines with "+".
- **Action tray:** every action that fits the type, as chips coloured by group, with AI actions marked ✦.
- **Editing:**
  - Drag a chip onto a slot to add or replace it.
  - Drag a wedge out of the wheel to remove it, with a poof/fade.
  - Drag between wedges to reorder.
  - Click "+" on an empty slot to pick from a popover list (an accessible alternative to drag).
- **Slot count:** a stepper or slider, 4-8. The wheel re-divides with an animation.
- **Buttons:** "Reset to defaults" for this type, and "Done".
- **Saving:** changes save to settings.json immediately, and Lite reloads them through its settings watch.
- **Opening it:** from Settings › File actions ("Customize wheel…"), from the wheel itself (a small gear on the centre disc, or right-click on the centre), and by voice "customize the file wheel" (Mint tool; optional).

### Settings page (settings_window.py): a new sidebar page "File actions" (SF Symbol "doc.badge.gearshape")
Sits after Connectors. Rows:
- **On/off switch:** "File actions: right-click files in Finder or press ⌃⌥F".
- **"Works on":** a checkbox per file kind, with All/None.
- **Wheel:** a small preview of the PDF wheel, plus a "Customize wheel…" button that opens the editor, and the slots count.
- **Shortcuts:** wheel ⌃⌥F and full card ⌃⌥⇧F, using the existing shortcut recorder rows if there are any (grep settings for "shortcuts.").
- **Finder Quick Action:** installed status, with Install/Remove (existing file_ops.install_quick_action/remove).
- **AI actions:** a note that Summarise, Translate and Tables use the Claude plan or Gemini; a switch `file_actions_ai` (default true) hides AI wedges and buttons when off.
- Aliases in settings: "files", "file actions", "wheel" open this page.
- Lite and Mint both honour `file_actions_on` and `shortcuts.files_all`. Ownership stays with Lite (it already owns "files"), and the hook in lite.py registers files_all too. Report the exact lite.py change needed; the Lite builder applies it.

### Tests
- prefs defaults and merge
- wheel_ops honouring file_wheel, slots, kinds and ai off
- editor model operations (add, replace, remove, reorder, reset) as pure functions
- settings page builds without exceptions
- off means the hotkey is not registered
- PNG shots of the editor (light and dark, with a drag in progress) and the settings page
