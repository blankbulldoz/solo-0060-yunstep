from .contracts import Facts
from .errors import Problem
from .facts import MAX_INPUT_ROWS
from .validation import identifier, invalid, row, sequence, shape


def revise(plan, facts, changes):
    """在旧运行的事实版本上应用一批变更，产出新的事实版本。

    编译计划保持不变；任一变更未实际增删一行即整批拒绝，
    调用方在拿到新事实前仍可继续使用旧运行。
    """
    original = facts.rows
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
    rows = {**original, **{name: frozenset(items) for name, items in touched.items()}}
    if sum(map(len, rows.values())) > MAX_INPUT_ROWS:
        invalid('changes', '变更后的原始事实超过总行数上限')
    return Facts(rows)
