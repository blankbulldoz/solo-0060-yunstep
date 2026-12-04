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
    if (node.kind === 'measure') {
      event.textContent = `第 ${node.stratum} 层 · 计数 ${node.measure} · 独立源 ${node.count} 个`;
      card.append(title, event);
      const sources = document.createElement('small');
      sources.className = node.truncated_nodes ? 'absent' : '';
      sources.textContent = `去重源 ${JSON.stringify(node.distinct_sources)}（图节点省略时计数与源清单仍完整）`;
      card.append(sources);
      for (const ref of node.scope ?? []) {
        const line = document.createElement('small');
        line.textContent = `分组范围 · ${ref.relation} ${JSON.stringify(ref.row)}`;
        card.append(line);
      }
    } else {
      event.textContent = node.kind === 'fact' ? '原始事实' : `第 ${node.stratum} 层 · 第 ${node.round} 轮 · ${node.rule}`;
      card.append(title, event);
    }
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
