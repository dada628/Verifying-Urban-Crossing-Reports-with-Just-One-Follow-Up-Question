// Independent Node check of the handbook's frozen JSON vectors.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");

const read = (name) => JSON.parse(readFileSync(join(__dirname, name), "utf8"));

function sorted(value) {
  if (Array.isArray(value)) return value.map(sorted);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.keys(value).sort().map(key => [key, sorted(value[key])]));
}

function check(title, payload, expected) {
  const hash = "sha256:" + createHash("sha256").update(JSON.stringify(sorted(payload))).digest("hex");
  assert.equal(hash, expected);
  console.log("PASS", title, hash);
}

for (const name of ["4927158-A", "5522687", "5587611", "5598799", "5625401"]) {
  const { input_fingerprint, ...input } = read("../../fixtures/replay/" + name + ".json");
  check(name, input, input_fingerprint);
  if (name === "4927158-A") {
    const delta = read("data/delta.json");
    check("4927158-B", {
      ...input,
      cutoff_utc: delta.cutoff_utc,
      allowed_segments: [...input.allowed_segments, ...delta.added_segments],
    }, delta.input_fingerprint);
  }
}
check("draft-A", read("data/t04.json"), read("data/lock.json").draft_fingerprint);
