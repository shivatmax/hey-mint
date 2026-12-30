# Notch widgets

What people put on their boards in **Customize your notch**. Each folder here is one widget: a small Python file that says what
it shows and what its buttons do. Mint does the rest: drawing, animation, the gallery, the options, VoiceOver, saving.

You can make one. When your pull request is merged, everyone gets it with the next Mint.

## Make one in five minutes

```bash
make setup                                          # once
python scripts/widget.py new coffee "Coffee"        # mint/widgets/coffee, a small widget that already works
python scripts/widget.py show coffee                # a picture of it in every size
python scripts/widget.py check coffee               # is everything there?
make run                                            # Mint from this folder: it is in the gallery of Customize your notch
```

(With `.venv/bin/python` if you didn't activate the environment.) This is a whole widget:

```python
from mint.widgets import kit

_cups = []                                              # (until Mint starts again: keep it in a file for longer)


class Coffee(kit.Widget):
    id, title, symbol, tint = "coffee", "Coffee", "cup.and.saucer.fill", "orange"
    about = "How many cups you had."
    group = "Everyday"
    sizes = ("2x1", "1x1")
    every = 60.0
    options = (kit.choice("most", "Cups a day", ((2, "2"), (3, "3"), (4, "4")), 3),)

    def read(self, chosen):
        return {"cups": len(_cups)}

    def sample(self):
        return {"cups": 2}

    def card(self, state, size, chosen):
        cups, most = state.get("cups", 0), chosen["most"]
        words = kit.column(kit.text(f"{cups} of {most}", "l", bold=True), kit.text("cups", "s", dim=True))
        return kit.row(kit.ring(cups / most, tint="orange", symbol=self.symbol), words, kit.space(),
                       kit.button("drink", symbol="plus", tip="One more"))

    def do(self, action, value, chosen):
        if len(_cups) >= chosen["most"]:
            return "That was the last one for today."
        _cups.append(value)


WIDGET = Coffee()
```

## The four functions

| | When | What it gives |
|---|---|---|
| `read(chosen)` | In the background, every `every` seconds, **only while the widget is visible** | What you found, as a dictionary: the *state*. It may take its time |
| `card(state, size, chosen)` | Each time something changed | The blocks to show. Quick: no files, no web. `state` is `{}` until the first reading is done |
| `do(action, value, chosen)` | A button was pressed or a slider moved, in the background | `None`, or what went wrong in words for the user |
| `sample()` | For the gallery and the tests | A made-up state. Nobody's real data |

`chosen` has the user's options (and `chosen["_id"]`, this widget's own id, never given to another one, for what you keep). `size` is in cells:
`size.w`, `size.h`. `available()` says whether it makes sense on this Mac.

Sizes go from `4x2` down to half a cell: `0.5x1` (an icon with its name), `1x0.5` (one line) and `0.5x0.5` (a small button). If you add those, begin
`card()` with `if size.small:` and show the one thing that matters, best as one button. `sizes[0]` is the size it is added with.

Widgets can take turns in one place, by hours the user sets; there is nothing to do for that. If yours has nothing to show at times, say so in
`idle(chosen, now)`: then the next one has its turn. `rests(chosen)` says that it will be idle at some hours by itself.

## The blocks

| Block | Shows |
|---|---|
| `text(words, size, bold, dim, tint, lines, align)` | Words. Sizes `s`, `m`, `l`, `xl` |
| `icon(symbol)`, `icon(app="com.apple.Safari")`, `picture(path)` | An [SF Symbol](https://developer.apple.com/sf-symbols/), an app's icon, an image file |
| `button(do, title, symbol, value, on, tip, soft)` | Something to press. Without a title it needs a `tip`. `on`: lit. `soft`: a breath of its `tint` behind it |
| `tile(symbol, tint, size, do, tip)` | A white symbol on a rounded square of a colour, as an app's icon. Sizes `m`, `l` |
| `slider(do, value)`, `bar(value)`, `ring(value, words)` | A level from 0 to 1 |
| `listing(line(title, sub, do, side, tick), ...)` | Lines under each other, as many as fit |
| `launch(do, title, sub, symbol, app, path, left, more)` | Something that opens: an icon with its name, `left` of its time, and a right-click menu (`more`) |
| `row(...)`, `column(...)`, `grid(...)`, `space()` | Arrange the others. `space()` takes the room that is left |
| `message(words, title, do)`, `figure(value, label)` | Ready arrangements: a sentence with one button; a number and what it is |

`wash(card, tint)` puts a breath of a colour behind the whole card.

What doesn't fit is left out from the end, so put what matters first. Colours are names (`mint`, `blue`, `amber`...) or `#RRGGBB`.

Three actions Mint does itself: `button("go", "Open", value="settings:clipboard")` (or `"tab:agents"`) goes somewhere, and
`button("ask", "My day", value="What does my day look like?")` asks Mint. `customize` opens "Customize your notch" on this widget (the quick
links give it the link whose box should open, or `new`).

**Your week** (`week`) is the one widget with a view of its own: the notch's calendar, which Mint had already. A new widget uses the blocks.

## The options

`switch`, `choice`, `several`, `words`, `apps`, `buttons` and `links` in `kit.py`. Mint makes the controls. A saved value that no longer
fits goes back to its default.

## Good to know

- **Light.** Mint runs all day on 8 GB Macs. Nothing runs while the widget isn't visible; no threads or timers of your own, `every` as
  long as it can be. Import what is heavy inside `read()`.
- **Honest.** Every button must do what it says. If macOS says no, return why. If something needs a permission, show `message()`
  with a button that calls `kit.allow("calendar")`; never ask by yourself.
- **Private.** If your widget sends anything to the internet, say so in `about` or in an option's `hint`, send only what the user
  typed for it, and add a line to `PRIVACY.md`. No keys, no accounts, no tracking.
- **Yours.** Code you copy needs a licence that fits GPL-3.0-or-later and a line in `THIRD_PARTY.md`.
- Use what Mint has: `mint.tools.switches`, `music`, `shortcuts`, `windows`, `mint.core.battery`... `python scripts/widget.py check` and
  `make test` try every widget in every size.

## Other ways to add something

- **A ready board**: a JSON file in [`ready/`](ready). Arrange it in Customize your notch, then **··· ▸ Copy, to share it**, and add an
  `"about"` line.
- **A group of apps**: a JSON file in [`with_apps/`](with_apps) with the bundle identifiers of its apps and what Home shows while one of them is in
  front. Two rows beside Mint (four cells) look best. An app missing in a group? Add its identifier (`osascript -e 'id of app "Name"'`).
- **A ready look** for the whole notch: a JSON file in [`looks/`](looks): what is beside Mint, its round buttons, and which ready boards.
- **A bigger thing of its own** (windows, a menu, its own process) is a [Mint app](../../mint-apps/README.md). Each installed app
  gets a widget by itself, with a button for each of its `commands`.
