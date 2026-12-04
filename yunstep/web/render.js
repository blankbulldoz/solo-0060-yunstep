export const element = id => document.getElementById(id);

function textNode(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

export function renderPlan(plan) {
  const strata = plan.strata;
  element('relationCount').textContent = plan.relations.length;
  element('stratumCount').textContent = strata.length;
  element('strata').replaceChildren(...strata.map(stage => {
    const chip = textNode('span', '', 'stage');
    chip.append(textNode('em', `层 ${stage.index}`), stage.relations.join(' · '));
    return chip;
  }));
  element('edges').replaceChildren(...plan.dependencies.map(edge => textNode('li',
    `${edge.from} ${edge.measure ? '#' : edge.negative ? '−' : '+'}→ ${edge.to}`,
    edge.negative ? 'negative' : '')));
}

export function renderRun(run) {
  element('workCount').textContent = run.work.toLocaleString('zh-CN');
  element('digest').textContent = run.result_hash;
  element('digest').title = run.result_hash;
  const rounds = run.rounds;
  const high = Math.max(1, ...rounds.map(round => round.work));
  element('roundLabel').textContent = `${rounds.length} 步 · 每层最后一轮无新增，计数在规则闭合后单遍聚合`;
  element('rounds').replaceChildren(...rounds.map(round => {
    const total = Object.values(round.added).reduce((sum, count) => sum + count, 0);
    const item = textNode('div', '', `round${total === 0 ? ' end' : ''}`);
    item.style.setProperty('--fill', `${Math.round(100 * round.work / high)}%`);
    const label = round.kind === 'measure'
      ? `${round.stratum}/#${round.measure} · 扫描 ${round.scanned} · 分组 ${round.groups}`
      : `${round.stratum}/${round.round}`;
    item.title = `候选检查 ${round.work} 次 ${JSON.stringify(round.added)}`;
    item.append(textNode('b', label), textNode('small', `+${total} 行`));
    return item;
  }));
}

export function options(select, entries, value) {
  select.replaceChildren(...entries.map(([key, label]) => new Option(label, key, false, value === key)));
}

export function renderRows(payload, choose) {
  const head = textNode('thead', '');
  const labels = textNode('tr', '');
  labels.append(...payload.columns.map(name => textNode('th', name)), textNode('th', '见证'));
  head.append(labels);
  const body = textNode('tbody', '');
  for (const record of payload.rows) {
    const tr = textNode('tr', '');
    const control = textNode('td', '');
    const button = textNode('button', '查看');
    button.addEventListener('click', () => choose(record));
    control.append(button);
    tr.append(...record.map(value => textNode('td', String(value))), control);
    body.append(tr);
  }
  element('rows').replaceChildren(head, body);
  element('emptyRows').hidden = payload.rows.length > 0;
  element('total').textContent = `共 ${payload.total} 行`;
  element('pageMark').textContent = payload.total ? `${payload.offset + 1}–${payload.offset + payload.rows.length}` : '0 行';
  element('previous').disabled = payload.offset === 0;
  element('next').disabled = payload.next === null;
}

export function renderComparison(diff) {
  const container = element('comparison');
  container.replaceChildren(textNode('p', `新增 ${diff.added_count} · 撤去 ${diff.removed_count} · 共有 ${diff.shared_count}`));
  for (const [rows, style, sign] of [[diff.added, 'added', '+'], [diff.removed, 'minus', '−']]) {
    container.append(...rows.map(row => textNode('p', `${sign} ${JSON.stringify(row)}`, style)));
  }
  if (diff.truncated) container.append(textNode('p', '部分差异已省略'));
}
