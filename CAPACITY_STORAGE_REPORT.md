# Technical Capacity & Storage Report — Live-Stream Clipping Platform

**Prepared by:** CTO (Engineering) — Emmanuel's AI Workspace  
**Date:** Mon Dec 7 2026  
**Status:** Report only. No code or infrastructure was changed.  
**Source:** Measured production data (AWS EC2, Dec 7 2026) + repo config (`packages/shared/config.py`, `infra/docker-compose.yml`, `.env`).

---

## How to read this report

- Measured values are used exactly as provided; nothing is presented as measured unless it appears in the source data.
- Projections for the 18-streamer target rely on **labeled assumptions [A1]–[A8]**; none are disguised as measured usage.
- One internal inconsistency in the measured render data is flagged in §1.6. It widens the safety margin needed but does not change the bottleneck conclusion.

---

## Labeled assumptions

| ID | Assumption | Basis |
|---|---|---|
| [A1] | Target load: 18 streamers × 3 h/day = 54 stream-hours/day; worst case 18 concurrent captures. | Target spec (owner). |
| [A2] | ~90 clips/day at target (planning range 80–100). | Measured 130 clips / 3 days ≈ 43/day at 9 streamers & peak 22.9 h/day → 43 × (54/22.9) ≈ 101/day. Segment method: 54 h × 12 segments/h × 0.95 candidates × 13% ≈ 80/day. Central estimate 90/day. |
| [A3] | Render = 104 s/job (stated). Aggregate 138,657 s / 130 clips implies either ~1,333 render jobs (retries/variants) or ~1,066 s/clip; either way renders are the bottleneck. | Measured. |
| [A4] | Finished clip = 44.5 MB, 79.7 s (measured avg). | Measured. |
| [A5] | Raw capture bitrate 0.8–1.5 GB/h per stream (central 1.1 GB/h ≈ 2.5 Mbps). | Anchored to repo comment ("5 TikTok + 5 Twitch ≈ 11 GB/h" across ~10 streams ≈ 1.1 GB/h/stream). Labeled assumption; not directly measured for TikTok-only. |
| [A6] | 16 kHz mono 16-bit WAV = 256 kbps = 32 KB/s for Deepgram upload. | Pipeline spec (measured). |
| [A7] | 24h clip expiry → steady-state R2 ≈ 1 day of output. Raw 4h TTL → worst-case on-disk raw ≈ 4h of concurrent captures. | Measured (config `RAW_SEGMENT_TTL_HOURS=4`). |
| [A8] | m7i-flex.large = 2 vCPU, 8 GiB RAM, 58 GB gp3, 39 GB free. | Measured. |

---

## 1. Capacity verdict — current box for 18 streamers at 3 h/day

### Verdict
**m7i-flex.large does NOT survive the target load.** It breaks first on disk space, then render throughput, then CPU/RAM. It survives only under reduced conditions (stated in §1.8).

### 1.1 Stream & clip volume at target

| Metric | Current (measured) | Target (18 × 3 h/day) |
|---|---|---|
| Streamers | 9 | 18 |
| Peak stream-hours/day | 22.9 h | 54 h (worst case) |
| Concurrent captures (cap) | 10 (config) / 3 (.env) | 18 possible |
| Segments/day (5-min TikTok) | ~1,070 measured over unknown window | 54 h × 12 ≈ 648/day |
| Candidates/day (0.95/segment) | — | ≈ 616/day |
| Clips/day (13% of candidates) | 43/day (130 in 3 d); Dec 7 = 41, Dec 6 = 88 | ≈ 80–100/day [A2] |
| Render jobs/day (1 variant) | ~9/day (130 clips / 14 d) | ≈ 90/day |
| Render jobs/day (4 variants/clipper) | — | ≈ 360/day |

### 1.2 CPU — capture, ffmpeg audio extraction, render, API, Postgres
- **Capture:** streamlink + ffmpeg per stream is I/O-bound but each capture process consumes CPU. At 18 concurrent captures, capture alone can consume a large fraction of the 2 vCPU.
- **Audio extraction:** 16 kHz mono WAV per segment is light CPU but runs for every segment (~648/day).
- **Render:** ffmpeg 1080×1920@30fps/4500k is CPU-intensive; on this box a render already saturates available cores for its ~104 s. One render at a time is enforced for bulk jobs.
- **API + Postgres 16 + Redis 7** share the same 2 vCPU.
- **Contention:** 18 capture ffmpeg processes plus a render oversubscribe 2 vCPU; render time stretches beyond 104 s, and the single render worker falls further behind → backlog compounds.

### 1.3 RAM
- 8 GiB total. Postgres (~1–2 GiB), Redis (~0.5 GiB), API + asyncio worker (~1 GiB), nginx + caddy + OS (~0.5–1 GiB) leave ~4–5 GiB.
- Eighteen ffmpeg capture processes (~100–150 MiB each ≈ 1.8–2.7 GiB) plus one render ffmpeg (~0.3–0.8 GiB) push the box to ~7–8 GiB with no headroom. OOM risk during spikes.

### 1.4 Disk I/O vs disk space (disk space is the first break point)
- **Disk I/O (throughput/IOPS):** 18 sequential segment writers at ~2.5 Mbps ≈ 5.6 MB/s aggregate write — well within gp3. Render does larger sequential reads/writes of 44.5 MB files; 90–360/day sequential is fine. **Disk I/O is not the first break.**
- **Disk SPACE:** raw captures have a 4h TTL (`RAW_SEGMENT_TTL_HOURS=4`). Worst case, 18 concurrent streams × 4 h × bitrate [A5]:
  - low 0.8 GB/h → 18 × 4 × 0.8 = **57.6 GB** on disk
  - central 1.1 GB/h → **79.2 GB**
  - high 1.5 GB/h → **108 GB**
  - Free disk today: 39 GB. Even the low case exceeds free space; the OS, Postgres data, scratch clips (5.5 GB today), and renders need room too.
- Measured raw scratch today is only 0.5 GB because processing keeps up at 9 streamers. At 18 concurrent, any processing lag accumulates a 4h raw backlog that fills the disk.

### 1.5 Network ingress & Deepgram upload bandwidth
- **Ingress to EC2:** 18 streams × ~2.5 Mbps ≈ **45 Mbps sustained**. EC2 can carry this, but sustained ingress plus egress leaves little headroom on a small instance with no load balancer.
- **Deepgram upload (off-box):** 54 h audio × 32 KB/s ≈ **6.2 GB/day egress** from EC2 to Deepgram. Bandwidth is trivial; cost is per-minute and off-box (not an EC2 capacity issue).
- **R2 upload of finished clips/variants:** ~4–16 GB/day to R2; off-box egress, modest.

### 1.6 Render throughput — the binding constraint (after disk)
- One render at a time, 104 s/job [A3]:
  - 1 variant: 90 jobs ≈ **2.6 h** of render compute/day — feasible on one worker, but shares 2 vCPU with captures.
  - 2 variants: 180 jobs ≈ **5.2 h/day** — no headroom; any capture contention stretches jobs → backlog.
  - 4 variants: 360 jobs ≈ **10.4 h/day** — exceeds practical single-worker capacity once CPU is shared with 18 captures; backlog grows unbounded.
- **Data-consistency note (measured):** 138,657 render s / 130 clips ≠ 104 s/job (130 × 104 = 13,520 s; 138,657 / 104 ≈ 1,333 jobs; 138,657 / 130 ≈ 1,066 s/clip). If the true per-clip render cost is closer to ~1,066 s, or there are ~1,333 render jobs (retries/variants), render load is ~10× the stated plan and the box fails even sooner. Either direction strengthens the bottleneck conclusion.
- Render is serialized ("one render at a time for bulk jobs") and there is **no separate render node** — so render cannot scale with capture.

### 1.7 Where the current design breaks first (ranked)
1. **Disk space:** raw capture 4h backlog at 18 concurrent streams exceeds 39 GB free (57–108 GB needed).
2. **Render throughput:** single serialized worker × 104 s on 2 vCPU cannot absorb per-clipper variants (2×/4×).
3. **CPU:** 2 vCPU oversubscribed by 18 capture ffmpeg + render + Postgres + API; render time stretches, backlog compounds.
4. **RAM:** 8 GiB with Postgres + Redis + API + 18 ffmpeg + render → OOM risk.
5. Network ingress / Deepgram bandwidth: fine, not a break point.

### 1.8 Conditions under which m7i-flex.large survives (or fails)
Survives only if **all** of: ≤9 streamers (current scale), single render variant per moment, raw TTL reduced to ≤1–2 h **or** capture concurrency capped well below 18, render off-box or strictly serialized at low volume, disk expanded, and RAM/CPU limits enforced.
Fails at target if: 18 concurrent captures with 4h raw TTL (disk), any multi-variant per-clipper rendering (render backlog), or full CPU sharing (contention/OOM).

---

## 2. Recommended instance and disk for 18 streamers

### 2.1 Recommendation (target: 18 streamers, 3 h/day, multi-variant renders)

| Resource | Recommendation | Reason |
|---|---|---|
| App/capture box | **m7i-flex.xlarge** (4 vCPU, 16 GiB RAM) | 2 vCPU is the CPU/RAM bottleneck; 4 vCPU + 16 GiB gives headroom for 18 ffmpeg captures, Postgres, Redis, API, and 2–3 concurrent renders. |
| Render | **Dedicated render worker(s), 2–3 parallel render processes** — either a second small box or a larger render node; one render at a time **per worker**. | Render must be parallelizable across workers; serializing within a worker avoids CPU thrashing. Do not run render on the same 2 vCPU as 18 captures. |
| Disk | **200–300 GB gp3** (boot + scratch) | Today 39 GB free is exhausted by raw backlog at target. 250 GB gives room for the raw 4h window, scratch clips, renders, Postgres, and logs with headroom. gp3 baseline 3,000 IOPS / up to 250 MB/s suffices for sequential segment + render I/O. |
| Object storage | Keep **R2** for clips + variants (free egress, cheap). | Already integrated via boto3 S3-compatible endpoint; egress free for downloads/publishing. |

### 2.2 Monthly cost estimate (on-demand list pricing — verify in AWS Pricing Calculator; config uses `EC2_USD_PER_HOUR=0.0832` for the current large)

| Item | Estimate | Notes |
|---|---|---|
| m7i-flex.xlarge (4 vCPU, 16 GiB) | ~$100–130/mo | Roughly 2× the current large. Verify. |
| Dedicated render worker (e.g. m7i-flex.large or c7i.large) | ~$60–90/mo | Separates render CPU from capture/API/Postgres. |
| gp3 storage 250 GB | ~$20–30/mo | $0.08/GB-month + provisioned IOPS only if needed. |
| R2 storage (clips + variants, ~4–16 GB steady state) | ~$0.10–0.25/mo | $0.015/GB-month; first 10 GB free; egress free. |
| Data transfer (EC2 egress to Deepgram/R2, viewer downloads) | variable | R2 egress free; EC2/S3 egress $0.09/GB beyond free tier. |
| **Subtotal (EC2 + disk + R2)** | **~$180–250/mo** | Excludes Deepgram (per-minute, off-box) and Groq. |

### 2.3 Next step beyond (30–50 streamers)
- Split into dedicated nodes: capture/app box, render node(s) (compute-optimized c7i, 4–8 parallel render workers), database (RDS PostgreSQL or a separate DB box), Redis (ElastiCache or separate), and a load balancer in front of the API.
- Object storage remains R2 (or S3 if viewer egress grows and CloudFront is added).
- Estimated $300–700/mo depending on render-node count; reassess at 30 streamers.

---

## 3. Storage architecture — R2 vs AWS S3 vs EBS

### 3.1 Retention math at target (18 streamers × 3 h/day; 24h clip expiry; raw 4h TTL)

| Stream tier | GB/day generated | Steady-state (24h TTL ≈ 1 day) | Notes |
|---|---|---|---|
| Finished clips (1/moment) | 90 × 44.5 MB ≈ **4 GB/day** | ~4 GB | Measured avg clip size [A4]. |
| Per-clipper variants, 2× renders | ≈ **8 GB/day** | ~8 GB | Two unique cuts per moment. |
| Per-clipper variants, 4× renders | ≈ **16 GB/day** | ~16 GB | Four unique cuts per moment. |
| Raw captures | 54 h × bitrate [A5] ≈ **43–81 GB/day generated** | worst-case on-disk ≈ 18 concurrent × 4 h × bitrate = **57–108 GB** | 4h TTL; steady-state only if processing keeps up; otherwise disk fills. |
| Thumbnails | ~10 KB × 90 ≈ **<1 MB/day** | <1 MB | Negligible. |

### 3.2 Comparison by data class

| Data class | R2 (paid tier) | AWS S3 Standard | EBS gp3 (on EC2) | Best choice |
|---|---|---|---|---|
| (a) Finished clips | $0.015/GB-mo; egress **free**; durable, off-box | $0.023/GB-mo; egress $0.09/GB (direct download) | $0.08/GB-mo; no egress charge but ties data to instance/AZ | **R2** — already integrated, free egress for downloads/publishing, cheap at ~4–16 GB |
| (b) Per-clipper variants | Same as (a); free egress | Same; egress cost on viewer/clipper download | Same; limited to instance disk | **R2** — variants multiply storage; free egress matters when clippers/downloaders fetch them |
| (c) Raw captures | Possible but pays storage for ephemeral data | Possible; egress on retrieval | Cheap fast scratch; 4h TTL purge | **EBS scratch** for capture + 4h purge; do not pay object storage for ephemeral raw. Need bigger disk at target. |
| (d) Thumbnails | R2 or EBS; negligible either way | S3 | EBS | **EBS or R2** — negligible volume; keep with clips in R2 for simplicity |

### 3.3 R2 tier watch-out
- Current R2 usage: **6.16 GB of 10 GB free**; soft alert at 8 GB → the alert **already triggers near current scale**.
- At target (4–16 GB steady state), R2 exceeds the 10 GB free tier → pay $0.015/GB over (~$0.09/mo for ~6 GB over; trivial cost), but the 8 GB soft alert will fire constantly unless raised. **Raise the alert threshold and budget for the paid tier.**

### 3.4 Egress implications for downloads and publishing
- **R2:** egress free → viewer downloads, clipper re-downloads, and publishing to social platforms incur no R2 egress. Best for clips and variants.
- **S3:** direct viewer downloads = $0.09/GB egress; at 4–16 GB/day that is ~$1.08–4.32/day ($32–130/mo) unless fronted by CloudFront. Only choose S3 if you need a feature R2 lacks.
- **EBS:** no object egress, but serving clips from EC2 consumes EC2 outbound data transfer (first 100 GB/mo free, then $0.09/GB) and ties availability to one AZ. Not suitable as the primary clip store at scale.

---

## 4. Concurrency and queue design

### 4.1 Design principle
Capture, transcribe, score, and render must be **independently bounded queues** so 18 simultaneous streams cannot starve rendering or the API. Render is the bottleneck; it must be isolated from capture.

### 4.2 Concrete limits (target, on the recommended 4 vCPU + render worker)

| Queue / resource | Concurrency limit | Rationale |
|---|---|---|
| Capture slots | **18 max**, throttle to **≤15** on a single 4 vCPU box; 18 OK if render is on a separate node | Leaves CPU for render/API/Postgres; matches MAX_CONCURRENT_STREAMS target with headroom. |
| Render workers | **2–3 parallel** on 4 vCPU (one render at a time per worker); **4–8** on a dedicated render node | 104 s/job; parallelism absorbs variants; per-worker serialization avoids CPU thrashing. |
| Render per clipper | **≤2 concurrent**, **≤10 queued** per clipper | Prevents one clipper flooding the render queue (multi-variant requirement). |
| Transcribe (Deepgram) | **4–8 concurrent**, rate-limited by provider | Off-box; bounded so API workers aren't blocked. |
| Score (Groq) | **4–8 concurrent**, rate-limited by provider | Off-box; bounded. |
| API requests | rate-limit per streamer + per clipper (e.g., 60 req/min) | Protects API from being starved by background workers. |
| Database connections | sized pool (e.g., 10–15) | Postgres on same box; avoid connection storms. |

### 4.3 Celery/RQ vs asyncio
- Current: single asyncio worker. Fine for capture orchestration; weak for render parallelism, retries, visibility, and per-clipper rate limiting.
- Recommendation: **adopt Celery (or RQ) backed by Redis (already on box)** for render, transcribe, and score queues; keep capture in asyncio or move all to Celery. Celery gives per-queue worker concurrency, retry/backoff, rate limits per clipper, queue-depth metrics, and dead-letter handling with minimal new dependency.
- Keep **one render at a time per worker** (do not parallelize ffmpeg within a job — it thrashes CPU). Scale by adding workers, not threads.

### 4.4 On-demand vs pre-rendered
- Requirement: each clipper wants a **unique cut** (different in/out points and headlines) → cannot pre-render one shared clip and reuse it.
- **Render on-demand per clipper**, with the per-clipper concurrency/queue caps above. Pre-rendering only makes sense for a single "house cut"; that does not satisfy the multi-clipper requirement. Optimize on-demand by reusing the extracted WAV + transcript across clippers (transcribe + score once per moment, render N times).

---

## 5. Multi-tenant and quota guardrails (18 streamers, 6+ clippers)

### 5.1 Per-streamer monitoring
Track and alert per streamer: capture hours/day, segments/day, clips/day, render seconds/day, storage GB (R2), error/stall rate, capture health (no new segment > `CAPTURE_STALL_MINUTES`). Alert when a streamer exceeds 80% of its daily budget or capture stalls.

### 5.2 Per-clipper quotas

| Quota | Example limit | Enforcement |
|---|---|---|
| Storage (variants) | 5 GB per clipper | Reject uploads beyond cap; 429 on API |
| Render jobs/day | 50 jobs/day (or render-seconds budget) | Worker defers beyond cap; API 429 |
| Concurrent renders | 2 | Queue concurrency limit |
| Queue depth | 10 jobs | Reject / deprioritize beyond depth |
| Clips/day | 100/day | API rate limit |

### 5.3 Upload caps
- Capture ingress per streamer (Mbps) to protect disk and network.
- Clips/day per streamer and per clipper, tied to subscription tier.

### 5.4 Database indexing needs
Support per-tenant/time-range queries without table scans:
- `clips(streamer_id, created_at DESC)`, `clips(clipper_id, created_at DESC)`, `clips(status, created_at)` — clip listing and quota rollups.
- `render_jobs(status, created_at, clipper_id)`, `render_jobs(clipper_id, created_at)` — queue depth and per-clipper render accounting.
- `segments(streamer_id, created_at)`, `segments(streamer_id, status)` — capture backlog and stall detection.
- `usage_records(streamer_id, created_at, metric)` and `usage_records(clipper_id, created_at, metric)` — cost/quota aggregation.
- Consider partial indexes for active/unprocessed rows to keep indexes small.

### 5.5 Avoiding starvation
- **Weighted fair queuing per clipper** in the render queue (round-robin across clippers, not global FIFO).
- Hard per-clipper queue depth and render caps; overflow is rejected/deferred, not allowed to block others.
- API rate limits separate from worker limits so one clipper cannot exhaust API concurrency.
- No preemption needed; caps + fair queue are sufficient.

---

## 6. Migration path — phases from single box to target

| Phase | What to do | When | Cost |
|---|---|---|---|
| **Phase 0 — Now** | Add monitoring: disk free %, RAM, CPU, render queue depth, per-streamer clip/render counts. Cap `MAX_CONCURRENT_STREAMS` at ≤10 (currently 3 in `.env`; raise carefully). Set disk alert above current usage (R2 8 GB soft alert already near trigger — raise threshold). Log render job counts to resolve the 138,657 s vs 104 s/job discrepancy. | Immediately | $0 (engineering time) |
| **Phase 1 — Next** | Upgrade box to **m7i-flex.xlarge (4 vCPU, 16 GiB)** + **250 GB gp3**. Introduce **Celery/RQ render workers (2–3)** with per-clipper caps. Move raw TTL to 2h and add disk backpressure (pause capture when scratch >85%). Per-streamer metrics + alerts. | Before 18 streamers | ~$130–160/mo (box + disk) |
| **Phase 2 — Later** | Split render to a **dedicated render node** (or larger instance) with 4–8 workers; separate Postgres box or RDS; separate Redis. EBS scratch for raw captures with 4h purge; R2 for clips + variants. Enforce per-clipper quotas. | At 18 streamers / multi-clipper | ~$250–400/mo |
| **Phase 3 — Beyond (30–50 streamers)** | Load balancer + multiple render nodes; managed DB/cache; auto-scaled capture; evaluate S3 + CloudFront if viewer egress grows. | 30–50 streamers | ~$500–900/mo |

Costs are on-demand list estimates; verify with AWS Pricing Calculator and your actual Reserved/Savings Plan rates.

---

## 7. Top five technical risks and mitigations

| # | Risk | Mitigation |
|---|---|---|
| 1 | **Render queue backlog** — single serialized worker × 104 s/job cannot absorb per-clipper variants (2×/4×); on 2 vCPU shared with captures, jobs stretch and backlog grows unbounded. | Parallel render workers (2–3+), one render at a time per worker, dedicated render CPU, per-clipper concurrency/queue caps, alert on queue depth. |
| 2 | **Disk exhaustion** — raw captures with 4h TTL at 18 concurrent streams need 57–108 GB on disk vs 39 GB free; any processing lag fills the disk and crashes capture/Postgres. | Larger disk (250 GB gp3), shorten raw TTL to 1–2 h, disk backpressure (pause capture at >85% scratch), monitor free GB and alert at 80%. |
| 3 | **CPU oversubscription** — 2 vCPU shared by 18 ffmpeg captures + render + Postgres + API → render time stretches, API latency spikes, contention cascade. | Dedicated render worker/cores, CPU limits per container, capture concurrency cap below core count, move API/Postgres off the render path. |
| 4 | **RAM exhaustion / OOM** — 8 GiB with Postgres + Redis + API + 18 ffmpeg + render leaves no headroom; spikes kill processes. | 16 GiB RAM, container memory limits, Postgres `shared_buffers` tuned, swap as last resort, monitor memory pressure. |
| 5 | **Noisy-neighbor clipper** — one clipper's multi-variant renders flood the queue and starve other clippers and the API. | Per-clipper render/storage quotas, weighted fair queue, per-clipper concurrency & depth caps, API rate limits, 429 on over-quota. |

---

## Bottom line

- **m7i-flex.large does not survive 18 streamers at 3 h/day with multiple per-clipper renders.** Disk space breaks first (raw 4h backlog at 18 concurrent streams exceeds 39 GB free), then render throughput (single serialized worker on 2 vCPU), then CPU/RAM.
- **Recommended:** m7i-flex.xlarge (4 vCPU, 16 GiB) + 250 GB gp3, parallel render workers with per-clipper caps, clips/variants on R2 (free egress), raw on EBS scratch with aggressive TTL, and Celery/RQ with Redis for bounded queues. This supports the 18-streamer target; 30–50 streamers requires dedicated render/DB nodes and a load balancer (~$300–700/mo).
- No code or infrastructure was changed in producing this report. All projected figures are labeled assumptions [A1]–[A8]; validate against AWS Pricing Calculator before spending.