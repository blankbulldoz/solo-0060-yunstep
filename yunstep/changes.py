from dataclasses import replace

from .errors import Problem
from .facts import MAX_INPUT_ROWS
from .validation import identifier, invalid, row, sequence, shape


def revise(plan, changes):
    original = plan.program.facts
    touched = {}
    seen = set()
    for i, item in enumerate(sequence(changes, 'changes', 1, 600)):
        path = f'changes[{i}]'
        shape(item, ('op', 'relation', 'row'), path)
        name = identifier(item['relation'], path + '.relation')
        if name not in original:
            invalid(path, '只能变更已声明的原始事实')
        key = row(item['row'], plan.program.relations[name], path + '.row')
        if (name, key) in seen:
            invalid(path, '一组变更中同一元组只能出现一次')
        seen.add((name, key))
        if name not in touched:
            touched[name] = set(original[name])
        current = touched[name]
        op = item['op']
        if op == 'add' and key not in current:
            current.add(key)
        elif op == 'remove' and key in current:
            current.remove(key)
        elif op in ('add', 'remove'):
            raise Problem('fact_conflict', '新增行已存在，或撤去行未登记', path, 409)
        else:
            invalid(path + '.op', '操作须为 add 或 remove')
    facts = {**original, **{name: frozenset(items) for name, items in touched.items()}}
    if sum(map(len, facts.values())) > MAX_INPUT_ROWS:
        invalid('changes', '变更后的原始事实超过总行数上限')
    return replace(plan, program=replace(plan.program, facts=facts))
