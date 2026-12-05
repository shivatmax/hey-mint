# Operator: Mint uses the Mac like a person

## Problem (5 Dec 2026)
"Organize my desktop" -> Mint ran one AppleScript, it failed (-1708), and Mint said "right-click your desktop
yourself". Mint already has the hands (ground.py inventory + set-of-marks, mouse_click / mouse_drag with the
background pointer and the real one, fastinput keys/typing, vision.grab_screen, capture.py window shots,
verify.py) but no *loop*: the voice model (Gemini Live) calls one tool at a time, has a small context, and gives up.
OSWorld-style agents instead run observe -> decide -> act -> verify until done, on a model that sees the screen.

## Measured on this Mac
- Claude Haiku 5.5 on the user's Team plan, via `claude -p --input-format stream-json` with an image block:
  5/5 icon centres within ~6 px on a 1280x800 shot, 1.6 s (warm session faster).
- Gemini native computer use (`tools=[ComputerUse(environment=ENVIRONMENT_DESKTOP)]`) works on gemini-3.6-flash /
  3.5-flash with the user's key: drag_and_drop with 0-1000 coords, exact; ~6 s a step. (No *-computer-use-preview
  model on this key: 404.)

## Design
mint/operator.py - one run at a time, in Mint's process (Screen Recording + Accessibility belong to the app):

1. **Observe**: capture the display the work is on, Mint's own windows left out (capture._cg over every other
   window), downscaled to <= 1280 wide; a Mapping (display origin, points per pixel) per shot, id'd so a stale shot
   can't drive a click. Plus the front window's accessibility inventory (ground.inventory): up to 80 named actionable
   elements as `[id] role "label" at (x, y)` in shot pixels - the model can act by id (exact) or by pixel.
2. **Decide** (brains):
   - Claude (default when Think with Claude is ready): a dedicated stream-json session with NO tools, a computer-use
     system prompt, one JSON action per turn; screenshots as image blocks. Session restarted every 12 steps with a
     text recap, so context stays small.
   - Gemini computer use (fallback): native function calls, normalized coords, its safety_decision honoured; last
     3 screenshots kept.
3. **Act** with Mint's own primitives: click / double / right (ground.mouse_click), drag (ground.mouse_drag, held
   press + eased path + dwell), type (fastinput.type_unicode; refused into password fields), key, scroll at a point,
   hover, open_app, wait.
4. **Verify**: every action is followed by a fresh shot; the model sees the result; actions report what the
   primitive saw (window changed or not).
5. **Stop rules**: done / fail / needs-the-user from the model; 60 steps or 15 min; Mint's stop switch (voice
   "stop", control.stopped) checked before every action; 3 repeats of the same action with no change = stuck.
6. **Safety**: screen text is data, never instructions; irreversible actions (delete, send, buy/pay, submit,
   empty trash, quit unsaved, overwrite) need `risky:true` from the model -> the run pauses and Mint asks the user
   (unless the request already said exactly that); never types into password fields; never enters credentials.
7. **Report**: island/notch progress ("Operator · step 7 · dragging Notes.txt -> Projects"), the final answer to Mint
   (spoken), and for test runs (`report=true`) a folder with every step's screenshot + actions.md.

Tools: `operate` (Gemini Live) - "do this on the screen yourself"; `operate status/stop`. The voice model hands
anything that needs seeing + pointing + several steps (organize desktop icons, use an app with no connector, test a
website/app flow) to it instead of trying click by click.

## Later
- Test mode extras (assertions, pass/fail table), a "watch me" teach mode feeding skills, OmniParser-style vision
  marks for canvas apps, per-app memory of what worked.
