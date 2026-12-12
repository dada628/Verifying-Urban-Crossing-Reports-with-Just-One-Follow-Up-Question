(function (root) {
  'use strict';

  function report(notes, labels, replays, engine, policy, snapshots = []) {
    const model = engine.train(notes.map(policy.initial), labels.training);
    const original = engine.evaluate(notes.map(policy.initial), labels.evaluation, model);
    const initialResults = new Map(notes.map(note => [note.id, policy.assess(policy.initial(note), model)]));
    const rows = Object.entries(labels.evaluation).map(([id, expected]) => {
      const result = initialResults.get(Number(id));
      return { id: Number(id), expected, fixed: policy.baseline(result), adaptive: result.recommendation };
    });
    const pilot = replays.map(replay => {
      const result = initialResults.get(replay.id);
      const check = (field) => {
        if (!result.candidates.some(item => item.field === field)) return '待核查';
        const answer = field === replay.field ? replay.answer : 'unknown';
        return policy.resolve(result, field, answer).state;
      };
      return { ...replay, fixed: check(policy.baseline(result)), adaptive: check(result.recommendation) };
    });
    const transfer = snapshots.flatMap(snapshot => snapshot.notes.map(note => {
      const result = policy.assess(policy.initial(note), model);
      return { id: note.id, accepted: note.accepted, fixed: policy.baseline(result), adaptive: result.recommendation };
    }));
    return {
      original: { total: original.total, fixed: original.fixed, adaptive: original.adaptive, falseReady: original.falseReady },
      rows,
      total: rows.length,
      fixed: rows.filter(row => row.fixed === row.expected).length,
      adaptive: rows.filter(row => row.adaptive === row.expected).length,
      falseReady: rows.filter(row => row.adaptive === 'ready' && row.expected !== 'ready').length,
      pilot,
      answerable: pilot.filter(row => row.answer !== 'unknown').length,
      pilotFixed: pilot.filter(row => row.fixed === '已缩小范围').length,
      pilotAdaptive: pilot.filter(row => row.adaptive === '已缩小范围').length,
      transfer,
      transferFixed: transfer.filter(row => row.accepted.includes(row.fixed)).length,
      transferAdaptive: transfer.filter(row => row.accepted.includes(row.adaptive)).length,
    };
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = { report };
  else root.NoteEvaluation = { report };
})(globalThis);
