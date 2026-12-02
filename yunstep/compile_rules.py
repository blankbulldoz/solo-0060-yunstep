from .contracts import Variable
from .validation import cell, invalid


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
