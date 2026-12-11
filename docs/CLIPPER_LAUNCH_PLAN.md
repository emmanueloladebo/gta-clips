# Clipper Launch Plan — 10 Streamers Maximum

**Date:** 7 December 2026
**Status:** Decision document. No code or infrastructure changed.
**Basis:** Measured production data (14 days, 23 Nov – 7 Dec 2026), repo configuration, verified vendor pricing. Assumptions labelled.
**Scope:** Hard cap of **10 monitored streamers**. All numbers below assume that cap.

> **Cost update:** the figures in this document assume the current AWS instance and Deepgram. A cheaper stack was reviewed separately in `docs/CHEAPER_STACK_OPTIONS.md` and can run the same workload for **$11–$30/month instead of $242**. Read that document before approving infrastructure spend.

---

## 1. What you spend today

| Cost line | Unit price | 14-day usage | 14-day cost | Monthly run-rate |
|---|---|---|---|---|
| Deepgram Nova-3 | $0.0043/min | 719,160 s = 11,986 min | $51.54 | $110.44 |
| Groq / 9router | $0.15 in / $0.75 out per M | 2.93 M in, 0.92 M out | $1.13 | $2.42 |
| EC2 m7i-flex.large | $0.0832/h | 336 h | $27.96 | $59.90 |
| EBS gp3, 58 GB | ~$0.08/GB-month | 58 GB | $2.17 | $4.64 |
| Cloudflare R2 | $0.015/GB, 10 GB free | 6.16 GB | $0.00 | $0.00 |
| **Total** | | | **$82.80** | **$177.42** |

- Transcription is **62%** of the bill. Compute is 36%.
- Cost per clip **$0.64**; cost per stream-hour **$0.41**.
- Average across the measured period: **1.59 stream-hours per streamer per day** (47.6 h per streamer per month). The 3 h/day figure is a worst-case planning mark, not current behaviour.
- Output: 43–88 clips/day from 9 streamers.

### The economics that make clippers profitable

Capture, transcription and scoring happen **once per streamer**. Every clipper with access sees the same clips. So an extra clipper on an already-monitored streamer costs **about $0.00–$0.01/month**. Revenue from that clipper is almost pure margin.

Cost scales with monitored streamers and stream-hours, not with clipper count. With a 10-streamer cap, the whole job is to sell access to those 10 to enough clippers.

---

## 2. Cost at 10 streamers

Infrastructure assumption: keep the current **m7i-flex.large** and enlarge the disk to **150 GB gp3**. No instance upgrade is required at this cap (see section 3). Fixed cost becomes **$71.90/month** (EC2 $59.90 + disk $12.00).

| Usage level | Stream-hours/month | Variable @ $0.264/h | Fixed | **Monthly total** |
|---|---|---|---|---|
| 1.59 h/day (current behaviour) | 477 | $125.93 | $71.90 | **$197.83** |
| 2.15 h/day (active-day average) | 645 | $170.28 | $71.90 | **$242.18** |
| 3 h/day (your planning mark) | 900 | $237.60 | $71.90 | **$309.50** |

**Use $242/month as the planning number.** It is the realistic middle. The range is $198–$310.

If transcription moves to Groq Whisper ($0.04/audio-hour, no diarization):

| Usage level | Transcription/month | Fixed | **Monthly total** |
|---|---|---|---|
| 1.59 h/day | $21.95 | $71.90 | **$93.85** |
| 2.15 h/day | $29.67 | $71.90 | **$101.57** |
| 3 h/day | $41.40 | $71.90 | **$113.30** |

That single change cuts the bill by roughly $140–$195/month at this cap. It is the biggest margin lever available. It must be tested first because you lose speaker diarization, which the headline system relies on for co-host attribution.

### Cost per streamer

At the $242 mid case: **$24.20 per monitored streamer per month** ($17.03 variable + $7.19 fixed). At 1.59 h/day it is $19.78. This is the number every price has to clear.

---

## 3. Capacity verdict for 10 streamers

**The current instance can handle 10 streamers, but only after the disk is enlarged and raw retention is shortened.**

| Resource | Verdict at 10 streamers |
|---|---|
| Disk space | **Breaks first.** 4h raw TTL × 10 concurrent streams × 0.8–1.5 GB/h = **32–60 GB**, against 39 GB free. Enlarge to 150 GB and cut raw TTL to 2–3h. |
| Render | 50–90 clips/day at one cut; 100–180 renders/day at two variants ≈ **3–5 h/day** of render compute. Fits on 2 vCPU if captures are mostly I/O, but there is little headroom. |
| CPU | 10 ffmpeg captures + render + Postgres + API on 2 vCPU is tight during peak. Acceptable at 2 variants; upgrade to 4 vCPU before going to 4 variants. |
| RAM | 10 captures (~1.5 GB) + Postgres/Redis/API (~4 GB) ≈ 5.5 GB of 8 GB. Fits. |
| Concurrency | `MAX_CONCURRENT_STREAMS=10` matches the cap exactly. No change needed. |

**Recommended setup for 10:**

| Item | Change | Monthly cost |
|---|---|---|
| EC2 | Keep m7i-flex.large | $59.90 |
| EBS | 58 GB → 150 GB gp3 | $12.00 |
| Raw TTL | 4h → 2–3h | $0 |
| Disk backpressure | Pause capture above 85% scratch | $0 |
| Variants | Start with 2 cuts per moment | $0 |
| **Total infrastructure** | | **$71.90** |

**Optional upgrade:** m7i-flex.xlarge (4 vCPU, 16 GB) at ~$120/month. Only needed when you move to 4 variants or see render backlog. Not required for launch.

No dedicated render worker is needed at 10 streamers.

---

## 4. Storage at 10 streamers

Your assumption that Cloudflare's 10 GB cap is the blocker is not correct at this size.

| Data | Steady state at 10 streamers | Where it goes | Cost |
|---|---|---|---|
| Clips, 1 cut | 2.2–4 GB/day | R2 | free |
| Clips, 2 variants | 4.4–8 GB/day | R2 | free to ~$0.05/mo |
| Clips, 4 variants | 8.8–16 GB/day | R2 | ~$0.09/mo |
| Raw captures | 16–30 GB at 2h TTL | EBS 150 GB | included |
| Thumbnails | under 1 MB/day | R2 | free |

- **R2 paid storage is $0.015/GB-month with free egress.** Even 16 GB costs about 9 cents a month.
- **AWS S3 charges about $0.09/GB to download.** At 4–16 GB/day of clipper downloads that is $11–43/month in egress. Do not move clips to S3.
- The real gap is the **EC2 disk**, not object storage.
- Raise `R2_SOFT_LIMIT_BYTES` to 40 GB and `R2_HARD_LIMIT_BYTES` to 50 GB so the 8 GB alert stops firing.

**Verified on 7 Dec 2026:** R2 $0.015/GB-month, free egress, 10 GB free. Deepgram Nova-3 pre-recorded $0.0043–0.0052/min. Groq Whisper large-v3-turbo $0.04/audio-hour (no diarization). AssemblyAI $0.23/h with diarization. ElevenLabs Scribe $0.20/h. AWS list prices could not be pulled from the pricing pages during the check; the EC2/EBS figures use the app's configured rates and should be confirmed against the bill.

---

## 5. Pricing for a 10-streamer platform

Because fixed cost is spread over only 10 streamers, each streamer costs **$24.20/month** at the mid case. That sets the floor:

- At **$5/slot**, every streamer needs 5 clippers to break even.
- At **$10/slot**, every streamer needs 3.
- At **$12/slot**, every streamer needs 2.
- At **$20/slot**, one clipper covers it but few will buy.

**Recommended card: $12 for the first streamer, with volume discounts.**

| Plan | Streamers | Price/month | Naira @ ₦1,600 | Per streamer |
|---|---|---|---|---|
| Trial | 1, 7 days, 10 clips | $0 | ₦0 | — |
| Single | 1 | **$12** | ₦19,200 | $12.00 |
| Starter | 3 | **$29** | ₦46,400 | $9.67 |
| Creator | 6 | **$49** | ₦78,400 | $8.17 |
| Pro | 10 (all) | **$75** | ₦120,000 | $7.50 |
| Extra streamer | +1 | $10 | ₦16,000 | — |
| Dedicated streamer | only one clipper wants it | +$15 | ₦24,000 | — |
| Overage | above 90 stream-hours/slot | $0.30/h | ₦480/h | — |

**Why this works at 10:** a clipper on 3 streamers gets roughly 15–30 clips a day across those streamers. At $29 that is under 5 kobo per clip. Opus Clip charges $29/month for uploaded clips and does not capture live streams. The price is market-normal.

**Break-even at $242/month:**

| Paying clippers | Revenue at ~$30 average | Profit |
|---|---|---|
| 5 | $150 | −$92 |
| 8 | $240 | −$2 (break-even) |
| 10 | $300 | +$58 |
| 15 | $450 | +$208 |
| 20 | $600 | +$358 |

**Your 5-clipper launch:** 5 × $29 = $145 against $242 → your net cost drops from $242 to **$97/month**. That is the realistic first win. Ten clippers clears the bill.

**Operational rule:** every streamer needs **at least two paying clippers**, or one clipper on the dedicated surcharge. A streamer with one $12 clipper loses about $12/month.

**Fair use:** 90 stream-hours per slot per month, $0.30/h overage. A single 24h streamer otherwise costs about $186/month in transcription alone at today's provider.

---

## 6. Producing more clips

Current yield: 0.95 candidates per 5-minute segment, 13% pass the ≥75 gate, 43–88 clips/day from 9 streamers. Do not lower the gate.

| Rank | Lever | Effect | Risk |
|---|---|---|---|
| 1 | Ask the scorer for 4–6 moments per segment instead of 1–3 | Highest yield, same quality gate | Slightly more output tokens |
| 2 | Per-streamer tuning from `content_focus` and rejection history | Medium–high | Low |
| 3 | Repeated-hook detection | Medium | Low–medium |
| 4 | Cross-segment moments (current continuation is 20s) | Medium | Medium |
| 5 | Audio/sound-event seeding | Medium | Medium (false positives) |
| 6 | Shorter segments | Small; transcription cost unchanged | Low |

At 10 streamers, lever 1 alone should move you from ~60 clips/day toward ~100–150/day without adding a streamer or lowering quality.

---

## 7. Clip diversity for clippers

Today every clipper on a streamer gets identical clips. With 5–6 clippers that is 5–6 identical posts.

**One moment → 1 canonical clip + 3 variants (4 cuts total).** Start with 2 cuts at launch.

| Axis | Rule |
|---|---|
| Cut points | Snap to whole-sentence boundaries. Must contain the full evidence quote, stay 30–120s, differ by at least 3s at one end. |
| Alternative moment | Phase 2: keep up to 6 non-overlapping moments per segment, all above the same gate. |
| Headline | 2–3 grounded angles from the same transcript, one cheap LLM call. Same speaker-attribution rules. |
| Layout / thumbnail | Deterministic per-clipper default from existing layouts. |

**Assignment:** order eligible users by `user_id`, rotate by a stable hash of `candidate_id`, assign round-robin. Six clippers on four variants spreads 2/2/1/1. A clipper always gets the same cut; existing assignments never change.

**Rendering:** cuts must be generated while the raw segment exists (2–4h). Headline and layout variants can re-render on demand over the finished master.

**Measurable differentness:** at least 3s difference at one end; headline text different; for six clippers, at least four distinct cuts and four distinct headlines, no more than three clippers on one cut.

---

## 8. Build order for the 10-streamer cap

### Phase 1 — Launch 5–10 clippers (no instance upgrade)
1. Entitlement fields: plan, slot limit, status, trial end.
2. Enforce slot count on streamer assignment; show "3 of 5 slots used".
3. Single-use invite link, 7 days.
4. `assigned_user_id` + `variant_index` on clips; 2 cut variants with different headlines.
5. `GET /api/clips` returns only the clipper's variants; admin sees all.
6. Per-clipper quotas via `UsageRecord`: renders, downloads, approvals.
7. Enlarge EBS to 150 GB, cut raw TTL to 2–3h, add disk backpressure.
8. Raise R2 limits to 40/50 GB.
9. Pricing page and manual billing record.

### Phase 2 — Mature the 10-streamer product
1. Raise to 4–6 candidates per segment.
2. Move to 4 variants (upgrade to 4 vCPU first).
3. Add a render queue with per-clipper fair scheduling.
4. Per-streamer cost and usage monitoring.
5. Invite email, self-serve streamer selection within slots.

### Phase 3 — Beyond 10
Only after the 10-streamer unit is profitable: dedicated render node, transcription switch, agency accounts, payment integration.

---

## 9. Decisions needed

| # | Decision | Recommendation |
|---|---|---|
| 1 | Slot unit | Per `(clipper, streamer)` assignment. |
| 2 | Price card | $12 / $29 / $49 / $75, extra $10, dedicated +$15. |
| 3 | Currency | USD with naira display at a monthly FX rate. |
| 4 | Minimum clippers per streamer | Two, or the dedicated surcharge. |
| 5 | Fair-use cap | 90 stream-hours per slot per month, $0.30/h overage. |
| 6 | Launch variants | 2 cuts, then 4 after the 4 vCPU upgrade. |
| 7 | Self-serve streamer choice | No at launch; admin assigns. |
| 8 | Transcription A/B | Run it before switching; do not trade away diarization blind. |

---

## 10. Top risks at 10 streamers

| Risk | Impact | Mitigation |
|---|---|---|
| Disk fills from raw backlog | Capture and Postgres stop | 150 GB volume, 2–3h raw TTL, backpressure at 85% |
| Render backlog at 4 variants | Clips arrive late | 2 variants at launch; 4 vCPU before 4 variants |
| One 24h streamer | ~$186/month transcription | 90 h/slot fair-use cap and overage |
| Identical clips across clippers | Core promise fails | Deterministic variants and more candidates per segment |
| A streamer with only one clipper | Loses ~$12/month | Two-clipper rule or dedicated surcharge |
| Naira depreciation | Margin erodes on USD costs | Price in USD, review FX monthly |
