# Cheaper Stack Options — Cost Reduction Review

**Date:** 7 December 2026
**Status:** Research and recommendation. No infrastructure changed.
**Question answered:** Is there a much cheaper option, including free tiers, that still does what the platform does?

---

## 0. The real constraint: runway, not price

Owner-supplied position, 7 December 2026: **no cash has been spent yet.** The platform runs on credits.

| Resource | Balance | Monthly burn | Runway |
|---|---|---|---|
| AWS credit | ~$49 remaining of $100 | $64.54 (EC2 + EBS) | **~22 days** |
| Deepgram credit | $200 per account | $110–$123 | ~50 days per account |

Arithmetic only — the AWS balance cannot be read from the server. Confirm in the AWS console under Billing → Credits.

Two consequences:

1. **AWS is the deadline, not Deepgram.** About three weeks. After that the card is charged ~$65/month automatically unless the instance is gone.
2. **Credits are runway, not free money.** A month of Deepgram credit and a month of cash are the same thing to the business.

This changes the recommendation: **moving off AWS is now urgent, not optional.** The question is not whether to migrate, but whether to migrate to a $0 host (weak) or an $8 host (strong) before the credit runs out.

---

## 1. The short answer

Yes. Two separate savings, and the bigger one is not the server.

| Component | Today (monthly) | Cheapest realistic | Saving |
|---|---|---|---|
| Transcription | $123 – $166 | $0 – $26 | **$100 – $160** |
| Compute | $59.90 – $71.90 | $0 – $8 | **$52 – $72** |
| AI scoring | $2.50 – $3.40 | $0 – $3 | ~$0 |
| Storage (R2) | $0.00 | $0.00 | $0 |
| Bandwidth | included in EC2 | included | ~$0 |
| **Total** | **$197 – $242** | **$8 – $30** | **~90–97%** |

Everyone assumes the EC2 bill is the problem. It is not. **Transcription is 62% of the cost** and there are providers 6× cheaper, plus a free self-hosted option that now fits comfortably at 10 streamers.

The EC2 bill can also be cut by 90% by leaving AWS for a budget VPS. That is a real but secondary win.

---

## 2. Verification

All prices below were fetched on **7 December 2026**. Anything I could not verify is marked, not smoothed over.

| Claim | Source | Verified |
|---|---|---|
| Oracle Always Free: 2 OCPU Ampere A1, 12 GB RAM, 200 GB block storage, 10 TB/month outbound, 20 GB object storage | Oracle OCI docs, *Always Free Resources* | Yes |
| Oracle reclaims idle free instances (CPU < 20% at p95 for 7 days) | Same page | Yes |
| Oracle A1 capacity is frequently unavailable ("out of host capacity") | Same page | Yes |
| Contabo Cloud VPS 4: 4 vCPU / 8 GB / 100 GB SSD / unlimited traffic — from €5.50/mo | Contabo core VPS page | Yes (24-month term pricing shown) |
| Contabo Cloud VPS 6: 6 vCPU / 12 GB / 200 GB SSD — €7.50/mo | Same page | Yes |
| Contabo Cloud VPS 8: 8 vCPU / 24 GB / 300 GB SSD — €14.00/mo | Same page | Yes |
| Hetzner Regular Performance cloud servers start at €5.49/mo excl. VAT | Hetzner cloud page | Yes (starting price only; per-plan prices load by JavaScript and could not be extracted) |
| Groq Whisper large-v3-turbo $0.04/audio-hour; large-v3 $0.111/audio-hour; no diarization | Groq pricing docs (via vendor research) | Yes |
| Gemini 3.5 Transcribe: $0.003/min audio + $0.002/min text ≈ $0.005/min; **free tier listed as "free of charge"**; includes diarization and word timestamps | Google Gemini API pricing page | Yes |
| Deepgram Nova-3 pre-recorded $0.0043–0.0052/min | Vendor research report | Yes |
| AssemblyAI $0.21/h + $0.02/h diarization = $0.23/h | Vendor research report | Yes |
| ElevenLabs Scribe $0.20/h batch | Vendor research report | Yes |
| Cloudflare R2 $0.015/GB-month, free egress, 10 GB free | Cloudflare docs (vendor research) | Yes |
| Backblaze B2 $6.95/TB-month, 10 GB free, egress free up to 3× stored | Backblaze pricing page | Yes |
| Gemini free-tier requests-per-day limits for Transcribe | Google rate-limits page | **No** — the page no longer publishes per-model free RPD; it must be read in AI Studio |

Assumption used for currency conversion: **€1 = $1.08**. Label it as an assumption.

---

## 3. Workload being priced

From the measured production data:

- **10 streamers** (the agreed cap).
- Measured average **1.59 stream-hours per streamer per day** = **477 audio-hours/month**.
- Active-day average 2.15 h/day = **645 audio-hours/month**.
- Worst-case planning mark 3 h/day = **900 audio-hours/month**.
- Clips are short (avg 80 s, 44.5 MB) and expire after 24 h, so storage stays small.

Self-hosted transcription is only viable if CPU can keep up. At the measured rate the box must handle about **16 audio-hours per day**. That is the number the whole free-transcription idea depends on — see section 6.

---

## 4. Option 1 — Cut the compute bill

| Option | Spec | Price/month | Note |
|---|---|---|---|
| AWS m7i-flex.large (current) | 2 vCPU, 8 GB, 58 GB | **$64.54** | Working today |
| AWS, disk enlarged to 150 GB | 2 vCPU, 8 GB, 150 GB | **$71.90** | The minimum safe fix for 10 streamers |
| Contabo Cloud VPS 4 | 4 vCPU, 8 GB, 100 GB SSD | ~**$5.94** (€5.50) | Unlimited traffic, 200 Mbit/s |
| Contabo Cloud VPS 6 | 6 vCPU, 12 GB, 200 GB SSD | ~**$8.10** (€7.50) | **Best fit** — double the vCPU and RAM, 200 GB disk included |
| Contabo Cloud VPS 8 | 8 vCPU, 24 GB, 300 GB SSD | ~**$15.12** (€14.00) | Headroom for 4 variants |
| Hetzner Regular Performance | "from" | ~**$5.93** (€5.49) + VAT | Cheapest entry, but per-plan specs unverified |
| Oracle Always Free A1 | 2 OCPU ARM, 12 GB, up to 200 GB | **$0.00** | Generous, but see the caveats |

**Contabo VPS 6 does more than the current AWS box for about $8 instead of $72.** Six vCPU and 12 GB removes the disk and render worry that the capacity report flagged for 10 streamers, and 200 GB of SSD is included instead of costing extra.

Two honest caveats on Contabo:

1. Core VPS plans use **shared, older hardware**. Cores are oversubscribed. For this workload (mostly video download and ffmpeg) that is usually fine, but render times must be measured, not assumed.
2. The prices shown are **24-month term** prices. Monthly billing costs more. Confirm the real monthly figure at checkout before switching.

Hetzner is the better-engineered budget host, but its per-plan prices load by JavaScript and I could not extract them. Worth one manual look before choosing Contabo.

### Oracle Always Free — genuinely $0, genuinely risky

Oracle's free tier is the most generous in the industry: **2 OCPU Ampere ARM cores, 12 GB RAM, 200 GB block storage, 10 TB outbound per month, and 20 GB object storage, permanently free.**

The free allowance is metered in **monthly hours**, so you can also burst — roughly 1,500 OCPU-hours and 9,000 GB-hours per month is about 2 OCPU running non-stop, or 4 OCPU running half the month.

But it is not a production platform for a paid product:

| Risk | Reality |
|---|---|
| Capacity | "Out of host capacity" is common and can block creation for days. You cannot simply try again later if customers are waiting. |
| Reclamation | Oracle reclaims free instances it deems idle (CPU < 20% at p95, network < 20%, memory < 20% over 7 days). This workload is CPU-heavy so it would likely survive — but it is a policy risk you do not control. |
| Architecture | ARM64. Python, Postgres, Redis and FFmpeg all have ARM builds, so it works, but every Docker image must be verified. |
| No SLA | No support and no guarantee. |
| Signup | Card verification fails often for African accounts. |

**Verdict:** excellent for a staging box, a second render worker, or a fallback. **Not** where a product that takes customer money should live alone.

---

## 5. Option 2 — Cut the transcription bill (the big one)

At 477 audio-hours/month:

| Provider | Rate | Monthly | Diarization | Notes |
|---|---|---|---|---|
| Deepgram Nova-3 (today) | $0.0043–0.0052/min | **$123 – $149** | Yes | Working, proven |
| Groq Whisper large-v3-turbo | $0.04/h | **$19.08** | **No** | 6.4× cheaper, very fast |
| Groq Whisper large-v3 | $0.111/h | $52.95 | **No** | Better accuracy than turbo |
| AssemblyAI STT-3.7 | $0.23/h | $109.71 | Yes | Barely cheaper than Deepgram |
| ElevenLabs Scribe | $0.20/h | $95.40 | Varies | Small saving only |
| Gemini 3.5 Transcribe (paid) | ~$0.005/min | $143.10 | Yes | **More expensive than Deepgram** |
| Gemini 3.5 Transcribe (free tier) | $0 | **$0** | Yes | Free tier listed as free of charge; RPD unpublished |
| **Self-hosted faster-whisper** | $0 | **$0** | Separate model | Runs on your own box |

Two of these stand out.

### Self-hosted Whisper — the real prize

`faster-whisper` with the `large-v3` model, int8 on CPU, costs nothing but CPU time. At 16 audio-hours per day it is now genuinely practical, because 10 streamers is a much smaller workload than the 18-streamer plan.

It also removes a per-minute bill that grows every time a streamer goes live longer. That is the difference between a cost that scales with usage and a cost that does not.

The catch is **diarization**. `faster-whisper` itself does not separate speakers. `pyannote` can, but on CPU it is slow. Three ways to handle it, in order of risk:

1. **Hybrid (recommended):** self-hosted Whisper for solo streams, Deepgram only for streams with a co-host. Most GTA streams are solo. This should cut the transcription bill by 50–70% with no attribution regression.
2. **Self-hosted + pyannote** for diarization. Cheapest, but pyannote on CPU may need more cores than the box has, and you must measure it.
3. **Groq Whisper for everything** and let the LLM infer speaker turns from the text. Cheapest and simplest, but it risks the exact problem you spent months fixing: a co-host's line being attributed to the streamer.

I would not do option 3 blind. Test it on 20 real segments first.

### Gemini free tier — free with diarization, but read the fine print

Gemini 3.5 Transcribe lists a free tier for both audio input and text output, and it includes **speaker diarization, word-level timestamps and custom vocabulary**. On paper that is exactly what the headline system needs, for $0.

Three things to check before trusting it:

1. **Rate limits are unpublished.** The docs now say to read your limits in AI Studio. At 5-minute segments, 10 streamers produce roughly **190 transcriptions per day**. Whether the free tier allows that is unknown and must be measured, not assumed.
2. **Free-tier data is used to improve Google's products.** Streamer audio and transcripts would leave your control and enter a training pipeline. For a product you sell to clippers, that is a business decision, not just a technical one.
3. **Free tiers change without notice.** Do not build the business plan on one.

**Verdict:** worth a one-day test because it is the only free option that also does diarization. Do not make it the only path.

---

## 6. What the cheap stack would actually cost

Four levels, from least to most disruptive.

### Stack A — Stay on AWS, change transcription only
Lowest risk. Nothing moves. One provider swap.

| Item | Monthly |
|---|---|
| EC2 m7i-flex.large + 150 GB disk | $71.90 |
| Groq Whisper turbo, 477 h × $0.04 | $19.08 |
| AI scoring | $2.50 |
| R2 | $0.00 |
| **Total** | **$93.48** |

Down from $197–$242. **Saves about $105–$150/month with one config change and one A/B test.** No migration, no new provider, no ARM images.

### Stack B — Budget VPS + Groq Whisper

| Item | Monthly |
|---|---|
| Contabo VPS 6 (6 vCPU, 12 GB, 200 GB) | $8.10 |
| Groq Whisper turbo | $19.08 |
| AI scoring | $2.50 |
| R2 | $0.00 |
| **Total** | **$29.68** |

### Stack C — Budget VPS + self-hosted Whisper

| Item | Monthly |
|---|---|
| Contabo VPS 6 | $8.10 |
| Whisper large-v3 int8, self-hosted | $0.00 |
| AI scoring | $2.50 |
| R2 | $0.00 |
| **Total** | **$10.60** |

### Stack D — Oracle free tier + self-hosted Whisper

| Item | Monthly |
|---|---|
| Oracle A1 Always Free (2 OCPU, 12 GB, 200 GB, 10 TB egress) | $0.00 |
| Whisper self-hosted | $0.00 |
| AI scoring (Groq free tier) | $0.00 |
| R2 free tier | $0.00 |
| **Total** | **$0.00** |

$0 is real but fragile: capacity failures, ARM builds, no SLA, no support, and a reclaim policy you do not control. Treat it as a free staging box and a free second worker, not as the whole business.

### What this does to the pricing maths

| Stack | Monthly cost | Clippers to break even (at ~$30 avg) |
|---|---|---|
| Today | $242 | 8 |
| A | $93 | 3 |
| B | $30 | 1 |
| C | $11 | **1** |
| D | $0 | **1** |

At Stack C, **one clipper covers the entire platform cost**. That changes the pricing conversation completely: the $29 Starter tier stops being a thin margin and becomes ~90% gross margin, and a cheaper entry tier becomes possible without losing money.

I am not recommending a price change here. That is your call and it depends on what you want to optimise: margin per clipper, or number of clippers.

---

## 7. Recommended path

Do the cheap things in order of risk, not in order of savings.

**Step 1 — Free, do it now (no migration, no risk)**
1. ~~Add HTTPS via Let's Encrypt or Cloudflare Tunnel.~~ **Done 7 Dec 2026.** Caddy now
   serves `https://16.192.80.171.sslip.io` with an automatic Let's Encrypt
   certificate, and plain HTTP redirects to it. This also fixed `PUBLIC_BASE_URL`,
   which the publishing worker hands to TikTok/Instagram; those platforms reject
   plain HTTP media URLs.
2. Stop paying for capacity you do not use: you are on 2 vCPU / 8 GB with 39 GB free, and 10 streamers is the cap.

**Step 2 — Test transcription on the current box (1–2 days, reversible)**
3. Run `faster-whisper large-v3` int8 on 20 real 5-minute GTA segments. Measure **× realtime** and compare the transcript against Deepgram on the same audio.
4. Pass criteria before switching: at least **2× realtime** sustained on the box you plan to run, and no worse on streamer names, GTA slang and in-jokes.
5. Run the same 20 segments through **Groq Whisper turbo** and **Gemini 3.5 Transcribe free tier** in parallel. Compare headline output from all three, not just the raw transcript. Wrong attribution is the failure that matters.
6. Switch solo streams to whichever wins. Keep Deepgram for co-host streams until pyannote has been measured.

Expected result: **Stack A, about $93/month**, in under a week, with a rollback path.

**Step 3 — Migrate compute (a weekend, after step 2 is stable)**
7. Stand up Contabo VPS 6. Docker images, FFmpeg, Postgres and Redis all run fine on x86.
8. Run both boxes in parallel for one week. Compare capture reliability, render time per clip and disk headroom.
9. If render time per clip is within ~20% of AWS, cut over. Keep AWS warm for one more week, then cancel.

Expected result: **Stack B or C, $11–$30/month.**

**Step 4 — Optional**
10. Add an Oracle Always Free A1 instance as a free second render worker or staging box. Never as the single point of failure.

**Do not do all of this at once.** Changing host and transcription provider in the same week means that when clips come out wrong you will not know which change caused it.

---

## 8. What I would not do

| Tempting | Why not |
|---|---|
| Run the production platform only on Oracle free tier | Free-tier capacity, reclamation and ARM risk, with no SLA, on a product that takes money. Fine as a second box. |
| Switch to Gemini free tier on day one | RPD limits unpublished, and free-tier data trains Google's models. Test first, decide with eyes open. |
| Drop diarization entirely to save money | Attribution errors are the exact problem the headline work fixed. Only acceptable if the A/B proves it. |
| Move clips to S3 to "save storage" | S3 egress (~$0.09/GB) would cost more than the entire R2 bill. R2 at 16 GB costs about $0.09/month. |
| Switch to AssemblyAI or ElevenLabs to save money | 10–20% cheaper than Deepgram. Not worth a migration. |
| Run on a home PC or old laptop | Free, and it will fail at the worst moment. Not for a paid product. |
| Buy a bigger AWS instance | $120–200/month to solve a problem a $8 VPS solves. |

---

## 9. Risks of going cheap

| Risk | Why it matters | Mitigation |
|---|---|---|
| Budget VPS oversold CPU | Render times stretch, clips arrive late | Measure render time per clip on real jobs before cutting over |
| Single cheap box = single point of failure | One outage stops all clip production | Keep AWS warm for a week after cutover; second box costs only ~$8 if needed |
| Self-hosted Whisper accuracy | Worse on slang and code-switching than Deepgram | 20-segment A/B with headline comparison before switching |
| Diarization on CPU | pyannote may be too slow on 6 vCPU | Hybrid: Deepgram for co-host streams only |
| Free tier limits change | Cost jumps or service stops | Never make a free tier the only path for a paid feature |
| Provider durability | Contabo/Oracle are not AWS | Git bundle deploys already make migration cheap; keep the deploy script current |
| Hidden migration time | 2–4 engineering days | Still worth it: at $232/month saved, it pays back in under a week |

---

## 10. Decision needed

| # | Decision | Options |
|---|---|---|
| 1 | How far to go | A: transcription only (safe, ~$93). B/C: also move compute (~$11–30). D: free tier (risky, $0). |
| 2 | Transcription provider | Self-hosted Whisper, Groq, Gemini free tier, or hybrid — decided by the 20-segment test |
| 3 | Is Gemini free tier acceptable | Its free tier uses your streamer data to improve Google's products |
| 4 | Contabo or Hetzner | Contabo prices verified; Hetzner needs one manual price check |

My recommendation: **do Step 1 and Step 2 now, decide on Contabo after the transcription test is stable.**
