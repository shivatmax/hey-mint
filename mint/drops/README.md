# Drops: what the notch offers for a file

Drag a file to the notch. On the left is the shelf; next to it are tiles: AirDrop, Smaller, To JPG, Zip. Each tile comes from a **drop**,
and each drop is one folder here. Add a folder and its tiles are there; nothing has to be registered.

A **Mint app** needs no folder here: it says in its `app.json` which files it takes
([how](../../mint-apps/README.md#let-people-drag-files-to-your-app)), and `mint_apps` shows its tile.

## Make one

`mint/drops/copy_path/__init__.py`:

```python
"""Copies where the files are, as text."""

from mint.drops.kit import Choice, Drop


class CopyPath(Drop):
    id, title, order = "copy_path", "Copy the path", 60
    about = "Where the files are, as text to paste."

    def choices(self, paths):
        return [Choice("copy", "Copy path", "link", "teal")]

    def do(self, key, paths, point):
        import AppKit
        board = AppKit.NSPasteboard.generalPasteboard()
        board.clearContents()
        board.setString_forType_("\n".join(paths), AppKit.NSPasteboardTypeString)


DROP = CopyPath()
```

| | |
|---|---|
| `id` | the folder's name |
| `title`, `about` | shown in Settings, where a person can switch your drop off |
| `order` | a whole number; lower is nearer to the start; the notch shows 12 tiles at most. With more, the drop that has the most loses some, but never its last one |
| `choices(paths)` | the tiles for these files; `[]` when there is nothing to do with them |
| `Choice(key, label, symbol, tint)` | `symbol` is an [SF Symbol](https://developer.apple.com/sf-symbols/), `tint` one of `mint.widgets.kit.TINTS`, or a colour such as `#22B07D` |
| `switches()` | only for a drop with several check boxes in Settings |
| `do(key, paths, point)` | the files were let go on your tile, at `point` on the screen |

## Rules

- `choices()` runs while the person is dragging. Look at names and sizes only: don't open files, start programs or use the internet there.
- `do()` runs on the main thread. Work that takes longer than a blink goes on a thread of its own.
- Never change or delete the files that were dropped: make a new file next to them.
- Import inside the functions, not at the top (only `mint.drops.kit` at the top), so an unused drop costs nothing.
- Only offer what works on this Mac. A tile that ends in "not installed" shouldn't be there.
- Two words at most on a tile, in plain English.

Check it with `python -m pytest tests/test_notch_drop.py`: every folder here is tested by itself.
