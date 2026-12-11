# Clip Studio — Updated Pricing & Unit Economics (Low-Cost Startup Model)

## 1. Real Infrastructure & Cost Breakdown

Switching from AWS EC2 to **Contabo** (or Hetzner) and eventually moving transcription from **Deepgram API** to **Local Whisper (`faster-whisper`)** changes the lowest price you can profitably charge.

### A. Cost Today (Contabo VPS + Deepgram `nova-3` + AI)
Assuming 1 active streamer goes live **~60 hours/month** (with silence auto-pause cutting ~30% dead air → **~42 billed audio hours/month**):
- **Contabo VPS** (`~$12–$20/mo` shared across ~10 active streamers): **~$1.50 / streamer**
- **Deepgram `nova-3`** (`~$0.26/hr` × 42 hrs): **~$10.90 / streamer**
- **AI Credits** (Groq / 9router for headlines + vision): **~$1.00 / streamer**
- **Cloudflare R2 Storage** (zero egress, `$0.015/GB`): **~$0.30 / streamer**
- **Total Hard Cost:** **~$13.70 / month** per dedicated streamer (or **~$7–$8** if capped at 25–30 live hours/month).

### B. Cost After Switching to Local Whisper (Contabo/Hetzner + Local Whisper + AI)
- **Contabo / Hetzner Server** (heavier CPU/GPU box `$35–$50/mo` shared across 15–20 streamers): **~$2.50 / streamer**
- **Transcription (Local `faster-whisper`):** **$0.00 / min**
- **AI Credits + R2 Storage:** **~$1.30 / streamer**
- **Total Hard Cost:** **~$3.80 / month** per dedicated streamer.

> **Important Margin Rule:** After payment fees (~3–4%) and marketing/support (~20%), you want at least **55–65% gross margin** so the business survives slow months and ad spend.

---

## 2. The Lowest Profitable Pricing Cards

### Option A: The "Shared Streamer Seat" (Best for Broke Solo Clippers)
*You record popular streamers ONCE, and sell seats to multiple clippers.*
- **Price:** **`$6 – $8 / month`** (`₦9,000 – ₦12,000 / month`)
- **What they get:**
  - Access to **1 popular streamer** already being captured
  - Up to **60 rendered clips / month**
  - Standard layouts + Battle Score Bar + 2-hour Segment Search
  - Live email alert when that streamer goes live
- **Why it works:** 10 clippers paying `$7` for the same streamer = **`$70/mo`** revenue against **`~$14`** cost (**80% margin**), while each beginner only pays `$7`.

---

### Option B: Starter — **1 Custom Streamer**
- **Lowest Profitable Price (with Deepgram):** **`$15 / month`** (`₦22,500 / month`) — *capped at 35 live capture hours/month*
- **Lowest Profitable Price (after Local Whisper):** **`$9 / month`** (`₦13,500 / month`) — *capped at 50 live capture hours/month*
- **Includes:**
  - 1 custom TikTok or Twitch streamer
  - 1 account (Owner only)
  - Up to **80 clips / month**
  - Core layouts (Square Frame, Full-Screen Fill, Letterbox + Blur)
  - Live Battle Score Bar
  - 2-hour Scratch Segment Search (single download)
  - Live stream email alert
- **Restrictions:**
  - No clipper sub-accounts
  - No bulk ZIP or bulk re-render
  - Auto-pause on silence required; capture stops once monthly hour cap is reached (can buy top-up hours)

---

### Option C: Pro Clipper — **3 Streamers** (`$39 / month` or `₦58,500 / month`)
*Once on Local Whisper, this can drop to `$29 / month` and still hold strong margins.*
- **Monitored Streamers:** Up to 3 (TikTok Live & Twitch)
- **User Seats:** 1 Owner + **2 Clipper sub-accounts**
- **Live Capture Cap:** Up to **120 live hours / month** total
- **Rendered Clips:** Up to **300 clips / month**
- **Includes:** All 7+ layouts, Dance & Non-Speech moments, Animated Battle Bar, House headline learning, Bulk ZIP + Bulk re-render (up to 5), 4-hour Segment Search (join up to 3 segments), Live + 60m digest emails.

---

### Option D: Studio Team — **5 Streamers** (`$79 / month` or `₦118,500 / month`)
*Agency / multi-page team plan.*
- **Monitored Streamers:** Up to 5 (extra streamer `+$14/mo`)
- **User Seats:** 1 Admin + **Up to 8 Clipper sub-accounts**
- **Live Capture Cap:** Up to **250 live hours / month** total
- **Rendered Clips:** Up to **800 clips / month**
- **Includes:** Priority AI & render queue, all layouts, Bulk re-render (up to 10), 4-hour Segment Search (join up to 6 segments), auto-publishing, full role-based email alerts & clipper activity tracking.

---

## 3. Marketing & Launch Strategy for Solo Clippers
1. **Free 48-Hour Trial (Capped at 8 Clips):** Let new clippers sign up, get 5–8 real viral clips, post them on TikTok, and see views before paying a dime.
2. **Pay-As-You-Go / Top-Up Option:** For people who can't commit monthly, sell a **`$5` Weekend Pass** (48 hours of live clipping for 1 streamer, max 25 clips).
3. **Why Contabo + Local Whisper is Your Unlock:** Moving off AWS + Deepgram is what takes your minimum viable price from **`$15–$29`** down to **`$6–$9`**, where almost any active TikTok clipper can afford it.
