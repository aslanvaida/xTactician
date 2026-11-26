# Frontend design: "chalkboard broadcast"

The base is a dark pitch at night: chalk-fine line work for the pitch and charts, a
broadcast scoreboard on top, and lab-notebook precision for numbers and citations. One
accent, signal amber, is reserved for alerts and the current minute. Nothing in the UI
glows, floats or uses gradients. Hierarchy comes from line weight, type and spacing.

## Tokens (CSS custom properties, `web/src/styles/tokens.css`)

| token | dark (default) | light | use |
| --- | --- | --- | --- |
| `--bg` | `#0c1310` | `#f3f1ea` | page (green-tinted near-black, or chalkboard-paper) |
| `--surface` | `#111a16` | `#fbfaf6` | panels: a flat fill only, no shadow |
| `--surface-2` | `#16211c` | `#ecebe3` | inset areas, hover |
| `--chalk` | `#e6e9e1` | `#18211c` | primary text, pitch lines |
| `--chalk-2` | `#a9b2a8` | `#4b564f` | secondary text |
| `--chalk-3` | `#8a948a` | `#5f6a63` | captions and axes |
| `--line` | `rgba(230,233,225,.16)` | `rgba(24,33,28,.16)` | hairlines, grid |
| `--line-strong` | `rgba(230,233,225,.42)` | `rgba(24,33,28,.42)` | pitch markings |
| `--amber` | `#f2a93b` | `#94520a` | **alerts and the current minute only** |
| `--amber-wash` | `rgba(242,169,59,.14)` | `rgba(181,101,10,.12)` | alert highlight |
| `--team-a` | `#6fb1df` | `#1f6fa8` | Team A identity (sky blue, Okabe-Ito based) |
| `--team-b` | `#cf8fbb` | `#9a3f7c` | Team B identity (reddish purple) |
| `--ok` | `#7cc79b` | `#1b6c3b` | verified, within SLA |
| `--warn` | `#e3cd6a` | `#7a6000` | repaired, near SLA |
| `--crit` | `#e7776e` | `#b3261e` | fallback, over SLA, error |
| `--seq-0`…`--seq-5` | `#18302a → #2f5d4f → #4f8a72 → #86b89a → #c6e0c9 → #f0f5ea` (chalk green) | the inverse ramp on paper | threat overlay: sequential and single-hue, so it never competes with amber |

- **Spacing**: a 4 px base (`--s1` = 4 … `--s8` = 48).
- **Radii**: `--r` 4 px. Square-ish, with no pill buttons except chips.
- **Borders**: 1 px `--line`.
- **Motion**: `--t-fast` 120 ms, `--t` 220 ms, `ease-out`. Everything is reduced to 0 ms
  under `prefers-reduced-motion: reduce`.

## Type (self-hosted with `@fontsource`, all under the SIL Open Font License)

| role | face | use |
| --- | --- | --- |
| display | **Barlow Condensed** 500/600 | scoreboard, section titles, tabs, all caps with +0.04em tracking |
| body | **Source Sans 3** 400/600 | prose, labels, answers |
| numbers | **JetBrains Mono** 400/500 | every number, with `font-variant-numeric: tabular-nums` |

Scale: 12 / 13 / 14 (body) / 16 / 20 / 28 / 40 (clock). Line-height is 1.45 for body
text and 1.1 for display.

Numbers always carry units and these precisions: xT to 3 dp (2 dp in narratives), metres
to 1, PPDA to 1, rates to 1, z to 1, latency to whole ms. Formatters live in
`web/src/lib/format.ts` and are unit-tested.

## Layout grid

The desktop grid is 12 columns, 24 px gutters and 1440 max content width. Below
1100 px the right rail drops under the main column. Below 720 px the live view is a
single column and the lower panels are hidden behind a "More" toggle.

```
┌ scoreboard bar ────────────────────────────────────────────────────────────────────────┐
│ XTACTICIAN  West Ham Utd 1 : 0 Liverpool   45+3'  P1  ⟳v7  ● live   ▶ ❚❚ 1 5 20 50 MAX │
│                                            ├──────── scrubber (match clock) ─────────┤  │
│ [Live] [Scouting] [Under the hood]        perspective: West Ham ▾       LLM: fake ⓘ    │
├────────────────────────────────────────────────────────┬───────────────────────────────┤
│ PITCH  (cols 1–8)                                       │ ALERTS (cols 9–12)            │
│  metric: [xT conceded] xT generated  progressive        │ ┌ 15' FLANK OVERLOAD · left ┐ │
│  window: [15] 5                                         │ │ ▁▂▃█▃▂▁ ─────●  z 5.2     │ │
│  ┌───────────────────────────────────────────────┐      │ │ observation…¹²            │ │
│  │ left        ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓  (outlined)   │      │ │ verified · trace · cd 3'  │ │
│  │ left hs     ░░░░░░░░                          │      │ └───────────────────────────┘ │
│  │ centre      ▒▒▒▒▒▒      · · ·  event marks     │      │ ASK                           │
│  │ right hs    ░░░                               │      │ [question……………………] [Ask]    │
│  │ right       ▒▒▒▒                              │      │ (chips) (chips)               │
│  │        ┆ def. action height (proxy) 41.2 m n=28 │      │ answer card…                  │
│  └───────────────────────────────────────────────┘      │                               │
│  legend: xT 0.00 ─────── 0.20                           │                               │
├──────────────────────────┬─────────────────────────────┴───────────────────────────────┤
│ PRESSING (PPDA, press/min)│ CHANNEL THREAT (5 small multiples)  │ SQUAD               │
│  ─╲_/‾‾╲__  │ goal │ card │  gen ── conc ‥ ▲alert                │ on pitch · bench    │
├──────────────────────────┴─────────────────────────────────────┴───────────────────────┤
│ SUMMARIES ticker: 40–45' West Ham generated …  [src][src]                              │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ Data © StatsBomb open data · decision support on historical data · associations only   │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

**Lobby**

```
XTACTICIAN — point-in-time tactical replay                    [What is this?]
DEV (weeks 20–24)                         TEST (weeks 25–38)
┌──────────────────────────┐              ┌──────────────────────────┐
│ Sat 2 Jan 2016 · MW20    │              │ …                        │
│ West Ham United          │
│ Liverpool                │  → choose perspective: (•) West Ham ( ) Liverpool  [Start]
└──────────────────────────┘
TRAIN (weeks 1–19): disabled. The xT grid was fitted on these (ADR-008).
```

**Scouting**: a boundary banner sits on top ("Showing 19 matches before 2 Jan 2016;
nothing on or after this date"). Below it are the record and recent results, then five
baseline distributions (detector-identical), then bench player cards, then narrative
search with similarity scores and the Phase 1 ranking note.

**Under the hood** is a two-column grid:

- freshness histogram (with the 2 s line) and the receive-latency panel
- trace waterfall and pipeline map
- verifier outcomes and log, and the determinism check
- the chaos panel (dev only) and the xT model card heatmap

## Components (`web/src/lib/components/`)

- **Structure**: `AppShell`, `Scoreboard`, `ReplayControls`, `Scrubber`, `LlmBadge`,
  `StateVersionChip`, `ConnectionDot`, `Tabs`.
- **Lobby**: `Lobby`, `MatchCard`, `PerspectivePicker`, `AboutPanel`.
- **Live view**:
  - `Pitch`, `ChannelOverlay`, `HeightLine`, `EventMarks`, `Legend`
  - `PressingChart`, `ChannelSmallMultiples`, `SquadPanel`, `SummariesTicker`
  - `AlertFeed`, `AlertCard`, `EvidenceStrip`
  - `AskBox`, `AnswerCard`, `CitationMarker`, `VerifierChip`, `EvidenceDrawer`
- **Scouting**: `ScoutingView`, `BoundaryBanner`, `BaselineDistribution`, `PlayerCard`,
  `NarrativeSearch`.
- **Under the hood**: `UnderTheHood`, `FreshnessHistogram`, `TraceWaterfall`,
  `PipelineMap`, `VerifierLog`, `DeterminismCheck`, `ChaosPanel`, `XtModelCard`.

## Motion rules

These move: the clock ticks, event marks fade out over 60 match-seconds, alert cards
slide in 12 px with a 1.2 s amber wash, and the `state_version` chip pulses once when it
changes. Nothing loops. All of it is disabled under reduced motion.

## Accessibility

- AA contrast for every text token on `--bg`, `--surface` and `--surface-2` in both themes, computed in F7. The minimum is 4.51:1, after darkening the light amber and ok tokens.
- Visible focus: a 2 px `--chalk` outline offset by 2.
- The drawer traps focus and closes with Esc.
- Every SVG chart has `role="img"` and an `aria-label` summarising its current values.
- Controls are buttons, not divs.
