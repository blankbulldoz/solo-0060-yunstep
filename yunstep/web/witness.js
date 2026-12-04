export function renderWitness(result, container, heading) {
  container.replaceChildren();
  heading.textContent = result.truncated ? `已显示 ${result.nodes.length} 节点 · 省略 ${result.omitted}` : `${result.nodes.length} 个节点`;
  for (const node of result.nodes) {
    const card = document.createElement('article');
    card.className = 'node';
    card.id = `witness-${node.id}`;
    const title = document.createElement('strong');
    title.textContent = `${node.relation} ${JSON.stringify(node.row)}`;
    const event = document.createElement('small');
    event.textContent = node.kind === 'fact' ? '原始事实' : `第 ${node.stratum} 层 · 第 ${node.round} 轮 · ${node.rule}`;
    card.append(title, event);
    for (const support of node.supports ?? []) {
      const link = document.createElement(support.node === null ? 'small' : 'a');
      link.textContent = `${support.node === null ? '省略' : '依赖'} ${support.relation} ${JSON.stringify(support.row)}`;
      if (support.node !== null) {
        link.href = `#witness-${support.node}`;
      }
      card.append(link);
    }
    for (const absent of node.absent ?? []) {
      const line = document.createElement('small');
      line.className = 'absent';
      line.textContent = `第 ${absent.stratum} 层封闭后缺席 · ${absent.relation} ${JSON.stringify(absent.row)}`;
      card.append(line);
    }
    container.append(card);
  }
}

const tuple = ref => `${ref.relation} ${JSON.stringify(ref.row)}`;

function smallLine(text, className) {
  const line = document.createElement('small');
  line.textContent = text;
  if (className) line.className = className;
  return line;
}

function branchLines(branch) {
  const lines = [];
  if (branch.kind === 'negative_block') {
    lines.push(smallLine(`候选绑定完成 · 但被低层负条件挡住：${branch.present.map(tuple).join('、')} 成立`, 'absent'));
    if (branch.supports.length) {
      lines.push(smallLine(`已绑定 ${branch.supports.map(tuple).join('、')}（探针可复核）`));
    }
    return lines;
  }
  const missing = branch.needs.role === 'input'
    ? `其余正体已绑定 · 缺少原始事实 ${tuple(branch.needs)}（探针可复核缺席）`
    : `其余正体已绑定 · 缺少派生元组 ${tuple(branch.needs)}`;
  if (branch.cycle) {
    lines.push(smallLine(`${missing}`, 'absent'));
    const link = document.createElement('a');
    link.className = 'cycle';
    link.textContent = `↩ 绕回节点 ${branch.node} · 互相等待，没有可成立的起点`;
    link.href = `#absence-${branch.node}`;
    lines.push(link);
    return lines;
  }
  lines.push(smallLine(missing));
  if (branch.node !== null) {
    const link = document.createElement('a');
    link.textContent = `追查节点 ${branch.node} 的缺席原因`;
    link.href = `#absence-${branch.node}`;
    lines.push(link);
  } else if (branch.needs.role === 'derived') {
    lines.push(smallLine('该派生元组未展开 · 仅由运行结果知其缺席', 'absent'));
  }
  if (branch.supports.length) {
    lines.push(smallLine(`已绑定 ${branch.supports.map(tuple).join('、')}`));
  }
  return lines;
}

export function renderAbsence(result, container, heading) {
  container.replaceChildren();
  const {spent, limit} = result.checks;
  heading.textContent = result.complete
    ? `缺席原因已查完 · 候选检查 ${spent} 次`
    : `部分分支未检查 · 候选检查 ${spent}/${limit} 次`;
  for (const node of result.nodes) {
    const card = document.createElement('article');
    card.className = 'node';
    card.id = `absence-${node.id}`;
    const title = document.createElement('strong');
    title.textContent = `${node.relation} ${JSON.stringify(node.row)}`;
    card.append(title, smallLine(node.complete ? `第 ${node.stratum} 层 · 已检查` : `第 ${node.stratum} 层 · 未检查完`, node.complete ? '' : 'absent'));
    if (node.role !== 'derived') {
      card.append(smallLine('输入关系 · 原始事实未登记'));
    } else if (!node.rules.length) {
      card.append(smallLine('未检查 · 仅由运行结果知其缺席', 'absent'));
    }
    for (const rule of node.rules) {
      card.append(smallLine(`规则 ${rule.rule}${rule.complete ? '' : ' · 还有候选分支未检查完'}`, 'rule'));
      for (const branch of rule.branches) {
        card.append(...branchLines(branch));
      }
      if (rule.unbound) {
        card.append(smallLine(`正体绑不齐 · 第 ${rule.unbound.atom + 1} 项 ${rule.unbound.relation} 之前只有 ${rule.unbound.reached} 个部分绑定，没有任何行能继续`, 'absent'));
      }
    }
    container.append(card);
  }
}
