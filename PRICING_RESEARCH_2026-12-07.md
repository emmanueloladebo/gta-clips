# Pricing Research — Emmanuel AI Workspace
**Retrieval date:** Monday, December 7, 2026 (all rows retrieved this date unless noted)
**Prepared by:** Research Analyst subagent
**Constraint:** Official pricing pages preferred; no affiliate or outdated blog prices; every number carries a source URL, retrieval date, and confidence level. Unverifiable prices are stated explicitly, not guessed.

---

## Research Objective

Establish current, source-backed prices for (1) US-region cloud infrastructure (AWS EC2/EBS/S3, Cloudflare R2), (2) transcription and LLM inference (Deepgram Nova-3, Groq Whisper, AssemblyAI, ElevenLabs Scribe, OpenAI Whisper, self-hosted faster-whisper on CPU, Groq gpt-oss-120b), and (3) AI video-clipping tool market benchmarks (Opus Clip, Vizard, Klap, Submagic, Whop-style marketplaces, emerging-market clipper spend). The intent is to inform a cost/build-vs-buy decision for a clipping tool — no product or architecture decision is made here.

---

## Table 1 — Infrastructure (US region unless noted)

| Item | Price | Unit | Source URL | Retrieved | Confidence |
|------|-------|------|------------|-----------|------------|
| Cloudflare R2 — Standard storage | $0.015 | /GB-month | https://developers.cloudflare.com/r2/pricing/ | 2026-12-07 | Confirmed |
| Cloudflare R2 — Class A operations | $4.50 | /million requests | https://developers.cloudflare.com/r2/pricing/ | 2026-12-07 | Confirmed |
| Cloudflare R2 — Class B operations | $0.36 | /million requests | https://developers.cloudflare.com/r2/pricing/ | 2026-12-07 | Confirmed |
| Cloudflare R2 — egress to Internet | Free | (no charge) | https://developers.cloudflare.com/r2/pricing/ | 2026-12-07 | Confirmed |
| Cloudflare R2 — free tier: storage | 10 | GB-month/month | https://developers.cloudflare.com/r2/pricing/ | 2026-12-07 | Confirmed |
| Cloudflare R2 — free tier: Class A ops | 1 million | requests/month | https://developers.cloudflare.com/r2/pricing/ | 2026-12-07 | Confirmed |
| Cloudflare R2 — free tier: Class B ops | 10 million | requests/month | https://developers.cloudflare.com/r2/pricing/ | 2026-12-07 | Confirmed |
| AWS EC2 m7i-flex.large — on-demand | Could not verify today | /hour, us-east-1 | https://aws.amazon.com/ec2/pricing/on-demand/ (JS-rendered; no numbers extracted) | 2026-12-07 | Unverified |
| AWS EC2 c7i-flex.large — on-demand | Could not verify today | /hour, us-east-1 | https://aws.amazon.com/ec2/pricing/on-demand/ | 2026-12-07 | Unverified |
| AWS EC2 m7i-flex.xlarge — on-demand | Could not verify today | /hour, us-east-1 | https://aws.amazon.com/ec2/pricing/on-demand/ | 2026-12-07 | Unverified |
| AWS EBS gp3 storage | Could not verify today (official page used $0.08/GB-month only as an illustrative "region that charges..." example, not confirmed as us-east-1) | /GB-month | https://aws.amazon.com/ebs/pricing/ | 2026-12-07 | Unverified |
| AWS S3 Standard storage | Could not verify today | /GB-month, us-east-1 | https://aws.amazon.com/s3/pricing/ (JS-rendered; no numbers extracted) | 2026-12-07 | Unverified |
| AWS S3 data transfer out to Internet | Could not verify today | /GB | https://aws.amazon.com/s3/pricing/ | 2026-12-07 | Unverified |

**Source notes (infrastructure):** Cloudflare R2 pricing was fetched from the official developer docs (page `dateModified: 2026-10-30`). AWS EC2/EBS/S3 official pages load their prices via JavaScript, so no numeric rates were extractable by static fetch today; the AWS Pricing API returned `application/octet-stream` (not parseable by the fetcher), and web search returned HTTP 402 (unavailable). DuckDuckGo was captcha-blocked. Instance types m7i-flex.large / m7i-flex.xlarge and c7i-flex.large were confirmed to exist on the official AWS m7i instance page (https://aws.amazon.com/ec2/instance-types/m7i/), but without prices.

---

## Table 2 — Transcription and LLM

| Item | Price | Unit | Source URL | Retrieved | Confidence |
|------|-------|------|------------|-----------|------------|
| Deepgram Nova-3 Monolingual — pre-recorded | $0.0043 | /minute (pay-as-you-go) | https://deepgram.com/pricing | 2026-12-07 | Confirmed |
| Deepgram Nova-3 Multilingual — pre-recorded | $0.0052 | /minute (pay-as-you-go) | https://deepgram.com/pricing | 2026-12-07 | Confirmed |
| Deepgram Nova-3 Monolingual — streaming | $0.0048 | /minute (pay-as-you-go; was $0.0077) | https://deepgram.com/pricing | 2026-12-07 | Confirmed |
| Deepgram Nova-3 Multilingual — streaming | $0.0058 | /minute (pay-as-you-go; was $0.0092) | https://deepgram.com/pricing | 2026-12-07 | Confirmed |
| Deepgram — speaker diarization, pre-recorded | Included | (no extra cost on Nova-3 pre-recorded) | https://deepgram.com/pricing | 2026-12-07 | Confirmed |
| Deepgram — speaker diarization, streaming | $0.0020 | /minute add-on (pay-as-you-go) | https://deepgram.com/pricing | 2026-12-07 | Confirmed |
| Deepgram — minimum / commitment | None | no minimums, no commitment; $200 free credit then pay-as-you-go | https://deepgram.com/pricing | 2026-12-07 | Confirmed |
| Groq Whisper large-v3 | $0.111 | /audio hour | https://console.groq.com/docs/speech-to-text | 2026-12-07 | Confirmed |
| Groq Whisper large-v3-turbo | $0.04 | /audio hour | https://console.groq.com/docs/speech-to-text | 2026-12-07 | Confirmed |
| Groq Whisper — diarization offered? | No | (not listed; only segment/word timestamps) | https://console.groq.com/docs/speech-to-text | 2026-12-07 | Confirmed |
| Groq Whisper — minimum billed length | 10 seconds | (requests under 10s billed as 10s) | https://console.groq.com/docs/speech-to-text | 2026-12-07 | Confirmed |
| AssemblyAI STT-3.7 — pre-recorded | $0.21 | /audio hour | https://www.assemblyai.com/pricing | 2026-12-07 | Confirmed |
| AssemblyAI — speaker diarization (async, standard) | +$0.02 | /audio hour add-on | https://www.assemblyai.com/pricing | 2026-12-07 | Confirmed |
| AssemblyAI — pre-recorded + diarization | $0.23 | /audio hour total ($0.21 + $0.02) | https://www.assemblyai.com/pricing | 2026-12-07 | Confirmed |
| AssemblyAI — commitment | None | $50 free credits, no card; pay-as-you-go after | https://www.assemblyai.com/pricing | 2026-12-07 | Confirmed |
| ElevenLabs Scribe v3 / v2 — batch | $0.20 | /audio hour | https://elevenlabs.io/pricing/api | 2026-12-07 | Confirmed |
| ElevenLabs Scribe v3 Live / v2 Realtime | $0.22 | /audio hour | https://elevenlabs.io/pricing/api | 2026-12-07 | Confirmed |
| ElevenLabs Scribe — billing | Per second, no minimum | keyterm prompting +$0.050/hr; transcript editing +$0.066/hr | https://elevenlabs.io/pricing/api | 2026-12-07 | Confirmed |
| OpenAI Whisper API | $0.006 | /minute (reference) | https://platform.openai.com/docs/pricing | 2026-12-07 | Confirmed |
| Groq openai/gpt-oss-120b — input | $0.33 | /million tokens | https://console.groq.com/docs/models | 2026-12-07 | Confirmed |
| Groq openai/gpt-oss-120b — output | $0.71 | /million tokens | https://console.groq.com/docs/models | 2026-12-07 | Confirmed |
| faster-whisper small, CPU, int8 | ~7.6× realtime | 13-min audio in 1m42s; Intel i7-12700K, 8 threads | https://github.com/SYSTRAN/faster-whisper | 2026-12-07 | Confirmed (benchmark) |
| faster-whisper small, CPU, fp32 | ~5.0× realtime | 13-min audio in 2m37s; same CPU/threads | https://github.com/SYSTRAN/faster-whisper | 2026-12-07 | Confirmed (benchmark) |
| faster-whisper small, CPU, int8 batch=8 | ~15.3× realtime | 13-min audio in 51s; batch mode, same CPU | https://github.com/SYSTRAN/faster-whisper | 2026-12-07 | Confirmed (benchmark) |
| faster-whisper large-v3 on CPU (4/8 vCPU) | Not available | README only benchmarks small model on CPU; large-v3 benchmarks shown are GPU-only | https://github.com/SYSTRAN/faster-whisper | 2026-12-07 | Unverified |
| pyannote diarization on CPU — acceptable? | Not available | Not addressed by the fetched sources | — | 2026-12-07 | Unverified |

**Realtime math (faster-whisper):** 13 minutes of audio = 780 seconds. small int8 1m42s = 102s → 780/102 ≈ 7.6× realtime. small fp32 2m37s = 157s → ≈ 5.0× realtime. Batch int8 (batch_size=8) 51s → ≈ 15.3× realtime. Benchmark ran on an Intel Core i7-12700K with 8 threads — not a 4- or 8-vCPU cloud instance, and not large-v3, so treat as directional only.

**Source notes (transcription/LLM):** All rates are from official vendor pricing pages fetched 2026-12-07. Deepgram page lists pay-as-you-go and (cheaper) Growth/Enterprise tiers; pay-as-you-go figures quoted. AssemblyAI page `last updated 2026-11-10`. Groq gpt-oss-120b and Whisper rates from console.groq.com docs. OpenAI Whisper from platform.openai.com/docs/pricing Transcription table. faster-whisper figures from the official GitHub README benchmark section.

---

## Table 3 — Competitor pricing (AI clipping tools)

| Tool | Cheapest paid tier (month) | What the cheapest paid tier includes | Source URL | Retrieved | Confidence |
|------|----------------------------|--------------------------------------|------------|-----------|------------|
| Opus Clip | Starter $15/mo | AI clipping, faster than Free, auto video import from verified YouTube, clipping by spoken/visual/sound/emotion, AI copilot (timeframe + length), reprompt clipping, custom clip lengths, virality score, storage, auto-hook, AI captions with watermark, animated caption templates, multi-language transcription, AI reframe (9:16), dynamic layout switch, screenshare/gameplay layout, text & timeline editing, AI image & stock B-Roll (3 clips/month), AI voice-over 20/day, speech cleanup (pause & filler), add text overlay, AI video upscaling, watermark-free export, MP4 30-day limit, post to social, scheduler, title/description/hashtag generator, team workspace, member seats, media storage expires after 29 days, collections, clip analytics (coming soon), email OTP, SOC II, Discord/AI chat support, Zapier integration up to 300 credits/mo | https://www.opus.pro/pricing | 2026-12-07 | Confirmed |
| Opus Clip | Free $0 | Regular-speed AI clipping, local video up to 10GB, AI copilot (select timeframe/length only), custom clip length, AI captions with watermark, multi-language transcription, AI reframe 9:16, auto emoji/keyword highlights, export MP4 up to 1080p 3-day limit, shareable links, email OTP, media storage expires after 3 days | https://www.opus.pro/pricing | 2026-12-07 | Confirmed |
| Opus Clip | Pro $29/mo | Faster than Starter, local video up to 30GB + public MP4 URL, auto video import from verified YouTube, all Starter features plus: topics search, prompt to clip, storage 100GB fixed, upload custom font (2), speaker-based caption colors (coming soon), auto censor curse words, moving object tracking, genre-specific reframing model, AI image & stock B-Roll (50 clips/day image, unlimited stock), AI video B-Roll (Agent Opus), AI voice-over 20/day, speech enhancement 10/day, speech cleanup (pause & filler + bad takes), eye contact correction, transition effects, upload media assets, add music, AI video dubbing, AI sound effects, brand kit (4 templates), intro/outro cards, upload custom font (2), brand vocabulary, custom media library, rename clips/projects, export no limit highest resolution, export in bulk, export to Premiere/DaVinci, post to social + multiple profiles, 4K schedule/download, team workspace 2 users/pack up to 4 users, media storage 100GB, auto-save, collections, sub-teams, member permissions, real-time trend analysis, SSO (coming soon), Intercom live chat/Discord/AI chat, invoice & ACH, Video Editing API, Scheduler API, MCP connector, CMS integration, Zapier | https://www.opus.pro/pricing | 2026-12-07 | Confirmed |
| Opus Clip | Business | Custom pricing | https://www.opus.pro/pricing | 2026-12-07 | Confirmed |
| Vizard | Free $0/mo | 60 credits/month, no watermark, export 720p, 3-day storage, 1 social account, invite team members, brand kit; Vizard Agent Flash model only | https://vizard.ai/pricing | 2026-12-07 | Confirmed |
| Vizard | Creator / Business | Dollar prices obscured by a "50% OFF" yearly promo rendering (showed "$0 billed yearly"); monthly credits listed as 600–6,200 for both; export 4K, 100 GB (Creator) / unlimited (Business) storage, 6 (Creator) / 20 (Business) social accounts, all Vizard Agent models | https://vizard.ai/pricing | 2026-12-07 | Partial (prices obscured) |
| Klap | Basic $14.50/mo billed yearly ($174/yr; $29/mo month-to-month) | 100 clips/month, AI clipping with virality score, active-speaker reframing, animated captions, 99+ languages, scheduling/publishing to TikTok/YouTube/Instagram/LinkedIn/Facebook, unlimited social accounts, post analytics, editor with B-roll and hook titles, source videos up to 3 hours, no watermark on paid | https://klap.app/pricing | 2026-12-07 | Confirmed (page states "last updated December 7, 2026") |
| Klap | Pro $29.50/mo billed yearly ($354/yr; $59/mo month-to-month) | 300 clips/month, all Basic features | https://klap.app/pricing | 2026-12-07 | Confirmed |
| Klap | Pro+ $94.50/mo billed yearly ($1,134/yr; $189/mo month-to-month) | 1,000 clips/month, all Pro features | https://klap.app/pricing | 2026-12-07 | Confirmed |
| Klap API | $0.44 / input video, $0.32 / short, $0.48 / export | Self-serve, separate from plans | https://klap.app/pricing | 2026-12-07 | Confirmed |
| Submagic | Starter $12/mo billed yearly ($144/yr; $19/mo regular) | 45 credits/month, 15 captioned videos, 5 long videos clipped, 2 min video duration, export 1080p 30 FPS, no watermark, free B-rolls & audio, text-based trimming | https://submagic.co/pricing | 2026-12-07 | Confirmed |
| Submagic | Pro $23/mo billed yearly ($276/yr; $39/mo regular) | 120 credits, 40 captioned videos, 15 long videos clipped, 5 min duration, export 2K 30 FPS, all Starter + pro caption templates, AI remove bad takes/silences, AI clean audio, publish & analytics, Storyblocks B-rolls/audio, Brand Kit | https://submagic.co/pricing | 2026-12-07 | Confirmed |
| Submagic | Business $41/mo billed yearly ($492/yr; $69/mo regular) | 300 credits, 100 captioned videos, 37 long videos clipped, 30 min duration, export 4K 60 FPS, all Pro + 30 custom templates, API & integrations (100 min/mo), 3 social accounts/platform, priority support/rendering, custom words dictionary | https://submagic.co/pricing | 2026-12-07 | Confirmed |
| Submagic API credit packs | $0.23–$0.10/min | 250 min $57/mo … 10,000 min $1,000/mo | https://submagic.co/pricing | 2026-12-07 | Confirmed |

**Whop / clipping-campaign marketplaces:** Could not research. Web search returned HTTP 402 and DuckDuckGo was captcha-blocked, so no marketplace payout data (per-1,000 views, revenue share, flat fee, or whether clippers pay a subscription to participate) was retrieved.

**Nigeria / emerging-market clipper spend:** No direct evidence found. No pricing or spend data for individual clippers in Nigeria or other emerging markets was retrieved; cannot characterize typical monthly tool spend there.

---

## What this means — Table 1 (Infrastructure)

Cloudflare R2 is fully verified and egress-free: $0.015/GB-month storage, $4.50/million Class-A writes and $0.36/million Class-B reads, with a 10 GB-month / 1M Class-A / 10M Class-B free tier. For a clipping app storing source videos and rendered clips, R2's zero-egress policy removes a major cost variable versus AWS S3, where egress to the internet is metered. However, the AWS numbers that matter most for a build-vs-buy comparison (EC2 m7i-flex/c7i-flex instance hours, EBS gp3 storage, S3 Standard storage, and S3 data-transfer-out) could not be extracted today because AWS pricing pages render client-side and the Pricing API / search were inaccessible. Do not treat the $0.08/GB-month figure seen on the EBS page as a confirmed us-east-1 rate — it appeared only as an illustrative example.

---

## What this means — Table 2 (Transcription and LLM)

Transcription costs are now low and well-defined. For pre-recorded clipping-workflow transcription: Groq large-v3-turbo is cheapest at $0.04/audio hour but offers no diarization; AssemblyAI STT-3.7 plus diarization is $0.23/audio hour; ElevenLabs Scribe is $0.20/audio hour; Deepgram Nova-3 pre-recorded is $0.0043/minute (~$0.26/hour) with diarization included; OpenAI Whisper is $0.006/minute ($0.36/hour) as the priciest reference. Groq's gpt-oss-120b costs $0.33 input / $0.71 output per million tokens. Self-hosted faster-whisper on CPU can reach roughly 5–8× realtime for the small model (int8 ~7.6×, fp32 ~5.0× on an i7-12700K with 8 threads), but no large-v3 CPU or 4/8-vCPU cloud benchmark was available, and pyannote diarization acceptability on CPU was not established by any source fetched.

---

## What this means — Table 3 (Competitor pricing)

Paid clipping tools cluster around roughly $12–$29/month at the cheapest paid tier when billed yearly (Submagic Starter $12/mo, Klap Basic $14.50/mo, Opus Clip Starter $15/mo), rising to ~$23–$29.50/mo for the mid tier and $41–$94.50/mo for the top self-serve tier. Klap and Opus Clip also publish month-to-month prices roughly 2× the yearly-equivalent ($29/$59/$189 for Klap; $15/$29 for Opus Clip Starter/Pro). All paid plans include AI clipping, captions, reframing, and social publishing; differences are mainly clip/minute quotas, export resolution, storage, team seats, and API access. Vizard's paid dollar prices were obscured by a promo render, so only its credit structure (60 free credits; 600–6,200 paid) is reliable. No data was obtained on Whop-style clipping marketplaces or on what clippers in Nigeria/emerging markets typically spend per month.

---

## Claims I could not verify (final section)

| # | Claim / item | Why it could not be verified | Last known value (if any) | Date of last known value | Status |
|---|--------------|------------------------------|---------------------------|--------------------------|--------|
| 1 | AWS EC2 m7i-flex.large on-demand hourly price, us-east-1 | AWS pricing page is JavaScript-rendered (no numbers extracted); Pricing API returned `application/octet-stream`; web search HTTP 402; DuckDuckGo captcha-blocked | None on record | — | Unverified |
| 2 | AWS EC2 c7i-flex.large on-demand hourly price, us-east-1 | Same as #1 | None on record | — | Unverified |
| 3 | AWS EC2 m7i-flex.xlarge on-demand hourly price, us-east-1 | Same as #1 | None on record | — | Unverified |
| 4 | AWS EBS gp3 price per GB-month, us-east-1 | Official EBS page cited "$0.08 per GB-month" only as an illustrative "region that charges..." example, not confirmed as us-east-1 | $0.08/GB-month (illustrative example only, NOT confirmed as us-east-1) | Page fetched 2026-12-07 | Unverified for us-east-1 |
| 5 | AWS S3 Standard storage per GB-month, us-east-1 | S3 pricing page JavaScript-rendered; no numbers extracted | None on record | — | Unverified |
| 6 | AWS S3 data transfer out to Internet per GB | Same as #5 | None on record | — | Unverified |
| 7 | faster-whisper large-v3 CPU throughput (× realtime) on 4 vCPU | README benchmarks small model on CPU only; large-v3 benchmarks are GPU-only | None | — | Unverified |
| 8 | faster-whisper distil/small int8 CPU throughput on 4 vCPU | README has small int8 on an 8-thread i7-12700K (~7.6× realtime), not a 4-vCPU cloud instance | small int8 ~7.6× realtime (8-thread desktop CPU, not 4 vCPU) | README fetched 2026-12-07 | Partial / directional only |
| 9 | faster-whisper distil/small int8 CPU throughput on 8 vCPU | Same hardware limitation as #8 | small int8 ~7.6× realtime (8-thread desktop CPU) | README fetched 2026-12-07 | Partial / directional only |
| 10 | pyannote speaker diarization runs acceptably on CPU | No fetched source addressed pyannote-on-CPU performance | None | — | Unverified |
| 11 | Whop/clipping-campaign marketplace payout structures (per 1,000 views, revenue share, flat) | Web search unavailable (HTTP 402); no marketplace page fetched | None | — | Unverified |
| 12 | Whether clippers typically pay a subscription to participate in clipping marketplaces | Same as #11 | None | — | Unverified |
| 13 | What individual clippers in Nigeria or other emerging markets pay per month for clipping tools | No direct evidence retrieved; no emerging-market pricing source found | None | — | No direct evidence |
| 14 | Vizard Creator / Business dollar monthly prices | Pricing page rendered a "50% OFF" yearly promo that obscured the dollar amounts; only credit quotas (600–6,200/mo) visible | None | Page fetched 2026-12-07 | Prices obscured |

**Recommended next investigation:** Retrieve the six unverified AWS infrastructure rates (EC2 m7i-flex/c7i-flex/m7i-flex.xlarge, EBS gp3, S3 Standard, S3 egress) via the AWS Pricing API or a parseable pricing page once web search / fetch capability is restored; obtain large-v3 and small/int8 CPU benchmarks on 4- and 8-vCPU instances and a pyannote-on-CPU diarization benchmark; and research Whop-style marketplace payouts and emerging-market (Nigeria) clipper tool spend once search is available.
