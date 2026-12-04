from .errors import Problem
from .provenance import origin_dict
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
            'rounds': model.rounds, 'work': model.work, 'limit': model.limit}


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
            'stratum': model.plan.levels[relation], 'round': witness.round if witness else None,
            'origin': origin_dict(witness.origin) if witness is not None else None}
