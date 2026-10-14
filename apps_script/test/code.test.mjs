// Unit tests for the pure helpers in Code.gs. Run: node --test apps_script/test/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const ctx = {};
vm.createContext(ctx);
vm.runInContext(readFileSync(new URL("../Code.gs", import.meta.url), "utf8"), ctx);

test("finds an unfinished execution", () => {
  const running = { name: "b", createTime: "2026-10-15T05:00:00Z" };
  assert.equal(ctx.findRunning_([running, { name: "a", completionTime: "x" }]), running);
  assert.equal(ctx.findRunning_([{ completionTime: "x" }]), null);
  assert.equal(ctx.findRunning_(undefined), null);
});

test("explains errors in plain language", () => {
  assert.match(ctx.explainError_(403), /isn't allowed/);
  assert.match(ctx.explainError_(404), /isn't set up yet/);
  assert.match(ctx.explainError_(500), /\(500\)/);
});

test("summarises the last run", () => {
  const header = ["Started", "Duration (s)", "Status", "Checked", "Pass", "Fail",
    "Needs review", "Already logged", "Issues logged", "Gemini calls", "Notes"];
  const row = ["2026-10-15 07:00", "63", "OK", "8", "2", "4", "2", "0", "1", "6", ""];
  const text = ctx.lastRunSummary_([header, row]);
  assert.match(text, /Status: OK/);
  assert.match(text, /Pass 2, Fail 4, Needs review 2/);
  assert.doesNotMatch(text, /Notes/);
  assert.equal(ctx.lastRunSummary_([header]), "No runs recorded yet.");
});

test("job URL points at the Cloud Run v2 API", () => {
  assert.equal(ctx.jobUrl_(),
    "https://run.googleapis.com/v2/projects/certification-verifier-511612/locations/africa-south1/jobs/certver-scan");
});
