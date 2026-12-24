# Circle to Search: design brief

For the implementer. GNOME Shell 51, libadwaita 1.10, checked 2026-12-24. Images and links: [references/SOURCES.md](references/SOURCES.md).
Tags: **[S]** read in the Shell 51 sources or theme, **[H]** GNOME HIG, **[G]** Google or Samsung page or video, **[D]** our decision.
Sizes are logical px. Multiply by `St.ThemeContext.scaleFactor` when drawing by hand.

## 1. Direction
1. It is a fourth mode of the screenshot UI, not a Google overlay on GNOME. Same frozen frame, shade, white handles, dark panel, 200 ms fades.
2. The one signature moment: the hand-drawn loop turns into the Shell's selection rectangle. Nothing else is decorated.
3. Android searches on release because results open in a sheet over the same screen. Here a search opens a browser and uploads pixels, so **releasing selects and a second action searches**. The bar's Search button has focus, so Return is enough. [D]
4. Drawing works from the first frame. Text recognition runs in the background and never blocks it.

## 2. Tokens
| Element | Value |
|---|---|
| Idle shade | `rgba(0,0,0,.3)`, as `.screenshot-ui-area-indicator-shade` [S] |
| Shade around a region | `rgba(0,0,0,.5)`, region itself clear [S] |
| Region border and handles | 2px white, square corners; four 24px white discs, shadow `0 1px 3px 2px rgba(0,0,0,.2)` [S] |
| Edge grab zone | 10px outside the edge [S] |
| Stroke | 4px white, round caps, over an 8px `rgba(0,0,0,.35)` underlay [D]. White on a 0.3 shade over a white page is only 2.1:1, so the underlay is required |
| Text highlight | `st-transparentize(-st-accent-color, 0.5)`, radius 4px, one rectangle per line, 2px outset [D]. The Shell uses 0.7, too weak on a dimmed page |
| Hint panel | `#2e2e33`, white text, 1px `rgba(255,255,255,.02)` border, radius 999px, padding 12px 18px, spacing 12px, margin-bottom 4em (as `.osd-window`) [S] |
| Action bar | Same colour and border, radius 999px, padding 6px, spacing 6px [D] |
| Bar button | Radius 999px, padding 9px 18px, bold, 1em, at least 36px tall. Hover `st-lighten(#2e2e33,7%)`, active 9% [S colours] |
| Primary button | Background `-st-accent-color`, text `-st-accent-fg-color`. One per view [H] |
| Focus ring | `inset 0 0 0 2px st-transparentize(st-mix(-st-accent-color,#fff,60%),.2)` [S] |
| Close button | Class `screenshot-ui-close-button`, icon `preview-close-symbolic`, centred on the panel's top corner, on the side of the user's window close button (copy `_refreshButtonLayout`) [S] |
| Tooltip | Class `screenshot-ui-tooltip`, 24px above the widget [S] |
| Type | System font only. 1em body, bold on buttons, 0.818em caption. Never px font sizes [S/H] |

The Shell's `.button` turns light in the light style. Overlay buttons need their own class with the OSD colours above, which are the same in light and dark. [S]

## 3. Motion
Everything uses `actor.ease()` with `EASE_OUT_QUAD`. That already respects the animations switch and slow-down factor; hand-made timelines must call `adjustAnimationTime()`. [S]

| Moment | Motion |
|---|---|
| Open, close | Opacity 0↔255, 200 ms. The frozen frame appears at once, only the shade and chrome fade [S] |
| Enter from the screenshot UI | Reuse its captured texture. Panels crossfade 200 ms. No flash, no second capture [D] |
| While drawing or dragging | Hint panel and close button to opacity 100/255 in 200 ms, back on release [S] |
| Release | Stroke fades 150 ms while the rectangle eases from the stroke's bounds and the shade goes .3→.5 in 200 ms [D] |
| Action bar | Fade, scale from .96, 6px rise, 150 ms (same as `BoxPointer`) [S] |
| Tooltip | 300 ms delay, 150 ms in, 100 ms out [S] |
| Spinner | `Spinner(16, {animate: true, hideOnStop: true})`: waits 1000 ms, fades 300 ms [S] |

**Reduced motion** (`St.Settings.get().reducedMotion === St.ReducedMotion.REDUCE`): no morph, scale or rise. Stroke and region crossfade in 150 ms. **Animations off**: everything is instant.

## 4. Interaction
**Start.** Shortcut, or a round icon button beside Show Pointer in the screenshot panel (class `screenshot-ui-show-pointer-button`, 6px spacing). It fits the panel: about 86px of the 118px free at default text size. Hide it in screencast mode. Never available on the lock or login screen.

**Layers, bottom to top.** Frozen stage, shade, text highlight, stroke or region, action bar, hint panel and close button, tooltips. The hint panel is on the primary monitor when coming from the screenshot UI, otherwise on the monitor with the pointer.

| Input | Result |
|---|---|
| Drag from empty space or an image (crosshair) | Freehand stroke. On release its bounds become the region, minimum 40×40px. Circle, scribble and underline are all handled this way |
| Drag from recognised text (I-beam) | Text selection in reading order, snapped to words |
| Ctrl+drag or secondary-button drag | Always a freehand stroke, even over text. The Shell uses the same override [S] |
| Click on a word | Selects the word. Shift+click extends |
| Click elsewhere | Region centred there: 25% of the monitor's short side, clamped to 160–400px, kept on screen |
| Drag a handle, an edge, or inside the region | Resize or move, with the Shell's cursors and edge clamping |
| Draw again | Replaces the selection. There is one selection at a time |
| Close button or Esc | Closes. A click outside the selection does not; it makes a new one |

- Click versus drag: 8px (the system `drag-threshold`).
- **Action bar**: centred under the selection, 24px gap for a region (clears the handles), 12px for text. Flips above if it does not fit, then goes inside the bottom edge. Stays 12px from monitor edges and never crosses monitors.
- Region: **Search**, plus **Copy Text** only if words were recognised inside it. Text: **Search**, **Copy**, **Translate**. No overflow menu.
- After Search or Translate: close (200 ms) and open the default browser. After Copy: close and show the Shell OSD with `edit-copy-symbolic`.
- **Recognition running**: circling works. The panel shows the spinner and “Recognizing text…” after 1 s, then returns to the hint. If no text is found, use the shorter hint and show no error.
- Touch: same model, with 24px discs at both ends of a text selection. A drag from the top or bottom screen edge belongs to the system [H].
- Monitor change: close at once, as the screenshot UI does [S].

### What we take from Android
| Android, late 2026 [G] | Here |
|---|---|
| Hold the handle or Home; glow within ~200 ms, search bar settled ~270 ms | Shortcut or button, 200 ms fade |
| Four-colour shimmer, “Google” wordmark, glow around the region | **No.** Neutral shade |
| White stroke with a glowing dot; a gradient trail was seen in a beta | White stroke, no dot |
| Release → region with white corner brackets in ~200 ms, page dims | Same timing, Shell rectangle and round handles |
| Drag borders or the whole selection to adjust | Same |
| Text not selected automatically → Select text → Copy or Translate | Direct drag on text, same actions |
| Bottom bar: text query, voice, song search, translate screen, scroll and translate | **No.** Overview search and the browser cover these |
| Results sheet, AI Mode, Find the look | The browser shows whatever Google returns |
| Swipe down, back gesture or X | Esc or close button |
| Vibration | None, and no sound |

Not confirmed: current official pages do not describe long-press text handles or a Select All chip, so nothing here depends on them. Google's timings are read from its own simulated promo video at 15 fps (±70 ms).

## 5. Strings
Use “…”, “’” and “×”. No final periods except between sentences. Do not name input devices or say “click here” [H]. All strings go through gettext, with translator comments on the verbs.

| Where | Text |
|---|---|
| Screenshot panel button, tooltip and accessible name | Circle to Search |
| Hint | Circle anything or select text |
| Hint, no text available | Circle anything to search |
| Hint caption, until the first completed search | Only your selection is sent to Google |
| Recognition running | Recognizing text… |
| Buttons | Search · Copy Text · Copy · Translate |
| Close, tooltip and accessible name | Close |
| OSD after copying | Text Copied |
| Hint panel, 4 s: offline | Cannot search while offline |
| Hint panel, 4 s: T or Ctrl+A with no text | No text found |
| Notification source | Circle to Search |
| Capture failed | **Screen Capture Failed** / Try again in a moment |
| Browser did not open | **Search Failed to Open** / Check the default web browser in Settings |
| Image could not be handed over | **Search Failed** / The selected area could not be sent to Google Lens |

Errors appear in the hint panel while the overlay is open, and as one notification after it closes. Never a dialog.

## 6. Keyboard
Default global shortcut **Super+C**: free in the Shell, Mutter and Settings Daemon defaults, one-handed, mnemonic. Inside the screenshot UI: **L** (S, C, W, V, P and R are taken [S]).

| Key | Action |
|---|---|
| Return, Space | Activate the focused button; Search has focus as soon as a selection exists |
| Tab, Shift+Tab | Canvas → bar buttons → close button |
| S | Region at the centre (3/8 to 5/8 of the monitor, as the Shell does) |
| Arrows | Resize 5px. Ctrl: 1px. Shift: to the screen edge [S] |
| Alt+arrows | Move, same steps [S] |
| R | Reset the region [S] |
| T | Put the text caret on the first recognised word |
| Arrows, Shift+arrows in text | Move by word or line; extend |
| Ctrl+A, Ctrl+C | Select all text; copy |
| Esc | During a drag: cancel the drag only [H]. Otherwise close |

`GrabHelper` ungrabs on Esc in the capture phase, so the drag-cancel handler must run before it. [S]

## 7. Accessibility
- Overlay: `Atk.Role.DIALOG`, named “Circle to Search”. Canvas: focusable, named “Screen”, described by the hint.
- Announce results: “Area selected, 480 × 320” and “Selected text: …”. Buttons take their label; icon buttons take the tooltip through `label_actor`.
- **High contrast**: the Shell only picks `-dark` or `-light` extension stylesheets, never a high-contrast one [S]. Watch `St.Settings` `high-contrast` and add a `.high-contrast` class to the overlay root. Panel `#000`, 2px `rgba(255,255,255,.4)` border, no shadows [S]. Add a 2px white border to text highlights and to the primary button.
- **Large text**: sizes in em. At 200% the bar wraps to two rows and must stay on screen; the hint wraps at 80% of the monitor width.
- Colour never works alone: a highlight comes with the bar, and focus always has a ring.
- Everything works by keyboard, touch and pen. No double-click-only or hover-only features.
- Test: Orca, on-screen keyboard, right-to-left, 100/125/200% scale, two monitors, white and black pages.

## 8. Preferences
`fillPreferencesWindow()` with one `Adw.PreferencesPage`, no tabs, no sidebar. Rows save immediately.

1. **General**
   - *Keyboard Shortcut* / Start a search from anywhere. `AdwShortcutLabel` suffix (1.8), `disabled-text` “Disabled”. Opens a dialog titled **Set Shortcut**: “Enter the new shortcut”, “Press Esc to cancel or Backspace to disable”. If taken: “Already used for %s”, with Set insensitive.
   - *Screenshot Button* / Show a search button when taking a screenshot. Switch, on.
2. **Search**, group description: Only the circled area or selected text is sent to Google, and only when you search
   - *Instant Search* / Search as soon as an area is circled, without adjusting it first. Switch, off.
3. **Text Recognition**
   - *Text Recognition* / Find selectable text on this device, without sending it anywhere. Switch, on.
   - *Languages* / installed languages, comma-separated. Opens a subpage of switch rows. If none: *No Languages Installed* / Install Tesseract language data to select text. Row insensitive while recognition is off.
4. No title: *Keyboard Shortcuts* row that opens an `AdwShortcutsDialog` (1.8) with section 6.

Skip `AdwInlineViewSwitcher`, `AdwWrapBox` (1.7) and `AdwSidebar` (1.9): there is too little content. Loading inside prefs uses `AdwSpinner`.

## 9. Icon
`circle-to-search-symbolic.svg`: 16×16, one open hand-drawn loop, 2px stroke, ends crossing slightly, aligned to the pixel grid, one colour. No magnifier, no sparkle, no “G”. Use it only at 16, 32 or 64px. Try it in Symbolic Preview.

## 10. Do NOT
- Use Google colours, gradients, glow, shimmer, sparkles, the Google or Lens logo, or the word “AI”.
- Blur the frozen screen, add glass effects, or tint the shade.
- Use Google's rounded corner brackets. Loupe has square ones for cropping, but the Shell has round handles, and this is the Shell.
- Outline every recognised word, or flash boxes when recognition finishes.
- Put an icon and a label on the same button, or an ✕ in the action bar.
- Use elastic or bounce easing, or anything over 250 ms.
- Hard-code blue; use `-st-accent-color`. Hard-code fonts or px text sizes.
- Show a welcome tour, a first-run dialog, a donation row or a top bar icon.
- Notify on success, play a sound, or save files to Pictures.
- Add settings for colours, stroke width, animation speed or search engines.
- Write “Oops”, exclamation marks, “Snatch Now !” (TextSnatcher) or a mascot (Frog).

## 11. Check before publishing
- extensions.gnome.org does not allow trademarked “brand names and phrases” without the owner's permission. “Circle to Search” and “Google Lens” are Google's. Fine privately; a public upload probably needs another name.
- Reviewers also require clipboard use in the description, no bundled binaries, and reject submissions that look AI-generated.
