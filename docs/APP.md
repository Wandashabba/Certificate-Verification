# XA Tracker web app

The app sits on top of the XA Gig & Learner Tracker sheet. `certver cohorts` builds the
sheet from Google Classroom; the app reads the sheet, so both always show the same numbers.
The app keeps its own records in `.certver/app.db` (git-ignored, it holds learner names):
daily history, follow-ups, uploads, payouts marked paid, data fixes and an activity log.

## Run it on your computer

    uv sync --extra app
    uv run certver app            # opens http://localhost:8501

On your own computer there is no sign-in: you are the coordinator.

## Pages

| Page | What it is for |
|---|---|
| Overview | Headline numbers, completion by cohort, retention, trend over time. Tiles and rings open the page behind them. |
| Follow-ups | At-risk and watch learners, most missing first. Log a call, message or meeting on each card. |
| Learners | One learner: where they stand, their follow-ups, every piece of work with a link to Classroom. |
| Cohorts | Each cohort and block, the change in completion this week, work items. |
| Payouts | Milestone payments learners are eligible for. Tick Paid once finance has paid. |
| Data | Checks (merge duplicate accounts, confirm cohort), uploads (saved as not verified, approved by a coordinator), the weekly digest, and the activity log. |

Addresses are shareable: `learners?key=…`, `cohorts?cohort=…`, `follow-ups?cohort=…&risk=Watch`.

## Every morning

`certver cohorts` saves that day's numbers, which is where the trend comes from. To run it
every morning on this Mac:

    uv run certver schedule              # shows the job
    uv run certver schedule --install    # turns it on (06:00)

## Weekly digest

    uv run certver digest

Prints at risk per cohort, who is new, who recovered, and who has no follow-up logged. It
sends nothing. The same text is on the Data page.

## Hosting for the team (not done yet)

Needs: a Google Cloud project, an OAuth client for sign-in, and a decision on where the
app's records live.

1. **Records.** On Cloud Run the container's disk is wiped on restart. Either run one
   instance with a mounted volume for `/data`, or move the store to Cloud SQL (Postgres).
   `src/certver/store.py` is the only file that talks to the database.
2. **Sign-in.** Create an OAuth client (Web application) in Google Cloud, with redirect URI
   `https://<app-url>/oauth2callback`. Copy `.streamlit/secrets.toml.example` to
   `.streamlit/secrets.toml` and fill it in. With that file present the app asks everyone
   to sign in with their Umuzi Google account.
3. **Who may use it.** Copy `config/access.yaml.example` to `secrets/access.yaml`.
   Coordinators see everything and can fix data, approve uploads and mark payouts.
   Facilitators see only their cohorts. Anyone not listed is turned away.
4. **Build and deploy** with `Dockerfile.app`, mounting the Google token, `secrets.toml`
   and `access.yaml` from Secret Manager.

## POPIA

- Learner data stays in Google (Classroom, the sheet) and in `.certver/app.db`. Neither the
  database nor uploads are committed.
- Viewing a learner, exporting a CSV, saving or approving an upload, logging a follow-up,
  marking a payout and fixing data are all written to the activity log with who and when.
- Uploaded data is never mixed into the numbers. Approved uploads show on the learner's
  page, labelled as typed up outside Classroom.
