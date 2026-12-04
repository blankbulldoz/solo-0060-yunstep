import { renderWitness } from './witness.js';

const $ = id => document.getElementById(id);
const STATUS_LABEL = { complete: '完整', absent: '确证缺席', incomplete: '未完成' };

async function api(action, data) {
  const response = await fetch(`/api/yunstep/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  const value = await response.json();
  if (!response.ok) {
    throw new Error(value.location ? `${value.message}（${value.location}）` : value.message);
  }
  return value;
}

function text(tag, content, className) {
  const node = document.createElement(tag);
  node.textContent = content;
  if (className) node.className = className;
  return node;
}

let graphSequence = 0;

function renderBatchProof(proof, box) {
  const heading = text('small', '');
  renderWitness(proof, box, heading);
  const prefix = `batch-graph-${++graphSequence}-`;
  box.querySelectorAll('[id^="witness-"]').forEach(node => {
    node.id = prefix + node.id;
  });
  box.querySelectorAll('a[href^="#witness-"]').forEach(link => {
    link.setAttribute('href', '#' + prefix + link.getAttribute('href').slice(1));
  });
  box.prepend(heading);
}

function renderMatchesTable(target) {
  const table = document.createElement('table');
  const head = document.createElement('thead');
  const headRow = document.createElement('tr');
  for (const column of target.columns) {
    headRow.append(text('th', column.name));
  }
  head.append(headRow);
  table.append(head);
  const body = document.createElement('tbody');
  const shown = target.matches.slice(0, 50);
  for (const row of shown) {
    const tr = document.createElement('tr');
    for (const value of row) {
      tr.append(text('td', String(value)));
    }
    body.append(tr);
  }
  table.append(body);
  return { table, shown: shown.length };
}

function renderTarget(target) {
  const card = text('article', '', `batch-target ${target.status}`);
  const header = document.createElement('header');
  header.append(text('strong', `${target.id} · ${target.relation}`));
  header.append(text('span', STATUS_LABEL[target.status] ?? target.status, `batch-badge ${target.status}`));
  card.append(header);

  const bindings = target.bindings.length
    ? target.bindings.map(binding => `${binding.field}=${JSON.stringify(binding.value)}`).join('，')
    : '无绑定（查询全部字段）';
  card.append(text('small',
    `绑定：${bindings} · 匹配 ${target.match_count} 行 · 所在层 ${target.stage}`, 'batch-meta'));

  if (target.status === 'incomplete') {
    card.append(text('p',
      `共享批次额度在该目标所在层收敛前耗尽（${target.reason}）。下表/见证仅为已合并轮次的部分结果，该目标标记为未完成，不能当作完整结论。`,
      'batch-note'));
  }
  if (target.status === 'absent' && target.absence?.confirmed) {
    const rounds = target.absence.stage_rounds?.length ?? 0;
    card.append(text('p',
      `确证缺席：目标关系所在层已封闭${rounds ? `（该层 ${rounds} 轮收敛记录）` : ''}，给定绑定过滤后没有匹配；这不同于额度耗尽的未知。`,
      'batch-cert'));
  }

  if (target.matches.length) {
    const { table, shown } = renderMatchesTable(target);
    card.append(table);
    if (target.match_count > shown) {
      card.append(text('p', `界面仅列前 ${shown} 行，共 ${target.match_count} 行；全部匹配在 API 响应的 matches 中。`, 'batch-meta'));
    }
  }

  if (target.proofs?.length) {
    const details = document.createElement('details');
    details.append(text('summary',
      `证明图 ${target.proofs.length} 条${target.proofs_beyond_cap ? `（另有 ${target.proofs_beyond_cap} 行仅附紧凑见证）` : ''}`));
    for (const graph of target.proofs) {
      details.append(text('small', `行 ${JSON.stringify(graph.row)}`, 'batch-meta batch-graph-label'));
      const box = document.createElement('div');
      box.className = 'proof batch-proof';
      renderBatchProof(graph.proof, box);
      details.append(box);
    }
    card.append(details);
  } else if (target.witnesses?.length) {
    const details = document.createElement('details');
    details.append(text('summary', `紧凑首次见证 ${target.witnesses.length} 条`));
    target.witnesses.forEach((witness, index) => {
      const line = witness
        ? `#${index + 1} 第 ${witness.stratum} 层第 ${witness.round} 轮 · ${witness.rule} · 正支持 ${witness.positive.length} 项 · 低层缺席 ${witness.absent.length} 项`
        : `#${index + 1} 原始事实行`;
      details.append(text('p', line, 'batch-witness-line'));
    });
    card.append(details);
  }
  return card;
}

function renderBatch(result) {
  const host = $('batchResults');
  host.replaceChildren();
  const cutoff = result.cutoff
    ? ` · 截止第 ${result.cutoff.stage} 层第 ${result.cutoff.round} 轮（${result.cutoff.reason}，中断轮计数 ${result.cutoff.round_work ?? 0}）`
    : ' · 整批已收敛并发布作用域运行';
  host.append(text('div',
    `整批计费：候选检查 ${result.work.toLocaleString('zh-CN')} / 额度 ${result.limit.toLocaleString('zh-CN')}`
    + ` · 完整 ${result.summary.complete} · 确证缺席 ${result.summary.absent} · 未完成 ${result.summary.incomplete}${cutoff}`,
    'batch-head'));
  for (const target of result.targets) {
    host.append(renderTarget(target));
  }
}

const DEFAULT_TARGETS = [
  { id: 'ridge-caps', relation: 'emits', bindings: { station: 'ridge' } },
  { id: 'sync-sites', relation: 'emits', bindings: { channel: 'sync' } },
  { id: 'silent-cold', relation: 'silent', bindings: { station: 'cold' } },
  { id: 'silent-ridge', relation: 'silent', bindings: { station: 'ridge' } },
];

$('batchTargets').value = JSON.stringify(DEFAULT_TARGETS, null, 2);

$('batchScene').addEventListener('click', async () => {
  const label = $('batchLabel');
  try {
    const response = await fetch('/yunstep/batch-request-low.json');
    if (!response.ok) throw new Error('核验场景资源不可用');
    const request = await response.json();
    $('document').value = JSON.stringify(request.document, null, 2);
    $('batchTargets').value = JSON.stringify(request.targets, null, 2);
    if (request.limit) $('limit').value = request.limit;
    label.textContent = `已载入核验场景：低额度 ${request.limit}（完整执行在此额度失败）；点击“运行批次”查看完整/缺席/未完成三态`;
  } catch (error) {
    label.textContent = `场景载入失败：${error.message}`;
  }
});

$('batchRun').addEventListener('click', async () => {
  const button = $('batchRun');
  const label = $('batchLabel');
  const host = $('batchResults');
  button.disabled = true;
  label.textContent = '正在执行定向绑定批次…';
  try {
    const document = JSON.parse($('document').value);
    const targets = JSON.parse($('batchTargets').value);
    const limit = Number($('limit').value) || 800000;
    const result = await api('batch', {
      document, targets, limit, proof_nodes: 300, proof_match_cap: 64,
    });
    renderBatch(result);
    label.textContent = `批次已返回 · 工作 ${result.work} / 额度 ${result.limit} · 三态计数见结果区`;
  } catch (error) {
    host.replaceChildren(text('p', error.message, 'empty batch-error'));
    label.textContent = '批次被拒绝或执行失败（见结果区与状态）';
  } finally {
    button.disabled = false;
  }
});
