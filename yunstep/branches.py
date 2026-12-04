"""分支修订交接凭证 ``yunstep-branch-pack:v2``。

一份交接包携带一份基础运行的完整 v1 凭证和若干条**只含实际事实变更**的
修订步骤。每个步骤用 ``parent`` 指回父节点（``base`` 或另一个步骤），因此
两条相邻分支共享同一份基础运行，共同前缀（含基础运行）只编译、复算一次。

接收端 :func:`verify_handover` 在**不登记任何运行**的前提下完成全部检查：

1. 封包结构、标识、指纹与额度；
2. 基础运行输入指纹核对并独立复算、核对结果指纹（共同前缀根，只算一次）；
3. 按父子拓扑逐步骤核对 ``parent_input_hash``（挂错父运行）、用父计划执行
   批内变更（批内重复目标 / add 已存在 / remove 未登记等冲突）、复算并核对
   步骤自身的输入与结果指纹；
4. 所有步骤共用同一个候选检查计量器，受交接包 ``quota`` 总额度约束。

只有全部步骤通过后，Workbench 才把整批运行一起登记；任一步骤失败都抛出带
``step`` 定位的 :class:`~yunstep.errors.Problem`，且不发布这一批。
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .budget import Meter
from .changes import revise
from .errors import Problem
from .fingerprints import canonical, digest, input_identity, result_identity
from .fixpoint import evaluate
from .planning import compile_program
from .receipts import FORMAT as RECEIPT_FORMAT
from .document import parse, serialize
from .validation import invalid, sequence, shape

BRANCH_FORMAT = 'yunstep-branch-pack:v2'

STEP_ID_RE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,63}\Z')
HASH_RE = re.compile(r'[a-f0-9]{64}\Z')

MAX_STEPS = 64
MAX_BRANCHES = 8
MAX_STEPS_PER_BRANCH = 32
MAX_PACK_QUOTA = 20_000_000
DEFAULT_PACK_QUOTA = 200_000

WEB_DIR = Path(__file__).with_name('web')


def step_identifier(value, path):
    if not isinstance(value, str) or not STEP_ID_RE.fullmatch(value):
        invalid(path, '步骤标识须为 1–64 位字母、数字、下划线或连字符，且以字母/数字/下划线开头')
    return value


def hash_value(value, path):
    if not isinstance(value, str) or not HASH_RE.fullmatch(value):
        invalid(path, '指纹须为 64 位小写十六进制')
    return value


def pack_problem(code, message, location, step=None, status=422):
    details = {'step': step} if step is not None else {}
    return Problem(code, message, location, status, details)


def annotate(exc, step_id, index=None):
    """把单步骤内抛出的错误改写为带步骤定位的交接错误。"""
    location = f'steps[{index}]' if index is not None else 'base'
    if exc.location:
        location += f'.{exc.location}'
    return Problem(exc.code, exc.message, location, exc.status, {'step': step_id})


# ---------------------------------------------------------------------------
# 演示场景：两条相邻分支
# ---------------------------------------------------------------------------

def demo_branches():
    """两条相邻分支的事实变更脚本。

    甲侧 ``alpha`` 先撤去整个 sync 递归分量的唯一种子根
    ``source(hub, sync)``（递归结果塌缩），再把同一根加回，终点与基础运行
    完全相同；乙侧 ``beta`` 改用一条新边 ``path(hub, cold)`` 接通原本无种子
    的 cold↔dusk 正循环（中间结果多出四行），随后撤掉该边，经不同的事实
    变化回到同一份最终事实。
    """
    return [
        {
            'id': 'alpha',
            'label': '甲侧 · 先失去递归根再恢复',
            'steps': [
                {'id': 'a1', 'label': '撤去 sync 递归的种子根 source(hub,sync)',
                 'changes': [{'op': 'remove', 'relation': 'source', 'row': ['hub', 'sync']}]},
                {'id': 'a2', 'label': '把递归根 source(hub,sync) 原样加回',
                 'changes': [{'op': 'add', 'relation': 'source', 'row': ['hub', 'sync']}]},
            ],
        },
        {
            'id': 'beta',
            'label': '乙侧 · 改接休眠循环后撤回，殊途同归',
            'steps': [
                {'id': 'b1', 'label': '新增 path(hub,cold)，把种子接入 cold/dusk 循环',
                 'changes': [{'op': 'add', 'relation': 'path', 'row': ['hub', 'cold']}]},
                {'id': 'b2', 'label': '撤去改接边 path(hub,cold)，回到原事实',
                 'changes': [{'op': 'remove', 'relation': 'path', 'row': ['hub', 'cold']}]},
            ],
        },
    ]


def demo_spec():
    document = json.loads((WEB_DIR / 'propagation.json').read_text(encoding='utf-8'))
    return {'document': document, 'branches': demo_branches(), 'quota': DEFAULT_PACK_QUOTA}


# ---------------------------------------------------------------------------
# 生产端：从基础文档与分支变更脚本构造已 attest 的交接包
# ---------------------------------------------------------------------------

def build_handover(document, branches, quota=DEFAULT_PACK_QUOTA, label=None):
    if type(quota) is not int or isinstance(quota, bool) or not 1 <= quota <= MAX_PACK_QUOTA:
        invalid('quota', f'交接总候选额度须为 1 到 {MAX_PACK_QUOTA} 的整数')
    lanes = sequence(branches, 'branches', 1, MAX_BRANCHES)

    plan0 = compile_program(parse(document))
    base_input_hash = input_identity(plan0.program)
    base_model = evaluate(plan0)
    base_result_hash = result_identity(base_model)
    base_receipt = {
        'format': RECEIPT_FORMAT,
        'document': serialize(plan0.program),
        'input_hash': base_input_hash,
        'result_hash': base_result_hash,
    }

    node_plans = {'base': plan0}
    node_hashes = {'base': base_input_hash}
    step_records = []
    lane_records = []
    used_ids = {'base'}

    for li, lane in enumerate(lanes):
        lane_path = f'branches[{li}]'
        shape(lane, ('id', 'steps'), lane_path, ('label',))
        lane_id = step_identifier(lane['id'], lane_path + '.id')
        if any(item['id'] == lane_id for item in lane_records):
            invalid(lane_path + '.id', '分支标识须唯一')
        specs = sequence(lane['steps'], lane_path + '.steps', 1, MAX_STEPS_PER_BRANCH)
        lane_step_ids = []
        previous = 'base'
        for si, spec in enumerate(specs):
            spec_path = f'{lane_path}.steps[{si}]'
            shape(spec, ('id', 'changes'), spec_path, ('label', 'parent'))
            sid = step_identifier(spec['id'], spec_path + '.id')
            if sid in used_ids:
                invalid(spec_path + '.id', f'步骤标识 {sid} 在交接包内重复')
            used_ids.add(sid)
            parent = spec.get('parent', previous)
            if not isinstance(parent, str) or (parent != 'base' and not STEP_ID_RE.fullmatch(parent)):
                invalid(spec_path + '.parent', '父节点须为 base 或已声明的步骤标识')
            if parent not in node_plans:
                invalid(spec_path + '.parent', f'父步骤 {parent} 必须在同一交接包中且先于本步骤声明')
            changes = spec['changes']
            child_plan = revise(node_plans[parent], changes)
            model = evaluate(child_plan)
            input_hash = input_identity(child_plan.program)
            result_hash = result_identity(model)
            record = {
                'id': sid,
                'branch': lane_id,
                'parent': parent,
                'changes': changes,
                'parent_input_hash': node_hashes[parent],
                'input_hash': input_hash,
                'result_hash': result_hash,
            }
            if spec.get('label'):
                record['label'] = spec['label']
            step_records.append(record)
            node_plans[sid] = child_plan
            node_hashes[sid] = input_hash
            lane_step_ids.append(sid)
            previous = sid
        lane_record = {'id': lane_id, 'steps': lane_step_ids}
        if lane.get('label'):
            lane_record['label'] = lane['label']
        lane_records.append(lane_record)

    if len(step_records) > MAX_STEPS:
        invalid('steps', f'交接包最多包含 {MAX_STEPS} 个步骤')
    pack = {'format': BRANCH_FORMAT, 'quota': quota, 'base': base_receipt,
            'branches': lane_records, 'steps': step_records}
    if label:
        pack['label'] = label
    return pack


# ---------------------------------------------------------------------------
# 接收端：结构校验、拓扑展开、整批复算
# ---------------------------------------------------------------------------

def _validate_pack(pack):
    shape(pack, ('format', 'base', 'quota', 'steps'), 'handover', ('label', 'branches'))
    if pack['format'] != BRANCH_FORMAT:
        raise Problem('unsupported_format', '不支持此分支交接凭证格式', 'format', 415)
    quota = pack['quota']
    if type(quota) is not int or isinstance(quota, bool) or not 1 <= quota <= MAX_PACK_QUOTA:
        invalid('quota', f'交接总候选额度须为 1 到 {MAX_PACK_QUOTA} 的整数')

    base = pack['base']
    shape(base, ('format', 'document', 'input_hash', 'result_hash'), 'handover.base')
    if base['format'] != RECEIPT_FORMAT:
        raise Problem('unsupported_format', '交接包基础运行须为 yunstep-receipt:v1 凭证',
                      'base.format', 415)
    hash_value(base['input_hash'], 'base.input_hash')
    hash_value(base['result_hash'], 'base.result_hash')

    raw_steps = sequence(pack['steps'], 'handover.steps', 1, MAX_STEPS)
    steps = {}
    for i, step in enumerate(raw_steps):
        path = f'steps[{i}]'
        shape(step, ('id', 'parent', 'changes', 'input_hash', 'result_hash'), path,
              ('branch', 'label', 'parent_input_hash'))
        sid = step_identifier(step['id'], path + '.id')
        if sid == 'base':
            invalid(path + '.id', '步骤标识 base 为基础运行根节点保留')
        if sid in steps:
            invalid(path + '.id', f'步骤标识 {sid} 在交接包内重复')
        if not isinstance(step['parent'], str) or (
                step['parent'] != 'base' and not STEP_ID_RE.fullmatch(step['parent'])):
            invalid(path + '.parent', '父节点须为 base 或步骤标识')
        sequence(step['changes'], path + '.changes', 1, 600)
        hash_value(step['input_hash'], path + '.input_hash')
        hash_value(step['result_hash'], path + '.result_hash')
        if 'parent_input_hash' in step:
            hash_value(step['parent_input_hash'], path + '.parent_input_hash')
        if 'branch' in step and step['branch'] is not None:
            step_identifier(step['branch'], path + '.branch')
        steps[sid] = step

    lanes = pack.get('branches')
    if lanes is not None:
        lane_ids = set()
        for li, lane in enumerate(sequence(lanes, 'handover.branches', 1, MAX_BRANCHES)):
            lpath = f'branches[{li}]'
            shape(lane, ('id',), lpath, ('label', 'steps'))
            lid = step_identifier(lane['id'], lpath + '.id')
            if lid in lane_ids:
                invalid(lpath + '.id', '分支标识须唯一')
            lane_ids.add(lid)
            if 'steps' in lane:
                for j, sid in enumerate(sequence(lane['steps'], lpath + '.steps', 1, MAX_STEPS_PER_BRANCH)):
                    if sid not in steps:
                        invalid(f'{lpath}.steps[{j}]', f'分支引用了不存在的步骤 {sid}')
    return pack, quota, base, steps


def _topo_order(steps):
    """返回父先子后的步骤标识顺序；缺父、成环都定位到具体步骤。"""
    order = []
    done = set()

    def visit(sid, stack):
        if sid in done:
            return
        if sid in stack:
            cycle = ' → '.join([*stack[stack.index(sid):], sid])
            raise pack_problem('parent_cycle', f'步骤父子关系成环：{cycle}',
                               f'steps.{sid}.parent', sid, 409)
        step = steps[sid]
        parent = step['parent']
        if parent != 'base':
            if parent not in steps:
                idx = list(steps).index(sid)
                raise pack_problem('parent_missing',
                                   f'步骤 {sid} 挂在不存在的父步骤 {parent} 上',
                                   f'steps[{idx}].parent', sid, 409)
            visit(parent, stack + (sid,))
        done.add(sid)
        order.append(sid)

    for sid in steps:
        visit(sid, ())
    return order


@dataclass
class VerifiedNode:
    id: str
    parent: str
    branch: str | None
    label: str
    changes: list
    plan: object
    model: object
    input_hash: str
    result_hash: str
    work: int


@dataclass
class Verification:
    pack: dict
    quota: int
    total_work: int
    order: list
    nodes: dict = field(default_factory=dict)
    content_groups: list = field(default_factory=list)
    convergence: list = field(default_factory=list)
    common_prefix: list = field(default_factory=list)


def _content_groups(nodes, order):
    groups = {}
    for nid in order:
        node = nodes[nid]
        key = digest({'input_hash': node.input_hash, 'result_hash': node.result_hash})
        groups.setdefault(key, []).append(nid)
    result = []
    for key, members in groups.items():
        first = nodes[members[0]]
        result.append({
            'key': key,
            'input_hash': first.input_hash,
            'result_hash': first.result_hash,
            'identical': len(members) > 1,
            'nodes': [{'id': nid, 'branch': nodes[nid].branch, 'parent': nodes[nid].parent}
                      for nid in members],
        })
    result.sort(key=lambda item: (-len(item['nodes']), item['key']))
    return result


def _convergence(pack, nodes):
    lanes = []
    for lane in pack.get('branches') or []:
        ids = list(lane.get('steps') or [])
        if not ids:
            ids = [s['id'] for s in pack['steps'] if s.get('branch') == lane['id']]
        lanes.append({'id': lane['id'], 'label': lane.get('label', lane['id']), 'steps': ids})
    if not lanes:
        grouped = {}
        for step in pack['steps']:
            grouped.setdefault(step.get('branch') or 'main', []).append(step['id'])
        lanes = [{'id': bid, 'label': bid, 'steps': ids} for bid in grouped.values()]

    reports = []
    for i in range(len(lanes)):
        for j in range(i + 1, len(lanes)):
            left, right = lanes[i], lanes[j]
            if not left['steps'] or not right['steps']:
                continue
            l_first, l_end = left['steps'][0], left['steps'][-1]
            r_first, r_end = right['steps'][0], right['steps'][-1]
            lf, rf = nodes[l_first], nodes[r_first]
            le, re_ = nodes[l_end], nodes[r_end]
            base = nodes['base']
            reports.append({
                'branches': [left['id'], right['id']],
                'labels': [left['label'], right['label']],
                'chains': {left['id']: ['base', *left['steps']],
                           right['id']: ['base', *right['steps']]},
                'intermediate': {
                    left['id']: {'node': l_first, 'input_hash': lf.input_hash,
                                 'result_hash': lf.result_hash},
                    right['id']: {'node': r_first, 'input_hash': rf.input_hash,
                                  'result_hash': rf.result_hash},
                },
                'intermediate_identical': lf.result_hash == rf.result_hash
                and lf.input_hash == rf.input_hash,
                'final': {left['id']: l_end, right['id']: r_end},
                'final_content_identical': le.input_hash == re_.input_hash
                and le.result_hash == re_.result_hash,
                'final_equals_base': le.input_hash == base.input_hash
                and le.result_hash == base.result_hash,
            })
    return reports


def _common_prefix(pack, order):
    lanes = []
    for lane in pack.get('branches') or []:
        ids = list(lane.get('steps') or [])
        if not ids:
            ids = [s['id'] for s in pack['steps'] if s.get('branch') == lane['id']]
        if ids:
            lanes.append(['base', *ids])
    if len(lanes) < 2:
        return ['base']
    prefix = []
    for node_id in lanes[0]:
        if all(node_id in chain for chain in lanes[1:]):
            prefix.append(node_id)
        else:
            break
    return prefix or ['base']


def verify_handover(pack, quota_override=None):
    """独立复算整份交接包。成功返回 :class:`Verification`，失败抛 Problem。

    本函数不接触运行索引：调用方在返回后才允许批量登记，保证失败不发布。
    """
    # 接收端边界等价物：经过规范化 JSON 往返，把进程内构造时的元组等
    # Python 结构还原为线上凭证的纯 JSON 形态，随后一切检查只认这份副本。
    pack = json.loads(canonical(pack).decode('utf-8'))
    pack, quota, base_receipt, steps = _validate_pack(pack)
    if quota_override is not None:
        if type(quota_override) is not int or isinstance(quota_override, bool) \
                or not 1 <= quota_override <= MAX_PACK_QUOTA:
            invalid('quota', f'交接总候选额度须为 1 到 {MAX_PACK_QUOTA} 的整数')
        quota = quota_override

    meter = Meter(quota)

    # 共同前缀根：基础运行只核一次、只算一次。
    try:
        program0 = parse(base_receipt['document'])
        base_input_hash = input_identity(program0)
    except Problem as exc:
        raise annotate(exc, 'base') from None
    if base_input_hash != base_receipt['input_hash']:
        raise pack_problem('input_mismatch', '基础运行凭证输入与输入指纹不一致',
                           'base.input_hash', 'base', 409)
    try:
        plan0 = compile_program(program0)
        base_model = evaluate(plan0, meter=meter)
    except Problem as exc:
        raise annotate(exc, 'base') from None
    base_result_hash = result_identity(base_model)
    if base_result_hash != base_receipt['result_hash']:
        raise pack_problem('result_mismatch', '基础运行复算结果与凭证指纹不一致',
                           'base.result_hash', 'base', 409)

    nodes = {
        'base': VerifiedNode('base', None, None, '基础运行（共同前缀）', [],
                             plan0, base_model, base_input_hash, base_result_hash,
                             base_model.work),
    }

    order = _topo_order(steps)
    index_by_id = {sid: i for i, sid in enumerate(steps)}

    for sid in order:
        step = steps[sid]
        index = index_by_id[sid]
        parent_id = step['parent']
        parent = nodes[parent_id]

        claimed_parent_hash = step.get('parent_input_hash')
        if claimed_parent_hash is not None and claimed_parent_hash != parent.input_hash:
            raise pack_problem(
                'parent_mismatch',
                f'步骤 {sid} 声明的父输入指纹是 {claimed_parent_hash[:12]}…，'
                f'但实际父节点 {parent_id} 复算输入指纹为 {parent.input_hash[:12]}…：'
                '该步骤挂错了父运行或父链被改动',
                f'steps[{index}].parent_input_hash', sid, 409)

        try:
            child_plan = revise(parent.plan, step['changes'])
        except Problem as exc:
            raise annotate(exc, sid, index) from None

        try:
            child_input_hash = input_identity(child_plan.program)
        except Problem as exc:
            raise annotate(exc, sid, index) from None
        if child_input_hash != step['input_hash']:
            raise pack_problem(
                'step_input_mismatch',
                f'步骤 {sid} 按父节点 {parent_id} 与所携事实变更复算后，输入指纹为 '
                f'{child_input_hash[:12]}…，与凭证声明 {step["input_hash"][:12]}… 不一致：'
                '变更未作用于所声明的父运行（挂错父运行）或步骤内容被改动',
                f'steps[{index}].input_hash', sid, 409)

        try:
            model = evaluate(child_plan, meter=meter)
        except Problem as exc:
            raise annotate(exc, sid, index) from None

        child_result_hash = result_identity(model)
        if child_result_hash != step['result_hash']:
            raise pack_problem(
                'step_result_mismatch',
                f'步骤 {sid} 独立复算的结果指纹 {child_result_hash[:12]}… 与凭证声明 '
                f'{step["result_hash"][:12]}… 不一致',
                f'steps[{index}].result_hash', sid, 409)

        nodes[sid] = VerifiedNode(
            sid, parent_id, step.get('branch'), step.get('label', sid),
            step['changes'], child_plan, model, child_input_hash, child_result_hash,
            model.work)

    node_order = ['base', *order]
    verification = Verification(
        pack=pack, quota=quota, total_work=meter.work, order=node_order, nodes=nodes,
        content_groups=_content_groups(nodes, node_order),
        convergence=_convergence(pack, nodes),
        common_prefix=_common_prefix(pack, order))
    return verification
