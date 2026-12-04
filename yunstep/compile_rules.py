from .contracts import Variable
from .validation import cell, invalid

GUARD_OPS = {
    'eq': lambda left, right: left == right,
    'ne': lambda left, right: left != right,
    'lt': lambda left, right: left < right,
    'le': lambda left, right: left <= right,
    'gt': lambda left, right: left > right,
    'ge': lambda left, right: left >= right,
}


def validate_rules(program):
    for rule in program.rules:
        types = {}
        bound = set()
        for index, atom in enumerate((*rule.body, rule.head)):
            head = index == len(rule.body)
            path = f'rule.{rule.name}.' + ('head' if head else f'body[{index}]')
            relation = program.relations.get(atom.relation)
            if relation is None:
                invalid(path, '规则引用了未声明的关系')
            if head and relation.role != 'derived':
                invalid(path, '规则只能生成派生关系')
            if len(relation.columns) != len(atom.terms):
                invalid(path, '规则项数与关系字段数不一致')
            for term, (_, kind) in zip(atom.terms, relation.columns):
                if isinstance(term, Variable):
                    if types.setdefault(term.name, kind) != kind:
                        invalid(path, f'变量 ?{term.name} 的字段类型不一致')
                    if not head and not atom.negative:
                        bound.add(term.name)
                else:
                    cell(term, path, kind)
        for atom in (rule.head, *(atom for atom in rule.body if atom.negative)):
            free = sorted(term.name for term in atom.terms if isinstance(term, Variable) and term.name not in bound)
            if free:
                invalid(f'rule.{rule.name}', '头和否定项的变量须来自正体：' + '、'.join('?' + name for name in free))
        _validate_guards(rule, types, bound)


def _validate_guards(rule, types, bound):
    type_names = {str: 'text', int: 'int', bool: 'bool'}
    for index, guard in enumerate(rule.guards):
        path = f'rule.{rule.name}.guards[{index}]'
        guard_types = []
        for side in ('left', 'right'):
            term = getattr(guard, side)
            if isinstance(term, Variable):
                if term.name not in bound:
                    invalid(path, f'比较项 ?{term.name} 须先由正体绑定')
                if term.name not in types:
                    invalid(path, f'比较项 ?{term.name} 的类型未知')
                kind = types[term.name]
            else:
                cell(term, path + '.' + side)
                kind = type_names[type(term)]
            guard_types.append(kind)
        left_kind, right_kind = guard_types
        if left_kind != right_kind:
            invalid(path, '比较两侧的字段类型须一致')
        if guard.operator in ('lt', 'le', 'gt', 'ge') and left_kind != 'int':
            invalid(path, '大小比较只能用于 int 字段')


def validate_measures(program):
    writers = {}
    for rule in program.rules:
        writers.setdefault(rule.head.relation, []).append(rule.name)
    seen_targets = set()
    for measure in program.measures:
        path = f'measure.{measure.name}'
        if measure.target in seen_targets:
            invalid(path, '同一派生关系只能声明一条计数')
        seen_targets.add(measure.target)
        if measure.target in writers:
            invalid(path, '计数目标不能同时由规则生成：' + '、'.join(writers[measure.target]))
        target = program.relations[measure.target]
        source_rel = program.relations[measure.source.relation]
        if len(measure.source.terms) != len(source_rel.columns):
            invalid(path + '.source', '来源项数与关系字段数不一致')
        source_vars = set()
        types = {}
        for term, (_, kind) in zip(measure.source.terms, source_rel.columns):
            if not isinstance(term, Variable):
                invalid(path + '.source', '来源只接受变量，常量过滤请用规则预聚合')
            if term.name in source_vars:
                invalid(path + '.source', '来源中的变量名须互不重复')
            source_vars.add(term.name)
            if types.setdefault(term.name, kind) != kind:
                invalid(path + '.source', f'变量 ?{term.name} 的字段类型不一致')
        if measure.distinct.name not in source_vars:
            invalid(path + '.distinct', '去重变量须出现在来源体中')
        bound = set()
        for index, atom in enumerate(measure.scope):
            atom_path = f'{path}.scope[{index}]'
            scope_rel = program.relations.get(atom.relation)
            if scope_rel is None or len(atom.terms) != len(scope_rel.columns):
                invalid(atom_path, '分组范围关系或字段数不匹配')
            for term, (_, kind) in zip(atom.terms, scope_rel.columns):
                if isinstance(term, Variable):
                    if types.setdefault(term.name, kind) != kind:
                        invalid(atom_path, f'变量 ?{term.name} 的字段类型不一致')
                    bound.add(term.name)
                else:
                    cell(term, atom_path, kind)
        group_names = [variable.name for variable in measure.group]
        if any(name not in bound for name in group_names):
            missing = sorted(name for name in group_names if name not in bound)
            invalid(path + '.group', '分组变量须由分组范围绑定：' + '、'.join('?' + name for name in missing))
        if measure.distinct.name in group_names:
            invalid(path + '.distinct', '去重变量不能同时是分组变量')
        target_kinds = dict(target.columns)
        if measure.count_label not in target_kinds:
            invalid(path + '.count_label', '计数字段名须是目标关系的字段')
        if target_kinds[measure.count_label] != 'int':
            invalid(path + '.count_label', '计数字段须为 int 类型')
        non_count = [item for item in target.columns if item[0] != measure.count_label]
        if len(non_count) != len(group_names):
            invalid(path + '.group', '分组变量数须与目标的非计数字段数一致')
        for (label, kind), name in zip(non_count, group_names):
            if types[name] != kind:
                invalid(path + '.group', f'分组变量 ?{name} 与目标字段 {label} 的类型不一致')
