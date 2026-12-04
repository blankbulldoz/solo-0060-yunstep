from dataclasses import dataclass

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


def evaluate(plan, limit=DEFAULT_LIMIT, meter=None):
    if meter is None:
        meter = Meter(validate_limit(limit))
    start_work = meter.work
    rows = {name: set(plan.program.facts.get(name, ())) for name in plan.program.relations}
    ordered = {name: sorted(values) for name, values in rows.items()}
    witnesses = {name: {} for name in rows}
    journal = []
    count = sum(map(len, rows.values()))
    for stage in plan.stages:
        if not stage.rules:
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
    return Model(plan, {name: frozenset(values) for name, values in rows.items()},
                 witnesses, tuple(journal), meter.work - start_work, meter.limit)
