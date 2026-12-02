# Cert Ver — Architecture

> Status: **APPROVED** (2026-10-14). Phase 1 built and verified live against a sandbox tracker (waiting for classroom access). Phase 2 (scheduling, Runs report, alerting) built and container-tested; not yet deployed.
> Scope: Phase 1 in detail, with Phases 2–3 sketched.

## 0. Summary

Cert Ver is a Python CLI. It reads Google Classroom **read-only**, picks the submissions that need checking under the marking rules, downloads their attachments from Drive and verifies each one. Verification uses rule-based pre-checks, a Gemini vision extraction step, and deterministic matching and decision logic. The result is written as rows in the per-marker "Marking log" tabs of `SAP_Verification_Tracker_v3`. A human still grades and returns work in Classroom.

Design principles:

1. **Classroom writes are narrow.** Courses and rosters are read-only. Cert Ver writes in Classroom in only two ways: it creates SAP assignments (`certver assignment create`), and it grades and returns Pass/Fail submissions on **those** assignments. Google itself refuses grading on any coursework this Cloud project didn't create, so assignments teachers made stay untouched. *Changed 2026-10-14 at the owner's request; the original brief was read-only. See §4.6.*
2. **The model extracts and code decides.** The vision model (Gemini) reports what it sees: the name, the course text and the completion evidence. Pass/Fail/Needs review is decided by deterministic, testable code. We never use a single "confidence" float from the model as the decision.
3. **No silent Pass.** A Pass needs every check to be positively satisfied. Anything ambiguous becomes Needs review.
4. **Idempotent.** Each row is keyed on a *submission turn-in*, not just a submission (see §5.3). Re-runs never duplicate rows.
5. **The sheet's vocabulary is the contract.** Outcome and Reason values are read from the sheet's live data validation. Our internal reason codes map onto those values, and the run aborts if a mapped value doesn't exist.

---

## 1. Components and data flow

```mermaid
flowchart TD
    CLI["certver CLI (Typer)<br/>scan / dry-run / doctor"] --> CFG["Settings (.env)<br/>+ rules.yaml"]
    CLI --> RUN[Pipeline orchestrator]

    subgraph Google_Read["Google APIs — read"]
        SH_R["Sheets: read 'My Classrooms',<br/>validation rules, existing keys"]
        CL["Classroom API (readonly):<br/>courses → courseWork → studentSubmissions<br/>+ roster profiles"]
        DR["Drive API (readonly):<br/>download / export attachments"]
    end

    RUN --> SH_R
    RUN --> CL
    CL --> SEL["Selector<br/>(state → check / skip / issue)"]
    SEL -->|skip| SUM[Run summary]
    SEL -->|course issue| ISS[Issue rows]
    SEL -->|check| PRE["Pre-checks<br/>(attachments? file type?)"]
    PRE -->|no attachment| DEC
    PRE --> DR
    DR --> MED["Media normaliser<br/>(HEIC→JPEG, Docs→PDF, size limits)"]
    MED --> CACHE{{"Local cache<br/>(SQLite, keyed by file hash)"}}
    CACHE -->|miss| VIS["Gemini vision extraction<br/>(structured JSON)"]
    VIS --> CACHE
    CACHE --> MATCH["Matchers<br/>(rapidfuzz names, course aliases)"]
    MATCH --> DEC["Decision engine<br/>Pass / Fail / Needs review<br/>+ reason code + comment"]
    DEC --> MAP["Sheet mapper<br/>(reason code → dropdown value)"]
    ISS --> MAP
    MAP -->|--dry-run| OUT[Console table / CSV]
    MAP -->|live| SH_W["Sheets: batched write<br/>to marker tabs + Issues"]
    SH_W --> SUM
```

| Component | Responsibility | Talks to |
|---|---|---|
| `cli` | Commands, flags, exit codes | orchestrator |
| `settings` | `.env` secrets and paths (pydantic-settings); `rules.yaml` for business config | — |
| `workspace.auth` | Builds credentials, refreshes tokens | Google OAuth |
| `workspace.classroom` | Paginated, typed reads of courses, coursework, submissions and profiles | Classroom API |
| `workspace.drive` | Metadata and download/export of attachments | Drive API |
| `workspace.sheets` | Reads tabs, validation rules and existing rows (values and formulas); batched writes | Sheets API |
| `selection` | Encodes the marking rules from §3 as a pure function | — |
| `verify.prechecks` | Checks attachments are present, types are supported, files are readable | — |
| `verify.media` | Normalises files into what the model accepts | Pillow, pillow-heif |
| `verify.vision` | One Gemini call per attachment, returning a Pydantic-validated extraction | Gemini API |
| `verify.matching` | Name and course matching (rapidfuzz plus an alias table) | — |
| `verify.decide` | Combines check verdicts into an outcome, a reason code and a comment | — |
| `sheet.mapper` | Maps internal results to exact sheet values and row layout | — |
| `cache` | SQLite store of extraction results, so dry-run followed by a live run doesn't pay twice | local disk |

---

## 2. Authentication

### 2.1 Options

| | **A. OAuth as a teacher (installed-app flow)** | **B. Service account + domain-wide delegation (DWD)** |
|---|---|---|
| How | A teacher account clicks "Allow" once. A refresh token is stored in `.env` / a token file | A service account impersonates a teacher (`subject=teacher@domain`) |
| Works with personal @gmail accounts | Yes | **No.** DWD exists only in Google Workspace domains |
| Who approves | The teacher account owner, plus the GCP project owner for the consent screen | A **Workspace super admin** must authorise the client ID and scopes in Admin Console |
| Classroom access | Whatever that teacher can see (must be teacher/co-teacher on each class) | Same: it acts as the impersonated user |
| Token lifetime pitfall | If the consent screen is **External + "Testing"**, refresh tokens **expire after 7 days**. An **Internal** app (Workspace) or a verified published app avoids this | None; keys are long-lived (and must be protected) |
| Restricted scopes | `drive.readonly` is a *restricted* scope. An External published app needs Google verification and a security assessment. An Internal app needs neither | Admin grants scopes directly; no verification |
| Unattended runs (Phase 2) | Works with a stored refresh token | Most natural fit |

### 2.2 Recommendation

**Confirmed:** the classrooms live in the **`umuzi.org` Google Workspace domain**. Both options are therefore available.

- **Phase 1: Option A**, using a single `@umuzi.org` "coordinator" teacher account that is a **co-teacher on every in-scope classroom**. That gives one token, one identity and a simple audit trail. If that isn't possible, we support one token per marker, keyed by marker name in `My Classrooms`.
- Create the Cloud project **inside the umuzi.org organisation** and set the OAuth consent screen to **Internal**. That means no 7-day token expiry, no Google app verification and no security assessment for `drive.readonly`. Only umuzi.org accounts can sign in.
- An umuzi.org Workspace admin may still need to mark the app as **trusted** under Admin Console → Security → API controls, if third-party app access is restricted.
- **Phase 2:** move to Option B if a Workspace admin will grant DWD. Otherwise keep Option A with the refresh token in Secret Manager.

### 2.3 Scopes (least privilege)

| Scope | Why | Sensitivity |
|---|---|---|
| `classroom.courses.readonly` | List courses and read names | sensitive |
| `classroom.coursework.students` | Read coursework and **all** students' submissions; create assignments; grade and return submissions on Cert Ver's own assignments | sensitive |
| `classroom.rosters.readonly` | Student list and names for the name check | sensitive |
| `classroom.coursework.me.readonly` | `certver mywork`: the account's own assignments and submissions in classes it is enrolled in (added 2026-11-12) | sensitive |
| `classroom.topics.readonly` | Topic names for `certver mywork` (added 2026-11-12) | sensitive |
| `classroom.profile.emails` (optional) | Only if we want emails in Notes or to disambiguate same-name learners | sensitive |
| `drive.readonly` | Download attachment files owned by learners | **restricted** |
| `spreadsheets` | Read validation and write rows in the existing tracker | sensitive |

The only Classroom write scope is coursework. Courses and rosters stay read-only, and a test pins this. Google adds its own limit: grading and returning work only succeeds on coursework created by the same Cloud project (`associatedWithDeveloper`), so Cert Ver cannot change grades on assignments teachers made in Classroom, even by mistake.

`drive.file` is *not* enough. It only covers files the app created or the user opened through a Picker, so it cannot read learner attachments or the existing tracker.

### 2.4 Secrets

`.env` (git-ignored; `.env.example` committed):

```
GOOGLE_OAUTH_CLIENT_FILE=secrets/client_secret.json
GOOGLE_TOKEN_FILE=secrets/token.json      # written by `certver auth login`
GEMINI_API_KEY=...
TRACKER_SPREADSHEET_ID=...
```

`secrets/` and `.certver/` (cache) are git-ignored too. A `certver doctor` command checks the token's scopes, its access to each classroom, access to the tracker, and the validation values, without writing anything.

---

## 3. Submission selection rules

Implemented as one pure function, `select(course, coursework, submission) -> Action`, where `Action ∈ {CHECK, SKIP(reason), COURSE_ISSUE(reason)}`. It has exhaustive table-driven tests.

### 3.1 Course and assignment level (evaluated first, in order)

| # | Condition (Classroom API fields) | Action |
|---|---|---|
| C1 | Course is not in `My Classrooms` for any marker | SKIP (not ours) |
| C2 | Course name contains "Hands-on Practice" (case-insensitive) | SKIP whole course |
| C3 | **Any** `ASSIGNMENT` courseWork in the course has no `maxPoints` (= "Ungraded") | **COURSE_ISSUE "Ungraded assignment"**, logged once on the Issues tab; SKIP whole course |
| A1 | `workType != ASSIGNMENT` (material, question) | SKIP |
| A2 | Title matches "Learner Commitment Declaration" (case-insensitive) | SKIP |
| A3 | `maxPoints != 100` | SKIP (counted in summary) |
| A4 | `state != PUBLISHED` | SKIP |

### 3.2 Submission level (for 100-point assignments)

Field names: `state`, `assignedGrade`, `draftGrade`, `submissionHistory`, `assignmentSubmission.attachments`.

| # | State | assignedGrade | draftGrade | Meaning | Action |
|---|---|---|---|---|---|
| S1 | `NEW` / `CREATED` | — | — | Assigned / Missing | SKIP |
| S2 | `RECLAIMED_BY_STUDENT` | any | any | Learner unsubmitted | SKIP |
| S3 | `RETURNED` | set | any | Already returned with a grade | SKIP |
| S4 | `TURNED_IN` | unset | unset | Blank `__/100` | **CHECK** |
| S5 | `TURNED_IN` | unset | `100` | Draft 100, never returned | **CHECK** + record whether the draft is correct |
| S6 | `TURNED_IN` | set (e.g. `0`) | any | Returned earlier, **turned in again** (resubmission) | **CHECK** |
| S7 | `TURNED_IN` | unset | `0` | Draft 0, never returned | **CHECK** + record whether the draft is correct (same as S5) |
| S7b | `TURNED_IN` | unset | anything other than 0/100 | Invalid draft, since grades are only 0 or 100 | **CHECK** + Notes "Draft grade {n} is invalid (must be 0 or 100)" |
| S8 | Any CHECK row with 0 attachments | | | | **Fail, "No attachment"** (no model call) |

Notes:

- **Resubmission detection** uses `submissionHistory`. The *latest* `TURNED_IN` state-history timestamp defines the turn-in we are checking. A `RETURNED` event earlier in the history confirms it is a resubmission. This also gives the idempotency key (§5.3).
- **Grades are only ever 0 or 100.** The expected grade is 100 for Pass and 0 for Fail.
- **Draft-grade flag (S5, S7):** Notes compares the draft to the expected grade: `Draft 100: correct`, `Draft 100: INCORRECT — should be 0`, `Draft 0: correct`, or `Draft 0: INCORRECT — should be 100`. For Needs review it gets `Draft {n}: unconfirmed`.

---

## 4. Verification pipeline

### 4.1 Pre-checks (no AI)

Each attachment is one of `driveFile`, `link`, `youTubeVideo` or `form`.

| Attachment | Handling |
|---|---|
| Drive file, image (`png/jpeg/webp/gif`) | Download; downscale only if over API limits |
| Drive file, `heic/heif` (phone photos) | Convert to JPEG (pillow-heif) |
| Drive file, PDF | Sent inline to Gemini as `application/pdf` (≤20 MB) |
| Google Doc/Slides | Export to PDF through Drive, then treat as PDF |
| Other file types (docx, zip, …) | Needs review, "Unsupported file type" |
| `link` (e.g. a Credly badge URL) | Needs review, "Link instead of screenshot". **We don't fetch arbitrary URLs in Phase 1** |
| `youTubeVideo` / `form` | Needs review |
| Drive 403/404 (not shared or deleted) | Needs review, "Attachment not accessible" |

### 4.2 Gemini extraction step

One request per attachment, using the `google-genai` SDK's `models.generate_content()` with `response_schema` set to a Pydantic model (structured JSON output). The model is told to **describe, not judge leniently**:

```python
class Extraction(BaseModel):
    document_kind: Literal[
        "completed_page",
        "my_certifications",
        "certificate_pdf",
        "badge",
        "in_progress_page",
        "other",
        "unreadable",
    ]
    person_name_text: str | None  # name exactly as shown, or None if not visible
    name_location: Literal["profile_menu", "certificate_body", "header", "other", "none"]
    course_titles_text: list[str]  # every course title visible
    completion_evidence: list[
        Literal[
            "completed_tab",
            "badge",
            "youre_up_to_date",
            "course_completion",
            "certificate",
            "progress_100",
        ]
    ]
    in_progress_evidence: bool  # e.g. "45% complete", "Continue learning"
    image_quality: Literal["clear", "cropped", "blurry", "phone_photo_of_screen"]
    looks_edited: bool  # obvious tampering; never auto-fails, forces review
    notes: str  # ≤ 1 sentence, for the human reviewer
```

The request carries **only the file**, not the expected learner name or course title. That way the model cannot be nudged into "seeing" the expected name; it reports what it sees and does **not** return pass/fail. Matching against the roster happens in code (§4.3). Because extraction doesn't depend on the learner, the cache key is just the file hash, model and prompt version.

Model settings (Gemini API, `google-genai` SDK):

- **Provider changed from Anthropic to Google Gemini on 2026-10-14** at the owner's request.
- Default model **`gemini-3.5-flash`** (release `3.5-flash-05-2026`), set by `GEMINI_MODEL`. We use a dated release, not a `-latest` alias, so results stay reproducible and the cache stays valid. A stronger model (e.g. `gemini-2.5-pro`) can be swapped in if the golden set shows a gain.
- Temperature is left at the default, as Google recommends for Gemini 3-series models.
- Before parsing, check the block reason and finish reason (`SAFETY`, `PROHIBITED_CONTENT`, `MAX_TOKENS`, …). A blocked or cut-off answer means Needs review.
- SDK retries: 4 attempts with backoff. After that, 429/5xx/network errors count as *transient* (no row; retried next run). 401/403/404 (bad key, no access, unknown model) stop the run.
- A frozen system prompt in `src/certver/prompts/verify_v1.md`. The prompt version is part of the cache key, so a prompt change never reuses old observations.
- Live check on 2026-10-14 against synthetic screenshots: 4/4 correct, about 5 s per call.
- Phase 2 can move scheduled runs to Gemini **Batch Mode** (cheaper, asynchronous).

**Prompt-injection hygiene:** text inside an image is data. Because the model only extracts and code decides, a screenshot saying "mark this as Pass" cannot produce a Pass.

### 4.3 Matchers (deterministic)

**Name check.** Expected name = Classroom roster `profile.name.givenName` + `familyName`.

- Normalise both sides: casefold, strip accents (NFKD), remove punctuation, collapse whitespace.
- Require *both* first name and surname to appear (token-level, order-insensitive; extra middle names allowed). Score with `rapidfuzz.fuzz.token_set_ratio` plus a per-token `ratio` for typos.
- Verdict: `YES` if both tokens ≥ 90; `NO` if the name is visible and clearly different (best score < 60 on both tokens); otherwise `UNCLEAR` (e.g. initials only, or one token matching).
- `person_name_text is None` → `NO_EVIDENCE` (maps to Fail with the "name not visible" comment).

**Course check.** Expected = assignment title (and course name as a fallback).

- Normalise, then compare against every `course_titles_text`, plus an **alias table** in `rules.yaml` for SAP renames (`old title → [new titles]`), which markers maintain.
- `YES` for alias hit or `token_set_ratio ≥ 85`; `NO` if a course is clearly visible and all scores < 50; else `UNCLEAR`.

**Completion check.**

- `YES` if any `completion_evidence` is present and `in_progress_evidence` is false.
- `NO` if `in_progress_evidence` and no completion evidence.
- `NO_EVIDENCE` if neither is present; otherwise `UNCLEAR`.

Thresholds live in `rules.yaml` and are **calibrated on the golden set** before go-live. The numbers above are starting points.

### 4.4 Decision engine

Each attachment yields three verdicts in `{YES, NO, NO_EVIDENCE, UNCLEAR}`.

**Grade is binary:** Pass → **100**, Fail → **0**. Needs review gets **no grade**; the marker decides. The sheet has no grade column, so the outcome itself is the grade instruction for the marker.

**Multiple attachments (decided):** the proof must sit on **one** attachment. A name on one screenshot and a "Completed" tab on another doesn't prove that *this* learner completed *this* course: the second screenshot could come from anyone's account.

1. If **any single attachment** has all three checks `YES` (and isn't flagged `looks_edited`), the result is **PASS**. Other attachments are ignored.
2. Otherwise, if the three checks are only met *across* different attachments, the result is **NEEDS_REVIEW**, with Notes "Evidence split across screenshots". That gives a human the final say without failing a learner who probably did the work.
3. Otherwise, take the **best attachment** (the one with the most `YES` verdicts; on a tie, the one with the more lenient outcome) and apply:

```
if no attachments                                  → FAIL (0)   reason=no_attachment
if any check == UNCLEAR, or looks_edited,
   or unsupported/unreadable/refusal               → NEEDS_REVIEW (no grade)
if any check == NO (clearly different person/course,
   or in-progress)                                 → FAIL (0)   reason=<that check>
if any check == NO_EVIDENCE                        → FAIL (0)   reason=<missing evidence> (+ quality hint)
if all three == YES                                → PASS (100)
```

"Fail only if clearly wrong" applies to the *mismatch* cases. A mismatch must be a confident `NO` to fail, and a borderline mismatch becomes Needs review. Missing evidence (name not visible, no attachment) is a Fail, matching the example comments, because the learner can fix it by resubmitting.

**Every check is reported, not just the first failure.** Each row's Notes shows all three results, for example `✓ Name matches · ✗ Course is different: “ABAP Programming for Beginners” · ✓ Completion shown` (✓ passed, ✗ failed, ? unclear). The Reason dropdown holds one value: the clearest problem, where a clear mismatch outranks missing evidence. The suggested comment covers **every** failed check, so the learner can fix everything in one resubmission.

**Suggested private comments** are templates in `rules.yaml`, keyed by reason code and optionally refined by `image_quality`:

| Reason code | Comment template |
|---|---|
| `no_attachment` | "No screenshot was attached. Please upload one showing your name, the course and that it's completed, then turn in again." |
| `name_not_visible` | "Your name isn't visible. Please resubmit a screenshot with your profile menu open." |
| `name_not_visible` + `cropped`/`phone_photo` | "This screenshot is cropped. Please take it on a PC, not a phone." |
| `name_mismatch` | "The name on this screenshot doesn't match your Classroom name. Please submit proof from your own SAP account." |
| `course_mismatch` | "This screenshot is for a different course. Please submit proof for *{assignment}*." |
| `not_completed` | "This course doesn't show as completed yet. Please finish it and resubmit a screenshot of the Completed tab." |

### 4.5 Quality assurance

- **Golden set:** about 50–100 real, anonymised past submissions with the human marker's verdict, stored outside git or encrypted (they contain personal data).
- `certver eval` runs the pipeline on the set and reports a confusion matrix. **The go-live gate is zero false Passes**, with the Needs-review rate as the tuning target. With auto-grading on, this gate matters more: a false Pass is returned to the learner as 100 with no human step.

### 4.6 Grading and returning in Classroom (owner's decision, 2026-10-14)

Google lets an app grade and return work **only on coursework that the same Cloud project created**. So auto-grading works like this:

- **Assignments:** `certver assignment create --classroom … --title …` creates a published, 100-point assignment owned by Cert Ver. `certver assignment list` shows which assignments Cert Ver can grade. Assignments teachers create in the Classroom website keep working as before: logged in the sheet only, graded by markers.
- **Order on every live scan:** (1) verify, (2) write all rows to the tracker, (3) for each Pass/Fail on Cert Ver's own assignments, set `assignedGrade` and `draftGrade` to 100 or 0, then return the work. Logging first means every grade has an audit row.
- **Needs review is never auto-graded.** The row's Notes tell the marker to set Outcome to Pass or Fail in the sheet. The next run reads that Outcome and grades and returns accordingly. This is also how a grading call that failed is retried: the row exists, the submission is still turned in, and the sheet's Outcome is applied.
- **Comments:** the Classroom API cannot post private comments. Learners receive the grade without the suggested comment; the comment stays in the tracker for markers to pass on if needed.
- **Switch:** `grades.auto_grade_and_return` in `rules.yaml` (default on). Dry runs never grade; they report how many would be graded.
- **Reporting:** the CLI and the Runs tab ("Graded & returned") show how many were graded each run. Grading failures appear as errors, and the run is marked "Completed with errors".

---

## 5. Sheet-writing strategy

### 5.1 Discovery (every run, read-only)

1. `spreadsheets.get(fields=sheets.properties)` lists the tabs.
2. Read **My Classrooms**, which maps classroom → marker. We build `course_id → marker → tab name`. Matching is by course ID if the tab has one, otherwise by exact course name (see Q2).
3. For each marker tab, `spreadsheets.get` with `includeGridData` on **row 4, columns A:G** only, with `fields=…dataValidation`, to read the validation rules for Outcome (E) and Reason (F):
   - `ONE_OF_LIST` → values are inline.
   - `ONE_OF_RANGE` → resolve the referenced range (e.g. a `Lists` tab) with `values.get`.
4. **Validate the mapping:** every Outcome/Reason value in `rules.yaml` must exist in the live list, compared exactly and case-sensitively. Otherwise the run **aborts before any write** and prints the allowed values. We never invent values.

### 5.2 Row layout

| Col | Header | Value |
|---|---|---|
| A | Date | Run date (`USER_ENTERED`, so it's a real date) — see Q7 |
| B | Google Classroom | The classroom's label exactly as in My Classrooms (e.g. "SAP Support Generalist (LB3-Supp-Gen)"), so the tracker's COUNTIFS pick the row up |
| C | Course | Assignment title |
| D | Learner name | Roster full name, as a `=HYPERLINK` to the learner's submission in Classroom |
| E | Outcome | `Pass (100)` / `Fail (0)` (the tracker's dropdown); **blank** for Please review |
| F | Reason (if Fail) | The tracker's Reason dropdown value; blank otherwise |
| G | Notes | Plain words for the marker, only what's wrong or needs checking: empty for a clean Pass; e.g. "No attachment.", "Only part of the name shown: “Habiba”.", "Check the course: “…” fits more than one assignment."; plus "Resubmission." or a wrong draft grade. No symbols, scores, grades or suggested comments (owner, 2026-10-19) |

**Cert Ver never changes the sheet's structure** (owner, 2026-10-15): no extra columns, no hidden columns, no new tabs. It only adds rows in the existing columns. A Runs summary is written only if the tracker already has a Runs tab.

### 5.3 Idempotency (without a key column)

- **Cert Ver's rows** are recognised by the submission link on the learner's name (read with `valueRenderOption=FORMULA`). The link identifies one learner's submission for one assignment.
- **Rows typed by hand** have no link and are recognised by (classroom, course, learner), normalised.
- **One row per turn-in:** every row Cert Ver writes records the turn-in it covers (South African time) inside the learner-name link formula as `&T(N("2026-09-09 05:26"))`, which shows nothing in the cell. Rows written 15 Oct kept it at the end of Notes; on 2026-10-19 it was moved into the link when those Notes were cleaned up. A submission is skipped when a row matches its latest turn-in exactly, so a resubmission gets a new row and a re-run of the same turn-in is a no-op.
- **Rows without that note** (typed by hand, or written before the note existed) cover every turn-in up to the row's Date: a row dated on or after the latest turn-in counts as logged. Counting rows against turn-ins doesn't work, because learners resubmitted before Cert Ver existed (found on the first live run, 2026-10-15).
- **Issues:** an Ungraded course is recognised by (classroom, issue), so it's logged once.
- The same check runs again right before writing, against a fresh read.

### 5.4 Writing

- First free row = max(4, last non-empty row in A:H + 1), computed from the same read. We **don't use `values.append`**, because its table detection is unreliable with header blocks and dropdown-formatted empty rows.
- All rows for all tabs go out in **one `values.batchUpdate`** (`valueInputOption=USER_ENTERED`). That's one write request per run regardless of volume.
- Race protection: re-read the tab right before the write. Phase 1 assumes one runner at a time, and the CLI holds a local lock file.
- **Quotas:** the Sheets API allows about 300 requests/min per project and 60/min per user per project. A run uses roughly 5–10 Sheets requests, so batching keeps us far below that.
- `--dry-run` performs every read (including validation checks) and prints the exact rows and target cells, with optional `--csv out.csv`. It never calls a Sheets write method.

---

## 6. Error handling, retries and quotas

| Failure | Handling |
|---|---|
| Google 429 / 5xx / connection errors | `tenacity` exponential backoff with jitter (max 5 attempts) around every API call; honour `Retry-After` |
| Google 403 `insufficientPermissions` | Fail fast with the missing scope named. `doctor` detects this ahead of time |
| Drive 403/404 on an attachment | That submission becomes **Needs review**, "Attachment not accessible"; the run continues |
| Gemini 429/5xx/network | SDK retries (4 attempts); then *transient*: no row, retried next run |
| Gemini 401/403/404 (key, access, model) | Run stops before writing |
| Gemini block / `MAX_TOKENS` / schema mismatch / 400 on the file | **Needs review**, never Pass |
| Unknown dropdown value / missing tab / header mismatch | **Abort before writing**, with a clear message |
| Partial failure mid-run | Verification results are cached, so a re-run resumes cheaply. Sheet writes are a single batch, so they're effectively all-or-nothing |

Other operational points:

- **Classroom quotas:** per-project and per-user limits are visible in Cloud Console. We paginate (max `pageSize`), request only the needed `fields`, and process submissions one at a time in Phase 1. Parallel Drive downloads and Gemini calls, or the Batch API, can come in Phase 2 if runs get slow.
- **Cost guard:** `--max-verifications N` and an estimated-cost line in the run summary.
- **Run summary** (stdout + `.certver/runs/<timestamp>.json`) contains counts per action and outcome, skipped reasons, issues and errors. The JSON omits learner images.
- **Logging:** structured, without file contents. Learner names appear only at debug level.

---

## 7. Repository layout

```
Certificate-Verification/
├── pyproject.toml            # uv-managed; console script `certver`
├── uv.lock
├── .env.example
├── .gitignore                # .env, secrets/, .certver/, tests/eval/data/
├── README.md
├── config/
│   └── rules.yaml            # skip patterns, thresholds, course aliases,
│                             # reason-code→dropdown mapping, comment templates
├── docs/
│   └── ARCHITECTURE.md
├── src/certver/
│   ├── cli.py                # Typer: auth login | doctor | scan | eval
│   ├── settings.py           # pydantic-settings (.env)
│   ├── rules.py              # rules.yaml schema + loader
│   ├── models.py             # Pydantic: Course, CourseWork, Submission, Attachment,
│   │                         # Extraction, Verdict, Outcome, Assessment, Decision
│   ├── pipeline.py           # scan orchestration, notes, batched write, run lock
│   ├── evaluate.py           # golden-set runner (`certver eval`)
│   ├── cache.py              # SQLite extraction cache (observations only, no files)
│   ├── doctor.py             # read-only environment checks
│   ├── prompts/
│   │   └── verify_v1.md      # versioned system prompt
│   ├── workspace/            # Google API adapters (named to avoid shadowing `google.*`)
│   │   ├── auth.py
│   │   ├── retry.py
│   │   ├── classroom.py
│   │   ├── drive.py
│   │   └── sheets.py
│   ├── selection/
│   │   └── rules.py          # §3 as pure functions
│   ├── verify/
│   │   ├── media.py          # pre-checks: file type, HEIC/Docs conversion, size limits
│   │   ├── vision.py         # Gemini (google-genai) call + parsing
│   │   ├── matching.py       # rapidfuzz + aliases
│   │   ├── decide.py         # verdicts → outcome, reason, suggested comment
│   │   └── submission.py     # one submission: fetch → extract (cached) → decide
│   └── sheet/
│       ├── schema.py         # validation discovery + mapping check
│       └── tracker.py        # My Classrooms mapping, keys, row placement, sanitising
└── tests/
    ├── factories.py          # test data shaped like Classroom API responses
    ├── unit/                 # selection table, matching, decide, media, tracker, vision
    ├── integration/          # scan pipeline against in-memory Classroom + sheet fakes
    └── eval/data/            # golden set (git-ignored; learner data)
```

Testing approach: the Google and Gemini clients sit behind small `Protocol` interfaces. Unit and integration tests use in-memory fakes with data shaped like the real API responses. No test touches the network or real learner data.

### Stack review (changes to your proposal)

| Proposal | Verdict |
|---|---|
| Python 3.12 + uv, Typer, Pydantic, pytest | ✅ Keep |
| google-api-python-client + google-auth-oauthlib | ✅ Keep. We skip `gspread` because we need data-validation metadata, which the raw API exposes directly |
| rapidfuzz | ✅ Keep, for names and courses, behind a matcher with an alias table |
| The model returning `name_match / course_match / completed / confidence` | ⚠️ **Change:** the model returns *observations* (§4.2) and code decides (§4.4). Self-reported confidence is poorly calibrated and makes "no silent Pass" hard to guarantee or test |
| Recorded/mocked responses | ✅ Keep, via Protocol fakes rather than VCR (httplib2 doesn't record cleanly) |
| **Add** | `pydantic-settings`, `tenacity`, `pillow` + `pillow-heif`, `rich` (dry-run tables), `google-genai` SDK |
| Phase 2 on GitHub Actions | ⚠️ Prefer **Cloud Run Job + Cloud Scheduler + Secret Manager**: Google-native, stores the refresh token or SA key properly, and keeps learner data in one cloud. GitHub Actions works but puts a broad-scope Google token in repo secrets |

---

## 8. Phased roadmap

### Phase 1: read, verify, write (CLI)

1. Scaffold, `certver auth login`, `certver doctor` (scopes, classroom access, tab and validation discovery).
2. Classroom reader + selector, with a dry-run listing of what *would* be checked.
3. Drive download + media normalisation.
4. Gemini extraction + matchers + decision engine.
5. Golden-set eval and threshold calibration. **Gate: 0 false Passes.**
6. Sheet writer (dry-run first, then live on a **copy** of the tracker, then the real tracker).

*Exit criteria:* a marker runs `certver scan --classroom X` and gets correct, non-duplicated rows. Re-running is a no-op.

### Phase 2: scheduling and reporting

*Status: built and tested locally (2026-10-14); not yet deployed.*

```mermaid
flowchart LR
    SCH["Cloud Scheduler<br/>weekdays 07:00 & 13:00 SAST"] -->|run| JOB["Cloud Run Job<br/>certver scan"]
    SM["Secret Manager<br/>Google token · Gemini key"] --> JOB
    JOB --> CL[Classroom / Drive<br/>read-only]
    JOB --> GEM[Gemini API]
    JOB --> TR["Tracker<br/>Marking logs · Issues · Runs"]
    JOB -->|exit ≠ 0| MON["Cloud Monitoring<br/>email alert"]
```

- **Job:** the same `certver scan` CLI, packaged by `Dockerfile` and deployed by `deploy/deploy.sh` (Cloud Build from source). One task, no automatic retries (the next scheduled run is the retry), 1 h timeout. Region `africa-south1` (Johannesburg) by default.
- **Identity:** still Wandile's OAuth refresh token, stored in Secret Manager and mounted read-only. Only the `certver-runner` service account can read it. Google refresh tokens don't rotate, so a read-only file works. DWD stays a later option if a Workspace admin approves it.
- **Run report:** a **Runs** tab gets one row per live run: start time, duration, status (OK / Completed with errors / Stopped early / Failed), checked, Pass/Fail/Needs review counts, already logged, issues, Gemini calls, and notes (the first errors). Failed runs are recorded too, as far as the tracker is reachable. Add the tab with `certver tracker add-runs-tab`.
- **Alerting:** `scan` exits non-zero on a failure or any per-submission error. That fails the Cloud Run execution, and a Cloud Monitoring policy emails `ALERT_EMAIL`. A revoked or expired Google token shows up this way: re-run `certver auth login` locally, then `deploy/deploy.sh` to upload it.
- **State:** each execution starts with an empty cache. That's fine, because already-logged turn-ins are skipped using the sheet keys before any Gemini call. Don't run a local live scan during a scheduled run: the run lock is per machine. The re-read of keys just before writing guards against most overlaps.
- **"Run check now" button:** an Apps Script menu in the tracker (`apps_script/`) starts the same Cloud Run job through the Cloud Run API, as the person clicking. Only people granted Cloud Run Invoker on the job (`RUN_CHECK_MEMBERS` in `deploy/deploy.sh`) can start a check. It refuses to start while an execution is still running. That also avoids two runs writing to the tracker at once, because the scan's own lock only covers one machine.
- **Deferred:** Gemini batch mode. Volumes are small and sequential calls are fine; batch would add up-to-24 h latency.

### Phase 3: review UI (only if needed)

- A small web view of Needs-review items, showing the attachment side by side with the extraction and a one-click outcome that writes to the sheet.
- Feedback loop: reviewer decisions grow the golden set and the alias table.

---

## 9. Open questions

Answers will be folded back into this document and `rules.yaml`.

### Resolved (2026-10-14)

| # | Question | Decision |
|---|---|---|
| — | Grade scale | Binary: Pass = 100, Fail = 0. Needs review = no grade (§4.4) |
| 1 | "Needs review" in the dropdown? | **Yes**, it exists. Exact spelling is read from the sheet's validation |
| 2 | Account type | **Google Workspace, `umuzi.org`**. Internal consent screen; DWD possible later (§2.2) |
| 3 | Hidden key column H | Approved, then **withdrawn** (2026-10-15): the sheet's structure must not change. Rows are recognised by the submission link instead (§5.3) |
| 4 | Multiple attachments | Left to the architect: one attachment must carry all three proofs; evidence split across attachments → Needs review (§4.4) |
| 2b | Coordinator account | **`Wandile.shabangu@umuzi.org`** (set as `GOOGLE_ACCOUNT` in `.env`) |
| 11 | POPIA | **Approved** by the project owner (data-processing authority) on 2026-10-14: learner names and submission images may be sent to an AI API for verification (originally Anthropic; **switched to the Google Gemini API on 2026-10-14**, see Q11b). Downloaded files are not kept after verification |
| 11b | Gemini tier | **Paid tier only** (project owner, 2026-10-14). Learner data may be sent to Gemini for verification, but **not** through the free tier. The key's Google Cloud project must have billing enabled (AI Studio shows the tier per key). On the paid tier Google does not use the content to improve its products. **Confirmed by the owner (2026-10-14): the key in use is on the paid tier** |
| 16 | Marking-guide rules | Initials only, a cut-off name, or a blurry/cropped screenshot → **Fail**, as the tracker's "How to use" tab says (owner, 2026-10-15). Genuinely ambiguous cases stay "Please review" |
| 17 | Needs review in the sheet | Outcome left **blank** with Notes starting "Please review: …"; the row isn't counted as marked until a marker sets it |
| 15 | Grading in Classroom | **Grade and return automatically** (owner, 2026-10-14), replacing the original read-only rule. Possible only on assignments Cert Ver creates; Needs review is never auto-graded (§4.6) |
| 6 | Draft grade other than 100 | Implied by binary grading: draft 0 is checked and flagged like draft 100; any other draft is flagged as invalid (§3.2) |

### Still open

**Pending access (doesn't block scaffolding; discovered by `certver doctor`):**

5. **"My Classrooms" format, Marking log tab names, Issues tab columns.** These will be confirmed once access to the classrooms and tracker is granted. Until then the code reads them through config (`rules.yaml`), not hard-coded names.

**Remaining:**

2c. **Co-teacher access and admin:** Can the coordinator account be added as co-teacher on all in-scope classrooms (`doctor` lists what it can see)? Who is the umuzi.org Workspace admin, in case the app must be marked as trusted (and for DWD in Phase 2)?

**Defaults I will use unless you say otherwise:**

7. **Date column:** run date (default) or the learner's turn-in date?
8. **Hand-logged rows** without a key: default is to detect probable duplicates and *not* write. Is that right?
9. **"Hands-on Practice":** matched on the course name only, or on the assignment title too?
10. **Model/cost:** Default is `gemini-3.5-flash`. Is there a monthly budget?
12. **Golden set:** Can markers supply about 50–100 past submissions with their verdicts for calibration?
13. **SAP course renames:** Is there an existing list of old → new course titles to seed the alias table?
14. **Credly/badge links:** Learners sometimes submit a link instead of a file. Keep these as Needs review (default), or should Phase 2 fetch public badge pages?
