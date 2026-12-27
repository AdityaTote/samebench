# Visual system

Use the original two-slat bench at its 46 × 36 aspect ratio. In the header, render it at about 38 × 30 beside a 23 px Lora semibold wordmark. Use an empty alt on the mark when the name is visible alongside. Use an accessible Samebench name on an icon-only link.

## Type

Load DM Sans, Lora and Caveat with next/font in the root layout, exposing --font-dm-sans, --font-lora and --font-caveat on html. Use next/font/local if approved font files are already available. Allow script-appropriate fallbacks for Indian languages and test mixed-script text. The references use fallback serifs. Compare line height and wrapping after fonts load.

| Role | Family and weight | Desktop size / line | Mobile size / line |
| --- | --- | --- | --- |
| Page title | Lora 600 | 34 / 44 | 26 / 34 |
| Section heading | Lora 600 | 20 / 28 | 19 / 26 |
| Report text | Lora 400 | 18 / 30 | 17 / 28 |
| Current spoken phrase | Lora 500 | 30 / 40 | 22 / 32 |
| UI and form text | DM Sans 400–500 | 16 / 24 | 16 / 24 |
| Button and navigation | DM Sans 600 | 15 / 20 | 15 / 20 |
| Metadata | DM Sans 400–500 | 13–14 / 20 | 13–14 / 20 |
| Optional margin note | Caveat 500 | 20 / 26 | 20 / 26 |

Use handwriting sparingly in explanatory illustrations. Keep actions, validation, transcripts and body paragraphs in readable type. Set timer digits tabular. Preserve author line breaks and cap reading width near 68 characters.

## Layout

- One light paper theme. Import assets/theme.css after Tailwind. Replace the starter Geist and automatic dark defaults. Board green #203F37 anchors headings and normal actions. Burnt orange #A44221 marks the lesson action and text links. Paper #FAF9F4 holds warm white #FFFEFA surfaces. Use subtle rules in place of heavy shadows. Danger #AD3431 is reserved for destructive actions and End.
- At 1440 × 960 use a 268 px left rail, 78 px header, main horizontal padding around 58 px and 24–28 px between panels. Keep the content centered above 1440. Use 4, 8, 12, 16, 20, 24, 32, 48 and 64 px spacing. The rail scrolls independently on short screens.
- At 1024–1279 reduce padding and stack overview panels when either would fall below 420 px. Below 1024 use a drawer. At 390 × 844 use a 68 px header, 20 px gutters and one column. At 320 px reduce gutters to 16 px. Wrap labels and filenames, move status to its own line and preserve usable touch controls. Use dynamic viewport height with safe area padding around the call dock. Keep the live text scrollable above it.
- Keep desktop navigation across create, settings, review and live routes. Expand the ancestor for the current route. Make each workspace disclosure a button with aria-expanded and separate links for destinations. On mobile preserve the same hierarchy in the drawer and give each workspace its own child links. Return focus to the opener on Escape or dismissal.

## Reusable controls

| Component | Implementation |
| --- | --- |
| Button | 46 px minimum height, 16–20 px horizontal padding, 9 px radius, 8 px icon gap. Board for save and continue, accent for lesson, outlined surface for secondary, plain link for quiet, danger for destructive. Darken fill on hover, retain width during pending, show a verb and busy status. |
| IconButton | 18–22 px Lucide stroke icon inside at least 44 × 44. Always name it. Show tooltips on focus as well as hover. |
| Field | Visible 14 px label, 8 px gap, 48 px control, 12–14 px padding. Use the stronger field border in theme.css. Error line connected by aria-describedby, aria-invalid on failure. Keep user input after errors. |
| List and panel | 12 px corners, 1 px rule, 16–24 px padding. Row minimum 76 px with leading 38 px icon tile. Avoid nested links and buttons. Use an actual button for a row menu. |
| Tabs and status | Use links for URL navigation with aria-current, or keyboard-operable tabs for local panels. Selected underline 3 px. Pair status text with an icon. Use progress percentages only for measured transfer progress. |
| Dialog | Label with title and description. Trap focus, allow Escape, restore focus. Default focus to Cancel on destructive actions. Name the affected item. On narrow screens allow a bottom sheet with equivalent semantics. |
| Call dock | Separate Mute, Captions, Sources and End. Indicate toggles using aria-pressed. Provide explicit mic and reconnect state. Only expose supported controls. Announce state changes without announcing every timer tick. |

Check keyboard focus with a high-contrast ring and 3 px offset. Use roughly 150 ms for simple transitions. Respect reduced motion. Illustrations in the screenshots describe example TCP content. Never inject subject-specific diagrams into unrelated workspaces. Icons are illustrative Lucide glyphs. The Google button should use approved identity assets when implemented.
