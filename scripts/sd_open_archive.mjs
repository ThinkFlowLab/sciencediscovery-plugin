// Compare persisted WorkSwarm artifacts with the pinned OpenEvolve CI assertions.
// This is an evidence check only. Never execute archived code or infer a UI pass.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";

const [upstream, evidence] = process.argv.slice(2);
if (!evidence) throw new Error("Usage: node sd_open_archive.mjs <upstream> <evidence-directory>");
const git = (...args) => execFileSync("git", ["-C", upstream, ...args], {encoding:"utf8"}).trim();
const pin = "a9c6b3c404a31e07f565060b6f34fed5725d3d48";
assert.equal(git("rev-parse", "HEAD"), pin);
const helper = "test/helpers/evolve-result.mjs";
assert.equal(git("status", "--porcelain", "--", helper), "");
const {evolutionScorecard} = await import(pathToFileURL(resolve(upstream, helper)));
const read = name => JSON.parse(readFileSync(resolve(evidence, name), "utf8"));
const job = read("metrics.json");
const design = read("run-summary.json");
assert.ok(job.id && design.job.id === job.id);
assert.equal(design.algorithm,"openevolve");
assert.equal(job.method,"open");
assert.ok(["succeeded","budget_exhausted"].includes(job.searchStatus));
const events = job.engineEvents.map(record => record.event);
assert.equal(events.filter(e => e.type === "search_finished").length, 1);
const last = events.at(-1);
assert.equal(last.type,"search_finished");
assert.equal(last.bestNodeIndex, job.winner);
assert.ok(last.status === job.searchStatus ||
  (last.status === "stopped" && job.searchStatus === "budget_exhausted"));
const archived = new Map();
for (const row of read("archive.json")) {
  assert.ok(typeof row.text === "string" && row.text.trim(), "empty archived source");
  const sha = createHash("sha256").update(row.text).digest("hex");
  assert.equal(row.sha,sha,"archived source mismatch for node " + row.index);
  archived.set(sha,row.text);
}
// Keep the last record per hash, preserving insertion order, as in the spec.
const byHash = new Map();
for (const e of events) {
  if (e.type === "expanded" && typeof e.codeHash === "string" && e.codeHash) byHash.set(e.codeHash,e);
}
const candidates = [...byHash.values()].map(e => {
  const contentHash = e.codeHash.replace(/^sha256:/,"");
  const source = archived.get(contentHash);
  assert.ok(source, "unreadable expansion " + e.codeHash);
  return {nodeIndex:e.nodeIndex,parentIndex:e.parentIndex ?? null,valid:e.valid,
    hash:e.codeHash,contentHash,sourceChars:source.length,score:e.score ?? null};
});
const distinct = new Set(candidates.map(c => c.contentHash)).size;
assert.ok(distinct >= 2, "fewer than two distinct archived programs");
const score = evolutionScorecard({id:job.id,status:job.searchStatus,goal:{scorecard:job.scorecard}},job.engineEvents);
const baseline = score.baseline_gate_score;
const evaluated = events.filter(e => e.type === "evaluated").map(e => e.gateScore).filter(Number.isFinite);
const best = Number.isFinite(score.best_gate_score) ? score.best_gate_score : Math.max(...evaluated);
assert.ok(Number.isFinite(baseline) && Number.isFinite(best) && best >= baseline, "check gate scores");
const ids = new Set(candidates.map(c => c.nodeIndex));
const chosen = candidates.find(c => c.valid && (c.parentIndex === null || !ids.has(c.parentIndex)))
  ?? candidates.find(c => c.valid) ?? candidates[0];
console.log(JSON.stringify({scope:"offline archive only",pin,id:job.id,status:job.searchStatus,
  distinct,baseline,best,panelCandidate:chosen,candidates,evaluation:score},null,2));
