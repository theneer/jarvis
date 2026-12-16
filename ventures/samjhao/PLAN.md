# Venture: Report → voice explanation in the patient's language

**Working name:** Samjhao ("explain it")
**One line:** A diagnostic lab's PDF report goes out on WhatsApp with a 90-second voice note in the
patient's own language, explaining what the numbers mean — because the PDF is English and the
patient is not.

This is the plan for the fastest thing you can build with the assets you already have
(Indic TTS research, WhatsApp bot design, LLM gateway, one laptop) and the fastest thing you can
sell in Gurgaon without a sales team.

---

## 1. Why this, and not the obvious ones

Every "voice → structured X" idea that looks easy is already a funded product:

| Idea | Occupied by | Verdict |
|---|---|---|
| Voice-note order clerk for distributors | Shopap, FlowKartAI, VIKMO, EinFlo, Aap Order Karo, VaaniAI | crowded |
| Voice → quotation for contractors/painters | KaryaPilot, Bid.Fast, Obra, VoxTrade, SpeakBid, SnapQuote | crowded |
| Voice → breakdown ticket for factories | TurboFix, Gemba MTS, Opsira, Facilio, Keep Wisely | crowded |
| Voice order taking for pharma distributors | VaaniAI Pharma suite, Lokam | crowded |

The pattern: anything that ends in *an order, a quote, or a ticket* is contested, because the
output is a document a business already pays for.

What nobody has built well is the **last mile of communication back to a person who cannot read
English** — the patient, the parent, the worker, the tenant. Labs and hospitals generate enormous
volumes of English documents for people whose language is Hindi, Haryanvi, Punjabi or Bhojpuri.
The document is the product; the understanding is nobody's job.

**The buyer is a standalone diagnostic lab owner.** They already send PDFs on WhatsApp, they
compete on service, they decide in one meeting, and they can charge ₹30–50 extra for a "voice
explanation" that costs you ₹4 to produce.

---

## 2. The pain, quantified

| Today | Cost |
|---|---|
| Patient receives an English PDF with 12 values, 4 flagged | ~60 % do not understand the flags |
| Patient calls the lab to ask "yeh kya hai?" | 10–20 calls/day for a busy lab, ~3 min each |
| Doctor visit booked just to read the report | wasted slot, patient frustration |
| Patient ignores an abnormal value | the actual harm, and the lab carries the blame |

Reception staff already answer these calls. A voice note that explains the report in the patient's
language removes a third of them in week one — that is the demo, and it is measurable from the
lab's own call log.

---

## 3. What gets built

```mermaid
sequenceDiagram
    autonumber
    participant lab as Lab (LIS / WhatsApp)
    participant svc as Samjhao service
    participant llm as OmniRoute
    participant tts as IndicF5
    participant p as Patient

    lab->>svc: report PDF + phone + language
    svc->>svc: parse values (pdfplumber) → {test, value, unit, range, flag}
    svc->>llm: constrained explanation prompt (no diagnosis)
    llm-->>svc: 90-second script in the patient's language
    svc->>tts: synthesise (reference voice = the lab's chosen presenter)
    tts-->>svc: wav 24 kHz
    svc->>svc: ffmpeg → opus 16 kHz + consent footer
    svc->>p: WhatsApp voice note + PDF
    svc->>lab: log (sent, replayed, escalated)
```

Day-by-day, ~7 working days:

| Day | Deliverable |
|---|---|
| 1 | FastAPI service + WhatsApp Cloud API sandbox number, webhook + media upload |
| 2 | PDF parser for the two report formats used by the first lab (pdfplumber, tolerant of tables) |
| 3 | LLM step with a strict JSON contract and a no-diagnosis system prompt; gold test set of 30 real (anonymised) reports |
| 4 | IndicF5 TTS with one reference clip per language (Hindi first), sentence chunking, ffmpeg to opus |
| 5 | Consent + disclaimer handling, replay counter, escalation ("abnormal flag → call the lab") |
| 6 | Dashboard: CSV/Excel log, one screen the lab owner can read (sent / replayed / escalated) |
| 7 | Pilot with lab #1: 50 real reports, measure call volume and complaint rate |

Not in scope for v1: LIS integration, HL7, apps, doctor portal, 22 languages. Hindi + Punjabi +
English mixed first; Haryanvi is covered by Hindi for comprehension.

---

## 4. Safety and law (non-negotiable, and a selling point)

Reports are sensitive personal data under the DPDP Act 2023.

- **Explicit consent** recorded per patient before the first voice note; opt-out in one reply.
- **No diagnosis, no dosage, no "you have X".** The script explains the value, the range, and what
  the flag means, then says: consult the doctor who ordered the test. Templates signed off by the
  lab's pathologist — that sign-off is what makes the lab the responsible party, not you.
- **Data minimisation:** store the parsed values and the audio hash, not the audio forever;
  delete after 30 days by default.
- **India hosting.** A ₹500/month VPS in Mumbai is enough for the pilot.
- Emergency flags (e.g. critical potassium) never travel as a voice note alone — they escalate to a
  human call, logged.

This section goes in the sales deck, not the appendix. Labs are scared of exactly this.

---

## 5. Money

| Line | Per report |
|---|---|
| LLM script (~700 tokens) | ₹0.06 |
| TTS (local IndicF5, ~90 s audio) | ₹0 (electricity) |
| WhatsApp utility message | ₹0.10–0.40 (check Meta's current India rate) |
| **Your cost** | **≈ ₹0.50** |

| Pricing option | Price | Buyer's maths |
|---|---|---|
| Per report | ₹4 | sells it onward at ₹30–50 |
| Monthly bundle | ₹3,000 for 1,000 reports | cheaper than one receptionist's day |
| Pilot | free, 50 reports, 2 weeks | decision made on their call log |

Break-even at ~15 labs on the monthly bundle. One laptop serves ~40 labs at 1,000 reports/month
each, because TTS is local and reports are small.

---

## 6. Day-1 selling (Gurgaon, walk-in)

1. **List 20 standalone labs** in Sectors 14, 29, 31, 46, 56 — franchise labs (Lal Path, Metropolis
   collection centres) are slower; independent labs decide faster.
2. **Demo with their own report.** Walk in, ask for one blank sample report, run it live in front of
   them, hand them the phone with the voice note playing in Hindi. This demo closes or dies in
   90 seconds.
3. **Ask the only question that matters:** "How many calls a day do you get asking what a report
   means?" If the answer is under 5, walk away — no pain, no sale.
4. **Pilot terms:** 50 reports free, 2 weeks, success = calls down or replay rate up. Then ₹3,000/month.
5. **Reference loop:** every lab that signs introduces one more lab; lab owners in a locality know
   each other.

Realistic: 10 demos in week 1, 2 pilots, 1 paid by week 3–4. "Day 1" means the first demo happens
the day after the build is done, not that money arrives that day.

---

## 7. Kill criteria (decide honestly, fast)

- 10 demos, 0 pilots → the pain is not big enough; switch to the fallback below.
- 2 pilots, 0 conversions → the lab will not pay for something patients like but it cannot bill.
- More than 1 in 50 reports produces a clinically wrong explanation → stop, the safety model is
  not good enough yet.
- WhatsApp template/message rejections block voice notes → the channel is wrong, test on
  Telegram/SMS link before building more.

---

## 8. Fallbacks, if this dies

| Fallback | Buyer | Why second |
|---|---|---|
| Car-service "extra repair" approval bot — mechanic's voice note → customer approval in Hindi | independent garages | revenue-linked pain, but owners haggle and pay late |
| Discharge summary → patient language, for 20–80 bed nursing homes | hospital administrator | bigger ticket, 4–8 week procurement |
| Safety SOP → audio in worker's language, per machine | factory EHS manager | compliance budget exists, but TurboFix-style players are adjacent |

All three reuse the same core: PDF/text → constrained script → Indic voice → WhatsApp. The build is
a week; the difference is only the buyer.

---

## 9. What makes this defensible (honestly: little, at first)

The moat is not the model — IndicF5 is MIT and anyone can call it. It is:

1. **The pathologist sign-off templates** per lab format, accumulated over months.
2. **The lab's own voice** (one reference clip, their brand) — switching cost is emotional.
3. **The call-log evidence** that their phone stopped ringing.
4. **Local trust**: you walk in, speak Hindi, and fix things the same day.

That is enough to own a city. It is not enough to own India; if it works, the next move is labs'
distributors, not a funding round.
