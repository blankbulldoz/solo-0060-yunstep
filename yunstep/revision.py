from dataclasses import replace

from .changes import revise
from .errors import Problem
from .fixpoint import Reuse, evaluate_revised
from .impact import affected_strata


def _same_program_shape(left, right):
    """修订只允许改变原始事实：关系声明与规则须逐字一致，才可确认局部影响。"""
    return left.relations == right.relations and left.rules == right.rules


def revise_run(previous, changes, limit):
    """基于已保存运行做局部修订，返回带复用报告的新模型。

    预算不足会在任何发布动作之前由求值层抛出，旧运行保持原样、仍可查看。
    """
    base_plan = previous.model.plan
    new_plan = revise(base_plan, changes)
    changed_inputs = tuple(sorted(
        name for name in base_plan.program.facts
        if base_plan.program.facts[name] != new_plan.program.facts[name]))
    if not changed_inputs:
        raise Problem('fact_conflict', '该批变更没有实际插入或撤去任何原始事实', 'changes', 409)
    if not _same_program_shape(base_plan.program, new_plan.program):
        # revise() 只改事实，正常不会走到这里；保留为结构性防线。
        raise Problem('invalid_input', '局部修订要求规则与关系声明保持不变', 'document')
    impacted, strata = affected_strata(new_plan, changed_inputs)
    model = evaluate_revised(new_plan, limit, previous.model, frozenset(impacted))
    all_strata = {stage.index for stage in new_plan.stages}
    reused_strata = tuple(sorted(all_strata - strata))
    relations = new_plan.program.relations
    reused_rows = sum(len(previous.model.rows[name]) for name in previous.model.rows
                      if new_plan.levels[name] in reused_strata and relations[name].role == 'derived')
    reused_witnesses = sum(len(previous.model.witnesses.get(name, ())) for name
                           in previous.model.witnesses
                           if new_plan.levels[name] in reused_strata
                           and relations[name].role == 'derived')
    reuse = Reuse('revised', changed_inputs, tuple(sorted(impacted)), tuple(sorted(strata)),
                  reused_strata, reused_rows, reused_witnesses, previous.key)
    return replace(model, reuse=reuse)
