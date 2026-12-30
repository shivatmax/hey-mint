# The landing page

How [hey-mint.pages.dev](https://hey-mint.pages.dev/) is designed, and the rules to keep when you change it.
Source: `guide/src/index.html`, `guide/assets/landing.css`, `guide/assets/landing.js`, and the head, bar and footer in
`guide/build.py`. The docs pages keep their own look (`guide/assets/guide.css`); the orb and the crew are shared
(`guide/assets/mint.css`, `guide/assets/critters.js`).

## The idea

On this page, the notch that Mint lives in becomes the site's bar, the hero, the frame of every picture, and the thing
that does what you type.

One shape: **flat on top, round below, hanging from whatever is above it.** Buttons, tiles, fields, table columns and
the letters in the footer all follow it. The big notches also have the concave ears of the app's own outline
(`Island` in `landing.js` draws the path of `mint/ui/notch.py`, on critically damped springs).

There is one Mint on the page. It sits in the hero, slips into the small notch under the bar when you scroll, and flies
out to point, number, click and come home. What it understands is the `KNOWS` list in `landing.js`: plain patterns,
nothing is sent anywhere. The Install buttons copy the line for Terminal and say what to do with it (`assets/install.js`); the app as a file is a link in that box. The page asks before it opens another site or starts a download, like the app does.

## Colour

| Token | Light | Used for |
|---|---|---|
| `--ground`, `--ink`, `--tile` | `#F3F6F8`, `#0B1114`, `#E2E9EE` | the page, text, quiet tiles |
| `--black` | `#000` | the notch, wherever it is, and nothing else large |
| `--field-mint`, `--field-pale` | `#5FE0CF`, `#BFF3EA` | hero, price; what Mint itself does ("Do it", "Yes") |
| `--field-sun` | `#FFD166` | **Install, always**, and the stage behind a notch |
| `--field-rose` | `#FF9DC0` | meeting notes, music; small doses |
| `--field-deep` | `#0B4B46` | the crew, making an add-on, the call to your Mac |

- Install is yellow in the bar and the welcome window; “Or download it” is black, the second choice. Never set it in mint: it disappears into the hero.
- Whole sections change colour; nothing fades into anything. No gradients (the orb is the exception), no shadows on
  things at rest, no hairlines, no glass.
- Dark is the same page with the tokens in `[data-theme=dark]`. Light is the default; the visitor's choice is kept.

## Type

Schibsted Grotesk (SIL OFL 1.1), served from `guide/assets/fonts/`, one family for everything but the Terminal line.
Weights 400, 600 and 800. Sizes are the `--step-*` tokens. Headlines take two lines at most at every width. No small
labels above headings, no numbering, no emoji.

## Sections

| Section | What it proves | What you can do |
|---|---|---|
| `#top` | It lives in the notch and does what you ask | Type or press a request; pull a coloured tab |
| `#notch` | The notch is useful by itself | Play, search, flip a switch, allow a command |
| `#hands` | Hears, finds, asks, checks | Drag Mint along the track; press Send or No |
| `#more` | Everything else, one small working scene each | Play the film, open the docs at that feature |
| `#crew` | Long jobs run beside you | Poke them; put on a show |
| `#add-ons` | Small apps you add, or make. **Only ones people can install today**, each with a picture drawn in HTML (`ad-` classes) | Open the guide for making one |
| `#compare` | What Mint does beside Skydive, Freefall and Boring Notch | On a phone, pick one to compare |
| `#price`, `#safety`, `#faq` | Free, careful, honest about limits | Answer the approval card |
| `#get` | Installing is short | Tell it your name; copy the line |

### The comparison

Its rows are features Mint has. The others' cells come only from their own pages: **Yes** or a few words when the page
says so, **Not listed** when it doesn't mention it. The note under the table says that, says when it was checked, and links
the sources. Check them again and change the date whenever you touch the table. Limits (Apple silicon only, no
Windows, Google's daily limits) belong in the questions, and stay there.

## Motion

- Only `transform` and `opacity`. Entrances use `--ease-out` for 0.7 to 1.1 s, 75 ms apart, once.
- Things drop in from what they hang from. Hover pulls them down a little.
- Scenes and the ticker run only on screen.
- With Reduce Motion nothing travels and every scene shows how it ends. Without the script everything is readable:
  the `js` class that hides things until they arrive is taken off again when `landing.js` didn't run.

## Scenes

The tiles in `#more` are small models of the app, drawn in HTML so they are whole and sharp at every size and follow the
theme. The docs have the recordings; don't put cropped ones here. A tile says how many steps its story has
(`data-scene="4"`), and `landing.js` counts them:

- `data-s="2"` appears at step 2; `data-until="3"` leaves after step 3; `data-last` stays when nothing runs.
- `data-lit="1 2"` is lit (`.sc-lit`) at steps 1 and 2.

Every class in a scene starts with `sc-`, so its rules can't reach the rest of the page. A scene must show only what Mint
really does, with made-up names and example.com, and nothing in it may cover or cut off text.

## Checking the layout

Look at 1920, 1440, 1100, 861, 768, 390 and 320 pixels, in every state: each tab of `#notch`, each step of `#hands`,
each step of each scene. No text may be cut off, leave its box, or lie on other text.

The share image, `guide/assets/og.png`, is the hero at 1200 by 630 without its form and buttons.

## What it learned from others

No single site gave more than a small part, and no code, copy or picture was taken from any of them.

| Decision | Seen in |
|---|---|
| A live demo of the product as the first screen | [Hey Clicky](https://www.heyclicky.com/), [Family](https://family.co/) |
| Showing the notch at work rather than describing it | [Boring Notch](https://theboring.name/), [NotchNook](https://lo.cafe/notchnook), [Alcove](https://tryalcove.com/) |
| Whole fields of flat colour, one per section | [Duolingo](https://www.duolingo.com/), [Wispr Flow](https://wisprflow.ai/) |
| A character with moods, used sparingly | Duolingo, [PostHog](https://posthog.com/) |
| Plain comparison with sources, install line next to the download | [Freefall](https://freefall.run/) |
| The idea, the shape, the travelling orb, the page that obeys | Mint itself |

## The search pages

`guide/src/pages/*.html` use the same shape, colours and type (`landing.css`, plus the little in `pages.css`), but not
`landing.js`: everything on them reads without a script. Each has one hero colour, one headline, a comparison or a list, an
honest "pick the other one if", and questions people really type. Write a page only when it says something the others don't.
A Mint app's page (`mint-apps/`) shows the drawing of its card, large, and ends with three apps that go well with it. The cards on the front
page are links to these pages: the whole card is the target.
On phones, a comparison shows one block per row instead of columns.
