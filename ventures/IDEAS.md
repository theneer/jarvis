# 27 ventures: build-quick, sell-day-1 candidates

Screened against four constraints:

1. **Build ≤ 10 days** on one laptop with the assets already in hand — Indic TTS (IndicF5),
   WhatsApp Cloud API, OmniRoute LLM, Python/desktop automation.
2. **The buyer is one person who can decide alone** — an owner, not a procurement committee.
3. **Cash inside 2–4 weeks**, ideally a paid pilot inside week 1.
4. **Crowding checked by search**, not by memory. An idea is only interesting if the gap is
   real, not "I haven't heard of a competitor".

Legend for **Comp**: `open` = no direct player found; `thin` = adjacent players, nobody doing this
exact job at SMB price; `crowded` = funded/direct competitors found by name.

---

## A. Healthcare last mile (English documents → people who don't read English)

| # | Idea | Buyer | Build | Comp | Note |
|---|---|---|---|---|---|
| 1 | **Lab report → 90-sec voice explanation in patient's language on WhatsApp** | standalone diagnostic lab owner | 7 d | `thin` | Envisstack does report *status* Q&A for chains; the explanation itself is unclaimed at SMB price |
| 2 | Discharge summary → patient-language voice + replayed at home | 20–80 bed nursing home administrator | 8 d | `thin` | Envisstack/LeapHealth sell enterprise; too heavy and too expensive for a 40-bed home |
| 3 | Physio / post-op adherence: voice check-in + exercise demo in Hindi, weekly | physiotherapy clinic owner | 7 d | `thin` | consumer fitness apps exist; clinic-facing, language-matched adherence does not |
| 4 | Hospital cashless claim file assembly + denial-risk check | hospital insurance desk | 25 d | `crowded` | LeapHealth, CareNav, Salvia, Pragati, Vitraya, InsuranceAIDesk — abandon |
| 5 | Prescription photo → dose explanation voice note in Hindi | chemist shop owner | 5 d | `thin` | real legal exposure (Schedule H, no diagnosis) — attractive pain, bad first venture |
| 6 | Home-collection slot + fasting/prep instructions bot in Hindi | independent lab / collection centre | 5 d | `thin` | smaller pain than #1, same buyer; a free add-on to #1, not a product |

## B. Local commerce paperwork (the boring middle)

| # | Idea | Buyer | Build | Comp | Note |
|---|---|---|---|---|---|
| 7 | Rent agreement + tenant KYC + rent receipts generator | PG owner / small landlord | 6 d | `crowded` | NoBroker, LegalDesk, StampJit |
| 8 | Broker's voice note + photos → portal-ready listing + WhatsApp broadcast | local property broker | 5 d | `thin` | broker CRMs (Sell.Do, Twist) start at ₹15k/yr and need a CRM mindset; a ₹500/mo listing tool does not exist |
| 9 | **MSME loan DPR generated from a 20-minute voice interview** | CA / loan consultant (not the borrower) | 8 d | `thin` | DPRs sell for ₹10–25k each; consultants write them by hand in Word; they buy tools, borrowers don't |
| 10 | Export documentation assistant (IEC, shipping bill, e-BRC) | small exporter / CHA | 12 d | `thin` | integration-heavy, DGFT portals break — good money, slow build |
| 11 | Voice → GST-ready invoice for small traders | trader | 6 d | `crowded` | Khatabook, Vyapar, OkCredit already ship voice entry |
| 12 | Licence/renewal tracker (FSSAI, shop & establishment) with voice reminders | restaurant / shop owner | 6 d | `thin` | IndiaFilings/LegalWiz sell the *service*; software-only is unclaimed but low willingness to pay |

## C. Blue-collar workforce (voice is the only realistic input)

| # | Idea | Buyer | Build | Comp | Note |
|---|---|---|---|---|---|
| 13 | Guard attendance / roster / patrol | security agency | 10 d | `crowded` | UpAndUp, Guard360, HaazriPro, HelloTime, UbiAttendance, AttendMitra — abandon |
| 14 | Labour contractor attendance + wage slips by voice (Haryanvi/Bhojpuri) | contractor with 20–200 workers | 7 d | `crowded` | LaborKhata, UpAndUp, SiteMates; voice input thin but the category is served |
| 15 | **Safety induction + machine SOP as audio in the worker's language, per site, with a voice quiz** | factory EHS/HR manager (20–200 workers) | 6 d | `thin` | SafetyCulture/Gemba priced for enterprises; a new-worker induction in Bhojpuri that proves itself with a recorded quiz answer is unclaimed |
| 16 | Driver voice note → POD + e-way bill sanity check | transport contractor (2–20 trucks) | 8 d | `thin` | FleetRabbit, LoGT adjacent; voice POD at low end is open but sales cycle is long |
| 17 | **Placement agency: candidate voice interview → structured profile + skill tags** | domestic staff / driver / cook placement agency | 5 d | `open` | agencies get 100s of WhatsApp voice notes and retype them into a notebook; nothing exists |
| 18 | Guard incident log by voice → client-facing report | security agency | 6 d | `crowded` | Guard360 incident module; skip |

## D. Education, transport, community

| # | Idea | Buyer | Build | Comp | Note |
|---|---|---|---|---|---|
| 19 | Weekly parent update voice notes in Hindi | coaching centre | 6 d | `crowded` | Classplus, Edmingle own this channel |
| 20 | Bus-route pickup confirmation voice to parents | school transport contractor | 6 d | `thin` | tracking apps serve schools, not the contractor who owns the buses |
| 21 | Spoken-English / interview practice in Haryanvi-accented Hindi | B2C job seeker | 10 d | `crowded` | EngVarta, Speak, dozens more |
| 22 | RWA complaint by voice → vendor assignment + escalation | 40–100 flat society secretary | 7 d | `crowded` | MyGate, NoBrokerHood at the top; small societies unserved but they pay ₹0 |
| 23 | Advocate's client updates in Hindi voice from case status | district-court advocate | 7 d | `thin` | case-status tools exist (Legodesk, CaseMine), voice client update does not; confidentiality risk |
| 24 | Mandi price + crop advisory daily voice note, monetised through input dealers | farmer (via dealer) | 8 d | `crowded` | DeHaat, AgroStar |
| 25 | Insurance renewal reminders in the client's language | small insurance agent | 6 d | `crowded` | renewal CRMs everywhere |
| 26 | **CSC operator: voice-guided form filling for govt schemes** | Common Service Centre owner | 10 d | `open` | 5 lakh CSCs, ₹20–50 per form, portals are hostile; brittle build, real pain, pay-per-use |
| 27 | Factory breakdown ticket by voice | plant maintenance head | 9 d | `crowded` | TurboFix, Opsira, Facilio, Gemba, Keep Wisely |

**Tally:** 9 of 27 are crowded enough to abandon, 5 are served adjacently, 4 look genuinely open —
and of those four, two (#17, #26) are small-ticket or brittle, which is why they are not the pick.

---

## Ranked shortlist

Scored on: build speed, buyer decides alone, cash in ≤ 2 weeks, competition, ticket size, legal risk.

| Rank | Idea | Build | First cash | Why it ranks here |
|---|---|---|---|---|
| **1** | **#1 lab report voice explanation** | 7 d | 2–4 wks | cost ₹0.50/report, sells at ₹4, lab owner decides in one visit, demo is their own report playing in Hindi, safety story is a selling point, thin competition at this price |
| 2 | #15 safety induction audio + voice quiz | 6 d | 2–4 wks | recurring per new worker, compliance budget, fastest build of all; but EHS managers are slower to reach than lab owners |
| 3 | #9 DPR from a voice interview | 8 d | 3–5 wks | highest ticket (₹2–5k per file), CA is a repeat buyer and a channel to 50 clients; build needs financial templates per bank |
| 4 | #17 placement agency voice → profile | 5 d | 1–2 wks | fastest to build and genuinely open, but ₹2–5k/mo ceiling and agencies are poor |
| 5 | #2 discharge explanation for nursing homes | 8 d | 4–8 wks | biggest patient impact, best story, slowest money |

**Recommendation stands: #1.** If 10 lab demos produce no paid pilot, move to #15 (same code, new
buyer, one week of work). If the voice tech itself is the constraint rather than the buyer, #9 pays
best per hour.

---

## What all of these have in common

The build is never the moat. In every case above the software is a week of work and reuses the same
three primitives: **document or voice in → constrained LLM step → Indic voice or structured record
out.** What decides the outcome is:

1. Whether one identifiable person loses money today from the problem.
2. Whether you can reach that person on foot this week.
3. Whether the thing you produce is *evidence* they can show someone else (a call log that stopped
   ringing, a signed induction record, a bank-accepted DPR).

Ideas fail here because of 2 and 3, never because of 1.
