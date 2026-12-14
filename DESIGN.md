# Garmin Data dashboard design

## Reference and direction

Reference inspected on 2026-12-14: [GarminDB README](https://github.com/tcgoetz/GarminDB), including its embedded screenshots of daily reports, activity details, and longer-term charts. Those examples make daily readings, individual activities, and trends the useful top-level sections. This dashboard uses that information hierarchy while keeping its own visual identity and a more compact responsive layout.

The dashboard borrows the idea of pairing daily measures with a history view. It does not reuse GarminDB artwork or code. [GarminDB](https://github.com/tcgoetz/GarminDB) is an inspiration reference only.

## Visual system

- Canvas: deep charcoal green (`#0b1115`), with subtle forest tint near the top.
- Surfaces: raised charcoal panels (`#111a20`) with fine blue-green borders (`#26343a`).
- Primary accent: mint (`#9ae6bd`) for health values, selection, and key actions.
- Secondary accent: warm amber (`#f0bb70`) for recovery comparison data.
- Typography: system sans-serif; large, tightly tracked page title; muted labels and captions.
- Shape: 18px cards, 11px controls, small pill tags, soft shadows.

## Page structure

1. Compact brand row and ZIP-import action.
2. Introductory heading and 30/90/365/all time-range controls.
3. Six KPI cards: activities, running distance, training time, sleep, HRV, and Body Battery.
4. A playful weekly movement tracker with user-adjustable active-day goal and a small celebratory badge when reached.
5. Sleep/recovery trend chart beside the latest readiness score.
6. Recent activities table.
7. Data coverage and short local-privacy note.

## Components and behavior

- The layout collapses from six KPI columns to three and then two on narrower screens; chart, activity table, and cards remain readable on mobile.
- Charts are drawn with inline SVG and use the local API; no CDN, analytics, web fonts, or third-party visualization service is loaded.
- Empty states explain that a Garmin ZIP import is needed. Values are not fabricated.
- The authenticated upload is processed on the server. The importer filters account identifiers and GPS/location fields and removes the uploaded ZIP after processing.
- The interface is Dutch, uses explicit units, and preserves missing measurements as an em dash rather than showing zero.
- The weekly goal is optional, editable, and stored only in the user's browser. Progress is positive and flexible: no streak loss, public ranking, pressure notifications, or shame language.
