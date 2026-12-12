const test = require('node:test');
const assert = require('node:assert/strict');
require('../data/notes.js');
require('../data/labels.js');
const engine = require('../engine.js');

const notes = globalThis.OSM_SNAPSHOT.notes;
const { training, evaluation } = globalThis.OSM_LABELS;
const model = engine.train(notes, training);
const note = id => notes.find(item => item.id === id);

test('Frozen source and labels are usable offline and disjoint', () => {
  const ids = notes.map(item => item.id);
  assert.equal(ids.length, 111);
  assert.equal(new Set(ids).size, ids.length);
  assert.equal(new Set(notes.map(item => item.text.toLowerCase().replace(/\s+/g, ' '))).size, ids.length);
  for (const id of Object.keys(evaluation)) {
    assert.ok(note(Number(id)));
    assert.equal(Object.hasOwn(training, id), false);
  }
});

test('Visibility of the later discussion cannot change an assessment', () => {
  const item = note(3670671);
  const initial = engine.assess(item, model);
  const altered = { ...item, thread: [{ event: 'commented', text: 'The conclusion should be footpaths only.' }] };
  assert.deepEqual(engine.assess(altered, model), initial);
  assert.equal(initial.recommendation, 'time');
  assert.equal(engine.fixedDecision(initial), 'access');
});

test('Direction, object, and proposed changes take distinct paths', () => {
  assert.equal(engine.assess(note(1030690), model).recommendation, 'direction');
  assert.equal(engine.assess(note(5503999), model).recommendation, 'object');
  assert.equal(engine.assess(note(2700716), model).recommendation, 'time');
  assert.equal(engine.assess(note(5643106), model).status, 'ready');
  assert.equal(engine.assess(note(5604569), model).status, 'review');
});

test('An AI import keeps only the current note and traceable evidence', () => {
  const item = note(3670671);
  const analysis = engine.assess(item, model);
  const input = { noteId: item.id, field: 'time', evidence: 'certain times' };
  assert.deepEqual(engine.readSuggestion(JSON.stringify(input), item, analysis), { field: 'time', evidence: 'certain times' });
  assert.throws(() => engine.readSuggestion(JSON.stringify({ ...input, noteId: 7 }), item, analysis));
  assert.throws(() => engine.readSuggestion(JSON.stringify({ ...input, evidence: 'unrelated field from the future' }), item, analysis));
  assert.throws(() => engine.readSuggestion(JSON.stringify({ ...input, field: 'delete' }), item, analysis));
  assert.throws(() => engine.readSuggestion('null', item, analysis));
});

test('An unknown answer remains unresolved and exports a local review draft', () => {
  const item = note(3670671);
  const analysis = engine.assess(item, model);
  const unresolved = engine.draftFor(item, analysis, 'time', '时间仍未知');
  assert.ok(unresolved.remaining.includes('生效时间'));
  assert.equal(unresolved.state, '待人工核验');
  assert.equal(unresolved.evidence, 'certain times');
  const answered = engine.draftFor(item, analysis, 'time', '按时段限制');
  assert.equal(answered.remaining.includes('生效时间'), false);
  assert.equal(answered.remaining.includes('通行对象与限制'), true);
  assert.throws(() => engine.draftFor(item, analysis, 'time', ''));
  assert.throws(() => engine.draftFor(item, analysis, 'ready'));
});

test('All benchmark totals can be recomputed from individual decisions', () => {
  const result = engine.evaluate(notes, evaluation, model);
  assert.equal(result.total, 38);
  assert.equal(result.fixed, result.rows.filter(row => row.fixed === row.expected).length);
  assert.equal(result.adaptive, result.rows.filter(row => row.adaptive === row.expected).length);
  assert.equal(result.falseReady, result.rows.filter(row => row.adaptive === 'ready' && row.expected !== 'ready').length);
  assert.deepEqual(engine.evaluate(notes, evaluation, model), result);
});
