(function (root) {
  'use strict';

  const engine = typeof module !== 'undefined' && module.exports ? require('./engine') : root.NoteEngine;
  const unknown = { label: '无法确认', action: '保留待核查，记录还缺的现场证据' };
  const questions = {
    object: {
      question: '你看到的情况对应哪个地图对象？',
      outcomes: {
        marked: { label: '当前标记处的对象', action: '核对当前对象的记录' },
        nearby: { label: '附近的另一处对象', action: '核对具体位置和对象关联' },
        absent: { label: '现场找不到这个对象', action: '复核对象是否已移除' },
      },
    },
    access: {
      question: '此处限制哪类通行者？',
      outcomes: {
        motor: { label: '仅限制机动车', action: '复核机动车通行限制' },
        cycles: { label: '机动车与骑行者受限，行人可通行', action: '分开核对机动车和骑行限制' },
        public: { label: '公众均不可通行', action: '核对公共通行与门禁要求' },
        none: { label: '三类通行者均无此限制', action: '复核是否应撤销该限制' },
        other: { label: '有其他限制组合', action: '记录受限对象和适用条件' },
      },
    },
    direction: {
      question: '同一种通行方式在哪个方向可通过？',
      outcomes: {
        one: { label: '仅一个方向', action: '核对允许通行方向的起点和终点' },
        both: { label: '两个方向均可', action: '复核现有单向记录' },
        neither: { label: '两个方向均不可', action: '复核禁止通过的原因和范围' },
      },
    },
    time: {
      question: '该通行限制在什么时间生效？',
      outcomes: {
        temporary: { label: '仅在一段日期内', action: '核对临时限制的起止日期' },
        recurring: { label: '按固定时段反复生效', action: '核对每天或每周的有效时段' },
        ongoing: { label: '持续生效', action: '核对长期限制及证据日期' },
        lifted: { label: '限制已经解除', action: '核对是否应撤销旧限制' },
      },
    },
  };
  const daytime = {
    question: '白天公众可以通过这扇门吗？',
    outcomes: {
      dayOpen: { label: '白天可以通行', action: '核实夜间上锁的具体时段' },
      dayClosed: { label: '白天也无法通行', action: '核实限制对象和持续时段' },
    },
  };
  const crossing = {
    question: '过街点是已经拆除，还是仍在附近可找到？',
    outcomes: {
      moved: { label: '仍在附近，可以指出位置', action: '核对过街点实际位置' },
      removed: { label: '现场确认已拆除', action: '核实移除证据和日期' },
      temporary: { label: '因临时施工无法确定', action: '核对施工结束后是否恢复' },
    },
  };
  const fixedOrder = Object.keys(questions);

  function assess(note, model) {
    const legacy = engine.assess(note, model);
    const raw = note.text;
    const matches = new Map(legacy.candidates.map(item => [item.field, { ...item }]));

    function evidence(field, pattern, score) {
      const match = raw.match(pattern);
      if (match && (!matches.has(field) || matches.get(field).score < score)) {
        matches.set(field, { field, score, quote: match[0] });
      }
    }

    const outsideScope = /\b(?:postcode|street name should|shopfront|website tag|duplicate (?:mapping|report)|submitted note from a business|filed by an autonomous agent|answering the question asked about|what is the width of the opening)\b/i.test(raw);
    if (outsideScope) return { status: 'review', candidates: [], recommendation: 'review' };

    if (/\b(?:bollard|barrier|gate)\s+(?:has been|was)\s+(?:removed|taken away)\b/i.test(raw)) {
      return { status: 'ready', candidates: [], recommendation: 'ready' };
    }

    const locationOfCrossing = /\b(?:no crossing here|crossing does not exist)\b/i.test(raw) && /\bosm\.org\/node\/\d+/i.test(raw);
    const nightGate = /\blocked gate\b/i.test(raw) && /\bat least at night\b/i.test(raw);
    evidence('object', /\bfront gate\b/i, 18);
    evidence('object', /\bnot a cycle path\b/i, 16);
    evidence('object', /\bdoesn.t appear to be suitable for cars\b/i, 15);
    evidence('object', /\bPOI types:[^\n]*highway-pedestrian\b/i, 13);
    evidence('object', /\bno (?:access to [^\n.]{1,90} here|road here)\b/i, 16);
    evidence('time', /\bnew traffic calming scheme\b/i, 19);
    evidence('time', /\b(?:always open|only open (?:at|on)|only locked (?:at|on))\b/i, 19);
    if (nightGate) evidence('time', /\bat least at night\b/i, 20);
    if (locationOfCrossing) evidence('object', /\b(?:no crossing here|crossing does not exist)\b/i, 20);

    if (!matches.size) return { status: legacy.status, candidates: [], recommendation: legacy.recommendation };

    const candidates = [...matches.values()].map(item => {
      const config = item.field === 'time' && nightGate ? daytime
        : item.field === 'object' && locationOfCrossing ? crossing : questions[item.field];
      const possibilities = Object.entries(config.outcomes).map(([id, outcome]) => ({ id, ...outcome }));
      const branches = possibilities.length;
      // Each supported answer retains one of the action branches for this field.
      // The prior weights relevance from the initial report, without using the discussion.
      const elimination = 1 - 1 / branches;
      return { ...item, question: config.question, possibilities, elimination, gain: item.score * elimination };
    });
    candidates.sort((a, b) => b.gain - a.gain || b.score - a.score || fixedOrder.indexOf(a.field) - fixedOrder.indexOf(b.field));
    return { status: 'clarify', candidates, recommendation: candidates[0].field };
  }

  function baseline(result) {
    return fixedOrder.find(field => result.candidates.some(candidate => candidate.field === field)) ?? result.status;
  }

  function resolve(result, field, answer) {
    const candidate = result.candidates.find(item => item.field === field);
    if (!candidate) throw new Error('先选择当前案例的追问。');
    const outcome = candidate.possibilities.find(item => item.id === answer);
    if (!outcome && answer !== 'unknown') throw new Error('请选择当前问题提供的回答。');
    return {
      resolvedField: outcome ? field : null,
      state: outcome ? '已缩小范围' : '待核查',
      action: (outcome ?? unknown).action,
      excluded: outcome ? candidate.possibilities.filter(item => item.id !== answer).map(item => item.label) : [],
      remaining: result.candidates.filter(item => !outcome || item.field !== field).map(item => engine.fields[item.field].name),
    };
  }

  function initial(note) {
    return { id: note.id, at: note.at, lat: note.lat, lon: note.lon, text: note.text };
  }

  const api = { assess, baseline, resolve, initial, unknown };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.NotePolicy = api;
})(globalThis);
