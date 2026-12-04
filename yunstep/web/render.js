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
    `${edge.from} ${edge.negative ? '−' : '+'}→ ${edge.to}`, edge.negative ? 'negative' : '')));
}

export function renderRun(run) {
  element('workCount').textContent = run.work.toLocaleString('zh-CN');
  element('digest').textContent = run.result_hash;
  element('digest').title = run.result_hash;
  const high = Math.max(1, ...run.rounds.map(round => round.work));
  element('roundLabel').textContent = `${run.rounds.length} 轮 · 每层最后一轮无新增`;
  element('rounds').replaceChildren(...run.rounds.map(round => {
    const total = Object.values(round.added).reduce((sum, count) => sum + count, 0);
    const item = textNode('div', '', `round${total === 0 ? ' end' : ''}`);
    item.style.setProperty('--fill', `${Math.round(100 * round.work / high)}%`);
    item.title = `候选检查 ${round.work} 次 ${JSON.stringify(round.added)}`;
    item.append(textNode('b', `${round.stratum}/${round.round}`), textNode('small', `+${total} 行`));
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

const statusLabel = {equal: '支持相同', changed: '支持改变', incomplete: '尚未查全'};

function factLines(supports) {
  return supports.map(support => support.facts
    .map(fact => `${fact.relation} ${JSON.stringify(fact.row)}`).join('，'));
}

export function renderSupportComparison(diff, inspect) {
  const container = element('comparison');
  container.replaceChildren();
  const heading = textNode('p',
    `共有 ${diff.shared_count} 行 · 已逐项核对 ${diff.examined_count} 行 · 未查全额度外 ${diff.unexamined_count} 行`);
  container.append(heading);
  const summary = textNode('p',
    `支持相同 ${diff.counts.equal} · 支持改变 ${diff.counts.changed} · 尚未查全 ${diff.counts.incomplete}`);
  container.append(summary);
  for (const item of diff.rows) {
    const card = document.createElement('article');
    card.className = `support-row ${item.status}`;
    const title = document.createElement('strong');
    title.textContent = `${diff.relation} ${JSON.stringify(item.row)} · ${statusLabel[item.status]}`;
    card.append(title);
    for (const text of factLines(item.lost)) card.append(textNode('small', `− 失去支持：${text}`, 'minus'));
    for (const text of factLines(item.gained)) card.append(textNode('small', `+ 新增支持：${text}`, 'added'));
    if (item.status === 'equal') {
      card.append(textNode('small', `两侧各有 ${item.left_support_count} 种最小支持，集合完全一致`));
    }
    if (item.status === 'incomplete') {
      card.append(textNode('small',
        `支持额度 ${diff.support_limit} 内未查全（左 ${item.left_complete ? '查全' : '截断'} · 右 ${item.right_complete ? '查全' : '截断'}），方向不计入已证实改变`));
    }
    const button = textNode('button', '逐项查看支持');
    button.addEventListener('click', () => inspect(item.row));
    card.append(button);
    container.append(card);
  }
  if (diff.unexamined_count) {
    container.append(textNode('p', `另有 ${diff.unexamined_count} 个共有行超出本次共有行额度，未与已证实行混同。`));
  }
}

export function renderSupportView(view) {
  const container = element('comparison');
  const card = document.createElement('article');
  card.className = 'support-row';
  const title = document.createElement('strong');
  title.textContent = `${view.relation} ${JSON.stringify(view.row)} 的最小原始事实支持`;
  card.append(title);
  if (!view.present) {
    card.append(textNode('small', '该元组在封闭结果中缺席，没有支持。'));
    container.replaceChildren(card);
    return;
  }
  card.append(textNode('small',
    view.complete ? `已查全：共 ${view.supports.length} 种按包含关系最小的支持`
                  : `支持额度 ${view.limit} 内未查全，已保留 ${view.supports.length} 种可复核支持`));
  view.supports.forEach((support, index) => {
    const facts = support.facts.map(fact => `${fact.relation} ${JSON.stringify(fact.row)}`).join('，');
    card.append(textNode('small', `${index + 1}. ${facts}`));
  });
  container.replaceChildren(card);
}
