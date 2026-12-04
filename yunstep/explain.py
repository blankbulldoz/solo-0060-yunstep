from collections import deque

from .errors import Problem
from .provenance import origin_dict, trace_dict
from .results import inspected_row
from .validation import invalid
from .witness import Reference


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
        relation = model.plan.program.relations.get(ref.relation)
        node = {'id': ids[ref], 'relation': ref.relation, 'row': ref.row,
                'stratum': model.plan.levels[ref.relation], 'kind': 'rule' if witness else 'fact',
                'relation_origin': trace_dict(relation.trace) if relation is not None else None}
        if witness:
            links = []
            for child in witness.positive:
                if child not in ids and len(ids) < limit:
                    ids[child] = len(ids)
                    pending.append(child)
                if child not in ids:
                    omitted.add(child)
                child_relation = model.plan.program.relations.get(child.relation)
                links.append({'node': ids.get(child), 'relation': child.relation, 'row': child.row,
                              'relation_origin': trace_dict(child_relation.trace)
                              if child_relation is not None else None})
            node.update({'rule': witness.rule, 'round': witness.round,
                         'origin': origin_dict(witness.origin), 'supports': links,
                         'absent': [{'relation': item.relation, 'row': item.row,
                                     'stratum': model.plan.levels[item.relation],
                                     'relation_origin': trace_dict(
                                         model.plan.program.relations[item.relation].trace)
                                     if item.relation in model.plan.program.relations
                                     else None} for item in witness.absent]})
        nodes.append(node)
    return {'root': 0, 'nodes': nodes, 'truncated': bool(omitted), 'omitted': len(omitted)}
