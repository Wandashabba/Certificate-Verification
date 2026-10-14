/**
 * Cert Ver menu for the tracker sheet: "Run check now" and "Show last run".
 *
 * "Run check now" starts the same Cloud Run job the weekday schedule runs, using the
 * signed-in person's Google account. They need the Cloud Run Invoker role on the job
 * (deploy/deploy.sh grants it to RUN_CHECK_MEMBERS). Setup: apps_script/README.md.
 */

const CERTVER = {
  projectId: 'certification-verifier-511612',
  region: 'africa-south1',
  job: 'certver-scan',
  runsTab: 'Runs',
};

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('Cert Ver')
    .addItem('Run check now', 'runCheckNow')
    .addItem('Show last run', 'showLastRun')
    .addToUi();
}

function runCheckNow() {
  const ui = SpreadsheetApp.getUi();

  const list = callRunApi_('get', jobUrl_() + '/executions?pageSize=5');
  if (list.code >= 300) {
    ui.alert('Could not start the check', explainError_(list.code), ui.ButtonSet.OK);
    return;
  }
  const running = findRunning_(list.body.executions);
  if (running) {
    ui.alert(
      'A check is already running',
      'It started at ' + formatTime_(running.createTime) + '. New rows appear in the ' +
        'marking logs, and a summary in the ' + CERTVER.runsTab + ' tab, when it finishes.',
      ui.ButtonSet.OK
    );
    return;
  }

  const answer = ui.alert(
    'Run a check now?',
    'Cert Ver will check new submissions in Google Classroom and add rows to the ' +
      'marking logs. This usually takes a few minutes.',
    ui.ButtonSet.OK_CANCEL
  );
  if (answer !== ui.Button.OK) return;

  const started = callRunApi_('post', jobUrl_() + ':run');
  if (started.code >= 300) {
    ui.alert('Could not start the check', explainError_(started.code), ui.ButtonSet.OK);
    return;
  }
  SpreadsheetApp.getActive().toast(
    'Check started. New rows appear when it finishes; see the ' + CERTVER.runsTab + ' tab.',
    'Cert Ver',
    10
  );
}

function showLastRun() {
  const ui = SpreadsheetApp.getUi();
  const sheet = SpreadsheetApp.getActive().getSheetByName(CERTVER.runsTab);
  const values = sheet ? sheet.getDataRange().getDisplayValues() : [];
  ui.alert('Last Cert Ver run', lastRunSummary_(values), ui.ButtonSet.OK);
}

// --- helpers (pure ones are unit-tested in apps_script/test) --------------------------

function jobUrl_() {
  return 'https://run.googleapis.com/v2/projects/' + CERTVER.projectId + '/locations/' +
    CERTVER.region + '/jobs/' + CERTVER.job;
}

function callRunApi_(method, url) {
  const response = UrlFetchApp.fetch(url, {
    method: method,
    contentType: 'application/json',
    payload: method === 'post' ? '{}' : undefined,
    headers: { Authorization: 'Bearer ' + ScriptApp.getOAuthToken() },
    muteHttpExceptions: true,
  });
  const text = response.getContentText();
  return { code: response.getResponseCode(), body: text ? JSON.parse(text) : {} };
}

/** The newest execution that hasn't finished, or null. */
function findRunning_(executions) {
  return (executions || []).find(function (e) { return !e.completionTime; }) || null;
}

function explainError_(code) {
  if (code === 401 || code === 403) {
    return 'Your Google account isn\'t allowed to start checks. Ask the Cert Ver ' +
      'coordinator to add you.';
  }
  if (code === 404) {
    return 'The scheduled check isn\'t set up yet. Ask the Cert Ver coordinator.';
  }
  if (code === 429) {
    return 'Too many requests right now. Try again in a minute.';
  }
  return 'Google Cloud returned an error (' + code + '). Try again in a few minutes; ' +
    'if it keeps happening, tell the Cert Ver coordinator.';
}

/** A readable summary of the last row of the Runs tab (header row first). */
function lastRunSummary_(values) {
  if (!values || values.length < 2) return 'No runs recorded yet.';
  const header = values[0];
  const row = values[values.length - 1];
  const get = function (name) { return row[header.indexOf(name)] || ''; };
  const lines = [
    'Started: ' + get('Started') + ' (' + get('Duration (s)') + ' s)',
    'Status: ' + get('Status'),
    'Checked: ' + get('Checked') + ' — Pass ' + get('Pass') + ', Fail ' + get('Fail') +
      ', Needs review ' + get('Needs review'),
  ];
  if (get('Notes')) lines.push('Notes: ' + get('Notes'));
  return lines.join('\n');
}

function formatTime_(iso) {
  return Utilities.formatDate(new Date(iso), 'Africa/Johannesburg', 'HH:mm');
}
