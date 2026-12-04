"""缺席解释：说明封闭结果中一个派生元组为何没有被任何规则推出。

对每条头部与目标元组匹配的规则，用与求值相同的连接顺序在封闭模型上
枚举候选分支：完整绑定被低层负条件挡住（negative_block）、其余正体都
已绑定唯独缺一行（missing，可递归追查，绕回祖先时标 cycle）、以及连
一行都不缺的绑不齐情形（规则级 unbound，给出最深的部分绑定位置）。
所有候选检查共用一个独立额度，耗尽后剩余的规则与分支标记为未检查完，
以便区分已解释的阻断和仅由运行结果知道缺席的分支。
"""
from .binding import extend, project
from .contracts import Variable
from .errors import Problem
from .results import inspected_row
from .validation import invalid

DEFAULT_CHECKS = 4000
MAX_CHECKS = 200000
MAX_DEPTH = 64
MAX_NODES = 256
MAX_EXAMPLES = 3


class _Exhausted(Exception):
    """检查额度在候选枚举中途耗尽。"""


class _Budget:
    def __init__(self, limit):
        self.limit = limit
        self.spent = 0

    def spend(self):
        if self.spent >= self.limit:
            raise _Exhausted
        self.spent += 1

    def available(self):
        return self.spent < self.limit


def explain_absence(model, relation, value, checks=DEFAULT_CHECKS):
    if type(checks) is not int or not 1 <= checks <= MAX_CHECKS:
        invalid('checks', f'检查额度须为 1 到 {MAX_CHECKS} 的整数')
    key = inspected_row(model, relation, value)
    if key in model.rows[relation]:
        raise Problem('not_absent', '该元组在封闭结果中成立，可改用见证入口', relation, 404)
    budget = _Budget(checks)
    program = model.plan.program
    ordered = {name: sorted(rows) for name, rows in model.rows.items()}
    rules_by_head = {}
    for rule in program.rules:
        rules_by_head.setdefault(rule.head.relation, []).append(rule)
    nodes = []
    ids = {}
    done = set()
    capped = False

    def ref(name, row):
        return {'relation': name, 'row': row, 'stratum': model.plan.levels[name],
                'role': program.relations[name].role}

    def make_node(name, row):
        nonlocal capped
        key = (name, row)
        if key in ids:
            return ids[key]
        if len(nodes) >= MAX_NODES:
            capped = True
            return None
        node = {'id': len(nodes), 'relation': name, 'row': row,
                'stratum': model.plan.levels[name], 'role': program.relations[name].role,
                'complete': False, 'rules': []}
        ids[key] = node['id']
        nodes.append(node)
        return node['id']

    def head_binding(rule, target):
        binding = {}
        for term, cell in zip(rule.head.terms, target):
            if isinstance(term, Variable):
                binding[term.name] = cell
            elif term != cell:
                return None
        return binding

    def analyze(rule, binding, entry, pending):
        positives = tuple(atom for atom in rule.body if not atom.negative)
        negatives = tuple(atom for atom in rule.body if atom.negative)
        branches = entry['branches']
        arrivals = [0] * (len(positives) + 1)
        examples = [[] for _ in positives] + [[]]

        def join(index, bindings, supports):
            arrivals[index] += 1
            if index < len(positives) and len(examples[index]) < MAX_EXAMPLES:
                examples[index].append(list(supports))
            if index == len(positives):
                blocking = []
                for atom in negatives:
                    budget.spend()
                    row = project(atom.terms, bindings)
                    if row in model.rows[atom.relation]:
                        blocking.append(ref(atom.relation, row))
                if not blocking:
                    raise Problem('inconsistent_run', '封闭模型中该候选分支应已推出目标元组', rule.name)
                branches.append({'kind': 'negative_block', 'supports': list(supports),
                                 'present': blocking})
                return
            atom = positives[index]
            for row in ordered[atom.relation]:
                budget.spend()
                extension = extend(atom.terms, row, bindings)
                if extension is not None:
                    join(index + 1, extension, (*supports, ref(atom.relation, row)))

        def skip_join(skipped, others, index, bindings, supports):
            if index == len(others):
                atom = positives[skipped]
                try:
                    required = project(atom.terms, bindings)
                except KeyError:
                    return
                if required not in model.rows[atom.relation]:
                    branch = {'kind': 'missing', 'atom': skipped,
                              'needs': ref(atom.relation, required),
                              'supports': list(supports), 'node': None, 'cycle': False}
                    branches.append(branch)
                    if program.relations[atom.relation].role == 'derived':
                        pending.append((atom.relation, required, branch))
                return
            atom = others[index]
            for row in ordered[atom.relation]:
                budget.spend()
                extension = extend(atom.terms, row, bindings)
                if extension is not None:
                    skip_join(skipped, others, index + 1, extension,
                              (*supports, ref(atom.relation, row)))

        join(0, binding, ())
        for skipped in range(len(positives)):
            others = positives[:skipped] + positives[skipped + 1:]
            skip_join(skipped, others, 0, binding, ())
        if not branches and positives:
            frontier = max(k for k in range(len(positives)) if arrivals[k])
            entry['unbound'] = {'atom': frontier, 'relation': positives[frontier].relation,
                                'reached': arrivals[frontier], 'examples': examples[frontier]}

    def expand(node_id, depth, path):
        if node_id in done:
            return
        done.add(node_id)
        node = nodes[node_id]
        if node['role'] != 'derived':
            node['complete'] = True
            return
        if depth >= MAX_DEPTH:
            node['reason'] = 'depth'
            return
        pending = []
        exhausted = not budget.available()
        for rule in rules_by_head.get(node['relation'], ()):
            binding = head_binding(rule, node['row'])
            if binding is None:
                continue
            entry = {'rule': rule.name, 'complete': False, 'branches': []}
            node['rules'].append(entry)
            if exhausted:
                continue
            try:
                analyze(rule, binding, entry, pending)
                entry['complete'] = True
            except _Exhausted:
                exhausted = True
        node['complete'] = not exhausted
        if exhausted:
            node['reason'] = 'budget'
        for name, row, branch in pending:
            if (name, row) in path:
                branch['cycle'] = True
                branch['node'] = ids[(name, row)]
                continue
            child = make_node(name, row)
            branch['node'] = child
            if child is not None:
                expand(child, depth + 1, path | {(name, row)})

    root = make_node(relation, key)
    expand(root, 0, {(relation, key)})
    return {'relation': relation, 'row': key, 'stratum': model.plan.levels[relation],
            'root': root, 'nodes': nodes,
            'checks': {'limit': checks, 'spent': budget.spent},
            'complete': not capped and all(node['complete'] for node in nodes)}
