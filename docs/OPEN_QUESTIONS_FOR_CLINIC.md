# Open questions for the clinic (nothing below was invented)

Everything in this list is configurable in **Dashboard → Settings / Schedule / Content review**. Until the clinic confirms an item, the chatbot says "the clinic will confirm" instead of guessing.

| # | Question | How the prototype handles it today |
|---|----------|-------------------------------------|
| 1 | Exact doctor name(s); who takes appointments | Seeded as **"Doctor (TEST - name to be confirmed)"** |
| 2 | Working days and opening/closing hours | TEST values: Mon-Sat 10:00-17:00, marked *not confirmed* in Schedule page |
| 3 | Appointment duration and buffer | TEST 30-minute slots (per-day setting); no buffer seeded |
| 4 | Auto-confirm bookings, or doctor/staff approval? | `confirmation_mode = staff_approval` (safer): chat says "request recorded, NOT confirmed yet" |
| 5 | Consultation fee; adjusted against treatment? | **Unknown (NULL)**. Chatbot: "the clinic will confirm the fee" |
| 6 | Are prices per session / per area / per vial where not stated? | Only what the PDF says is shown (e.g. "starting at", "depends on brand/area/graft count"); never says "per session" |
| 7 | Which treatments need a consultation before a final quote? | Not stated anywhere → not claimed |
| 8 | Approved wording of descriptions / FAQs from the audio notes | Voice notes **not transcribed in the build environment**; poster text is stored as `needs_review` and hidden from patients |
| 9 | Who may edit prices and treatment plans? | One shared staff login (test). Production needs roles (Supabase Auth) |
| 10 | Notification lead times | `followup_lead_days = 3`, `appointment_reminder_lead_days = 1` (editable, marked not confirmed) |

## Data conflicts and gaps flagged for review (Dashboard → Content review)
* **PRP Rs. 8,000** appears only on the melasma poster, not in the revised price list → stored `needs_review`, not quoted.
* **Subcision Rs. 15,000** appears only on the acne-scar poster (the price list has only "PRP + Subcision" and "RF + Subcision") → `needs_review`, not quoted.
* **Face Exosome Rs. 35,000** (melasma poster) equals the Korean "1 Billion" exosome price in the PDF; the link between melasma and exosomes is `needs_review`.
* **"PRP + Nano Needling"** (poster) vs **"PRP + Microneedling"** (PDF) → PDF wording used.
* **Spelling**: Resilielle / Resilience, Invitra / In vitra / invit(r)a, Exovex → PDF spelling used; poster spelling kept as alias for search.
* **Hair Transplant → hair fall** mapping is inferred, not stated → `needs_review`.
* **Poster "3-4 sessions"** is general poster information, never given as a plan for an individual; treatment plans are doctor-entered only.
* PDF footer says prices should be verified before launch.
* **Voice notes** (Acne scars, Hair fall, Laser hair removal, Melasma, Wrinkles) could not be transcribed here (no network access to download a speech model). `backend/scripts/transcribe_voice_notes.py` does it locally; there is no mapping yet for "Wrinkles".
