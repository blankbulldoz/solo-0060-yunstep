from .errors import Problem
from .validation import invalid, row


def definition(model, name):
    if not isinstance(name, str) or name not in model.rows:
        raise Problem('unknown_relation', '运行中没有该关系', 'relation', 404)
    return model.plan.program.relations[name]


def inspected_row(model, name, value):
    return row(value, definition(model, name), 'row')


def summary(model):
    return {'relations': [{'name': name, 'role': relation.role, 'count': len(model.rows[name]),
                           'stratum': model.plan.levels[name]}
                          for name, relation in model.plan.program.relations.items()],
            'rounds': model.rounds, 'work': model.work, 'limit': model.limit,
            'billed_work': model.work, 'reused': reuse_summary(model.reuse)}


def reuse_summary(reuse):
    return {'mode': reuse.mode,
            'changed_inputs': list(reuse.changed_inputs),
            'impacted_relations': list(reuse.impacted_relations),
            'affected_strata': list(reuse.affected_strata),
            'reused_strata': list(reuse.reused_strata),
            'reused_rows': reuse.reused_rows,
            'reused_witnesses': reuse.reused_witnesses,
            'baseline_run': reuse.baseline_run}


def page(model, relation, offset=0, size=40):
    decl = definition(model, relation)
    if type(offset) is not int or offset < 0:
        invalid('offset', '起始位置须为非负整数')
    if type(size) is not int or not 1 <= size <= 100:
        invalid('size', '分页大小须为 1 到 100 的整数')
    rows = sorted(model.rows[relation])
    return {'relation': relation, 'columns': [name for name, _ in decl.columns], 'total': len(rows),
            'offset': offset, 'rows': rows[offset:offset + size],
            'next': offset + size if offset + size < len(rows) else None}


def probe(model, relation, value):
    key = inspected_row(model, relation, value)
    witness = model.witnesses[relation].get(key)
    return {'relation': relation, 'row': key, 'present': key in model.rows[relation],
            'stratum': model.plan.levels[relation], 'round': witness.round if witness else None}
