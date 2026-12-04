from .contracts import Measure, Variable
from .syntax import parse_atom
from .validation import identifier, invalid, sequence, shape


def parse_measure(value, path, program_relations):
    shape(value, ('name', 'target', 'source', 'scope', 'distinct', 'group'), path,
          ('count_label',))
    name = identifier(value['name'], path + '.name')
    target = identifier(value['target'], path + '.target')
    relation = program_relations.get(target)
    if relation is None or relation.role != 'derived':
        invalid(path + '.target', '计数目标须是已声明的派生关系')
    source = parse_atom(value['source'], path + '.source')
    if source.negative:
        invalid(path + '.source', '计数来源须为正体')
    if source.relation not in program_relations:
        invalid(path + '.source.relation', '计数来源引用了未声明的关系')
    scope = tuple(parse_atom(atom, f'{path}.scope[{j}]') for j, atom in
                  enumerate(sequence(value['scope'], path + '.scope', 1, 3)))
    for atom in scope:
        if atom.negative:
            invalid(path + '.scope', '分组范围只接受正体')
        if atom.relation not in program_relations:
            invalid(path + '.scope', '分组范围引用了未声明的关系')
    distinct = value['distinct']
    if not isinstance(distinct, str) or not distinct.startswith('?'):
        invalid(path + '.distinct', '去重列须是 ?变量')
    distinct_var = Variable(identifier(distinct[1:], path + '.distinct'))
    group_items = sequence(value['group'], path + '.group', 1, 5)
    group = []
    group_names = set()
    for j, item in enumerate(group_items):
        if not isinstance(item, str) or not item.startswith('?'):
            invalid(f'{path}.group[{j}]', '分组列须是 ?变量')
        variable = Variable(identifier(item[1:], f'{path}.group[{j}]'))
        if variable.name in group_names:
            invalid(f'{path}.group[{j}]', '分组变量须互不重复')
        group_names.add(variable.name)
        group.append(variable)
    count_label = value.get('count_label', 'count')
    identifier(count_label, path + '.count_label')
    if count_label not in {label for label, _ in relation.columns}:
        invalid(path + '.count_label', '计数字段名须是目标关系的字段')
    return Measure(name, target, source, scope, group, distinct_var, count_label), relation


def measures(items, relations):
    if items == ():
        return ()
    parsed = []
    names = set()
    sequence(items, 'measures', maximum=24)
    for i, value in enumerate(items):
        measure, _relation = parse_measure(value, f'measures[{i}]', relations)
        if measure.name in names:
            invalid(f'measures[{i}]', '计数声明名称须唯一')
        names.add(measure.name)
        parsed.append(measure)
    return tuple(parsed)
