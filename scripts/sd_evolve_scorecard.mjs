// Read the actual events of a completed WorkSwarm program experiment. No model
// calls, executable imports from the experiment, or inference of missing events.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import assert from "node:assert/strict";
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [upstream, jobFile, contentFile, output] = process.argv.slice(2);
if (!output) throw new Error("Usage: node sd_evolve_scorecard.mjs <upstream> <job.json> <delivered-file-or-dash> <new-dir>");
const pin = "a9c6b3c404a31e07f565060b6f34fed5725d3d48";
const git = (...args) => execFileSync("git", ["-C", upstream, ...args], {encoding:"utf8"}).trim();
assert.equal(git("rev-parse", "HEAD"), pin);
const helper = "test/helpers/evolve-result.mjs";
assert.equal(git("status", "--porcelain", "--", helper), "");
const {evolutionScorecard, deliveryOutcome} = await import(pathToFileURL(resolve(upstream, helper)));
const job = JSON.parse(readFileSync(jobFile, "utf8"));
const events = job.engineEvents;
assert.ok(job.id && job.scorecard && Array.isArray(events));
assert.ok(["puct","open"].includes(job.method));
assert.ok(["succeeded", "budget_exhausted"].includes(job.searchStatus));
const run = {id:job.id, status:job.searchStatus, goal:{scorecard:job.scorecard}};
const finished = events.filter(e => e.event.type === "search_finished");
assert.equal(finished.length, 1, "one persisted engine termination required");
const last = finished[0].event;
assert.ok(last.status === run.status || (run.status === "budget_exhausted" && last.status === "stopped"));
assert.equal(last.bestNodeIndex, job.winner);
const delivery = deliveryOutcome(run, last.bestNodeIndex);
const score = evolutionScorecard(run, events);
let code;
if (!delivery.skipped) {
  const expansion = events.findLast(r => r.event.type === "expanded" && r.event.nodeIndex === job.winner);
  const expected = expansion?.event.codeHash?.replace(/^sha256:/, "");
  assert.ok(expected, "winning expansion has no content hash");
  assert.notEqual(contentFile, "-", "must supply the actual artifact");
  code = readFileSync(contentFile);
  assert.ok(code.toString("utf8").trim());
  assert.equal(createHash("sha256").update(code).digest("hex"), expected, "artifact mismatch");
  assert.equal(job.nodes.find(n => n.index === job.winner)?.sha, expected, "recorded node mismatch");
  delivery.sha256 = expected;
} else {
  assert.equal(contentFile, "-", "unexpected delivery");
}
mkdirSync(output);
const save = (name, value) => writeFileSync(join(output,name),JSON.stringify(value,null,2));
save("quality-scorecard.json", score);
save("evolve-events.json", events);
save("delivery.json", delivery);
if (code) writeFileSync(join(output, "result.py"), code);
console.log(JSON.stringify({scope:"saved engine events and artifact content only",score:score.score,delivery}));
