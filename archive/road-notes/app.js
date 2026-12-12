(function () {
  'use strict';

  const engine = globalThis.NoteEngine;
  const policy = globalThis.NotePolicy;
  const { notes } = globalThis.OSM_SNAPSHOT;
  const labels = globalThis.OSM_LABELS;
  const replays = globalThis.OSM_REPLAYS;
  const map = globalThis.OSM_MAP;
  const initialId = 5589356;
  const notesById = new Map(notes.map(note => [note.id, note]));
  const ordered = [initialId, ...replays.map(item => item.id).filter(id => id !== initialId)];
  const priorities = new Set(ordered);
  ordered.push(...notes.filter(note => !priorities.has(note.id)).map(note => note.id));
  const model = engine.train(notes.map(policy.initial), labels.training);
  const report = globalThis.NoteEvaluation.report(notes, labels, replays, engine, policy, globalThis.OSM_TRANSFER);
  const $ = id => document.getElementById(id);
  const set = (id, text) => { $(id).textContent = text; };
  const name = field => engine.fields[field]?.name ?? engine.statuses[field] ?? field;

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  let note;
  let analysis;
  let question;
  let message;
  let overview;
  let markers = [];

  for (const id of ordered) {
    const item = notesById.get(id);
    const option = element('option', `#${id}  ${item.text.replace(/\s+/g, ' ').slice(0, 48)}`);
    option.value = id;
    $('caseSelect').append(option);
  }

  function drawMap() {
    if (!note || $('replayView').hidden) return;
    const canvas = $('map');
    const { width, height } = canvas.getBoundingClientRect();
    if (!width || !height) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    const ctx = canvas.getContext('2d');
    ctx.scale(ratio, ratio);
    ctx.fillStyle = '#e4eee8';
    ctx.fillRect(0, 0, width, height);

    const inside = (entry, bounds) => entry.lon >= bounds[0] && entry.lon <= bounds[2]
      && entry.lat >= bounds[1] && entry.lat <= bounds[3];
    const hasRoads = Boolean(map?.bbox && inside(note, map.bbox));
    const detail = hasRoads && !overview;
    const bounds = detail ? map.bbox : [-0.19, 51.49, -0.08, 51.55];
    const [west, south, east, north] = bounds;
    const stretch = Math.cos((north + south) / 360 * Math.PI);
    const scale = Math.min((width - 36) / ((east - west) * stretch), (height - 52) / (north - south));
    const project = (lon, lat) => [width / 2 + (lon - (west + east) / 2) * scale * stretch,
      height / 2 - (lat - (south + north) / 2) * scale];
    ctx.strokeStyle = '#ccdcd4';
    ctx.lineWidth = 1;
    for (let x = 14; x < width; x += 29) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, height); ctx.stroke();
    }
    for (let y = 15; y < height; y += 29) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke();
    }
    if (detail) {
      const prominent = new Set(['primary', 'secondary', 'tertiary']);
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      for (const [type, coordinates] of map.roads) {
        ctx.beginPath();
        coordinates.forEach(([lon, lat], index) => {
          const [x, y] = project(lon, lat);
          if (index === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = prominent.has(type) ? '#fff5ce' : '#ffffff';
        ctx.lineWidth = prominent.has(type) ? 4 : 1.7;
        ctx.stroke();
      }
    } else if (map?.bbox) {
      const [left, top] = project(map.bbox[0], map.bbox[3]);
      const [right, bottom] = project(map.bbox[2], map.bbox[1]);
      ctx.fillStyle = '#d8e7dd';
      ctx.fillRect(left, top, right - left, bottom - top);
      ctx.strokeRect(left, top, right - left, bottom - top);
    }
    markers = notes.filter(item => item.id !== note.id && inside(item, bounds)).map(item => ({ id: item.id, point: project(item.lon, item.lat) }));
    ctx.fillStyle = '#648c83';
    for (const { point: [x, y] } of markers) {
      ctx.beginPath(); ctx.arc(x, y, 2.4, 0, Math.PI * 2); ctx.fill();
    }
    const [x, y] = project(note.lon, note.lat);
    ctx.beginPath(); ctx.arc(x, y, 11, 0, Math.PI * 2); ctx.fillStyle = '#fffbf2'; ctx.fill();
    ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.fillStyle = '#a6502b'; ctx.fill();
    ctx.fillStyle = '#19313a';
    ctx.font = 'bold 11px Consolas, monospace';
    ctx.fillText(`#${note.id}`, Math.min(x + 13, width - 59), Math.max(y - 10, 36));
    set('mapMode', detail ? '伦敦 · 局部道路底图' : '伦敦 · 报错坐标总览');
    set('zoom', detail ? '区域总览' : '查看局部');
    $('zoom').hidden = !hasRoads;
    $('map').setAttribute('aria-label', `报错 ${note.id}，北纬 ${note.lat.toFixed(5)}，经度 ${note.lon.toFixed(5)}`);
  }

  function renderQuestion() {
    const field = $('strategy').value === 'fixed' ? policy.baseline(analysis) : analysis.recommendation;
    question = analysis.candidates.find(candidate => candidate.field === field);
    message = null;
    $('result').hidden = true;
    $('answerGroup').hidden = !question;
    $('applyAnswer').hidden = !question;
    $('applyAnswer').disabled = true;
    $('external').hidden = !question;
    $('explanation').hidden = !question;
    $('prompt').value = question ? engine.makePrompt(policy.initial(note), analysis) : '';
    $('suggestion').value = '';
    set('suggestionStatus', '');
    set('questionField', question ? name(field) : '处理建议');
    set('question', question?.question ?? name(analysis.status));
    set('basis', question ? `首报依据「${question.quote}」` : '根据首报把此条记录交由编辑者核验。');
    renderBranches();
    const answers = [ ...(question?.possibilities ?? []), { id: 'unknown', label: policy.unknown.label } ];
    $('answers').replaceChildren(...answers.map(item => {
      const label = element('label', undefined, 'answer');
      const radio = element('input');
      radio.type = 'radio'; radio.name = 'answer'; radio.value = item.id;
      label.append(radio, document.createTextNode(item.label));
      return label;
    }));
    const list = element('dl');
    for (const candidate of analysis.candidates) {
      const caption = `${name(candidate.field)} · ${candidate.possibilities.length} 种处理分支`;
      const score = `${candidate.score.toFixed(1)} × ${Math.round(candidate.elimination * 100)}% = ${candidate.gain.toFixed(1)}`;
      list.append(element('dt', caption), element('dd', `${candidate.question} 依据「${candidate.quote}」。排序值 ${score}。`));
    }
    $('choices').replaceChildren(list);
  }

  function renderBranches() {
    $('branches').replaceChildren(...(question?.possibilities ?? []).map(item => element('span', item.label,
      `branch${message?.excluded.includes(item.label) ? ' excluded' : ''}`)));
  }

  function selectCase(id) {
    note = notesById.get(id);
    overview = false;
    analysis = policy.assess(policy.initial(note), model);
    $('caseSelect').value = id;
    $('source').href = `https://www.openstreetmap.org/note/${id}`;
    set('coordinates', `${note.lat.toFixed(5)}, ${note.lon.toFixed(5)}`);
    set('noteDate', note.at);
    const summary = note.text.replace(/\s+/g, ' ');
    set('notePreview', summary.length > 100 ? `${summary.slice(0, 100)}…` : '首报全文');
    set('noteText', note.text);
    $('sourceText').open = summary.length <= 100;
    $('history').hidden = true;
    set('showHistory', '查看真实讨论');
    $('explanation').open = false;
    $('external').open = false;
    drawMap();
    renderQuestion();
  }

  function applyAnswer() {
    const response = $('answers').querySelector('input:checked');
    if (!question || !response) return;
    message = policy.resolve(analysis, question.field, response.value);
    const result = $('result');
    result.hidden = false;
    result.classList.toggle('pending', message.state === '待核查');
    result.replaceChildren(element('h3', message.state), element('p', message.action));
    if (message.remaining.length) result.append(element('p', `其余待核查：${message.remaining.join('、')}`));
    const download = element('button', '下载复核记录', 'secondary download');
    download.type = 'button';
    download.addEventListener('click', () => {
      const data = {
        noteId: note.id,
        source: $('source').href,
        location: { lat: note.lat, lon: note.lon },
        policy: $('strategy').value,
        question: question.question,
        evidence: question.quote,
        answer: question.possibilities.find(item => item.id === response.value)?.label ?? policy.unknown.label,
        answerSource: '交互回放试答',
        ...message,
      };
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
      const link = element('a');
      link.href = url;
      link.download = `osm-note-${note.id}-review.json`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    result.append(download);
    renderBranches();
  }

  function toggleHistory() {
    const history = $('history');
    history.hidden = !history.hidden;
    set('showHistory', history.hidden ? '查看真实讨论' : '隐藏真实讨论');
    if (history.hidden) return;
    const replay = replays.find(item => item.id === note.id);
    set('historyCount', `${note.thread.length} 条事件`);
    set('historyNote', replay?.reason ?? '此处展示冻结样本中的讨论记录。');
    const events = { commented: '回复', closed: '关闭', reopened: '重新打开' };
    $('historyItems').replaceChildren(...note.thread.map(item => {
      const row = element('li');
      row.append(element('span', `${events[item.event] ?? item.event} · ${item.at}`, 'data-text'));
      if (item.text) row.append(element('p', item.text));
      return row;
    }));
  }

  function setView(view) {
    const replay = view === 'replay';
    $('replayView').hidden = !replay;
    $('evaluationView').hidden = replay;
    $('showReplay').toggleAttribute('aria-current', replay);
    $('showEvaluation').toggleAttribute('aria-current', !replay);
    (replay ? $('showReplay') : $('showEvaluation')).setAttribute('aria-current', 'page');
    if (replay) drawMap();
  }

  function caseLink(id) {
    const button = element('button', `#${id}`, 'link-button');
    button.type = 'button';
    button.addEventListener('click', () => {
      setView('replay');
      selectCase(id);
      $('caseSelect').focus();
    });
    const cell = element('td');
    cell.append(button);
    return cell;
  }

  function renderEvaluation() {
    const filter = $('caseFilter').value;
    const selected = report.rows.filter(row => filter === 'all'
      || (filter === 'differ' && row.fixed !== row.adaptive)
      || (filter === 'missed' && row.adaptive !== row.expected));
    $('evaluationRows').replaceChildren(...selected.map(row => {
      const tr = element('tr');
      tr.append(caseLink(row.id), element('td', name(row.expected)),
        element('td', name(row.fixed), row.fixed !== row.expected ? 'miss' : ''),
        element('td', name(row.adaptive), row.adaptive !== row.expected ? 'miss' : ''));
      return tr;
    }));
  }

  const metrics = [
    ['固定顺序 · 标注命中', `${report.fixed} / ${report.total}`],
    ['按候选方案 · 标注命中', `${report.adaptive} / ${report.total}`],
    ['历史回答 · 可缩小范围', `${report.pilotAdaptive} / ${report.pilot.length}`],
  ];
  for (const [label, measurement] of metrics) {
    const metric = element('div', undefined, 'metric');
    metric.append(element('p', label), element('strong', measurement));
    $('metrics').append(metric);
  }
  set('evaluationContext', `人工标注集用于开发回归。历史试点中，固定顺序与候选方案分别有 ${report.pilotFixed} 条和 ${report.pilotAdaptive} 条获得足以缩小范围的回答。`);
  $('pilotRows').replaceChildren(...report.pilot.map(row => {
    const tr = element('tr');
    tr.append(caseLink(row.id), element('td', row.reason), element('td', row.fixed), element('td', row.adaptive));
    return tr;
  }));
  set('transferContext', `冻结初版首次运行时，两种策略均命中 5 / ${report.transfer.length}。根据跨城案例改进规则后的本组回归，固定顺序命中 ${report.transferFixed} 条，候选方案命中 ${report.transferAdaptive} 条。`);
  $('transferRows').replaceChildren(...report.transfer.map(row => {
    const url = element('a', `#${row.id}`);
    url.href = `https://www.openstreetmap.org/note/${row.id}`;
    url.target = '_blank'; url.rel = 'noreferrer';
    const cell = element('td'); cell.append(url);
    const tr = element('tr');
    tr.append(cell, element('td', row.accepted.map(name).join(' / ')),
      element('td', name(row.fixed), row.accepted.includes(row.fixed) ? '' : 'miss'),
      element('td', name(row.adaptive), row.accepted.includes(row.adaptive) ? '' : 'miss'));
    return tr;
  }));
  renderEvaluation();

  $('caseSelect').addEventListener('change', event => selectCase(Number(event.target.value)));
  $('prev').addEventListener('click', () => selectCase(ordered[(ordered.indexOf(note.id) - 1 + ordered.length) % ordered.length]));
  $('next').addEventListener('click', () => selectCase(ordered[(ordered.indexOf(note.id) + 1) % ordered.length]));
  $('reset').addEventListener('click', () => { $('strategy').value = 'adaptive'; selectCase(initialId); });
  $('strategy').addEventListener('change', renderQuestion);
  $('answers').addEventListener('change', () => {
    $('applyAnswer').disabled = false;
    $('result').hidden = true;
    message = null;
    renderBranches();
  });
  $('applyAnswer').addEventListener('click', applyAnswer);
  $('showHistory').addEventListener('click', toggleHistory);
  $('zoom').addEventListener('click', () => { overview = !overview; drawMap(); });
  $('showReplay').addEventListener('click', () => setView('replay'));
  $('showEvaluation').addEventListener('click', () => setView('evaluation'));
  $('caseFilter').addEventListener('change', renderEvaluation);
  $('validateSuggestion').addEventListener('click', () => {
    try {
      const suggestion = engine.readSuggestion($('suggestion').value, policy.initial(note), analysis);
      set('suggestionStatus', `已核对案例编号、选项与原文。建议「${name(suggestion.field)}」，证据「${suggestion.evidence}」。`);
    } catch (error) {
      set('suggestionStatus', error.message);
    }
  });
  $('map').addEventListener('click', event => {
    const { left, top } = $('map').getBoundingClientRect();
    const closest = markers.map(({ id, point: [x, y] }) => ({ id, distance: Math.hypot(event.clientX - left - x, event.clientY - top - y) }))
      .sort((a, b) => a.distance - b.distance)[0];
    if (closest?.distance < 10) selectCase(closest.id);
  });
  new ResizeObserver(drawMap).observe($('map'));
  selectCase(initialId);
})();
