---
name: "JourneyGuard Design System"
description: "Institutional healthcare SaaS design system for JourneyGuard, built around the Truth Ladder (Claimed, Recorded, Verified) with calm clarity for patients and high-density scannability for hospital staff."
---

## Overview

JourneyGuard is a patient-journey reliability and recovery console for an AI hospital receptionist. Its core promise is honesty: the system never lets the AI claim an action is complete until the hospital system has verified it. Every fact in the interface carries an explicit epistemic state on the **Truth Ladder** — **Claimed** (grey), **Recorded** (blue), or **Verified** (green with a check icon and source attribution).

The aesthetic is **Corporate / Modern Institutional Healthcare SaaS**: trustworthy, spacious, and calm under pressure, never cartoonish or gimmicky. It balances two distinct modes of reading:
1. **Patient Passport**: warm, plain-language, reassuring, free of technical state names or jargon.
2. **Staff & Simulation Consoles**: high-contrast, dense, scannable, with tabular numerals, monospace identifiers, and unmistakable fault/escalation signifiers.

## Colors

The palette anchors on deep institutional navy (`navy-900` `#0A2540` and `navy-700` `#123A6B`) for authority and primary actions, paired with clinical blue (`blue-600` `#1D6FB8`) for focus rings, links, and active recording states, over airy ice-blue surfaces (`blue-50` `#F3F8FD` and `blue-100` `#E3EFFA`). Semantic status colors (`success` `#1B7F4B`, `warning` `#B45309`, `danger` `#B42318`) are strictly reserved for system state and never used decoratively. Every status indicator pairs color with an icon and a text label.

```yaml
colors:
  navy-900: "#0A2540"
  navy-700: "#123A6B"
  blue-600: "#1D6FB8"
  blue-100: "#E3EFFA"
  blue-50: "#F3F8FD"
  ink: "#101828"
  muted: "#475467"
  border: "#D0D5DD"
  success: "#1B7F4B"
  success-surface: "#ECFDF3"
  warning: "#B45309"
  warning-surface: "#FEF3C7"
  danger: "#B42318"
  danger-surface: "#FEF2F2"
  claimed: "#475467"
  claimed-surface: "#F2F4F7"
  recorded: "#1D6FB8"
  recorded-surface: "#EDF5FD"
  verified: "#1B7F4B"
  verified-surface: "#ECFDF3"
  light:
    primary: "#123A6B"
    on-primary: "#FFFFFF"
    primary-container: "#E3EFFA"
    on-primary-container: "#0A2540"
    secondary: "#1D6FB8"
    on-secondary: "#FFFFFF"
    secondary-container: "#E3EFFA"
    on-secondary-container: "#0A2540"
    background: "#F3F8FD"
    on-background: "#101828"
    surface: "#FFFFFF"
    surface-dim: "#E3EFFA"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F3F8FD"
    surface-container: "#E3EFFA"
    surface-container-high: "#D5E6F7"
    on-surface: "#101828"
    on-surface-variant: "#475467"
    outline: "#D0D5DD"
    outline-variant: "#E4E7EC"
    error: "#B42318"
    on-error: "#FFFFFF"
    error-container: "#FEF2F2"
    on-error-container: "#B42318"
  dark:
    primary: "#A8C8FF"
    on-primary: "#023061"
    primary-container: "#123A6B"
    on-primary-container: "#D5E3FF"
    secondary: "#A1C9FF"
    on-secondary: "#00325A"
    secondary-container: "#00487F"
    on-secondary-container: "#E3EFFA"
    background: "#0B1323"
    on-background: "#DBE2F9"
    surface: "#141B2C"
    surface-dim: "#0B1323"
    surface-container-lowest: "#060E1E"
    surface-container-low: "#141B2C"
    surface-container: "#182030"
    surface-container-high: "#222A3B"
    on-surface: "#DBE2F9"
    on-surface-variant: "#C3C6D0"
    outline: "#43474F"
    outline-variant: "#2D3546"
    error: "#FFB4AB"
    on-error: "#690005"
    error-container: "#93000A"
    on-error-container: "#FFDAD6"
```

## Typography

**Inter** is used across all headings, UI controls, and body copy, with a **16px minimum** for standard body text (`body-md`) and `14px` (`body-sm`) reserved strictly for dense clinical tables and secondary metadata. **JetBrains Mono** is used exclusively for journey IDs (`JRN-1001`), appointment/lab references (`APT-555`, `LAB-3001`), state-transition tokens, and database table values. All counters, timestamps, and KPI figures use `tabular-nums`. Icons use a consistent Lucide-style 1.75px stroke inline SVG set.

```yaml
typography:
  display-lg:
    fontFamily: "Inter"
    fontSize: 36px
    fontWeight: 700
    lineHeight: 44px
    letterSpacing: -0.75px
  display-lg-mobile:
    fontFamily: "Inter"
    fontSize: 28px
    fontWeight: 700
    lineHeight: 36px
    letterSpacing: -0.5px
  headline-lg:
    fontFamily: "Inter"
    fontSize: 28px
    fontWeight: 700
    lineHeight: 36px
    letterSpacing: -0.5px
  headline-lg-mobile:
    fontFamily: "Inter"
    fontSize: 22px
    fontWeight: 700
    lineHeight: 30px
    letterSpacing: -0.25px
  headline-md:
    fontFamily: "Inter"
    fontSize: 22px
    fontWeight: 600
    lineHeight: 30px
    letterSpacing: -0.25px
  title-lg:
    fontFamily: "Inter"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 26px
    letterSpacing: -0.1px
  title-md:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Inter"
    fontSize: 18px
    fontWeight: 400
    lineHeight: 28px
    letterSpacing: 0px
  body-md:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0.1px
  label-md:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 600
    lineHeight: 16px
    letterSpacing: 0.2px
  mono-md:
    fontFamily: "JetBrains Mono"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  mono-sm:
    fontFamily: "JetBrains Mono"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
```

## Layout & Spacing

The system follows an **8px spatial grid** (with a 4px half-step for micro-alignments inside chips and badges).
- **Desktop (1440px)**: Persistent collapsible left sidebar (`256px` expanded) for staff and simulation views, paired with a sticky `64px` translucent glass top bar and a 12-column fluid main content grid (`24px` page margins, `24px` gutters). Patient Passport removes the sidebar and centers a calm single-column container (`max-w-3xl`).
- **Mobile (360–390px)**: Single-column fluid layout (`16px` page margins, `16px` gutters), sticky `56px` top app bar, fixed bottom tab bar (`64px`, 44px+ touch targets), bottom sheets replacing side drawers, and sticky primary actions where needed.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 48px
  page-margin: 24px
```

## Elevation & Depth

Hierarchy is established through clean tonal separation (`#F3F8FD` page canvas → `#FFFFFF` cards → `#E3EFFA` nested panels), crisp `1px` borders (`#D0D5DD`), and soft layered shadows (`0 1px 2px rgba(10,37,64,0.05), 0 4px 12px rgba(10,37,64,0.04)`). Top bars, sticky mobile headers, and drawers use subtle translucent glass (`backdrop-blur-md` over `rgba(255,255,255,0.88)`). Hero strips incorporate a very soft blue gradient mesh (`#E3EFFA` to `#F3F8FD`) to add depth without visual noise.

## Shapes

Cards and primary panels use generous `12px` (`md`) to `16px` (`lg`) corner radii. Interactive controls (buttons, inputs, table rows) use `8px` (`DEFAULT`) or `12px` (`md`). StatusChips and TruthBadges use pill (`full`) or `6px` (`sm`) radii depending on whether they represent a status pill or a database state-transition token.

```yaml
rounded:
  sm: 6px
  DEFAULT: 8px
  md: 12px
  lg: 16px
  xl: 20px
  full: 9999px
```

## Motion & Micro-interaction

Motion is modeled after spring physics (stiffness `300`, damping `30`) and `cubic-bezier(0.22, 1, 0.36, 1)` ease-out curves—never linear.
- **Micro-interactions (150–250ms)**: Button hover lift (`scale(1.02)`), press (`scale(0.98)`), spring toggle thumbs, and TruthBadge morphs (`CLAIMED → RECORDED → VERIFIED`).
- **Layout & Entrances (300–450ms)**: Staggered card fade-up (`60ms` stagger, `12px` rise), timeline event slide-in with fading highlight, database diff blue flash, and drawer/bottom-sheet spring entrances.
- **Urgent Alerts**: Slide down with a gentle repeating pulse (max 3 cycles, <= 1 Hz, then static).
- **Reduced Motion**: Under `prefers-reduced-motion: reduce`, all transforms and loops are replaced with calm `150ms` opacity fades.

```yaml
motion:
  micro-interaction:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.22, 1, 0.36, 1)
  state-change:
    duration: 220ms
    delay: 0ms
    timingFunction: cubic-bezier(0.22, 1, 0.36, 1)
  surface-enter:
    duration: 350ms
    delay: 0ms
    timingFunction: cubic-bezier(0.22, 1, 0.36, 1)
  surface-exit:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
  truth-morph:
    duration: 400ms
    delay: 0ms
    timingFunction: cubic-bezier(0.22, 1, 0.36, 1)
  reduced-motion:
    duration: 150ms
    delay: 0ms
    timingFunction: ease-out
```

## Voice & Content Strategy

- **Audience-adaptive tone**:
  - *Patient Passport*: Warm, plain-spoken, reassuring. Never expose internal state names (`UNKNOWN_OUTCOME`), IDs (`PAT-1001` internals), or the word "engine". Example: *"We are checking with the hospital. We will confirm once they have."*
  - *Staff & Simulation Consoles*: Crisp, factual, calm under pressure. Explicit honesty markers (`Simulated`, `Synthetic data`, `as of 01:15`) everywhere mocked or cached data appears.
- **Truth Ladder discipline**: Never use the word "confirmed" on any item that is not `VERIFIED`.
- **Action labels**: Use outcome-oriented verb phrases (`Retry Operation`, `Acknowledge Alert`, `Export CSV Report`, `Reset Synthetic Scenario`).
- **Formatting**: Dates use `9 Dec 2026 10:00`, IDs use uppercase monospace (`JRN-1001`, `APT-555`, `LAB-3001`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Banner** → `@components/banner.html` — `banner-info`, `banner-with-action`, `banner-dismissible`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Chip** → `@components/chip.html` — `chip-action`, `chip-input`, `chip-with-icon`
- **Modal** → `@components/modal.html` — `modal-standard`, `modal-alert`, `modal-drawer`
- **Stepper** → `@components/stepper.html` — `stepper-standard`, `stepper-invalid`
- **Table** → `@components/table.html` — `table-standard`, `table-interactive`, `table-selectable`
