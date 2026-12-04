// 多单元链接工作台：驱动 /api/yunstep 的 unit-check / link-* 动作，
// 并把各维护方的原始规则与字段位置渲染到报告、计划与见证中。
const $ = id => document.getElementById(id);

const UNIT_BASE = '/yunstep/link-units';
const UNIT_FILES = {
  collector: 'collector.json',
  reachability: 'reachability.json',
};
const state = { run: null, manifest: null };

function text(tag, content, className) {
  const node = document.createElement(tag);
  if (content !== undefined && content !== null) node.textContent = content;
  if (className) node.className = className;
  return node;
}

async function api(action, data) {
  const response = await fetch(`/api/yunstep/${action}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
  });
  const value = await response.json();
  if (!response.ok) {
    const error = new Error(value.location ? `${value.message}（${value.location}）` : value.message);
    error.payload = value;
    throw error;
  }
  return value;
}

async function fetchUnitFile(name) {
  const response = await fetch(`${UNIT_BASE}/${name}`);
  if (!response.ok) throw new Error(`无法读取示例单元 ${name}`);
  return response.json();
}

function setStatus(message, error = false) {
  const status = $('linkStatus');
  status.textContent = message;
  status.style.color = error ? 'var(--accent)' : 'var(--muted)';
}

function clearError() { $('errorSlot').replaceChildren(); }

function showError(payload) {
  clearError();
  const card = text('div', '', 'error-card');
  card.append(text('h3', `${payload.error} · 链接被拒绝`));
  card.append(text('div', payload.message));
  if (payload.location) card.append(text('div', `定位：${payload.location}`));
  const details = payload.details;
  if (details) {
    const box = text('details');
    box.open = true;
    box.append(text('summary', '结构化定位与来源'));
    box.append(text('pre', JSON.stringify(details, null, 2)));
    card.append(box);
  }
  $('errorSlot').append(card);
}

function locLabel(loc) {
  if (!loc) return '';
  if (loc.line) return `${loc.file.split('/').pop()}:${loc.line}:${loc.column || 1}`;
  return loc.path || loc.file || '';
}

function renderContracts(reports) {
  const box = $('linkReport');
  box.replaceChildren();
  $('reportLabel').textContent = '两边合约各自通过';
  for (const report of reports) {
    const section = text('section');
    section.append(text('h3', `${report.unit} · ${report.maintainer.name}（${report.maintainer.id}）`));
    section.append(text('div', `文件：${report.file.split('/').pop()} · 规则 ${report.rules.length} 条`));
    const ul = text('ul');
    for (const rule of report.rules) {
      const li = text('li');
      li.append(text('span', `规则 ${rule.id} → ${rule.head_relation} `));
      li.append(text('span', `[${locLabel(rule.location)}]`, 'origin-chip'));
      ul.append(li);
    }
    section.append(ul);
    const rels = text('div');
    for (const rel of report.relations) {
      const chip = text('span', `${rel.visibility === 'public' ? '公开 ' : '私有 '}${rel.name}(${rel.columns.map(c => c.name + ':' + c.type).join(', ')})`,
        `origin-chip ${report.unit}`);
      rels.append(chip);
    }
    section.append(rels);
    if (report.imports.length) {
      const imp = text('div', `导入：${report.imports.map(i => `${i.name}[${i.columns.map(c => c.name).join(',')}]`).join('；')}`);
      section.append(imp);
    }
    box.append(section);
  }
}

function renderLinkReport(link) {
  const box = $('linkReport');
  box.replaceChildren();
  $('reportLabel').textContent = link.id || '链接报告';
  const head = text('section');
  head.append(text('h3', `${link.name || link.id}（${link.units.length} 个单元）`));
  box.append(head);

  for (const unit of link.units) {
    const section = text('section');
    section.append(text('h3', `${unit.unit} · ${unit.maintainer.name}`));
    const line = text('div', `原始规则 ${unit.rules.length} 条 · 事实行数 ${Object.values(unit.facts).reduce((a, b) => a + b, 0)} · 来源文件 ${unit.file.split('/').pop()}`);
    section.append(line);
    const ul = text('ul');
    for (const rule of unit.rules) {
      const li = text('li');
      li.append(text('span', `${rule.id} → ${rule.head_relation} `));
      li.append(text('span', locLabel(rule.location), 'origin-chip'));
      ul.append(li);
    }
    section.append(ul);
    box.append(section);
  }

  const pub = text('section');
  pub.append(text('h3', '公开有序签名与贡献许可'));
  for (const rel of link.public_relations) {
    const block = text('div');
    block.append(text('div', `公开关系 ${rel.name} — 声明方 ${rel.owner_unit}（${rel.owner_maintainer}） @ ${locLabel(rel.declaration)}`));
    const sig = text('div', rel.signature.map(f => `${f.index}:${f.name}:${f.type} @${locLabel(f.location)}`).join(' ｜ '));
    block.append(sig);
    block.append(text('div', `许可贡献单元：${rel.contributors.join('、') || '（空）'}`));
    pub.append(block);
  }
  box.append(pub);

  const map = text('section');
  map.append(text('h3', '命名空间映射（内部全局名 → 各维护方原名）'));
  const ul = text('ul');
  for (const m of link.mappings) {
    ul.append(text('li', `${m.global} ← ${m.unit}/${m.local}（${m.visibility}）`));
  }
  map.append(ul);
  box.append(map);
}

function renderPlan(plan) {
  const strata = $('linkStrata');
  strata.replaceChildren(...plan.strata.map(stage => {
    const chip = text('span', '', 'stage');
    chip.append(text('em', `层 ${stage.index}`));
    for (const entry of stage.rules) {
      const origin = entry.origin || {};
      const label = origin.rule_id ? `${origin.unit}/${origin.rule_id}` : entry.id;
      const tag = text('span', ` ${label}`, `origin-chip ${origin.unit || ''}`);
      tag.title = origin.location ? `${origin.location.file}:${origin.location.line || ''} ${origin.location.path || ''}` : entry.id;
      chip.append(tag);
    }
    return chip;
  }));
  $('linkEdges').replaceChildren(...plan.dependencies.map(edge =>
    text('li', `${edge.from} ${edge.negative ? '−(not)→' : '+→'} ${edge.to}`, edge.negative ? 'negative' : '')));
}

function renderRunHead(run, link) {
  $('unitCount').textContent = link.units.length;
  $('publicCount').textContent = link.public_relations.length;
  $('ruleCount').textContent = Object.keys(link.rule_origins).length;
  $('linkDigest').textContent = run.result_hash;
  $('linkDigest').title = run.result_hash;
  const select = $('linkRelation');
  select.replaceChildren(...run.relations.map(rel => new Option(`${rel.name} (${rel.count})`, rel.name)));
  const preferred = run.relations.find(r => r.name === 'link' && r.count) || run.relations.find(r => r.count);
  if (preferred) select.value = preferred.name;
  select.onchange = () => fillRows();
  fillRows();
}

async function fillRows() {
  if (!state.run) return;
  const relation = $('linkRelation').value;
  const page = await api('relation', { run: state.run, relation, size: 100 });
  $('linkTotal').textContent = `共 ${page.total} 行 · 字段顺序：${page.columns.join(' / ')}`;
  const table = $('linkRows');
  table.replaceChildren();
  const thead = text('thead');
  const headRow = text('tr');
  for (const col of page.columns) headRow.append(text('th', col));
  headRow.append(text('th', '见证'));
  thead.append(headRow);
  table.append(thead);
  const tbody = text('tbody');
  for (const row of page.rows) {
    const tr = text('tr');
    for (const value of row) tr.append(text('td', String(value)));
    const td = text('td');
    const button = text('button', '查看来源');
    button.addEventListener('click', () => showWitness(relation, row));
    td.append(button);
    tr.append(td);
    tbody.append(tr);
  }
  table.append(tbody);
}

function renderWitness(result) {
  const box = $('linkProof');
  box.replaceChildren();
  $('linkProofLabel').textContent = `${result.nodes.length} 节点${result.truncated ? ' · 有省略' : ''}`;
  for (const node of result.nodes) {
    const card = text('article', '', 'node proof-node');
    card.append(text('strong', `${node.relation} ${JSON.stringify(node.row)}`));
    const event = text('small');
    event.textContent = node.kind === 'fact'
      ? '原始事实'
      : `第 ${node.stratum} 层 · 第 ${node.round} 轮 · 合并规则 ${node.rule}`;
    card.append(event);
    if (node.origin) {
      const o = node.origin;
      const line = text('small', `来源：${o.maintainer}（${o.unit}）原始规则 ${o.rule_id} @ ${locLabel(o.location)}`, 'origin-line');
      card.append(line);
      if (o.head_fields?.length) {
        card.append(text('small', '头字段位置：' + o.head_fields.map(f => `${f.index}:${f.name}:${f.type}@${locLabel(f.location)}`).join('；'), 'origin-line'));
      }
    }
    if (node.relation_origin) {
      const r = node.relation_origin;
      card.append(text('small', `关系来源：${r.unit} 单元内原名 ${r.local_name}（${r.visibility}）@ ${locLabel(r.declaration)}`, 'origin-line'));
    }
    for (const support of node.supports ?? []) {
      card.append(text('small', `${support.node === null ? '省略' : '依赖'} ${support.relation} ${JSON.stringify(support.row)}`));
    }
    for (const absent of node.absent ?? []) {
      const line = text('small', `低层缺席 · ${absent.relation} ${JSON.stringify(absent.row)}`, 'absent');
      card.append(line);
    }
    box.append(card);
  }
}

async function showWitness(relation, row) {
  const result = await api('proof', { run: state.run, relation, row, nodes: 120 });
  renderWitness(result);
}

async function runGood() {
  clearError();
  setStatus('正在从仓库样例链接两份单元并计算跨单元正递归（文件级来源）…');
  const result = await api('link-scenario', { scenario: 'good' });
  state.run = result.run;
  renderLinkReport(result.link);
  renderPlan(result.link_plan);
  renderRunHead(result, result.link);
  await showWitness('link', ['n0', 'n4']);
  setStatus(`好链接已收敛：公开 link 共 ${result.relations.find(r => r.name === 'link').count} 行；结果指纹 ${result.result_hash.slice(0, 12)}；见证带文件行列定位`);
}

async function checkContracts() {
  clearError();
  setStatus('正在分别检查采集方与可达性方单元合约…');
  const collector = await fetchUnitFile(UNIT_FILES.collector);
  const reachability = await fetchUnitFile(UNIT_FILES.reachability);
  const reports = await Promise.all([
    api('unit-check', { unit: collector }),
    api('unit-check', { unit: reachability }),
  ]);
  renderContracts(reports);
  $('linkStrata').replaceChildren();
  $('linkEdges').replaceChildren();
  $('linkRows').replaceChildren();
  $('linkProof').replaceChildren(text('p', '合约检查通过；运行好链接后可查看计划与见证。', 'empty'));
  setStatus('两边合约各自通过：同名私有 node 互不碰撞，公开 link 签名与贡献许可一致');
}

async function runCycle() {
  clearError();
  setStatus('正在加载换规则变体并编译组合依赖（文件级定位）…');
  try {
    const result = await api('link-scenario', { scenario: 'cycle' });
    renderLinkReport(result.link);
    renderPlan(result.link_plan);
    setStatus('意外：负环变体未被拒绝', true);
  } catch (error) {
    showError(error.payload || { error: 'request_failed', message: error.message });
    setStatus('组合负环已被拒绝，定位到被更换的 extend_blocked 规则（reachability_cycle.json:73:5）', true);
  }
}

async function runOrder() {
  clearError();
  setStatus('正在核对字段次序不合的导入（文件级定位）…');
  try {
    const result = await api('link-scenario', { scenario: 'order' });
    renderLinkReport(result);
    setStatus('意外：字段次序错位未被拒绝', true);
  } catch (error) {
    showError(error.payload || { error: 'request_failed', message: error.message });
    setStatus('字段次序不合已在导入列单独定位（reachability_bad_order.json:15:18）', true);
  }
}

async function runEditor() {
  clearError();
  const manifest = JSON.parse($('manifestEditor').value);
  const result = await api('link-execute', { manifest });
  state.manifest = manifest;
  state.run = result.run;
  renderLinkReport(result.link);
  renderPlan(result.link_plan);
  renderRunHead(result, result.link);
  setStatus(`编辑器链接已执行：${result.result_hash.slice(0, 12)}`);
}

$('checkContracts').addEventListener('click', () => { checkContracts().catch(e => { showError(e.payload || { error: 'request_failed', message: e.message }); setStatus(e.message, true); }); });
$('runGood').addEventListener('click', () => { runGood().catch(e => { showError(e.payload || { error: 'request_failed', message: e.message }); setStatus(e.message, true); }); });
$('runCycle').addEventListener('click', () => { runCycle().catch(e => { showError(e.payload || { error: 'request_failed', message: e.message }); setStatus(e.message, true); }); });
$('runOrder').addEventListener('click', () => { runOrder().catch(e => { showError(e.payload || { error: 'request_failed', message: e.message }); setStatus(e.message, true); }); });
$('runEditor').addEventListener('click', () => { runEditor().catch(e => { showError(e.payload || { error: 'invalid_json', message: e.message }); setStatus(e.message, true); }); });
$('manifestFile').addEventListener('change', async event => {
  const file = event.target.files[0];
  event.target.value = '';
  if (!file) return;
  try {
    $('manifestEditor').value = await file.text();
    setStatus(`已载入清单 ${file.name}，点击「执行编辑器中的链接」`);
  } catch (error) { setStatus('文件读取失败', true); }
});

// 首屏自动跑好链接，让页面打开即有完整证据。
runGood().catch(e => { showError(e.payload || { error: 'request_failed', message: e.message }); setStatus(e.message, true); });
