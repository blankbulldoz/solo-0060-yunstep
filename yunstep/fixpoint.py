from dataclasses import dataclass, field

from .budget import DEFAULT_LIMIT, MAX_MODEL_ROWS, MAX_STAGE_ROUNDS, Meter, validate_limit
from .errors import Problem
from .join import candidates
from .planning import Plan
from .witness import Witness


@dataclass(frozen=True)
class Reuse:
    mode: str
    changed_inputs: tuple = ()
    impacted_relations: tuple = ()
    affected_strata: tuple = ()
    reused_strata: tuple = ()
    reused_rows: int = 0
    reused_witnesses: int = 0
    baseline_run: str = ''


@dataclass(frozen=True)
class Model:
    plan: Plan
    rows: dict
    witnesses: dict
    rounds: tuple
    work: int
    limit: int
    reuse: Reuse = field(default_factory=lambda: Reuse('full'))


def evaluate(plan, limit=DEFAULT_LIMIT):
    meter = Meter(validate_limit(limit))
    rows = {name: set(plan.program.facts.get(name, ())) for name in plan.program.relations}
    witnesses = {name: {} for name in rows}
    rows, witnesses, journal = _run_stages(plan, rows, witnesses, meter, frozenset())
    return Model(plan, {name: frozenset(values) for name, values in rows.items()},
                 witnesses, tuple(journal), meter.work, limit)


def evaluate_revised(plan, limit, previous, affected_relations):
    """只重算受影响层，其余层逐行复用旧运行（含首次见证），且不消耗候选额度。

    受影响层从空集重新封闭，层内所有规则照常运行，保留与从头执行一致的
    轮次时钟；整层复用的层完全不进入候选循环，其见证原样保留且不计费。
    """
    meter = Meter(validate_limit(limit))
    rows = {name: set(values) for name, values in previous.rows.items()}
    witnesses = {name: dict(items) for name, items in previous.witnesses.items()}
    relations = plan.program.relations
    for name, relation in relations.items():
        if relation.role == 'input':
            rows[name] = set(plan.program.facts.get(name, ()))
    affected_levels = frozenset(plan.levels[name] for name in affected_relations)
    for name, relation in relations.items():
        if relation.role == 'derived' and plan.levels[name] in affected_levels:
            rows[name] = set()
            witnesses[name] = {}
    skip_stages = frozenset(stage for stage in plan.stages
                            if stage.index not in affected_levels)
    rows, witnesses, journal = _run_stages(plan, rows, witnesses, meter, skip_stages)
    return Model(plan, {name: frozenset(values) for name, values in rows.items()},
                 witnesses, tuple(journal), meter.work, limit)


def _run_stages(plan, rows, witnesses, meter, skip_stages):
    """与原实现逐字相同的轮次屏障循环；skip_stages 中的层整层跳过。"""
    ordered = {name: sorted(values) for name, values in rows.items()}
    journal = []
    count = sum(map(len, rows.values()))
    for stage in plan.stages:
        if stage in skip_stages or not stage.rules:
            continue
        for index in range(1, MAX_STAGE_ROUNDS + 1):
            before = meter.work
            delta = {}
            for rule in stage.rules:
                name = rule.head.relation
                for row, positive, absent in candidates(rule, rows, ordered, meter):
                    if row in rows[name] or (name, row) in delta:
                        continue
                    if count + len(delta) >= MAX_MODEL_ROWS:
                        raise Problem('model_limit', '推导关系超过模型行数上限', name)
                    delta[name, row] = Witness(rule.name, stage.index, index, positive, absent)
            additions = {}
            for (name, row), witness in delta.items():
                rows[name].add(row)
                witnesses[name][row] = witness
                additions[name] = additions.get(name, 0) + 1
            for name in additions:
                ordered[name] = sorted(rows[name])
            count += len(delta)
            journal.append({'stratum': stage.index, 'round': index,
                            'added': additions, 'work': meter.work - before})
            if not delta:
                break
        else:
            raise Problem('round_limit', '达到单层轮次上限，计算未收敛', str(stage.index))
    return rows, witnesses, journal
