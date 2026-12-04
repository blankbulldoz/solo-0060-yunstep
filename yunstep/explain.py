from collections import deque

from .errors import Problem
from .results import inspected_row
from .validation import invalid
from .witness import MeasureWitness, Reference


def explain(model, relation, value, limit=60):
    if type(limit) is not int or not 1 <= limit <= 300:
        invalid('nodes', '见证额度须为 1 到 300 个节点')
    key = inspected_row(model, relation, value)
    if key not in model.rows[relation]:
        raise Problem('not_derived', '该元组在封闭结果中缺席', relation, 404)
    root = Reference(relation, key)
    ids = {root: 0}
    pending = deque([root])
    nodes = []
    omitted = set()
    while pending:
        ref = pending.popleft()
        witness = model.witnesses[ref.relation].get(ref.row)
        node = {'id': ids[ref], 'relation': ref.relation, 'row': ref.row,
                'stratum': model.plan.levels[ref.relation], 'kind': 'rule' if witness else 'fact'}
        if isinstance(witness, MeasureWitness):
            node.update(_measure_node(witness, ids, pending, limit, omitted, model))
        elif witness:
            node.update(_rule_node(witness, ids, pending, limit, omitted, model))
        nodes.append(node)
    return {'root': 0, 'nodes': nodes, 'truncated': bool(omitted), 'omitted': len(omitted)}


def _rule_node(witness, ids, pending, limit, omitted, model):
    links = []
    for child in witness.positive:
        if child not in ids and len(ids) < limit:
            ids[child] = len(ids)
            pending.append(child)
        if child not in ids:
            omitted.add(child)
        links.append({'node': ids.get(child), 'relation': child.relation, 'row': child.row})
    return {'rule': witness.rule, 'round': witness.round, 'kind': 'rule', 'supports': links,
            'absent': [{'relation': item.relation, 'row': item.row,
                        'stratum': model.plan.levels[item.relation]} for item in witness.absent]}


def _measure_node(witness, ids, pending, limit, omitted, model):
    # 每个去重源给一条代表性贡献行作为可追查子节点；额度用尽只省略图节点，
    # distinct_sources 与 count 仍完整保留，省略绝不等于缺席。
    links = []
    local_omitted = 0
    for child in witness.examples:
        if child not in ids and len(ids) < limit:
            ids[child] = len(ids)
            pending.append(child)
        if child not in ids:
            omitted.add(child)
            local_omitted += 1
        links.append({'node': ids.get(child), 'relation': child.relation, 'row': child.row})
    scope = [{'relation': item.relation, 'row': item.row,
              'stratum': model.plan.levels[item.relation]} for item in witness.scope]
    return {'kind': 'measure', 'measure': witness.measure, 'count': witness.count,
            'distinct_sources': list(witness.sources), 'supports': links, 'scope': scope,
            'shown_nodes': len(witness.examples) - local_omitted,
            'truncated_nodes': bool(local_omitted)}
