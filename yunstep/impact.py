from collections import defaultdict


def impacted_relations(plan, changed_inputs):
    """沿依赖边求受变更输入影响的派生关系闭包。

    边 subject → needs 表示 subject 的规则读取 needs；反向传播即可得到
    “可能因这些输入事实变化而改变”的全部关系。不在闭包内的派生关系
    与其所在整层都可安全复用旧运行结果。
    """
    reverse = defaultdict(set)
    for edge in plan.edges:
        reverse[edge.needs].add(edge.subject)
    seen = set()
    pending = list(changed_inputs)
    while pending:
        current = pending.pop()
        for child in reverse[current] - seen:
            seen.add(child)
            pending.append(child)
    return {name for name in seen if plan.program.relations[name].role == 'derived'}


def affected_strata(plan, changed_inputs):
    impacted = impacted_relations(plan, changed_inputs)
    strata = {plan.levels[name] for name in impacted}
    return impacted, strata
