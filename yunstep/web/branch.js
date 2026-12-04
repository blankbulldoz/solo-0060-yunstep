// 分支修订交接面板：渲染 v2 交接包结构、整批复算报告与失败定位。
const $ = id => document.getElementById(id);

const short = (hash, length = 10) => (typeof hash === 'string' ? hash.slice(0, length) : '—');

function text(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined && value !== null) node.textContent = value;
  return node;
}

function changeText(change) {
  return `${change.op} ${change.relation} ${JSON.stringify(change.row)}`;
}

function setStatus(text, kind = '') {
  const status = $('branchStatus');
  status.textContent = text;
  status.className = `branch-status${kind ? ` ${kind}` : ''}`;
}

function hashLine(label, hash) {
  const line = text('p', 'hash-line');
  line.append(text('span', 'hash-label', label), text('code', '', short(hash, 12)));
  line.querySelector('code').title = hash || '';
  return line;
}

function changeList(changes) {
  const list = text('ul', 'change-list');
  for (const change of changes || []) {
    list.append(text('li', change.op === 'remove' ? 'change remove' : 'change add', changeText(change)));
  }
  return list;
}

function relationCounts(node) {
  return (node.relations || [])
    .filter(relation => relation.role === 'derived')
    .map(relation => `${relation.name} ${relation.count}`)
    .join(' · ');
}

function card({ node, verified, sameGroup, onSelect }) {
  const card = text('article', `branch-card${node.id === 'base' ? ' is-base' : ''}${sameGroup ? ' is-same' : ''}`);
  const head = text('header', 'card-head');
  const idBadge = text('span', 'node-id', node.id);
  head.append(idBadge);
  if (node.branch) head.append(text('span', 'node-branch', node.branch));
  if (sameGroup) head.append(text('span', 'same-tag', '同内容 · 独立定位'));
  head.append(text('span', `verify-tag ${verified ? 'ok' : 'pending'}`, verified ? '已复算' : '待复算'));
  card.append(head);

  if (node.label) card.append(text('p', 'card-label', node.label));
  const parentText = node.parent ? `父节点：${node.parent}` : '基础运行（共同前缀根）';
  card.append(text('p', 'parent-line', parentText));
  if (node.changes && node.changes.length) card.append(changeList(node.changes));

  const hashes = text('div', 'hashes');
  hashes.append(hashLine('输入', node.input_hash));
  hashes.append(hashLine('结果', node.result_hash));
  card.append(hashes);

  const meta = text('p', 'card-meta');
  const work = node.candidate_work ?? node.work;
  if (work !== undefined) meta.append(text('span', '', `候选检查 ${Number(work).toLocaleString('zh-CN')} 次`));
  const counts = relationCounts(node);
  if (counts) meta.append(text('span', '', counts));
  card.append(meta);

  if (verified && onSelect) {
    const button = text('button', 'card-open', '查看此步结果与见证 →');
    button.addEventListener('click', () => onSelect(node));
    card.append(button);
  }
  return card;
}

function laneOrder(reportOrPack) {
  const lanes = (reportOrPack.branches || []).map(lane => ({
    id: lane.id,
    label: lane.label || lane.id,
    steps: lane.steps || [],
  }));
  if (!lanes.length) {
    const grouped = new Map();
    for (const step of reportOrPack.steps || reportOrPack.tree || []) {
      const key = step.branch || 'main';
      if (!grouped.has(key)) grouped.set(key, { id: key, label: key, steps: [] });
      grouped.get(key).steps.push(step.id);
    }
    return [...grouped.values()];
  }
  return lanes;
}

function nodeIndex(report) {
  const index = new Map();
  for (const node of report.tree || []) index.set(node.id, node);
  return index;
}

function sameContentIds(report) {
  const ids = new Set();
  for (const group of report.content_groups || []) {
    if (group.identical) for (const member of group.nodes) ids.add(member.id);
  }
  return ids;
}

function renderConvergence(report) {
  const box = text('div', 'conv-box');
  for (const item of report.convergence || []) {
    const row = text('div', 'conv-row');
    const intermediate = item.intermediate || {};
    const [leftId, rightId] = item.branches;
    const leftHash = intermediate[leftId]?.result_hash;
    const rightHash = intermediate[rightId]?.result_hash;
    row.append(text('span', `conv-flag ${item.intermediate_identical ? 'warn' : 'good'}`,
      item.intermediate_identical ? '中间结果相同' : '中间结果曾经不同'));
    row.append(text('span', 'conv-detail',
      `${leftId}=${short(leftHash, 8)} ⇄ ${rightId}=${short(rightHash, 8)}`));
    row.append(text('span', `conv-flag ${item.final_content_identical ? 'good' : 'warn'}`,
      item.final_content_identical ? '终点内容相同' : '终点结果不同'));
    if (item.final_equals_base) row.append(text('span', 'conv-flag good', '终点等于基础运行'));
    box.append(row);
  }
  return box;
}

function renderContentGroups(report) {
  const groups = (report.content_groups || []).filter(group => group.identical);
  if (!groups.length) return null;
  const box = text('div', 'group-box');
  box.append(text('p', 'group-title', '内容相同的步骤仍按分支分别定位（各自运行句柄）：'));
  for (const group of groups) {
    const chips = text('div', 'group-chips');
    for (const member of group.nodes) {
      chips.append(text('span', `group-chip ${member.id === 'base' ? 'chip-base' : ''}`,
        `${member.id}${member.branch ? `@${member.branch}` : '@base'}`));
    }
    box.append(chips);
  }
  return box;
}

export function renderBranchPack(pack) {
  setStatus(`已载入交接包 ${pack.format}：总候选额度 ${Number(pack.quota).toLocaleString('zh-CN')}，`
    + `${pack.steps.length} 个事实变更步骤；请接收端执行整批复算。`, 'info');
  const tree = $('branchTree');
  tree.replaceChildren();
  const declared = {
    branches: pack.branches || [],
    steps: pack.steps.map(step => ({ ...step, candidate_work: undefined })),
  };
  const byId = new Map(pack.steps.map(step => [step.id, step]));
  const baseCard = card({
    node: { id: 'base', label: '基础运行（交接包内嵌 v1 凭证）', parent: null,
      input_hash: pack.base.input_hash, result_hash: pack.base.result_hash },
    verified: false,
  });
  const lanes = text('div', 'lanes');
  for (const lane of laneOrder(declared)) {
    const column = text('section', 'lane');
    column.append(text('header', 'lane-head', `${lane.label}（${lane.id}）`));
    for (const sid of lane.steps) {
      const step = byId.get(sid);
      if (step) column.append(card({ node: step, verified: false }));
    }
    lanes.append(column);
  }
  tree.append(baseCard, lanes);
}

export function renderBranchReport(report, onSelect) {
  setStatus(`整批 ${report.steps_total} 个选中步骤全部复算通过，已一起登记为批次 ${short(report.batch, 8)}；`
    + `候选检查合计 ${Number(report.work).toLocaleString('zh-CN')} / 额度 ${Number(report.quota).toLocaleString('zh-CN')}。`, 'ok');
  const tree = $('branchTree');
  tree.replaceChildren();

  const summary = text('div', 'branch-summary');
  summary.append(
    text('span', 'pill ok', '✓ 全部步骤通过并可见'),
    text('span', '', `总候选 ${Number(report.work).toLocaleString('zh-CN')} / ${Number(report.quota).toLocaleString('zh-CN')}`),
    text('span', '', `共同前缀 ${(report.common_prefix || ['base']).join(' → ')} 只核一次`),
    text('span', '', `节点 ${report.nodes_total}（含基础运行）`),
  );
  tree.append(summary);

  const convergence = renderConvergence(report);
  if (convergence) tree.append(convergence);
  const groups = renderContentGroups(report);
  if (groups) tree.append(groups);

  const index = nodeIndex(report);
  const same = sameContentIds(report);
  const baseNode = index.get('base');
  if (baseNode) tree.append(card({ node: baseNode, verified: true, sameGroup: same.has('base'), onSelect }));

  const lanes = text('div', 'lanes');
  for (const lane of laneOrder(report)) {
    const column = text('section', 'lane');
    column.append(text('header', 'lane-head', `${lane.label}（${lane.id}）`));
    for (const sid of lane.steps) {
      const node = index.get(sid);
      if (node) column.append(card({ node, verified: true, sameGroup: same.has(sid), onSelect }));
    }
    lanes.append(column);
  }
  tree.append(lanes);
}

export function renderBranchFailure(payload) {
  setStatus('交接批次校验失败：未发布任何步骤，原运行与已查看结果保持不变。', 'error');
  const tree = $('branchTree');
  tree.replaceChildren();
  const box = text('div', 'branch-failure');
  box.setAttribute('role', 'alert');
  box.append(text('strong', '', `✕ ${payload.error || 'handover_rejected'}`));
  box.append(text('p', 'failure-message', payload.message || '交接包未通过复算'));
  const stepLine = text('p', 'failure-step');
  stepLine.append(text('span', '', '失败步骤：'), text('b', '', payload.step || '（未定位到步骤）'));
  box.append(stepLine);
  if (payload.location) box.append(text('p', 'failure-location', `位置：${payload.location}`));
  box.append(text('p', 'failure-note', '本批所有选中步骤均未登记；修正交接包后可重新校验，旧 v1 凭证仍可单独复算。'));
  tree.append(box);
}
