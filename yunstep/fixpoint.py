from dataclasses import dataclass

from .aggregation import aggregate
from .budget import DEFAULT_LIMIT, MAX_MODEL_ROWS, MAX_STAGE_ROUNDS, Meter, validate_limit
from .errors import Problem
from .join import candidates
from .planning import Plan
from .witness import Witness


@dataclass(frozen=True)
class Model:
    plan: Plan
    rows: dict
    witnesses: dict
    rounds: tuple
    work: int
    limit: int


def evaluate(plan, limit=DEFAULT_LIMIT):
    meter = Meter(validate_limit(limit))
    rows = {name: set(plan.program.facts.get(name, ())) for name in plan.program.relations}
    ordered = {name: sorted(values) for name, values in rows.items()}
    witnesses = {name: {} for name in rows}
    journal = []
    count = sum(map(len, rows.values()))
    for stage in plan.stages:
        for step in stage.steps:
            count = sum(map(len, rows.values()))
            if step.kind == 'rules':
                _fixpoint(stage, step.rules, rows, ordered, witnesses, meter, journal, count)
            else:
                for measure in step.measures:
                    count = _measure(stage, measure, plan, rows, ordered, witnesses, meter, journal, count)
    return Model(plan, {name: frozenset(values) for name, values in rows.items()},
                 witnesses, tuple(journal), meter.work, limit)


def _fixpoint(stage, stage_rules, rows, ordered, witnesses, meter, journal, count):
    for index in range(1, MAX_STAGE_ROUNDS + 1):
        before = meter.work
        delta = {}
        for rule in stage_rules:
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
        journal.append({'kind': 'round', 'stratum': stage.index, 'round': index,
                        'added': additions, 'work': meter.work - before})
        if not delta:
            return
    raise Problem('round_limit', '达到单层轮次上限，计算未收敛', str(stage.index))


def _measure(stage, measure, plan, rows, ordered, witnesses, meter, journal, count):
    before = meter.work
    relation = plan.program.relations[measure.target]
    produced, measure_witnesses, scanned, groups = aggregate(
        measure, relation.columns, ordered, meter, stage.index)
    if count + len(produced) - len(rows[measure.target]) >= MAX_MODEL_ROWS:
        raise Problem('model_limit', '计数关系超过模型行数上限', measure.target)
    count += len(produced) - len(rows[measure.target])
    rows[measure.target] = produced
    ordered[measure.target] = sorted(produced)
    witnesses[measure.target] = measure_witnesses
    journal.append({'kind': 'measure', 'stratum': stage.index, 'measure': measure.name,
                    'added': {measure.target: len(produced)}, 'scanned': scanned,
                    'groups': groups, 'work': meter.work - before})
    return count
