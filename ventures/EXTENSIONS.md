# 20 Chrome extension ventures, ranked by time to first ₹

The appeal is real: an extension can charge in the first session, needs no sales meeting, and gets
free distribution from Web Store search. The catch is equally real, so it goes first.

---

## 0. Extension reality check (read this before picking)

**What works in India, by observed price point** (from live competitor pages, Nov 2026):

| Model | Example seen | Why it works |
|---|---|---|
| One-time licence, ₹4,999 + GST | Indiamart Lead Autoclick (Pro) | SMBs pay once, hate subscriptions, no churn maths |
| Credit pack, ₹399 / 50 uses | Scout (resume tailoring) | "pays per use", no commitment, feels like a top-up |
| Time bundle, ₹450 / 6 months | JobHunter Global | cheap enough to be an impulse, long enough to feel safe |
| Per-transaction, ₹3 / receipt | Digi SetuSeva (CSC operators) | mirrors how the buyer already charges their own customer |

**What does not work:** ₹499/month SaaS sold to an unknown extension with 0 reviews. The Web Store
gives you no trust signals, so your first 20 buyers must feel the value in one use.

**Hard constraints:**

- Manifest V3, no remote code. All logic bundled; the LLM call is a `fetch` to your backend.
- Chrome Web Store **payments are dead** — use ExtensionPay, Paddle, Razorpay payment links, or a
  licence-key check against your own API. Razorpay + a key file is the cheapest for India.
- Review takes days to weeks for new publishers. Plan a 2-week lag before the first rupee.
- Scraping a portal violates most portals' terms. Auto-*clicking* (buying leads) is what existing
  extensions do; auto-*applying* gets accounts banned. Stay on the side of "helps a human do their
  own job faster".
- Single purpose + minimum permissions, or review rejects you.

**So "pays immediately" means one of two things:** a consumer utility with urgent intent, or a
micro-transaction tool for a professional who already bills per task. Everything else is a
subscription business wearing an extension costume.

---

## 1. The 20 ideas

`Comp` = checked by search this session. `open` = no direct player found, `thin` = adjacent players
only, `crowded` = named competitors.

### Tier A — consumer, cash in the first session

| # | Idea | Who pays | Price | Build | Comp |
|---|---|---|---|---|---|
| 1 | **Exam-form photo & signature toolkit: resize to every portal's exact px/KB spec, validate, convert PDF** | SSC/UPSC/state-PSC/bank exam applicants | ₹29 one-time, ₹99 season pack | 4 d | `crowded` but free/ad-supported; nobody sells a spec *validator* with per-portal presets |
| 2 | Resume/certificate photo → correct size for visa & passport applications | visa applicants | ₹49 | 4 d | `thin` |
| 3 | Any Hindi/regional PDF or notice → plain-language summary + audio | older users, patients | ₹10/document | 4 d | `thin` |
| 4 | Job-post reader that rewrites your resume for it | job seekers | ₹399/50 uses | 7 d | `crowded` (Scout, Teal, Jobscan, ResumeIQ) |
| 5 | Coupon auto-apply at Indian checkout | shoppers | affiliate | 3 d | `crowded` |
| 6 | Old Hindi document (1950s–90s) OCR + transliteration | lawyers, genealogists | ₹5/page | 6 d | `thin` |

### Tier B — professional micro-transaction (they bill their own customer per task)

| # | Idea | Who pays | Price | Build | Comp |
|---|---|---|---|---|---|
| 7 | **Speak the form, extension fills it: voice-guided filling of govt/bank forms in Hindi** | CSC/VLE operator, cyber café | ₹3–10 per form | 8 d | `thin` — Digi SetuSeva sells a ₹3/receipt management OS, not form automation |
| 8 | Placement agency: WhatsApp voice note → structured candidate profile + skill tags | domestic-staff / driver agency | ₹2,000/mo | 5 d | `open` |
| 9 | Lab LIS tab → "explain to patient" button producing a voice note in their language | diagnostic lab | ₹4/report | 7 d | `thin` (extends the Samjhao plan) |
| 10 | Advocate: case status page → client update drafted in Hindi, sent on WhatsApp | district-court advocate | ₹500/mo | 6 d | `thin` |
| 11 | Admission season: marksheet scan → college application data entry | admission consultants | ₹2/student | 7 d | `thin` |
| 12 | Bulk e-way bill / courier manifest entry from a spreadsheet | small transporter | ₹1/shipment | 8 d | `thin` |
| 13 | GST portal: 2A/2B mismatch highlighter before filing | CA / tax consultant | ₹299/filing | 8 d | `crowded` at suite level (ClearTax, Marg), thin as a bolt-on |
| 14 | IndiaMART lead auto-reply + WhatsApp greeting | IndiaMART seller | ₹4,999 one-time | 7 d | `crowded` (LeadsCruise, AutoSift, Autoclick, BizNuma, WappBlaster) |
| 15 | GeM/CPPP bid pack → compliance checklist + drafted annexures | MSME bidder | ₹299/bid | 9 d | `crowded` (GemSetu, Tendra, HexaBid, Minaions, YuktiAI, Edafter) |
| 16 | Recruiter: Naukri profile → JD match score + outreach draft | staffing agency | ₹20/application | 6 d | `crowded` (PingIN, SafalHires, Talent Matcher) |
| 17 | Pharmacy: price + substitute + margin check at the counter | retail chemist | ₹300/mo | 6 d | `crowded` (Marg, PharmIQ, Pharmacy Pro, Phairo, Nesayo) |

### Tier C — interesting but wrong shape or wrong money

| # | Idea | Why it fails the test |
|---|---|---|
| 18 | School bus pickup confirmation to parents | buyer is the school, 6-week cycle, not an extension problem |
| 19 | Bulk WhatsApp sender | ban risk, extension gets delisted, and the buyer blames you |
| 20 | Stock/crypto alerting | regulated, crowded, and the user judges you on returns |

**Tally:** 6 of 20 are crowded enough to drop, 4 are drop-for-risk, leaving 10 real candidates — and
only 4 of those can take money in the first week.

---

## 2. Ranked by time to first ₹

| Rank | Idea | First ₹ | Ceiling | Verdict |
|---|---|---|---|---|
| 1 | #1 Exam photo/signature toolkit | 2–3 weeks (store review) | ₹10–30k/mo | best cash-per-hour, not a company |
| 2 | #7 Voice form filling for CSC/VLE | 3–5 weeks | ₹1–3L/mo if 300+ VLEs | the only Tier B with volume, but brittle portals and support load |
| 3 | #8 Placement-agency voice → profile | 2 weeks (direct DM, no store needed) | ₹50k/mo | genuinely open; sell by WhatsApp to 20 agencies |
| 4 | #9 Lab "explain to patient" button | 3–4 weeks | same as the Samjhao plan | best strategic fit with the voice work already done |
| 5 | #10 Advocate client updates | 4 weeks | ₹40k/mo | small, sticky, thin competition |
| 6 | #3 Document → plain-Hindi audio | 3 weeks | ₹20k/mo | consumer, thin, but low repeat |

---

## 3. Recommendation

**Ship #1 this week for immediate cash, and run #8 in parallel as the one with a real ceiling.**

Why not the others: #14/#15/#16/#17 all have two or more funded players and you would be the tenth
extension in the store; #2/#4/#5 are commodity; #7 is the biggest opportunity in the list but its
value depends on government portals that change layout without notice — it is a support business,
not a build-once product.

**#1, concretely — 4 days:**

- Day 1: extension skeleton, image canvas pipeline, spec table for 12 portals (SSC, UPSC, IBPS,
  RRB, NTA, state PSC, passport, visa) with px / KB / format / DPI rules.
- Day 2: validators that say *why* a file fails ("312 KB, portal allows 50 KB — recompress?"), JPEG
  quality search to hit a KB target exactly, signature crop-to-white-box.
- Day 3: PDF output (photo sheet, signature sheet), batch mode for a family, Razorpay one-time
  ₹29 via a licence key checked against your API.
- Day 4: store listing with 4 screenshots shot on a real exam form, privacy policy, publish.

Money model: ₹29 one-time, no free tier beyond a watermark preview — the intent is urgent and the
price is below the cost of a failed application. Realistic month 1: 100–400 installs, 5–10 %
conversion, ₹1.5–12k. That is pocket money; treat it as proof that you can ship, not as the venture.

**#8, concretely — 5 days:** an extension on `web.whatsapp.com` that records a 90-second voice note
from a candidate, transcribes it (Whisper via OmniRoute), extracts a fixed profile schema (role,
experience, languages, area, expected pay, availability, ID docs), and writes it to a sheet the
agency already uses. Sell by WhatsApp to 20 Gurgaon placement agencies at ₹2,000/month; the pitch is
"you retype 40 voice notes a day, this does it in 20 seconds".

---

## 4. The uncomfortable summary

No extension pays on day 1 — store review alone costs you a week or two. The honest ranking of
*immediacy* is:

1. **Direct-to-buyer WhatsApp DM with a screen recording** (money in days, no store) — #8, #9.
2. **Per-use credits on an urgent consumer task** (money in 2–3 weeks) — #1.
3. **Subscription SaaS** (money in 1–3 months) — everything else.

If the goal is cashflow this month, the extension is the wrong container; a 5-minute Loom sent to 20
placement agencies or 10 labs is faster. Build the extension when a buyer has already said yes.
