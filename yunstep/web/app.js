import { element, options, renderComparison, renderPlan, renderRows, renderRun } from './render.js';
import { renderWitness } from './witness.js';
import { renderBranchPack, renderBranchReport, renderBranchFailure } from './branch.js';

const state = { runs: new Map(), run: null, offset: 0, next: null, busy: false };
const size = 18;
const RUN_CACHE_CAP = 64;
const emptyProof = '点选结果元组，查看成立依据。';
const limit = () => element('limit').valueAsNumber;
const writeDocument = value => { element('document').value = JSON.stringify(value, null, 2); };
let branchPack = null;

async function api(action, data) {
  const response = await fetch(`/api/yunstep/${action}`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
  });
  const value = await response.json();
  if (!response.ok) {
    const error = new Error(value.location ? `${value.message}（${value.location}）` : value.message);
    error.payload = value;
    throw error;
  }
  return value;
}

function readEditor(id) {
  try { return JSON.parse(element(id).value); }
  catch { throw new Error('输入不是有效的 JSON'); }
}

function current() {
  if (!state.run) throw new Error('请先求值或复算');
  return state.run;
}

function message(text, problem = false) {
  const status = element('status');
  status.textContent = text;
  status.classList.toggle('error', problem);
}

async function task(action) {
  if (state.busy) return;
  state.busy = true;
  document.querySelector('main').setAttribute('aria-busy', 'true');
  try { await action(); }
  catch (error) { message(error.message, true); }
  finally {
    state.busy = false;
    document.querySelector('main').setAttribute('aria-busy', 'false');
  }
}

function selectRun(run, compareWith) {
  if (!state.runs.has(run.run)) {
    state.runs.set(run.run, run);
    if (state.runs.size > RUN_CACHE_CAP) state.runs.delete(state.runs.keys().next().value);
  }
  state.run = run.run;
  const previous = element('relation').value;
  const labelOf = item => item.node_id
    ? `${item.node_id} · ${item.result_hash.slice(0, 6)} · ${item.run.slice(0, 5)}`
    : `${item.result_hash.slice(0, 8)} / ${item.run.slice(0, 5)}`;
  const entries = Array.from(state.runs.values()).reverse().map(item => [item.run, labelOf(item)]);
  options(element('activeRun'), entries, run.run);
  options(element('leftRun'), entries, compareWith || entries[1]?.[0] || run.run);
  const preferred = run.relations.find(item => item.name === previous)
    || run.relations.find(item => item.name === 'emits' && item.count)
    || run.relations.find(item => item.role === 'derived' && item.count)
    || run.relations[0];
  options(element('relation'), run.relations.map(item => [item.name, `${item.name} (${item.count})`]), preferred.name);
  renderPlan(run.plan);
  element('planLabel').textContent = '所选运行的计划';
  renderRun(run);
}

function clearProof(text, label) {
  const line = document.createElement('p');
  line.className = 'empty';
  line.textContent = text;
  element('proof').replaceChildren(line);
  element('proofLabel').textContent = label;
}

function selection() { return {run: current(), relation: element('relation').value}; }

async function showWitness(row) {
  const result = await api('proof', {...selection(), row});
  element('probeInput').value = JSON.stringify(row);
  renderWitness(result, element('proof'), element('proofLabel'));
}

async function fillRows(offset = 0) {
  const page = await api('relation', {...selection(), offset, size});
  state.offset = offset;
  state.next = page.next;
  clearProof(emptyProof, '等待选取');
  renderRows(page, row => task(() => showWitness(row)));
}

async function display(run, caption) {
  const historic = state.run;
  selectRun(run, historic);
  await fillRows();
  message(caption);
}

async function execute() {
  const document = readEditor('document');
  message('正在计算不动点…');
  const run = await api('execute', {document, limit: limit()});
  await display(run, '已收敛 · 结果可核对');
}

async function preset() {
  const response = await fetch('/yunstep/propagation.json');
  if (!response.ok) throw new Error('无法读取内置示例');
  writeDocument(await response.json());
  await execute();
}

const bind = (id, action) => element(id).addEventListener('click', () => task(action));
bind('sample', preset);
bind('execute', execute);
bind('plan', async () => {
  renderPlan(await api('plan', {document: readEditor('document')}));
  element('planLabel').textContent = '编辑器内容的编译计划';
  message('已编译编辑器中的规则 · 结果区保留所选运行');
});
bind('previous', () => fillRows(Math.max(0, state.offset - size)));
bind('next', () => state.next === null ? null : fillRows(state.next));
bind('patch', async () => {
  const run = await api('patch', {run: current(), changes: readEditor('changes'), limit: limit()});
  const receipt = await api('receipt', {run: run.run});
  writeDocument(receipt.document);
  await display(run, '原始事实已变更 · 基准运行仍可查看');
});
bind('compare', async () => {
  const diff = await api('compare', {left: element('leftRun').value, right: current(), relation: element('relation').value});
  renderComparison(diff);
  message('对照已完成');
});
bind('receipt', async () => {
  const receipt = await api('receipt', {run: current()});
  const url = URL.createObjectURL(new Blob([JSON.stringify(receipt)], {type: 'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = `yunstep-${receipt.result_hash.slice(0, 12)}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  message('凭证已生成');
});
element('activeRun').addEventListener('change', event => task(async () => {
  selectRun(state.runs.get(event.target.value), state.run);
  await fillRows();
  message('已切换观察运行');
}));
element('relation').addEventListener('change', () => task(() => fillRows()));
element('probeForm').addEventListener('submit', event => {
  event.preventDefault();
  task(async () => {
    const row = readEditor('probeInput');
    const result = await api('probe', {...selection(), row});
    if (result.present) await showWitness(row);
    else clearProof('该元组在封闭结果中缺席。', '缺席');
    message(result.present ? '探针成立' : '探针缺席');
  });
});
function fileInput(id, action) {
  element(id).addEventListener('change', event => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    task(async () => {
      if (file.size > 4 * 1024 * 1024) throw new Error('JSON 文件超过 4 MiB');
      let data;
      try { data = JSON.parse(await file.text()); }
      catch { throw new Error('文件不是有效的 JSON'); }
      await action(data);
    });
  });
}
fileInput('inputFile', async value => {
  writeDocument(value);
  await execute();
});

function holdBranchPack(pack) {
  branchPack = pack;
  element('branchDownload').disabled = false;
  element('branchReplay').disabled = false;
  element('branchQuota').textContent =
    `包内总候选额度 ${Number(pack.quota).toLocaleString('zh-CN')} · ${pack.steps.length} 个步骤 · ${(pack.branches || []).length} 条分支`;
  renderBranchPack(pack);
}

async function publishBranchReport(report, autoNode = 'a2') {
  for (const node of report.tree) state.runs.set(node.run, node);
  renderBranchReport(report, node => task(() =>
    display(node, `分支步骤 ${node.id}（${node.branch || '基础'}）· 父 ${node.parent || '—'} 已载入结果区`)));
  const target = report.tree.find(node => node.id === autoNode)
    || report.tree[report.tree.length - 1];
  await display(target, `整批 ${report.steps_total} 步已一起发布 · 正在查看 ${target.id}`);
}

fileInput('replayFile', async receipt => {
  if (receipt && receipt.format === 'yunstep-branch-pack:v2') {
    holdBranchPack(receipt);
    const report = await api('handover-replay', {pack: receipt});
    await publishBranchReport(report);
    message('v2 交接包复算完成 · 全部步骤已一起可见');
    return;
  }
  const run = await api('replay', {receipt, limit: limit()});
  writeDocument(receipt.document);
  await display(run, 'v1 凭证复算完成 · 输入与结果指纹一致');
});

fileInput('branchFile', async pack => {
  if (!pack || pack.format !== 'yunstep-branch-pack:v2') {
    throw new Error('这不是 yunstep-branch-pack:v2 交接包；v1 凭证请使用“导入 v1 并单次复算”');
  }
  holdBranchPack(pack);
  message('已导入 v2 交接包 · 点击“校验并整批复算”');
});

bind('branchDemo', async () => {
  const pack = await api('handover', {demo: true});
  holdBranchPack(pack);
  message('已载入内置相邻分支演示包 · 可下载文件或直接整批复算');
});

bind('branchDownload', () => {
  if (!branchPack) throw new Error('请先载入或导入交接包');
  const blob = new Blob([JSON.stringify(branchPack, null, 2)], {type: 'application/json'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `yunstep-branch-pack-${branchPack.base.result_hash.slice(0, 12)}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  message('v2 分支交接文件已下载');
});

bind('branchReplay', async () => {
  if (!branchPack) throw new Error('请先载入或导入交接包');
  renderBranchPack(branchPack);
  try {
    const report = await api('handover-replay', {pack: branchPack});
    await publishBranchReport(report);
    message(`交接批次通过 · 候选 ${report.work}/${report.quota} · 失败步骤无 · 整批已发布`);
  } catch (error) {
    renderBranchFailure(error.payload || {error: 'handover_rejected', message: error.message});
    message('交接批次被拒绝 · 未发布这一批', true);
  }
});

task(preset);
