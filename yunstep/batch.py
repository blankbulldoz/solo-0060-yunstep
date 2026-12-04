"""定向绑定批次求值。

与 ``fixpoint.evaluate`` 的全模型求值不同，本模块面向一批“给定任意字段绑定”
的目标：

1. 先编译完整文档（沿用全部语法、类型与分层校验，负依赖环照样拒绝）；
2. 按符号依赖求每个目标关系的反向可达闭包，整批只计算闭包内的关系与规则，
   与查询无关的链路（例如无关大扇出）不会进入候选枚举；
3. 整批共用同一个 :class:`~yunstep.budget.Meter` 额度与同一份共享行/见证
   状态——两个目标命中同一中间关系时，该关系只求值一次；
4. 额度在层/轮边界处优雅截止：已封闭层中的目标给出 ``complete``（含全部匹配
   与逐行首次见证/证明图）或 ``absent``（封闭集合上确无匹配的确证缺席），
   未封闭层中的目标一律 ``incomplete``，绝不把未知写成缺席。

求值循环与 ``fixpoint.evaluate`` 同构（同一 ``candidates``、同一轮屏障、同一
确定性首次见证），因此高额度批次的每个目标都能与完整运行的关系切片逐行核对。
"""

import argparse
import json
from dataclasses import dataclass, replace
from pathlib import Path

from .budget import (
    DEFAULT_LIMIT,
    MAX_MODEL_ROWS,
    MAX_STAGE_ROUNDS,
    Meter,
    validate_limit,
)
from .document import parse
from .errors import Problem
from .explain import explain
from .fingerprints import input_identity
from .fixpoint import Model
from .join import candidates
from .planning import compile_program
from .validation import cell, identifier, invalid, sequence, shape
from .witness import Witness

MAX_TARGETS = 64
MAX_PROOF_NODES = 300
DEFAULT_PROOF_NODES = 120
DEFAULT_PROOF_MATCH_CAP = 24
MAX_PROOF_MATCH_CAP = 500

STATUS_COMPLETE = 'complete'
STATUS_ABSENT = 'absent'
STATUS_INCOMPLETE = 'incomplete'


@dataclass(frozen=True)
class Target:
    id: str
    relation: str
    columns: tuple
    bindings: tuple  # ((字段序号, 已类型化值), ...)，按序号排序


@dataclass(frozen=True)
class Cutoff:
    reason: str  # work_limit | round_limit
    stage: int
    round: int
    work: int
    round_work: int = 0  # 截止轮在中断前已消耗的候选计数（该轮 delta 未合并）


@dataclass(frozen=True)
class BatchEvaluation:
    plan: object
    model: Model
    journal: tuple
    work: int
    limit: int
    cutoff: object  # Cutoff | None
    closed_stages: frozenset
    close_work: dict


@dataclass(frozen=True)
class BatchRun:
    payload: dict
    model: Model
    scope_input_hash: str
    completed: bool


def _proof_node_limit(value):
    if type(value) is not int or not 1 <= value <= MAX_PROOF_NODES:
        invalid('proof_nodes', f'见证节点额度须为 1 到 {MAX_PROOF_NODES} 的整数')
    return value


def _proof_match_cap(value):
    if type(value) is not int or not 0 <= value <= MAX_PROOF_MATCH_CAP:
        invalid('proof_match_cap', f'每目标内嵌证明图的匹配上限须为 0 到 {MAX_PROOF_MATCH_CAP} 的整数')
    return value


def parse_targets(raw, program):
    """校验批次目标并把绑定值按关系列类型定型。"""
    items = sequence(raw, 'targets', 1, MAX_TARGETS)
    targets = []
    seen_ids = set()
    for i, item in enumerate(items):
        path = f'targets[{i}]'
        shape(item, ('relation', 'bindings'), path, ('id',))
        rel_name = identifier(item['relation'], path + '.relation')
        rel = program.relations.get(rel_name)
        if rel is None:
            invalid(path + '.relation', '批次目标引用了未声明的关系')
        tid = item.get('id')
        if tid is None:
            tid = f't{i}'
        if not isinstance(tid, str) or not 1 <= len(tid) <= 64 or any(
                ord(ch) < 0x20 or ord(ch) == 0x7F for ch in tid):
            invalid(path + '.id', '目标标识须为 1 到 64 个字符且不含控制字符的字符串')
        if tid in seen_ids:
            invalid(path + '.id', f'批内目标标识须唯一：{tid}')
        seen_ids.add(tid)
        raw_bindings = item['bindings']
        if not isinstance(raw_bindings, dict):
            invalid(path + '.bindings', '绑定须为“字段名 → 绑定值”的对象')
        index_of = {label: j for j, (label, _kind) in enumerate(rel.columns)}
        bindings = []
        for field, value in raw_bindings.items():
            if not isinstance(field, str) or field not in index_of:
                invalid(path + f'.bindings.{field}', '绑定字段必须是目标关系已声明的字段名')
            j = index_of[field]
            kind = rel.columns[j][1]
            bindings.append((j, cell(value, path + f'.bindings.{field}', kind)))
        targets.append(Target(tid, rel_name, rel.columns, tuple(sorted(bindings))))
    return tuple(targets)


def relevance(plan, targets):
    """返回整批作用域关系、作用域规则与每个目标的反向依赖闭包。"""
    needs_of = {}
    for edge in plan.edges:
        needs_of.setdefault(edge.subject, set()).add(edge.needs)
    closures = {}
    scope = set()
    for target in targets:
        seen = set()
        stack = [target.relation]
        while stack:
            name = stack.pop()
            if name in seen:
                continue
            seen.add(name)
            stack.extend(needs_of.get(name, ()))
        closures[target.id] = tuple(sorted(seen))
        scope |= seen
    scope_rules = tuple(rule for rule in plan.program.rules if rule.head.relation in scope)
    return scope, scope_rules, closures


def build_scope_program(program, scope, scope_rules):
    relations = {name: program.relations[name] for name in sorted(scope)}
    facts = {name: program.facts.get(name, frozenset())
            for name, relation in relations.items() if relation.role == 'input'}
    return replace(program, relations=relations, rules=scope_rules, facts=facts)


def evaluate_scope(plan, limit):
    """对作用域计划做与 fixpoint.evaluate 同构的分层求值，预算截止时优雅收口。"""
    meter = Meter(validate_limit(limit))
    rows = {name: set(plan.program.facts.get(name, ())) for name in plan.program.relations}
    ordered = {name: sorted(values) for name, values in rows.items()}
    witnesses = {name: {} for name in rows}
    journal = []
    count = sum(map(len, rows.values()))
    closed_stages = set()
    close_work = {}
    cutoff = None

    for stage in plan.stages:
        if not stage.rules:
            closed_stages.add(stage.index)
            close_work[stage.index] = meter.work
            continue
        converged = False
        budget_hit = False
        for round_index in range(1, MAX_STAGE_ROUNDS + 1):
            before = meter.work
            delta = {}
            try:
                for rule in stage.rules:
                    head = rule.head.relation
                    for row, positive, absent in candidates(rule, rows, ordered, meter):
                        if row in rows[head] or (head, row) in delta:
                            continue
                        if count + len(delta) >= MAX_MODEL_ROWS:
                            raise Problem('model_limit', '推导关系超过模型行数上限', head)
                        delta[head, row] = Witness(rule.name, stage.index, round_index,
                                                   positive, absent)
            except Problem as problem:
                if problem.code != 'work_limit':
                    raise
                cutoff = Cutoff('work_limit', stage.index, round_index, meter.work,
                                meter.work - before)
                budget_hit = True
                break
            additions = {}
            for (name, row), witness in delta.items():
                rows[name].add(row)
                witnesses[name][row] = witness
                additions[name] = additions.get(name, 0) + 1
            for name in additions:
                ordered[name] = sorted(rows[name])
            count += len(delta)
            journal.append({'stratum': stage.index, 'round': round_index,
                            'added': additions, 'work': meter.work - before,
                            'cumulative': meter.work})
            if not delta:
                converged = True
                break
        if budget_hit:
            break
        if not converged:
            cutoff = Cutoff('round_limit', stage.index, MAX_STAGE_ROUNDS, meter.work)
            round_hit = True
            break
        closed_stages.add(stage.index)
        close_work[stage.index] = meter.work

    model = Model(plan, {name: frozenset(values) for name, values in rows.items()},
                  witnesses, tuple(journal), meter.work, limit)
    return BatchEvaluation(plan, model, tuple(journal), meter.work, limit, cutoff,
                           frozenset(closed_stages), close_work)


def witness_record(witness):
    if witness is None:
        return None
    return {'rule': witness.rule, 'stratum': witness.stratum, 'round': witness.round,
            'positive': [{'relation': ref.relation, 'row': list(ref.row)}
                         for ref in witness.positive],
            'absent': [{'relation': ref.relation, 'row': list(ref.row)}
                       for ref in witness.absent]}


def _filtered_rows(model, target):
    result = []
    for row in sorted(model.rows[target.relation]):
        if all(row[index] == value for index, value in target.bindings):
            result.append(list(row))
    return result


def _target_payload(target, evaluation, matches, proof_nodes, proof_match_cap):
    model = evaluation.model
    stage = model.plan.levels[target.relation]
    closed = stage in evaluation.closed_stages
    if closed:
        status = STATUS_ABSENT if not matches else STATUS_COMPLETE
    else:
        status = STATUS_INCOMPLETE

    witnesses = [witness_record(model.witnesses[target.relation].get(tuple(row)))
                 for row in matches]
    graphs = []
    for row in matches[:proof_match_cap]:
        graphs.append({'row': row, 'proof': explain(model, target.relation, row, proof_nodes)})

    payload = {
        'id': target.id,
        'relation': target.relation,
        'columns': [{'name': label, 'type': kind} for label, kind in target.columns],
        'bindings': [{'field': target.columns[index][0], 'value': value}
                     for index, value in target.bindings],
        'status': status,
        'resolved': closed,
        'stage': stage,
        'match_count': len(matches),
        'matches': matches,
        'witnesses': witnesses,
        'proofs': graphs,
        'proofs_embedded': len(graphs),
        'proofs_beyond_cap': max(0, len(matches) - len(graphs)),
        'work_to_close': evaluation.close_work.get(stage),
    }
    if status == STATUS_ABSENT:
        stage_rounds = [entry for entry in evaluation.journal if entry['stratum'] == stage]
        payload['absence'] = {
            'confirmed': True,
            'reason': '目标关系所在层已收敛，绑定过滤后的封闭集合为空',
            'stage_rounds': stage_rounds,
            'closed_stages': sorted(evaluation.closed_stages),
        }
    if status == STATUS_INCOMPLETE:
        payload['reason'] = evaluation.cutoff.reason if evaluation.cutoff else 'unfinished'
        payload['cutoff_stage'] = evaluation.cutoff.stage if evaluation.cutoff else stage
        payload['work_so_far'] = evaluation.work
        payload['note'] = '共享批次额度在该目标所在层收敛前耗尽，已有行仅为已合并轮次的部分结果'
    return payload


def run_batch(document, targets_raw, limit=DEFAULT_LIMIT,
              proof_nodes=DEFAULT_PROOF_NODES, proof_match_cap=DEFAULT_PROOF_MATCH_CAP):
    """执行一次定向绑定批次，返回可序列化结果与作用域模型（供 Workbench 发布）。"""
    limit = validate_limit(limit)
    proof_nodes = _proof_node_limit(proof_nodes)
    proof_match_cap = _proof_match_cap(proof_match_cap)

    full_program = parse(document)
    full_plan = compile_program(full_program)
    targets = parse_targets(targets_raw, full_program)
    full_input_hash = input_identity(full_program)

    scope, scope_rules, closures = relevance(full_plan, targets)
    scope_program = build_scope_program(full_program, scope, scope_rules)
    scope_plan = compile_program(scope_program)
    scope_input_hash = input_identity(scope_program)

    evaluation = evaluate_scope(scope_plan, limit)
    cutoff = evaluation.cutoff

    target_payloads = [
        _target_payload(target, evaluation, _filtered_rows(evaluation.model, target),
                        proof_nodes, proof_match_cap)
        for target in targets
    ]
    counts = {STATUS_COMPLETE: 0, STATUS_ABSENT: 0, STATUS_INCOMPLETE: 0}
    for item in target_payloads:
        counts[item['status']] += 1

    sharing = []
    for name in sorted(scope):
        sharing.append({
            'relation': name,
            'stratum': scope_plan.levels[name],
            'rows': len(evaluation.model.rows[name]),
            'served_targets': [target.id for target in targets if name in closures[target.id]],
        })

    payload = {
        'format': 'yunstep-batch:v1',
        'input_hash': full_input_hash,
        'limit': limit,
        'work': evaluation.work,
        'remaining': max(0, limit - evaluation.work),
        'completed': cutoff is None,
        'cutoff': None if cutoff is None else {
            'reason': cutoff.reason, 'stage': cutoff.stage, 'round': cutoff.round,
            'work': cutoff.work, 'round_work': cutoff.round_work,
        },
        'billing': {
            'scope': 'whole_batch_shared_meter',
            'limit': limit,
            'work': evaluation.work,
            'remaining': max(0, limit - evaluation.work),
            'per_candidate': '每个参与匹配的正候选与每个被检查的负项计一次',
        },
        'scope': {
            'relations': sorted(scope),
            'rules': [rule.name for rule in scope_rules],
            'target_closures': closures,
        },
        'sharing': sharing,
        'rounds': list(evaluation.journal),
        'proof_nodes': proof_nodes,
        'proof_match_cap': proof_match_cap,
        'targets': target_payloads,
        'summary': {'targets': len(targets), **counts},
    }
    return BatchRun(payload, evaluation.model, scope_input_hash, cutoff is None)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='蕴阶定向绑定批次：对一份文档的多个任意字段绑定目标做共享额度求值')
    parser.add_argument('request', help='批次请求 JSON 文件：{document, targets, limit?, '
                                        'proof_nodes?, proof_match_cap?}')
    args = parser.parse_args(argv)
    request = json.loads(Path(args.request).read_text(encoding='utf-8'))
    from .workbench import Workbench
    result = Workbench().batch(
        request['document'], request['targets'],
        request.get('limit', DEFAULT_LIMIT),
        request.get('proof_nodes', DEFAULT_PROOF_NODES),
        request.get('proof_match_cap', DEFAULT_PROOF_MATCH_CAP),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
