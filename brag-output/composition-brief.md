# Hyperframes Composition Brief: Clip Studio

## Objective
Create a 22-second, broadcast-grade product launch video for **Clip Studio**.

## Output
- Composition directory: `brag-output/composition/`
- Rendered video: `brag-output/brag.mp4`
- Format: landscape — 1920x1080 at 30fps
- Duration: 22s

## Source Material
- Project root: `c:\Users\olade\Documents\GitHub\gta-clips`
- Primary files read: `apps/web/index.html`, `apps/web/src/index.css`, `apps/web/tailwind.config.js`, `apps/web/src/components/OverviewView.tsx`, `apps/web/src/components/StreamersView.tsx`, `apps/web/src/components/SegmentsView.tsx`, `apps/web/src/components/SettingsView.tsx`, `packages/shared/battle_bar.py`
- Product name: Clip Studio
- Tagline / strongest claim: Live streams in. Viral clips out.
- Key UI or visual moment to recreate:
  1. Streamer cards with live tally dot and `"Live for 42m · 6 clips made · Last clip 8m ago"`
  2. 9:16 vertical clip card with animated TikTok Battle Score Bar (`315` vs `6` / `14,250` vs `9,840`, slanted white clash divider)
  3. Live Segments search + 3-engine AI failover + Daily Clipper Analytics bars
- Copy that must appear verbatim:
  - `Clip Studio`
  - `Streams move fast.`
  - `Your clips should too.`
  - `Live streams in. Viral clips out.`

## Creative Direction
- Tone preset: `polished`
- Creative direction: Broadcast-grade studio launch film — real product UI, crisp typography, tactile contrast, zero AI-looking filler.
- Avoid:
  - Generic SaaS language
  - Sparkle icons anywhere
  - Full-screen linear gradients that band under H.264 (use solid `#0B0E0F` + local radial glow)
  - Unreadable low-contrast text

## Visual Identity
- Background: `#0B0E0F` (`#131719` panels, `#171C1E` raised cards)
- Text: `#E9E7E1` primary, `#A2ABAD` dim
- Accent: `#E4674B` (Tally Coral-Red), `#3AAFA8` (Studio Teal)
- Display font: `Sora`
- Body font: `Inter`, Mono: `JetBrains Mono`

## Storyboard
1. **Hook** — 3.5s (0–3.5s) — Tally `LIVE` pill + `"Streams move fast. Your clips should too."`
2. **Live Capture** — 4.5s (3.5–8.0s) — 3 Streamer cards with live clip rate + Deepgram `nova-3` transcript bar
3. **Battle Clip** — 5.0s (8.0–13.0s) — 9:16 clip frame with animated Battle Score Bar + 7+ layouts list
4. **Control & Search** — 5.0s (13.0–18.0s) — Live Segments search, 3-Engine AI failover, Daily Clipper Analytics chart
5. **Outro** — 4.0s (18.0–22.0s) — `"Live streams in. Viral clips out."` + Clip Studio lockup

## Audio
- Music: `assets/music/happy-beats-business-moves-vol-1-by-ende-dot-app.mp3` (`data-volume="0.24"`, `data-fade-in="0.4"`, `data-fade-out="2.0"`)
- SFX:
  - `assets/sfx/interface/click_003.ogg`
  - `assets/sfx/impact/impactSoft_medium_001.ogg`
  - `assets/sfx/casino/card-slide-1.ogg`
  - `assets/sfx/impact/impactBell_heavy_000.ogg`
