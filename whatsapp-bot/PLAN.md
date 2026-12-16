# WhatsApp Voice Bot — Indic Voices, Distillation Plan

An official WhatsApp bot that answers in any of India's 22 scheduled languages with a voice
that sounds like a person talking — no dead air, no robotic pauses, no hangs — and optionally a
talking-head video clip.

This document is the plan. No training has been started yet.

---

## 1. What "done" means

| Requirement | Target | Measured how |
|---|---|---|
| Language coverage | 22 scheduled languages + English code-mixing ("Blue Whale" inside a Hindi sentence) | language list in the eval set, one sentence per language |
| Sounds human | MOS ≥ 4.0 (5-point) on blind listening, and Human Fooling Rate ≥ 20 % on a 50-clip test | listener panel, plus a round-trip CER |
| No hanging | first audio byte ≤ 1.5 s after the LLM reply is ready; whole reply ≤ 4 s for a two-sentence answer | server timing logs |
| WhatsApp-native | voice note (OGG/Opus, mono, 16 kHz) and video message both accepted by WhatsApp | real handset test |
| Cost | ₹0 model spend per message once the student is served locally | gateway logs |

Non-goals for phase 1: real-time phone calls, voice cloning of users, on-device inference.

---

## 2. The constraint that shapes everything

```
Lenovo Y520-15IKBN
  CPU   Intel i5-7300HQ, 4 cores / 4 threads, 2.5 GHz
  RAM   15 GB (8.8 GB free)
  GPU   GTX 1050 Ti, 4 GB VRAM, Pascal (sm_61) — fp32 only in practice, fp16 is 1/64 rate
  Disk  75 GB free
  Env   torch / transformers NOT installed yet; ffmpeg present
```

Pascal + 4 GB is the hard boundary:

- **Can train**: ≤100 M parameter models with batch 1–2 and gradient checkpointing (VITS,
  FastPitch, HiFi-GAN, Whisper-tiny/base LoRA, Wav2Lip).
- **Can run inference**: 0.3–0.4 B parameter TTS in fp32 (IndicF5 is 351 M ≈ 1.3 GB),
  Whisper-small in int8, a Wav2Lip/MuseTalk avatar at 256 px.
- **Cannot train**: anything with billions of parameters. Indic-Speak (3.36 B) and
  Indic Parler-TTS (0.94 B) are teachers, never students.

So the shape of the project is fixed: **teachers generate data on a rented/free cloud GPU,
students train and serve on this laptop.**

---

## 3. Model selection — one pick

| Candidate | Params | Fits 4 GB inference | Fits 4 GB training | Languages | Licence |
|---|---|---|---|---|---|
| **IndicF5** (`ai4bharat/IndicF5`) | 351 M | ✅ 1.3 GB fp32, CPU too | fine-tune with LoRA only | 11 | MIT |
| Indic-Speak (`bodhan-ai/indic-speak`) | 3.36 B | 4-bit ≈ 2 GB, slow | ❌ | 22 | custom, gated, share-alike |
| Indic Parler-TTS | 0.94 B | 4-bit, tight | ❌ | 20 | Apache 2.0 |
| Indic-TTS (FastPitch + HiFi-GAN per language) | ~60 M/lang | ✅ | ✅ | 13 | open |

**Pick for phase 1: IndicF5.** It is the only open model that is both natural and small enough
to run on this machine today (MIT, 1.3 GB, no GPU required), it covers Hindi, Bengali, Gujarati,
Marathi, Kannada, Malayalam, Odia, Punjabi, Tamil, Telugu, Assamese — and it needs a reference
clip, which gives us the "sounds like this person" control the bot needs.

**Long-term student: a distilled 60–90 M streaming model per language** (VITS2 or FastPitch +
HiFi-GAN), because that is what removes hangs: F5-style flow matching costs seconds per sentence,
while a trained VITS renders 10 s of audio in ~100–300 ms on CPU.

The 22-language gap (Kashmiri, Sindhi, Santali, Manipuri, Bodo, Konkani, Dogri, Maithili,
Nepali, Sanskrit, Urdu) is closed in phase 3 by adding those languages to the corpus and training
per-language students; the same teacher recipe applies, no architecture change.

---

## 4. Distillation design

Two teachers, two students. Speech-in and speech-out are separate problems.

```mermaid
flowchart TB
    subgraph teacher["Teacher side — cloud GPU or API, never this laptop"]
        corpus["Text corpus<br/>IndicCorp / Wikipedia sentences<br/>+ WhatsApp-style mixed script"]
        ttsT["IndicF5 + Indic Parler-TTS<br/>(22-language coverage)"]
        asrT["whisper-large-v3<br/>(already reachable via OmniRoute)"]
        gold["Human recordings<br/>Rasa · IndicTTS · LIMMITS · IndicVoices-R"]
    end

    subgraph data["Distillation corpus — 1–3 GB on disk"]
        triplets["TTS pairs: text → 80-bin mel → durations → speaker id"]
        labelled["ASR pairs: audio → transcript"]
    end

    subgraph student["Student side — trains and serves on the 1050 Ti"]
        ttsS["Small TTS student<br/>VITS2 / FastPitch + HiFi-GAN<br/>60–90 M per language"]
        asrS["faster-whisper small<br/>int8, LoRA-tuned on Indic"]
    end

    corpus --> ttsT --> triplets
    gold --> triplets
    gold --> labelled
    asrT --> labelled
    triplets --> ttsS
    labelled --> asrS
```

**TTS distillation** is mel-domain, not logit-domain (the tokenizers differ):

1. Teacher synthesises every sentence; we keep `(text, mel, duration, speaker)`.
2. Student is trained with L1 mel loss + duration loss against the teacher's alignment, plus a
   small GAN discriminator (HiFi-GAN) for realism.
3. Quantised to ONNX int8 for serving; one model per language keeps voices stable and files small.

**ASR distillation** is sequence-level: the teacher transcribes unlabeled audio (WhatsApp voice
notes, IndicVoices), and `faster-whisper small` is LoRA-tuned on those pairs. Whisper's Indic
coverage is already decent, so this is a 2-day job, not the main effort.

**Why this kills "hanging":** the student has no diffusion/flow loop — one forward pass per
sentence, no iteration, no sampling schedule. Sentence-level chunking (split on `।`, `?`, `.`)
plus streaming upload makes the first chunk leave the server in ~250 ms.

---

## 5. Serving architecture

```mermaid
sequenceDiagram
    autonumber
    participant u as User (WhatsApp)
    participant wa as WhatsApp Cloud API
    participant svc as Bot service (FastAPI)
    participant asr as ASR student
    participant llm as OmniRoute
    participant tts as TTS student
    participant mq as Media upload

    u->>wa: voice note / text (any Indic language)
    wa->>svc: webhook (media id, sender, lang hint)
    svc->>wa: 200 OK within 100 ms
    svc->>wa: download media
    alt voice note
        svc->>asr: transcribe (int8, ~0.3 s)
        asr-->>svc: text + detected language
    end
    svc->>llm: reply in the user's language, short sentences
    llm-->>svc: text
    svc->>tts: synthesise sentence 1
    tts-->>svc: wav 16 kHz
    svc->>svc: ffmpeg → opus, concat chunks
    svc->>mq: upload media
    svc->>wa: send voice note (or video message)
    wa->>u: voice note
```

Rules that remove perceived lag:

- Acknowledge the webhook immediately; do the work in a worker, send once when audio is complete.
  WhatsApp cannot stream a partial voice note, so the win is *short replies* (≤ 2 sentences) and a
  pre-warmed model, not chunked upload.
- Pre-warm both models at boot; keep the TTS student in memory (~150 MB per language, idle-reload
  after 10 min to stay inside RAM).
- Cache the 200 most common replies as pre-rendered audio (greetings, "ek minute", business hours).
- Never wait for the LLM to finish before synthesising sentence 1: start TTS on the first
  sentence boundary.

---

## 6. Video (talking head) — phase 4, deliberately last

"Looks like a person speaking" needs lip-sync, and on 4 GB that means a small, non-diffusive
model. Plan: **Wav2Lip (or MuseTalk at 256 px) on one fixed presenter portrait** — one Indian
presenter, neutral background, 15 s clips — not a generative avatar per reply.

| Approach | VRAM | Render speed | Naturalness | Verdict |
|---|---|---|---|---|
| Wav2Lip 96 px | <2 GB | ~5–10 s per 10 s clip | dated, blurry mouth | fallback |
| MuseTalk 256 px | ~4 GB (tight) | ~15–25 s per 10 s clip | good | **pick** |
| LivePortrait | 4–6 GB | slower | excellent, needs a driving video | later |
| Hosted (HeyGen etc.) | 0 | seconds | best | paid fallback |

Delivery: voice note first, then an opt-in "video reply" command that renders once and can be
re-sent. Rendering is async; the user gets the voice note immediately, the clip follows.

---

## 7. Data plan

| Source | Role | Size | Notes |
|---|---|---|---|
| IndicF5 / Indic Parler-TTS generation | student training mels | 20 h per language ≈ 25 k sentences | gated download, accept terms once |
| Rasa, IndicTTS, LIMMITS, IndicVoices-R | real speech, better prosody | 10–20 h per language | already used by the teachers, licences allow research/derived use; check each |
| User's own WhatsApp voice notes (with consent) | domain adaptation for the actual users | grows over time | opt-in only, strip metadata, 90-day retention |
| IndicCorp / Wikipedia | sentence text to synthesise | unlimited | normalise numbers, keep English words in Latin script |

Storage estimate: 20 h opus per language ≈ 250 MB; 22 languages ≈ 5.5 GB of audio plus ~2 GB of
mels. Fits in the 75 GB free.

---

## 8. Phases, gates and time

Phases 3–6 (training students) are **conditional** — see §13 before starting any of them.

| Phase | Work | Compute | Gate to pass before moving on |
|---|---|---|---|
| 0. Harness (2 days) | venv, torch 2.5.1+cu121, ffmpeg pipeline, eval scripts (CER, UTMOS proxy, first-audio latency), WhatsApp sandbox number | laptop | a Hindi sentence goes text → wav → WhatsApp voice note |
| 1. Baseline voice (3 days) | run IndicF5 for 11 languages, measure RTF and listening quality, tune reference clips, sentence chunking | laptop GPU | RTF < 1.5, first audio < 1.5 s, MOS spot-check ≥ 4 |
| 2. Teacher corpus (1 week, background) | generate 20 h/language mels for Hindi, Tamil, Telugu, Bengali, Marathi | rented/Colab T4 (~40 GPU-h) | corpus checksum + 100-clip spot listen per language |
| 3. Student v1 (1 week) | train VITS2 per language, ONNX int8, A/B against teacher | laptop | CER within 5 % of teacher, RTF < 0.2, MOS ≥ 3.8 |
| 4. Remaining 17 languages | repeat 2–3, add low-resource handling (transfer from a related language) | laptop + cloud | coverage table 22/22 |
| 5. Video | MuseTalk on one portrait, async render, WhatsApp video message | laptop | 15 s clip renders in < 30 s, lip-sync passes eyeball check |
| 6. ASR fine-tune | LoRA on whisper-small with teacher labels | laptop | WER improvement ≥ 15 % relative on Indic eval set |

```mermaid
gantt
    title Phase plan (part-time, one engineer + this laptop + a free cloud GPU)
    dateFormat  YYYY-MM-DD
    axisFormat  %d %b
    section Foundation
    Harness, torch, eval scripts      :p0, 2026-11-16, 2d
    WhatsApp sandbox + voice note     :p1, 2026-11-17, 2d
    section Voice
    IndicF5 baseline, 11 languages    :p2, after p1, 3d
    Teacher corpus, top 5 languages   :p3, after p2, 7d
    Student v1 (Hindi) + A/B          :p4, after p3, 7d
    Remaining 17 languages            :p5, after p4, 21d
    section Later
    ASR LoRA fine-tune                :p6, after p5, 5d
    Talking-head video (MuseTalk)     :p7, after p6, 10d
```

Total: roughly 6–8 weeks of part-time work, dominated by corpus generation, not by training.

---

## 9. Latency budget (targets)

| Stage | Budget | Lever |
|---|---|---|
| Webhook ack | 0.1 s | return 200 before processing |
| Media download | 0.4 s | cache by media id |
| ASR (voice note in) | 0.4 s | int8 small, 30 s cap, trim silence |
| LLM reply | 1.2 s | short prompt, `max_tokens` cap, gateway fallback chain |
| TTS (2 sentences) | 0.6 s | student model, sentence-wise |
| Encode + upload + send | 1.3 s | opus 16 kHz, pre-warmed HTTP session |
| **Total to "delivered"** | **≈ 4 s** | |

Anything above 6 s reads as broken in WhatsApp, so the bot must answer short. Long answers are
split into follow-up voice notes, each sent as soon as it is ready.

---

## 10. Evaluation

1. **Round-trip CER**: synthesise 200 sentences per language, transcribe with whisper-large-v3,
   compare. Catches dropped syllables better than listening does.
2. **MOS proxy**: UTMOS or NISQA on 50 clips per language, 3 raters for a spot sample.
3. **Human Fooling Rate**: 20 real + 20 synthetic clips shuffled, "which is a person?" — the metric
   AI4Bharat uses for its own Turing-style test.
4. **Latency**: p50/p95 of first-audio and full-delivery from server logs.
5. **Regression set**: 30 WhatsApp-style messages (code-mixed, emoji, Hinglish) that must not hang
   or answer in the wrong language.

---

## 11. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| IndicF5/Parler downloads are gated | blocked at phase 1 | accept terms once with an HF token; Indic-TTS FastPitch as fallback |
| 4 GB can't hold MuseTalk + TTS together | video phase blocked | render video in a separate process, unload TTS while rendering |
| Pascal has no usable fp16 | training 2–4× slower | fp32, batch 1, gradient accumulation; rent a T4 for long runs |
| Teacher licence (Indic-Speak share-alike) | commercial use unclear | use IndicF5 (MIT) and Indic Parler (Apache) for distillation; keep Indic-Speak for evaluation only |
| WhatsApp policy: 24-hour window, template rules | bot cannot cold-message | reply-only design; templates only for opt-in follow-ups |
| Low-resource languages sound robotic | fails the "sounds human" bar | cross-lingual transfer from a related language + more teacher data, accept a lower MOS for those |

---

## 12. Decisions taken in this document

1. **Voice first, video last** — video is the expensive, low-value half until the voice is good.
2. **IndicF5 is the one model that works on this config** and is the phase-1 engine, not the end state.
3. **Distillation is mel-domain, pseudo-labelled** — no logits needed, no shared tokenizer needed.
4. **Official WhatsApp Cloud API**, webhook + media upload, reply-only. Either Meta directly or a
   BSP (360dialog, Twilio) — the choice is pricing and onboarding paperwork, not code. Unofficial
   libraries (Baileys, whatsapp-web.js) are excluded: account bans are a business risk, not a
   technical one.
5. **Students are per-language** (~60–90 M each). One multilingual student sounds like a compromise
   in every language; per-language keeps 22 files around 150 MB each.

---

## 13. Do you actually need to train anything?

Probably not yet. Distillation buys **speed, size and licence freedom — never quality**. The
student's ceiling *is* the teacher, so a distilled Hindi voice can only ever sound as good as
IndicF5, and usually a little worse. If the goal is "sounds like a person", the open model already
reaches it; training cannot improve on it.

So the honest split:

| Need | Train? | Why |
|---|---|---|
| Natural voice for the 11 IndicF5 languages | **No** | MIT licence, runs on this laptop, quality is the ceiling |
| Lower latency / smaller footprint | **Only if measured slow** | That is the single thing distillation is for |
| The other 11 scheduled languages (Kashmiri, Sindhi, Santali, Manipuri, Bodo, Konkani, Dogri, Maithili, Nepali, Sanskrit, Urdu) | **Yes** | No open MIT model covers them; you either train or use a paid API |
| A consistent brand voice across all 22 | Maybe | Train once per language, or hold one reference clip per language for the teacher |

**Decision gate — measure before deciding anything:**

1. Run IndicF5 on this laptop for Hindi, Tamil, Telugu.
2. Record RTF, first-audio latency, peak VRAM/RAM for a two-sentence reply.
3. Score 20 clips per language (round-trip CER + a listening check).

Then apply this rule:

- RTF < 0.5 and first audio < 1.5 s → **ship the open model, train nothing.** The plan ends at
  phase 1, and the remaining work is the WhatsApp service, not models.
- RTF ≥ 1 → the hang is real; distillation of that one language is justified.
- A language not in IndicF5 → training is the only open-weights route, and it costs a corpus,
  not a licence.

Training is the fallback, not the plan.
