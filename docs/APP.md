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

## Where the app keeps its records

`APP_STORE=sheet` (in `.env`, and always when hosted) keeps history, follow-ups, uploads,
payouts, fixes and the activity log in hidden "App ·" tabs of the tracker sheet. Nothing is
lost when the server restarts and there is no database to pay for. The laptop and the
hosted app then share the same records. `APP_STORE=sqlite` keeps them in
`.certver/app.db` on this computer only.

The tracker sheet itself is unchanged: people who prefer the sheet keep using it. The
refresh never touches the hidden tabs.

## Hosting for the team (Google Cloud Run, free tier)

At this size it fits Cloud Run's free tier (one instance, scales to zero when nobody is
using it). Secret Manager costs a few cents a month.

One-off setup, by someone with access to the `certification-verifier-511612` project:

1. Install and sign in to the Google Cloud CLI:
   `brew install --cask google-cloud-sdk` then `gcloud auth login`.
2. Find the app's address. It will be
   `https://xa-tracker-<project number>.africa-south1.run.app`; the number comes from
   `gcloud projects describe certification-verifier-511612 --format='value(projectNumber)'`.
3. Google sign-in: in Google Cloud console > APIs & Services, set the OAuth consent screen
   to **Internal** (Umuzi accounts only), then create an OAuth client of type
   **Web application** with redirect URI `<app address>/oauth2callback`.
4. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and fill in the
   address, the client ID and secret, and a long random `cookie_secret`.
5. Copy `config/access.yaml.example` to `secrets/access.yaml` and list the coordinators and
   facilitators (with their cohorts).
6. Run `./deploy/deploy-app.sh`. It stops if sign-in or the access list is missing, so
   learner data is never online without sign-in.

## POPIA

- Learner data stays in Google (Classroom, the sheet) and in `.certver/app.db`. Neither the
  database nor uploads are committed.
- Viewing a learner, exporting a CSV, saving or approving an upload, logging a follow-up,
  marking a payout and fixing data are all written to the activity log with who and when.
- Uploaded data is never mixed into the numbers. Approved uploads show on the learner's
  page, labelled as typed up outside Classroom.
