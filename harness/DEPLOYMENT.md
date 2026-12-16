# Running the harness without subscriptions — device and migration plan

Goal: drop the Claude/ChatGPT subscription, run the harness on models you control, and not feel a
quality drop. Prices checked 2026-11-20 (India listings where they exist, else US list × landed
factor — and DRAM prices roughly **doubled during 2026**, so any pre-2026 figure you remember is
wrong).

---

## 1. Verdict first

**No device sold in India runs a frontier model. Not cheap, not expensive.** "Frontier" today is
roughly 400 B–1 T total parameters. At 4-bit that is 200–500 GB of weights, before the KV cache for
a long agent prompt. The largest consumer unified-memory box on sale tops out at 128 GB and holds a
120 B model at best — a good model, not a frontier one.

So the goal splits into two different problems, and only one of them is a hardware problem:

| Goal | Answer | Capex |
|---|---|---|
| Stop paying a subscription, keep quality | **Open-weight frontier-class models over API** (DeepSeek V4, Kimi K2.7, GLM-5.3, Qwen3.7) | **₹0** |
| Run fully local / offline | 128 GB unified-memory box, 30–120 B models | ₹3.5 L+ |
| Both at once | Hybrid: local cheap tier + API strong tier | ₹0–2.6 L |

**The device you are asking for does not exist, and you do not need it.** A coding agent on
DeepSeek V4 Flash costs about **$0.11 per large coding run** (≈ ₹10). Three hundred runs a month is
**₹3,000**. Local hardware cannot save money against that — see §3.

---

## 2. What the money actually buys in India (Nov 2026)

| Device | Memory | Runs comfortably | India price | Note |
|---|---|---|---|---|
| *Your current laptop* | 15 GB / GTX 1050 Ti 4 GB | 7–8 B at ~4–6 tok/s | ₹0 | Fine as a batch cheap-tier test, too slow for an interactive loop |
| Used tower, 2× RTX 3090 | 48 GB VRAM | 70 B-dense q4, **fast prefill** | ~₹2.0–2.4 L | Best decode-per-rupee for dense models; 936 GB/s; noisy, hot, no warranty, 48 GB is tight |
| GMKtec EVO-X2 / Bosgame M5 | 64 GB unified | gpt-oss-120B MoE, 30 B dense | **₹2.2–2.6 L** | Cheapest useful local box; ~₹2.5 L imported |
| Same, 128 GB | 128 GB unified | 120 B MoE + a second small model | **₹3.5–4.5 L** | $3,299–$4,699 abroad, median $3,799; ₹ landed adds ~28 % (duty + 18 % GST) |
| DGX Spark (ASUS Ascent GX10) | 128 GB unified | 120 B MoE, **3× faster prefill** | **₹5.8–6.5 L** | ₹5,83,509 on-order / ₹6,49,989 in-stock; CUDA, 2,444 tok/s prefill vs ~720 |
| Mac Studio M4 Max | 36 GB | 30 B dense | ₹2,79,900 | 128 GB config lands ~₹4.5–5 L; 546 GB/s is the fastest decode here |
| Mac Studio M3 Ultra | 96–512 GB | 70–120 B | ₹5,99,900 | Most memory per rupee at the high end, still not frontier |

### 2.1 Laptops — the most expensive way to buy memory

A laptop is the **worst value per rupee** for local inference: you pay for screen, keyboard and
battery, the memory is soldered and cannot be upgraded, and the chip throttles on battery. Same
128 GB of unified memory costs ~₹3.5–4.5 L in a mini PC and ~₹6.5 L in a laptop. Buy a laptop for
portability, never for tokens.

| Laptop (India, Nov 2026) | Memory | Runs well | Price | Verdict |
|---|---|---|---|---|
| Asus ProArt P16, RTX Spark N1X | **128 GB** unified | gpt-oss-120b, 120B MoE | **₹6,49,990** | Cheapest 128 GB laptop in India; CUDA-class; newest platform, so driver maturity is the risk |
| MacBook Pro M5 Max 128 GB | 128 GB, 614 GB/s | gpt-oss-120b at ~80 tok/s; 122B-A10B ~66 | ~₹6.5–7.5 L landed | The only laptop that holds 120B *and* is silent; 2× the mini-PC price |
| MacBook Pro M5 Max 64 GB | 64 GB, 614 GB/s | 35B-A3B at 150+ tok/s, 27B at Q8 | ~₹5.3 L | Best balance if portability is required |
| RTX 5090 laptop (Legion / ProArt / ROG) | 24 GB VRAM | ≤30B at Q4, fastest decode of the group | ₹4.8–7.0 L | CUDA ecosystem; **24 GB is a hard ceiling** — no 70B, no 120B |
| MacBook Pro M5 Pro 48 GB | 48 GB, 307 GB/s | 35B at Q8, full context | ~₹4.2 L | Quiet middle; half the bandwidth of Max |
| **Your Y520** (i5-7300HQ, GTX 1050 Ti 4 GB) | 15 GB | 7–8B at ~4–6 tok/s | ₹0 | Run `qwen3:8b` via Ollama to test the cheap tier; not an interactive loop |

Where a laptop genuinely wins: gpt-oss-120b at 80 tok/s on battery, silent, in a bag. If that is
not the requirement, the same money buys a 128 GB mini PC plus the API budget for years.

Two facts that decide between these boxes:

- **Only MoE models are usable.** gpt-oss-120B (5 B active) decodes at **56–59 tok/s** on a 128 GB
  box. A dense 70B on the *same* machine does **~5 tok/s**. A 12× gap for the same memory. Buy for
  MoE, never for dense.
- **Prefill matters more than decode for an agent harness.** Every step resends a long prompt.
  DGX Spark's 2,444 tok/s prefill against Strix Halo's 720 tok/s is the difference between a
  2-second step and a 7-second step — unless prefix caching absorbs it, which is why §4.11 of
  `harness/PLAN.md` makes cache discipline a hard requirement.

---

## 3. The arithmetic that decides this

"Cloud is cheap" is not a law, it is a function of **how many runs you do per month**. Payback is a
curve, not a verdict:

| Large runs/mo | API cost/mo (DeepSeek V4 Flash, ~$0.11/run) | ₹3.5 L local box pays back in |
|---|---|---|
| 100 | $11 · ₹1,000 | never (100 years) |
| 300 | $33 · ₹3,000 | ~9 years |
| 1,000 | $110 · ₹10,000 | ~32 months |
| ~1,800 | $200 · ₹18,000 | ~19 months — the crossover against a $200/mo plan |
| 5,000 | $550 · ₹50,000 | ~7 months |
| 10,000 | $1,100 · ₹1,00,000 | ~3.5 months |

So: **cloud is cheap at 100–1,000 runs a month, which is what one developer actually does. Local
hardware wins above roughly 2,000 runs a month** (+ ~₹350/mo electricity), which is a team, a CI
fleet, or a batch workload like "write tests for 400 files" — not one person. That is the whole
reason the ₹0 route is the primary plan and hardware is optional.

Three things that quietly change the bill, all worth knowing:

1. **Peak-hour pricing hits Indian working hours.** DeepSeek charges roughly **2× from 01:00–04:00
   and 06:00–10:00 UTC** — that is **06:30–09:30 and 11:30–15:30 IST**, i.e. most of a normal
   workday. Batching non-interactive runs overnight halves that share of the cost, and the harness
   can schedule it (`--queue off-peak`).
2. **Caching is the price, not the list rate.** Cached input on DeepSeek Flash is **$0.003–0.006 per
   million** against $0.15–0.30 uncached — a 25–50× difference. Without prefix discipline (§4.11)
   the cheap model stops being cheap; with it, most of a 40-step loop is nearly free.
3. **Open-weight prices are forgiving even when you are sloppy.** A wasteful 40-step loop resending
   60k context is ~2.4 M input tokens: about **$0.36** on DeepSeek Flash, and about **$36** on a
   frontier model at $15/M. So token discipline is what makes a *frontier* budget work; it is not
   what makes open models cheap. They are cheap already.

What cloud is genuinely bad at, and no price fixes: your repo leaves the machine, a provider outage
stalls a DAG mid-run, and latency varies 5× between hosts on the same task class.

---

## 4. Plan A — ₹0 capex, subscription gone this week

Route everything through OmniRoute (already configured at `localhost:20128`) with an
OpenAI-compatible provider. The table below is the **roster**, not a fixed assignment: the decision
layer in `harness/PLAN.md` §4.13 picks the model and host per work unit from these entries, filtered
by context, data class, budget and measured competence, then learns from gate results.

| Role | Model | In / Out per 1M | Why |
|---|---|---|---|
| `strong` — planning, hard edits | DeepSeek V4 Pro · Kimi K2.7 Code | $0.44–0.89 / $0.87–3.71 | near-frontier on coding; K2.7 is the better of the two on repo-scale edits |
| `cheap` — triage, routing, summaries, grep queries | DeepSeek V4 Flash | $0.08–0.30 / $0.17–1.20 | $0.11 per large run; cache hit input $0.003 |
| `judge` — conformance scoring | GLM-5.3 or Qwen3.7-Max | $1.25–1.40 / $4.00–4.40 | used rarely; keep it off the hot path |
| Free tier for harness dev | GLM-4.7-Flash | $0 | 10 calls/day cap — good enough to test the loop |

**Steps**

1. **Today:** put a DeepSeek key in OmniRoute, point `base_url` at it, run the M0 smoke task. Keep
   the frontier subscription alive for now — it is your control group.
2. **Days 2–5:** build the conformance scorecard (§4.12) and run it on DeepSeek Flash and K2.7.
   It is 20 probe tasks; it needs the harness to exist, which is why it lands after M1.
3. **Days 6–10:** run the same 10 real tasks (5 from your own repos) twice — open model through the
   harness, and the subscription through a plain chat. Score: gate pass rate, tokens, and whether
   you would have merged the diff.
4. **Cancel when the harness's gate pass rate matches the baseline, not before.** That is the only
   definition of "no quality issue" that is not vibes. Expect this to take 2–3 weeks of daily use,
   and expect the failures to be *visible* (a failing gate, a stuck loop) rather than silent.

**What changes in feel:** long single-shot "refactor this whole module while I watch" requests get
worse. Short, verifiable steps get cheaper and faster. The harness's job is to keep you in the
second mode.

---

## 5. Plan B — hybrid, ₹2.2–2.6 L, the design the harness was built for

Buy the **64 GB Strix Halo box (₹2.2–2.6 L)** — not 128 GB, not DGX Spark — and split by role:

```
cheap tier  → local gpt-oss-120B (MoE) or Qwen3-Coder-30B on llama.cpp / vLLM
              handles triage, routing, summaries, grep-query writing, test-log parsing
strong tier → DeepSeek V4 Pro / Kimi K2.7 over API
              handles planning and the actual code edits
```

Why this is the right split and not a compromise: §4.11 already routes mechanical, token-heavy work
to a cheap model. Those steps are 70–85 % of the *tokens* and almost 0 % of the *difficulty*. Moving
them local cuts the API bill by roughly that share while the strong tier keeps the quality. You get
offline capability for the boring work and never ship code written blind by a 30 B model.

Skip this tier if ₹2.5 L matters to you — Plan A is strictly cheaper and better on quality. Buy it
for offline work, prompt privacy, or to stop paying per summary token.

**Cheapest way to test before spending ₹2.5 L:** install Ollama on the current laptop, run
`qwen3:8b`, and point the harness cheap tier at `localhost:11434`. It will be slow (~4–6 tok/s) but
it answers the real question — is a small local model good enough at triage and summarisation? It
is. That experiment costs ₹0 and is worth doing in week one.

---

## 6. Plan C — full local, and when it is the wrong answer

Buy 128 GB (₹3.5–4.5 L) or DGX Spark (₹5.8–6.5 L) only if **all** of these are true: you work in a
repo you cannot send to any API, you need it offline, and ₹4 L is not a decision you have to justify.

Then: 120 B MoE at 4-bit, 32k context, `gpt-oss-120b` class, vLLM with prefix caching on. Quality is
roughly one tier below frontier on coding — visible on multi-file refactors, invisible on scoped
fixes, and the harness's gate converts the difference into a slower run rather than a worse commit.
Pick DGX Spark over Strix Halo only if you need CUDA; otherwise you are paying ~₹2 L for prefill
speed.

---

## 7. The device question, answered directly

- **Cheapest device that runs a *frontier* model in India: none exists.** Cheapest new thing that
  runs a genuinely strong open model: a 64 GB Strix Halo box at ~₹2.2–2.6 L.
- **Cheapest device that meets your actual goal (no subscription, no quality drop): the laptop you
  already own**, because the model runs on someone else's GPU and costs ₹10 a run.
- **Cheapest local box if you insist:** used 2× RTX 3090 tower, ~₹2.0–2.4 L — fastest dense decode
  per rupee, but 48 GB caps you at 70 B and the noise makes it a workshop machine, not a desk one.

---

## 8. Numbers that decide the next move

Record these monthly; they are what makes the subscription decision reversible:

| Metric | Target | Where |
|---|---|---|
| Gate pass rate (harness) vs manual baseline | ≥ baseline before cancelling | `runs/<id>/run.json` |
| Cost per delivered task | ≤ ₹50 on the open-model route | token ledger |
| Tokens/task vs naive loop | lower, measured not claimed | `test/baselines/` |
| Hours/mo saved or lost vs subscription | positive | count it honestly for 2 weeks |

If the gate pass rate stalls two tiers below baseline, the problem is the harness (context,
retrieval, persona routing) — not the model. Fix the harness before buying hardware; that ordering
is the entire point of `harness/PLAN.md`.

---

## 9. Buy list and model matrix

### 9.1 The three picks, with the honest catch on each

| Pick | India price | The catch |
|---|---|---|
| **GMKtec EVO-X2 128 GB / 1 TB** (Strix Halo) — *best overall for this harness* | ~₹4.0–4.5 L landed ($3,499 + duty + 18 % GST) | Weak prefill (~720 tok/s) and ROCm/Vulkan friction on `gfx1151`; buy from GMKtec direct and budget the duty |
| **Same box, 64 GB / 1 TB** — *budget pick* | ~₹2.5–2.8 L landed ($2,199) | 56 GB usable cannot hold a 120 B model with room for context — this is a 30–35 B machine, i.e. a strong `cheap` tier, not a frontier replacement |
| **Mac Studio M3 Ultra 96 GB** — *best quality per token if Apple is acceptable* | ₹5,99,900 (Apple India) | 819 GB/s holds a dense 70B at a usable rate and a 120B MoE comfortably; you pay ~₹1.5 L over the 128 GB Strix Halo for silence and polish |

Avoid: **DGX Spark / Ascent GX10** (₹5.8–6.5 L) unless you specifically need CUDA — you pay ~₹1.5–2 L
for prefill speed the prefix cache largely recovers. **RTX 5090 laptops** (₹4.8–7 L) because 24 GB
VRAM is a hard ceiling. **Mac Studio M4 Max 36 GB** (₹2,79,900) is fine hardware that caps you at 32 B.

Cheapest usable alternative: **used 2× RTX 3090 tower, ₹2.0–2.4 L** — 48 GB VRAM with fast prefill,
but noisy, hot, no warranty, and 48 GB still will not hold 120 B.

### 9.2 Checkout rules (these decide more than the spec sheet)

1. **Buy memory you cannot upgrade.** Every box in this class has soldered LPDDR5X. Pick the RAM for
your needs in three years, not today — the DRAM market roughly doubled during 2026 and may move again.
2. **Buy for MoE, never for dense.** Same machine: 120 B MoE (5 B active) decodes at ~56 tok/s, a
dense 70B at ~5 tok/s. A 12× gap for identical memory. A dense-model benchmark is not evidence
about your workload.
3. **Prefill beats decode for an agent loop.** Each step resends a long prompt. Prefer the box with
better prompt processing *if* you cannot keep a warm prefix cache; otherwise the cheap box is fine.
4. **Check the power and the noise before the flops.** A 128 GB box pulling ~140 W is a desk machine;
a 2× 3090 tower is a workshop machine.
5. **Verify the India landed price**, do not convert the dollar list: add ~28 % (duty + 18 % GST) and
confirm the seller is willing to invoice with GST so the 18 % is recoverable if you have a business.

### 9.3 What actually runs on each tier

Sizing rule: **~0.6 GB per billion parameters at Q4**, plus KV cache for the context you intend to use.
Reserve ~8 GB for the OS.

| Model | Type | Q4 size | 64 GB box | 128 GB box | Use in the harness |
|---|---|---|---|---|---|
| **gpt-oss-120b** | 120 B MoE, 5 B active | ~59–65 GB | ✗ | ✓ ~56 tok/s | `strong` tier when offline |
| **Qwen3.5-122B-A10B** | 122 B MoE | ~72–80 GB | ✗ | ✓ ~66 tok/s @4K, ~55 @32K | strongest local option; 262K context, vision |
| **Qwen3-Coder-30B** | 30 B MoE, 3 B active | ~18 GB | ✓ ~40–60 tok/s | ✓ | `cheap` tier + code edits; 256K context |
| **Qwen3.6-35B-A3B** | 35 B MoE | ~20 GB | ✓ ~40–53 tok/s | ✓ | best all-round small model; the 64 GB default |
| **Qwen3.8-27B** | 27 B dense | ~17 GB | ✓ ~36 tok/s | ✓ | dense fallback; slower per token than the MoEs |
| **GLM-4.6-Air / GLM-5-Flash** | ~100 B MoE | ~60 GB | ✗ | ✓ | second opinion for the `judge` role |
| Dense 70B (Llama/Qwen class) | dense | ~40 GB | ✗ | ✓ but **~5–13 tok/s** | avoid; a MoE one-third the size beats it locally |
| `bge-m3`, `Qwen3-Embedding-0.6B` | embed / rerank | <2 GB | ✓ | ✓ | retrieval inside `context.py`; never send it to an API |
| DeepSeek V4 / Kimi K2.7 / GLM-5.3 | 400 B–1 T | 200–400 GB+ | ✗ | ✗ | **API only.** No consumer device holds these |

### 9.4 The configuration this plan actually assumes

```
local  (cheap tier)  Qwen3-Coder-30B or Qwen3.6-35B-A3B   → triage, routing, summaries, grep queries
local  (embeddings)  bge-m3                              → retrieval, 0 tokens, 0 ₹
cloud  (strong tier) DeepSeek V4 Pro / Kimi K2.7 Code    → planning and code edits
local  (offline)     gpt-oss-120b, 128 GB box only       → when data class forbids egress
```

On the 64 GB box, drop the offline row — and that is the honest reason to buy 128 GB: not speed,
but the ability to finish a job with the network unplugged.

### 9.5 The ₹2 lakh build

New unified-memory hardware starts at ₹2.5 L, so at ₹2 L you are buying **discrete VRAM on the used
market**. That is not a compromise; a 3090 has 936 GB/s and CUDA, which is better raw agent-loop
hardware than any ₹2 L new machine.

Used RTX 3090 prices in India, checked Nov 2026: retail refurbishers list ₹62,000–₹1,05,000, OLX
asks ₹1,10,000–₹1,45,000 (asking ≠ sold), global eBay median ≈ $1,275. **Budget ₹75,000–₹90,000 for
a card that is not a mining pull**, and prefer a seller offering a 30-day replacement window.

| Build | Cost | Runs | Power draw | Catch |
|---|---|---|---|---|
| **Single 3090 + used Ryzen 5600 / B550 / 32 GB DDR4 / 850 W** | **≈ ₹1.25–1.45 L** | 30–35 B at 40–50 tok/s, 27 B at Q5, 32k ctx | ~400 W → ~₹800/mo | 24 GB ceiling: no 70B |
| **2× 3090, same platform + 1000–1200 W** | **≈ ₹1.9–2.1 L** | 70B dense Q4 at 15–20 tok/s (tensor parallel) | ~700 W → ~₹1,450/mo | Loud, hot, 48 GB still misses 120B |
| **Used Mac Studio M1 Max 64 GB** | **₹2.0–2.2 L** (OLX Mumbai, 2 TB) | 35B-A3B at ~55 tok/s, 70B at ~10 tok/s | ~80 W → ~₹165/mo | Silent and cheap to run, but no CUDA and 400 GB/s (~⅔ a 3090 rig's aggregate bandwidth) |
| 64 GB Strix Halo, new | ₹2.5–2.8 L | 30–35 B at 40–53 tok/s | ~140 W | Over budget; 3-year warranty is what you'd be paying extra for |

**Recommendation at ₹2 L: the single-3090 build at ~₹1.3 L, and keep the other ₹70,000.**

The reasoning is the same one that runs through this whole document: the harness's `strong` tier stays
on the API, because a local 70B is still weaker than DeepSeek V4 Pro at ~₹10 a run. The local box
exists to absorb the *cheap* tier — triage, routing, summaries, grep queries, embeddings — and for
that, 24 GB of fast VRAM running a 30 B MoE is the right amount of machine. Spending the second
₹70,000 on a 70B-class local model buys quality you already have over the network and electricity
you pay for monthly.

Choose 2× 3090 only if you have a concrete `no-egress` requirement, and pick the Mac Studio only if
the machine sits in the room you work in — 80 W and no fan noise is worth real money, and it is the
one build here that holds 64 GB of unified memory inside the budget.

**Before you pay:** test the card with FurMark and a real LLM load inside the return window; check
it is not a blower server pull (unbearable at desk distance); confirm the PSU has the right number of
8-pin connectors (a 3090 wants 2, and 2×3090 wants 4); and price a 16 A socket, because 700 W on a
normal 5 A Indian circuit with other loads is asking for a tripped breaker.

### 9.6 Gaming laptops on Linux — why ₹2 L does not buy one that works

The blocker is VRAM, and the Indian price ladder is steep:

| Laptop GPU | VRAM | Cheapest India price | Largest model that fits |
|---|---|---|---|
| RTX 5070 | **8 GB** | ₹1,80,990 | 7–8B at Q4. Nothing more |
| RTX 5070 Ti | 12 GB | ₹2,69,999 | 14B at Q5; 20B at Q3 |
| RTX 5080 | 16 GB | ₹2,77,900 (HP Omen Max 16) | 22–24B at Q4; 30B is too tight |
| RTX 5090 | 24 GB | ₹4,89,490 | 30–32B at Q4 comfortably |

So **at ₹2 L you are buying 8 GB of VRAM** — a 7–8 B model, which is weaker than the API it is meant
to replace and slower than the same money spent on a used 3090 (24 GB, ₹1.3 L). A gaming laptop at
this budget is a fine *development* machine and a poor *inference* machine. It also throttles: expect
60–70 % of desktop throughput after ten minutes of sustained load, which is exactly the duty cycle of
an agent loop.

**Linux is no longer the hard part.** NVIDIA's open kernel modules became the default at R560 and are
mandatory on Blackwell, so every RTX 50 laptop runs them (`sudo ubuntu-drivers install`, or
`nvidia-driver-595-open`). What still matters is **who controls the GPU from Linux**:

| Brand | MUX / fan / charge control on Linux | Verdict |
|---|---|---|
| **ASUS ROG / TUF** | `asusctl` + `supergfxctl`, mainline `asus-armoury` driver | **Best supported.** Flip MUX, set fan curves, cap charge, all from Linux |
| **HP Omen** | Works; a published known-good Ubuntu 26.04 + `nvidia-driver-595-open` build exists for the Omen Max 16 | Good, and the most documented path at this price |
| **Lenovo Legion** | `LenovoLegionLinux` is out-of-tree and still validating Gen 10; MUX may need Windows or firmware first | Usable, more fiddling |
| **Acer / MSI** | Vendor utilities are Windows-only; expect to set the MUX once and live with it | Weakest |

Two concrete traps on current hardware: RTX 50 laptops are Blackwell, so there is no proprietary
driver fallback if the open module misbehaves — an open NVIDIA bug has 5080 Max-Q machines dropping
off the PCIe bus in hybrid mode; and prefer Intel Wi-Fi over MediaTek, which has the worst Linux
history of the common options.

**What to actually do with ₹2 L:** buy the single-3090 desktop from §9.5 for ~₹1.3 L and use the
Y520 you already own as a thin client over SSH. That is 24 GB instead of 8 GB, no throttling, and
₹70,000 left over. Buy the laptop only if portability is a hard requirement — then budget
₹2.8–3 L for a 16 GB RTX 5080 machine (ASUS for the best Linux control) and accept that it caps at
about a 24 B model.

### 9.7 The M6 MacBook Pro (shipping 6 Nov 2026)

The 14-inch M6 MacBook Pro is on sale now, announced 27 Oct 2026 and in stores 6 Nov. It is a
2 nm part: 12-core CPU (2 super + 4 performance + 6 efficiency), 12-core GPU, dual 16-core Neural
Engine, Wi-Fi 7, 24-hour battery.

**The number that matters for a harness is 170 GB/s.** That is the memory bandwidth ceiling, and it is
the whole story:

| Config | Bandwidth | India price |
|---|---|---|
| 16 GB / 1 TB | 153 GB/s | ₹2,39,900 (education ₹2,27,900) |
| 24 GB / 1 TB | 170 GB/s | ₹2,63,900 |
| 32 GB / 1 TB — **the maximum** | 170 GB/s | ₹2,87,900 |

There is no M6 Pro or M6 Max yet. Pro and Max remain on M5, where an M5 Max carries 460 GB/s —
**2.7× the M6** — at ₹3,99,900 for the 14-inch.

Bandwidth per rupee, at the numbers we have already established:

| Option | Bandwidth | Cost | GB/s per ₹1,000 |
|---|---|---|---|
| 2× used 3090 | 1,872 GB/s (aggregate) | ₹2.0 L | 9.4 |
| 1× used 3090 | 936 GB/s | ₹1.3 L | **7.2** |
| Used Mac Studio M1 Max 64 GB | 400 GB/s | ₹2.15 L | 1.9 |
| **M6 MacBook Pro 32 GB** | **170 GB/s** | **₹2.88 L** | **0.6** |

What 32 GB at 170 GB/s actually runs, since decode speed tracks bandwidth ÷ model size:

| Model | Tokens/s (rough) | Fits in 32 GB? |
|---|---|---|
| 8B at Q5 | 35–45 | ✓ easy |
| 14B at Q4 | ~20 | ✓ |
| 24–27B at Q4 | 11–13 | ✓ |
| 30–32B at Q4 | 9–11 | ✓ tight with context |
| 35B-A3B MoE at Q4 | 40–55 | ✓ — the good case |
| 70B / gpt-oss-120b | — | ✗ never, 32 GB is the cap |

**Verdict: buy it as your dev machine, not as your inference box.** It is the best *computer* in this
document — silent, cool, 24 hours of battery, fastest single-core for running the harness itself — and
the weakest *inference* buy. It is also already over the ₹2 L ceiling at the base spec, and 16 GB is
the wrong config for anything local (macOS and a toolchain eat a third of it before a model loads).

The one genuinely attractive case is a 35B-A3B MoE, where only 3 B parameters are active per token:
40–55 tok/s on 170 GB/s is enough for triage and summaries, and it is a real cheap tier. If that is
what you want, buy 32 GB, not 24 GB — the ₹24,000 is the difference between comfortable context and
constant pressure. If you want the thing to run a 70B at a usable speed, stop looking at the M6 and
look at an M5 Max (460 GB/s) or the 3090 desktop.

One trap: Apple markets the dual 16-core Neural Engine as the AI story (1.9× M5). It does not run
LLMs in any mainstream local runtime. The engine that matters is the GPU through MLX.

### 9.8 Video generation (Wan) — the one case that justifies the second card

Open weights stop at **Wan 2.2** (28 Jul 2025, Apache 2.0). Wan 2.5, 2.6, 2.7 and 3.0 all shipped
hosted-only on Alibaba Cloud Model Studio with no weights published. Wan 3.0 (public beta Aug 2026)
does 30 s, 1080p, native audio — and cannot be run locally at any budget.

| Tier | Model | VRAM | Notes |
|---|---|---|---|
| Consumer | Wan 2.2 TI2V-5B | 8 GB with ComfyUI offloading, comfortable at 24 GB | Apache 2.0, silent video |
| Quality | Wan 2.2 A14B (T2V / I2V / S2V) | 24 GB FP8 **at 640×640 only**, 23.9 GB peak | official README wants 80 GB single-GPU |
| Quality, useful | A14B at 720p | **48 GB** in FP8 | 80 GB unquantized |
| Frontier | Wan 2.5 / 2.6 / 2.7 / 3.0 | — | hosted API only |

Measured on a single RTX 3090: 81 frames at 1280×720, FP8, 30 steps = **7 min 10 s** (RTX 4090:
4 min 20 s). Ampere has no FP8 tensor cores, so the FP8 weights save memory but dequantize to BF16 at
compute time — hence the 1.65× wall-clock penalty. The 4-step Lightning LoRA cuts a 640×640 clip from
~16 min to ~110 s at some quality cost.

**This revises §9.5.** The argument there for buying one 3090 and keeping ₹70,000 holds for LLM work,
where the strong tier is remote. It does not hold for video, where 24 GB is the floor rather than a
target: the 14B fits at 640×640 with the memory gauge at 97% and one OOM at the final VAE decode kills
a seven-minute render — a documented failure on 24 GB cards. If local video is on the roadmap, the
2×3090 build (~₹2 L, 48 GB) is the correct buy and 720p FP8 becomes comfortable.

Laptop answer (§9.6) is unchanged and now worse: 8 GB runs the 5B with offloading and nothing else.
Mac answer (§9.7) is possible but slow — 32 GB runs TI2V-5B through `mlx-video`, 64 GB+ runs A14B.

Storage: the ComfyUI repack for 2.2 is ~47 GB of models. Budget a dedicated 1 TB NVMe, not the OS disk.

### 9.9 ASUS ProArt P16 / RTX Spark N1X — excellent hardware, unsupported OS

Launched in India 3 Nov 2026. 20-core NVIDIA Grace CPU + 6144-core Blackwell RTX GPU, CUDA
capability 12.1, up to 128 GB unified memory on a 256-bit interface, 16" 4K 120 Hz OLED touch,
1.29 cm, 1.77 kg, 99.9 Wh, two M.2 PCIe 5.0 slots.

| Config | India price |
|---|---|
| ProArt P14, 24 GB | ₹3,29,990 |
| **ProArt P16, 64 GB** | **₹4,99,990** |
| **ProArt P16, 128 GB** | **₹6,49,990** (some listings ₹6,29,990) |
| ProArt P16, 48 GB | announced, unpriced |

That is the cheapest 128 GB unified-memory **laptop** sold in India, and against a DGX Spark
($6,950, ~₹7.8 L landed) it is good value. Two problems follow.

**1. NVIDIA does not publish the bandwidth.** Its RTX Spark porting guide (v0.1.0) states 300 GB/s;
the DGX Spark with the same 6144-core GPU and 20-core CPU is 273 GB/s. Treat ~300 GB/s as the
figure. Measured on a 32 GB P14 with `llama-bench`: **Qwen3.8-27B dense at 14.5 tok/s**, **Qwen3.6-35B-A3B
MoE at ~61 tok/s**. A 3090 does the 27B at roughly 3× that. So 128 GB is capacity, not speed — it
genuinely holds a 120B-class MoE, and the MoE keeps throughput tolerable because only ~3 B
parameters move per token.

**2. The supported OS is Windows 11 on Arm, not Linux.** NVIDIA lists native N1X Linux as **deferred**
and says not to claim N1X as supported. The public open kernel modules know GB10 but contain **no N1X
device IDs** (the Windows porting guide gives `10de:2e03`, which is absent from the Linux list). Native
Linux exists only as community bring-up: Omarchy's aarch64 edge channel with a patched 7.2.8 kernel and
`nvidia-open` 615.78.08, validated on **one ProArt P14 and one XPS 16**. Arch Linux ARM does boot on the
P16 and CUDA sees 116 GiB of the 128 GB (Windows sees 109.7 GiB) — but the ACPI overrides are pinned to
firmware `H7607BA.300`, and the port's own limits page says **do not update the BIOS after installing**.
Firmware also reserves ~62.5 GiB for the GPU by default until patched down. EC, USB4, audio, pin-control
and power patches are not upstream.

**Verdict: not the machine for this harness.** The project in `PLAN.md` is a Linux tool that must be
reproducible; a one-maintainer port pinned to a single BIOS revision on one validated chassis is the
opposite of that, and the escape hatch is Windows on Arm, where `cudaMallocManaged` is discouraged and
the usable model budget is smaller than the badge suggests.

If 128 GB of unified memory is the actual goal, the machine that *does* have supported Linux is the
global Strix Halo box (GMKtec EVO-X2 128 GB, ₹4.0–4.5 L landed, ~256 GB/s, ROCm) or a DGX Spark at
a much worse price. If cheap, fast, supported Linux inference is the goal, 2× 3090 at ₹2 L still wins
on everything except model capacity — 48 GB at an aggregate 1,872 GB/s, on a stack with fifteen years
of driver support.
