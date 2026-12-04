import { element, options, renderComparison, renderPlan, renderRows, renderRun, renderSupportComparison, renderSupportView } from './render.js';
import { renderWitness } from './witness.js';

const state = { runs: new Map(), run: null, offset: 0, next: null, busy: false };
const size = 18;
const emptyProof = '点选结果元组，查看成立依据。';
const limit = () => element('limit').valueAsNumber;
const writeDocument = value => { element('document').value = JSON.stringify(value, null, 2); };

async function api(action, data) {
  const response = await fetch(`/api/yunstep/${action}`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
  });
  const value = await response.json();
  if (!response.ok) throw new Error(value.location ? `${value.message}（${value.location}）` : value.message);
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
    if (state.runs.size > 8) state.runs.delete(state.runs.keys().next().value);
  }
  state.run = run.run;
  const previous = element('relation').value;
  const entries = Array.from(state.runs.values()).reverse().map(item => [item.run, item.result_hash.slice(0, 8) + ' / ' + item.run.slice(0, 5)]);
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
bind('supportCompare', async () => {
  const diff = await api('support_compare', {
    left: element('leftRun').value, right: current(), relation: element('relation').value,
    maximum: Number(element('sharedLimit').value), support_limit: Number(element('supportLimit').value),
  });
  renderSupportComparison(diff, row => task(async () => {
    const view = await api('supports', {run: current(), relation: element('relation').value, row,
      support_limit: Number(element('supportLimit').value)});
    renderSupportView(view);
    message('已列出该行在当前运行中的最小支持');
  }));
  message('支持对照已完成 · 未查全行与已证实行分开');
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
fileInput('replayFile', async receipt => {
  const run = await api('replay', {receipt, limit: limit()});
  writeDocument(receipt.document);
  await display(run, '复算完成 · 输入与结果指纹一致');
});
task(preset);
