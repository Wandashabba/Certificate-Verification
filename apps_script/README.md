# "Run check now" button

This adds a **Cert Ver** menu to the tracker sheet with two items:

- **Run check now** starts the same Cloud Run job the weekday schedule runs. It refuses to start while a check is already running, and it asks for confirmation first.
- **Show last run** shows the latest row of the Runs tab.

It only works once Phase 2 is deployed (`deploy/deploy.sh`).

## Who can use it

Anyone who can edit the tracker sees the menu. Only people with the **Cloud Run Invoker** role on the `certver-scan` job can start a check; everyone else gets "Your Google account isn't allowed to start checks". Grant access when deploying:

```sh
RUN_CHECK_MEMBERS="user:wandile.shabangu@umuzi.org,group:markers@umuzi.org" \
ALERT_EMAIL=you@umuzi.org ./deploy/deploy.sh
```

## One-time setup (about 5 minutes, done by the coordinator)

1. Open the tracker, then **Extensions → Apps Script**.
2. Replace the contents of `Code.gs` with [Code.gs](Code.gs).
3. Go to **Project Settings** (gear icon) and tick **Show "appsscript.json" manifest file in editor**. Then replace that file's contents with [appsscript.json](appsscript.json).
4. Still in Project Settings, under **Google Cloud Platform (GCP) Project**, click **Change project** and enter the project *number* of `certification-verifier-511612`. The number is on the Cloud Console dashboard. This lets the script call Cloud Run.
5. Click **Save**, then reload the tracker. The **Cert Ver** menu appears after a few seconds.
6. The first time someone clicks **Run check now**, Google asks them to allow the script to see the spreadsheet and Google Cloud. This is a one-off.

If you change `CERTVER` (project, region or job name) in `deploy/deploy.sh`, change the same values at the top of `Code.gs`.

## Tests

```sh
node --test apps_script/test/*.test.mjs
```
