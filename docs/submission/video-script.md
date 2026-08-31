# Continuum Demo Video Script (Duration: ~3:30)

**Target Category:** Taskmaster  
**Key Principle:** *Confidence != Authority — Moving AI from Disposable Tasks to Persistent Intentions*

---

### [0:00 – 0:20] ACT I: THE PROBLEM
**Visual:**  
- Split screen: an overflowing inbox and a packed Google Calendar.
- Presenter on camera or voiceover over Continuum title card: *"Continuum — The Personal State Runtime"*.

**Narration:**  
> "AI models can read our emails and call APIs. But today, humans are still the manual synchronization layer of their digital lives. When an appointment shifts, we have to notice the email, recalculate our travel time, edit the calendar, and negotiate if a conflict arises.
> 
> Traditional AI agents only execute one-off tasks when prompted. Continuum asks a different question: **What if AI maintained the human intention continuously, without waiting for another prompt?**"

---

### [0:20 – 0:45] ACT II: THE MENTAL MODEL
**Visual:**  
- Continuum Architecture Diagram highlighting the reconciliation loop:
  `Observe External Reality → Gemini 3.5+ Fact Extraction → Invariant Engine → Policy Guard (confidence != authority) → Calendar Actuator → Closed-Loop Verifier`.

**Narration:**  
> "Continuum introduces the concept of a **Personal State Runtime**.
> 
> Instead of disposable tasks, Continuum stores persistent desired states: *'Attend my Cardiology Exam with Dr. Smith without violating protected commitments or travel requirements.'*
> 
> When external reality drifts, Continuum automatically detects the change, calculates the constraints, enforces strict authority boundaries, and verifies the outcome."

---

### [0:45 – 1:45] ACT III: PROOF OF LIVE AUTONOMOUS ACTION
**Visual:**  
- Real Google Calendar open on screen showing:
  - `Cardiology Follow-up - Dr. Smith` at **2:00 PM (14:00 UTC)**.
  - Travel buffers at **1:30–2:00 PM** and **3:00–3:30 PM**.
- Live terminal / Continuum dashboard running.
- Presenter sends real email:
  - *Subject:* `Dr. Smith Cardiology Appointment Rescheduled`
  - *Body:* `Notice: Dr. Smith's schedule opened up early. Your exam is moved to 1:00 PM today.`
- **Presenter raises hands away from keyboard: "TOUCH NOTHING."**
- Continuum daemon terminal / UI reacts in real time:
  - `Gmail Change Detected` (Pub/Sub push notification).
  - `Gemini 3.5+ Fact Extraction: RESCHEDULE_CONFIRMED -> 13:00 UTC`.
  - `Deterministic Policy: AUTONOMOUS_ACTION_ALLOWED`.
  - `Google Calendar PATCH: Patched 14:00 -> 13:00 UTC`.
  - `Independent Read-Back GET: 13:00 Observed == 13:00 Target`.
  - `State Verified: RESOLVED ✓`.
- Live Google Calendar refreshes automatically: the appointment and travel buffers have cleanly moved to 1:00 PM.

**Narration:**  
> "Let's watch this live.
> 
> Dr. Smith's office emails notifying me my exam has moved to 1:00 PM. I touch nothing.
> 
> Continuum receives the Gmail push event via Cloud Pub/Sub, uses Gemini 3.5+ to interpret the structured fact, calculates travel requirements, checks policy, and autonomously updates Google Calendar.
> 
> Crucially, it doesn't trust the write response—it executes an independent read-back query to verify external reality matches the target state before marking the intention resolved."

---

### [1:45 – 2:30] ACT IV: HUMAN CONTROL — CONFIDENCE != AUTHORITY
**Visual:**  
- Google Calendar shows a protected meeting: `Series A Investor Pitch` (4:00–5:00 PM / 16:00–17:00 UTC) with external board attendees.
- Presenter receives a new urgent clinic email:
  - *Body:* `Dr. Smith must reschedule your exam to 3:30 PM - 4:30 PM today.`
- Continuum dashboard alerts:
  - `CONFLICT DETECTED: Overlaps Protected 'Series A Investor Pitch' (16:00–17:00 UTC)`.
  - `POLICY DECISION: APPROVAL_REQUIRED (Refusing autonomous mutation)`.
  - `NEEDS YOU: 1 Decision Card Displayed`.
- Presenter clicks **`[Approve Reschedule Draft]`**.
- Shows generated Gmail draft in Gmail client:
  - *"The new 3:30 PM appointment conflicts with an existing commitment. Could you please provide another available time for the cardiology exam?"*
- Status updates to: **`PENDING_EXTERNAL_CONFIRMATION`** (Intention is NOT marked resolved!).

**Narration:**  
> "Now, what happens when things go wrong?
> 
> Later, the clinic emails moving the exam to 3:30 PM. This directly collides with my protected Series A Investor Pitch.
> 
> Gemini understands perfectly how to clear the calendar. But **confidence is not authority**.
> 
> Continuum's deterministic Policy Guard strictly refuses to modify protected meetings. Instead, it creates a concise **NEEDS YOU** card.
> 
> I approve a scoped, one-time action: drafting a reschedule reply using only verified facts. Notice the intention is **not marked resolved**—Continuum stays responsible for the outcome while waiting for the clinic."

---

### [2:30 – 3:05] ACT V: THE BREAKTHROUGH — PERSISTENT INTENTION SURVIVAL
**Visual:**  
- Presenter receives third email:
  - *Subject:* `Cardiology Appointment Rescheduled`
  - *Body:* `Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM.`
- Continuum reacts autonomously:
  - `Matched to Existing Intention: intent_doctor_01`.
  - `Constraint Check for Tomorrow 08:30–10:30 UTC: FREE`.
  - `Calendar Updated to Tomorrow 09:00`.
  - `Old travel buffers removed; new buffers created`.
  - `Investor Pitch verified untouched`.
  - `Status: RESOLVED ✓`.
- Visual Intention Lifecycle Lineage displayed on UI:
  `14:00 Today → 13:00 Today (Auto) → 15:30 Today (Conflict) → Draft Sent → Tomorrow 09:00 (RESOLVED ✓)`.

**Narration:**  
> "Here is the core breakthrough of Continuum:
> 
> The clinic replies confirming tomorrow at 9:00 AM. Continuum doesn't create a new task or duplicate commitment. It matches the email to the **same long-running intention**.
> 
> It recalculates travel buffers for tomorrow, verifies the schedule is free of conflicts, safely cleans up obsolete buffers from today, verifies the investor pitch was never touched, and finally marks the intention **RESOLVED**."

---

### [3:05 – 3:25] ACT VI: ARCHITECTURE & GOOGLE CLOUD
**Visual:**  
- Google Cloud Console view showing:
  - Cloud Run Service: `continuum-agent` (Healthy & Serving).
  - Cloud Pub/Sub Topic: `gmail-push`.
  - Google Cloud Firestore: `continuum_state`.
- Architecture Diagram overlay.

**Narration:**  
> "Under the hood, Continuum is powered by Google Cloud Run, Cloud Pub/Sub for real-time mailbox push webhooks, Cloud Firestore for atomic lease locking across distributed workers, and Gemini 3.5+ for zero-shot structured reasoning."

---

### [3:25 – 3:35] ACT VII: CLOSING
**Visual:**  
- Continuum clean web dashboard with the tagline:
  *"Continuum: Software that responsibly maintains human intent."*
- Devpost / GitHub links.

**Narration:**  
> "Continuum represents a new paradigm: moving AI from software that waits for prompts to an autonomous runtime that reliably protects and maintains human intent.
> 
> Thank you."
