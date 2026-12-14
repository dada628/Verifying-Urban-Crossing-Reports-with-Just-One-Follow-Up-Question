// Run against the compiled TypeScript boundary, with the server's real fixture output.
const assert = require('node:assert/strict')
const path = require('node:path')
const [build, data] = process.argv.slice(2).map(x => path.resolve(x))
const {matchesRanking} = require(path.join(build, 'app/ranking.js'))
const {plan, receipt} = require(path.join(data, 'competition.json'))
const {rows} = require(path.join(data, 'probe.json'))
assert(matchesRanking(plan, receipt))
let accepted = 0
function raw(order) {
  const a = structuredClone(plan)
  for (const s of a.ranking.scores) s.normalized_from_order = [...order]
  return a
}
for (const [order] of rows) {
  if (matchesRanking(raw(order), receipt)) accepted++
}
console.log('Browser contract accepted', accepted, '/', rows.length, 'inputs')
assert.equal(accepted, 528)
for (const bad of [['T', 'LN', 'R', 'R'], ['L0', 'LN', 'T', 'R', 'UNKNOWN'], []]) {
  assert.equal(matchesRanking(raw(bad), receipt), false)
}
for (const tamper of [
  r => r.scores[1].normalized_from_order.reverse(),
  r => r.scores[0].branch_matrix[0].full_actions.reverse(),
  r => r.scores[1].branch_matrix[0].gain++,
  r => r.scores[2].branch_matrix.at(-1).remaining_actions.pop(),
  r => r.winner = 'q_works_scope',
]) {
  const a = structuredClone(plan)
  tamper(a.ranking)
  assert.equal(matchesRanking(a, receipt), false)
}
console.log('PASS 8 rejections: missing, unknown, empty, provenance, matrix order, gain, fallback, winner')
