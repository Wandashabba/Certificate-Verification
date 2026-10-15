# Certificate Verification (Cert Ver)

Checks learners' SAP course-completion submissions in Google Classroom and logs the results in the `SAP_Verification_Tracker_v3` sheet. On assignments Cert Ver created itself, it also grades (Pass = 100, Fail = 0) and returns the work. Needs review always waits for a marker. Google doesn't let any app grade assignments made in the Classroom website, so on those a marker grades as before.

```sh
uv run certver assignment create -c "Cohort A" --title "SAP Analytics Cloud Basics" --due 2026-11-30
uv run certver assignment list -c "Cohort A"     # which assignments Cert Ver can grade
```

Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Business rules (skip lists, dropdown values, comments, thresholds): [config/rules.yaml](config/rules.yaml).

> Status: Phase 1 working live against a sandbox tracker (waiting for classrooms). Phase 2 scheduling is built but not yet deployed.

## One-time setup

You need a umuzi.org Google account that can create a Cloud project, plus the coordinator account (`GOOGLE_ACCOUNT` in `.env`).

1. **Create a Google Cloud project** inside the **umuzi.org** organisation.
2. **Enable APIs:** Google Classroom API, Google Drive API, Google Sheets API.
3. **OAuth consent screen:** set *User type* to **Internal**. No scopes need adding here. Then go to *Credentials → Create credentials → OAuth client ID → Desktop app*, download the JSON, and save it as `secrets/client_secret.json`.
4. If umuzi.org restricts third-party apps, ask a Workspace admin to mark the OAuth client as **Trusted** under *Admin console → Security → API controls*.
5. **Access for the coordinator account:**
   - Add it as a **co-teacher** on every classroom Cert Ver should check.
   - Share the tracker sheet with it as **Editor**.
6. **Local install** (needs [uv](https://docs.astral.sh/uv/)):

   ```sh
   cp .env.example .env        # then fill in TRACKER_SPREADSHEET_ID and GEMINI_API_KEY
   uv sync
   uv run certver auth login   # sign in as the coordinator account
   uv run certver doctor       # read-only checks; fix anything marked FAIL
   ```

No access to the real tracker yet? Create a sandbox with the same layout. It is owned by the signed-in account, and its ID is saved to `.env`:

```sh
uv run certver tracker create-sandbox --marker Wandile   # repeat --marker for each marker
```

`doctor` prints the tracker's tabs, the first rows of *My Classrooms* and *Issues*, and the live Outcome/Reason dropdown values. Use that output to finish the `TODO`s in `config/rules.yaml`.

### Gemini API key

Create the key in [Google AI Studio](https://aistudio.google.com/apikey) under a Google Cloud project with **billing enabled** (paid tier). The project owner requires this (2026-10-14): learner data may be sent to Gemini, but not through the free tier, where Google may use content to improve its products. In AI Studio, the API keys page shows each key's tier. `doctor` checks that the key works and that the model exists, but it can't see the billing tier.

## Running

```sh
uv run certver scan --dry-run                 # verify everything, print rows, write nothing
uv run certver scan --dry-run -c "Cohort A"   # one classroom (ID or part of its name)
uv run certver scan --dry-run --csv out.csv   # also save the rows for review
uv run certver scan                           # verify and write to the tracker
```

- A live `scan` refuses to write if any Outcome/Reason value in `config/rules.yaml` is missing from the sheet's dropdowns. Run `doctor` and fill in the `TODO`s first.
- Re-running is safe. Each turn-in is logged once (recognised by the submission link on the learner's name), and a resubmission gets a new row. Cert Ver only adds rows; it never changes the sheet's columns or tabs.
- Gemini results are cached in `.certver/cache.db` (observations only, no files), so a dry run followed by a live run doesn't pay twice. `--max-verifications` caps Gemini calls per run (default 200).
- Temporary failures (Drive or Gemini outages) write no row; the next run retries them. A run summary is saved to `.certver/runs/`.

### Before go-live: the golden set

Put past submissions with the marker's verdict in `tests/eval/data/` (git-ignored) and list them in a CSV:

```csv
file,given_name,family_name,assignment,expected
shots/001.png,Thandi,Nkosi,SAP Analytics Cloud Basics,Pass
```

Then run `uv run certver eval tests/eval/data/cases.csv`. The go-live bar is **zero false Passes**. Tune `thresholds` and `course_aliases` in `rules.yaml` until it holds.

## Scheduled runs (Phase 2)

`deploy/deploy.sh` deploys `certver scan` as a Cloud Run Job. Cloud Scheduler runs it on weekdays at 07:00 and 13:00 (Africa/Johannesburg). The Google token and Gemini key go into Secret Manager, and failed runs trigger an email alert. Every live run (local or scheduled) adds a summary row to the tracker's **Runs** tab (`certver tracker add-runs-tab` creates it).

```sh
docker build -t certver:local .                          # optional: test the image locally
ALERT_EMAIL=you@umuzi.org ./deploy/deploy.sh             # needs gcloud + billing on the project
gcloud run jobs execute certver-scan --region africa-south1 --wait   # run once now
```

Markers can also start a check from the tracker itself: a **Cert Ver → Run check now** menu, set up as described in [apps_script/README.md](apps_script/README.md).

The script is safe to re-run: re-run it after `certver auth login` to upload a new token, or after changing `config/rules.yaml` (the rules are baked into the image).

## Development

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check .
node --test apps_script/test/*.test.mjs        # the tracker's Cert Ver menu
```

Secrets (`.env`, `secrets/`) and local run data (`.certver/`) are git-ignored. Never commit learner data.
