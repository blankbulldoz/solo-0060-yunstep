from .binding import extend, project
from .contracts import Variable
from .errors import Problem
from .validation import invalid
from .witness import Reference

DEFAULT_SUPPORT_LIMIT = 24
MAX_SUPPORT_LIMIT = 200
# 单次枚举内部允许检查的规则实例上限，防止额度设置下笛卡尔爆炸
MAX_GROUND_CLAUSES = 20000
# 内部递归暂存的支持集合上限，远超对外额度以便顶层判断查全与否
INTERNAL_CAP = 400


def validate_support_limit(value):
    if type(value) is not int or not 1 <= value <= MAX_SUPPORT_LIMIT:
        invalid('support_limit', f'支持额度须为 1 到 {MAX_SUPPORT_LIMIT} 的整数')
    return value


def validate_shared_limit(value):
    if type(value) is not int or not 1 <= value <= 300:
        invalid('maximum', '共有行额度须为 1 到 300 行')
    return value


def _fact_key(reference):
    return reference.relation, reference.row


def _ground_clauses(rule, target, model, meter):
    """枚举能生成目标行、且负检查在本运行封闭结果中有效的规则实例。

    每条实例返回 (正体引用, 已核实的缺席引用)。头中的常量与变量先固定，
    正体只取本运行封闭模型里成立的行，负体投影行必须在对应关系中缺席。
    """
    positives = tuple(atom for atom in rule.body if not atom.negative)
    negatives = tuple(atom for atom in rule.body if atom.negative)
    head_bindings = {}
    for term, value in zip(rule.head.terms, target.row):
        if isinstance(term, Variable):
            if head_bindings.setdefault(term.name, value) != value:
                return
        elif term != value:
            return

    def join(index, bindings, positive):
        if meter['clauses'] >= MAX_GROUND_CLAUSES:
            return
        if index < len(positives):
            atom = positives[index]
            for row in model.rows[atom.relation]:
                meter['clauses'] += 1
                extension = extend(atom.terms, row, bindings)
                if extension is None:
                    continue
                yield from join(index + 1, extension, (*positive, Reference(atom.relation, row)))
            return
        absent = []
        for atom in negatives:
            row = project(atom.terms, bindings)
            meter['clauses'] += 1
            if row in model.rows[atom.relation]:
                # 负检查在本运行的低层封闭结果里不成立，该实例不能作为支持
                return
            absent.append(Reference(atom.relation, row))
        yield tuple(positive), tuple(absent)

    yield from join(0, dict(head_bindings), ())


def _sort_key(fact_set):
    return tuple(sorted((relation, list(row)) for relation, row in fact_set))


def _prune(sets, cap):
    """保留按包含关系最小的集合，确定性截断到容量。"""
    ordered = sorted(sets, key=lambda item: (len(item), _sort_key(item)))
    kept = []
    for candidate in ordered:
        if all(not existing <= candidate for existing in kept):
            kept.append(candidate)
        if len(kept) == cap:
            break
    return kept


def _minimal_sets(model, target, meter, ancestors, memo):
    """枚举目标行全部按包含关系最小的原始事实集合。

    只接受有根的有限推导：正体依赖再次遇到祖先时该分支直接舍弃，
    因此含环输入里的无根循环本身不会产生任何支持。
    返回 (最小集合元组, 查全标志, 规则实例是否触及内部上限)。
    """
    relation = model.plan.program.relations[target.relation]
    if relation.role == 'input':
        return (((frozenset((_fact_key(target),)),), True, False)
                if target.row in model.rows[target.relation] else ((), True, False))
    if target in ancestors:
        return (), True, False
    memo_key = (target, ancestors)
    if memo_key in memo:
        return memo[memo_key]
    collected = []
    complete = True
    capped = False
    next_ancestors = ancestors | {target}
    for rule in model.plan.program.rules:
        if rule.head.relation != target.relation:
            continue
        for positive, _absent in _ground_clauses(rule, target, model, meter):
            if meter['clauses'] >= MAX_GROUND_CLAUSES:
                complete = False
                break
            branch_sets = [frozenset()]
            branch_complete = True
            for child in positive:
                child_sets, child_complete, child_capped = _minimal_sets(
                    model, child, meter, next_ancestors, memo)
                branch_complete = branch_complete and child_complete
                capped = capped or child_capped
                merged = []
                for base in branch_sets:
                    for child_set in child_sets:
                        combined = base | child_set
                        if all(not existing <= combined for existing in merged):
                            merged = [item for item in merged if not combined <= item]
                            merged.append(combined)
                branch_sets = merged
                if len(branch_sets) > INTERNAL_CAP:
                    capped = True
                    branch_sets = _prune(branch_sets, INTERNAL_CAP)
            for support in branch_sets:
                if all(not existing <= support for existing in collected):
                    collected = [item for item in collected if not support <= item]
                    collected.append(support)
                    if len(collected) > INTERNAL_CAP:
                        capped = True
                        collected = _prune(collected, INTERNAL_CAP)
            if not branch_complete:
                complete = False
        if meter['clauses'] >= MAX_GROUND_CLAUSES:
            complete = False
            break
    result = (tuple(sorted(collected, key=_sort_key)), complete, capped)
    memo[memo_key] = result
    return result


def enumerate_supports(model, relation, row, limit=DEFAULT_SUPPORT_LIMIT):
    validate_support_limit(limit)
    target = Reference(relation, row)
    if row not in model.rows[relation]:
        return {'relation': relation, 'row': list(row), 'present': False,
                'supports': [], 'complete': True, 'omitted': 0, 'limit': limit}
    meter = {'clauses': 0}
    supports, complete, capped = _minimal_sets(model, target, meter, frozenset(), {})
    if meter['clauses'] >= MAX_GROUND_CLAUSES:
        complete = False
    documents = [_support_doc(support) for support in supports[:limit]]
    # 只有真的还有最小集合没列出，或内部枚举触顶，才算未查全
    truncated = len(supports) > limit or capped or not complete
    return {'relation': relation, 'row': list(row), 'present': True,
            'supports': documents, 'complete': not truncated,
            'omitted': len(supports) - len(documents) if truncated else 0,
            'limit': limit, 'ground_clauses': meter['clauses']}


def _support_doc(fact_set):
    return {'facts': [{'relation': relation, 'row': list(row)} for relation, row in sorted(fact_set)]}


def support_comparison(left, right, name, maximum=100, support_limit=DEFAULT_SUPPORT_LIMIT):
    validate_shared_limit(maximum)
    validate_support_limit(support_limit)
    if left.plan.program.relations[name].columns != right.plan.program.relations[name].columns:
        raise Problem('schema_mismatch', '字段名称、顺序和类型须一致才可比较', name, 409)
    if left.plan.program.rules != right.plan.program.rules:
        raise Problem('rules_mismatch', '两次运行的规则清单不一致，支持无法逐项对照', name, 409)
    shared = sorted(left.rows[name] & right.rows[name])
    examined = shared[:maximum]
    rows = []
    counts = {'equal': 0, 'changed': 0, 'incomplete': 0}
    for value in examined:
        left_view = enumerate_supports(left, name, value, support_limit)
        right_view = enumerate_supports(right, name, value, support_limit)
        left_sets = _to_sets(left_view)
        right_sets = _to_sets(right_view)
        gained = right_sets - left_sets
        lost = left_sets - right_sets
        complete = left_view['complete'] and right_view['complete']
        if not complete:
            status = 'incomplete'
        elif gained or lost:
            status = 'changed'
        else:
            status = 'equal'
        counts[status] += 1
        rows.append({'row': list(value), 'status': status,
                     'left_complete': left_view['complete'], 'right_complete': right_view['complete'],
                     'gained': [_support_doc(setting) for setting in sorted(gained, key=_sort_key)],
                     'lost': [_support_doc(setting) for setting in sorted(lost, key=_sort_key)],
                     'shared_support_count': len(left_sets & right_sets),
                     'left_support_count': len(left_sets), 'right_support_count': len(right_sets)})
    return {'relation': name, 'shared_count': len(shared), 'examined_count': len(examined),
            'unexamined_count': len(shared) - len(examined), 'maximum': maximum,
            'support_limit': support_limit, 'counts': counts, 'rows': rows}


def _to_sets(view):
    return {frozenset((item['relation'], tuple(item['row'])) for item in support['facts'])
            for support in view['supports']}
