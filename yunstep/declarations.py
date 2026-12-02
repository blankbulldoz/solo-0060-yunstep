from .contracts import Relation
from .validation import TYPES, identifier, invalid, sequence, shape


def declarations(items):
    result = {}
    for i, item in enumerate(sequence(items, 'relations', 1, 40)):
        path = f'relations[{i}]'
        shape(item, ('name', 'role', 'columns'), path)
        name = identifier(item['name'], path + '.name')
        role = item['role']
        if name in result or role not in ('input', 'derived'):
            invalid(path, '关系名须唯一，角色须为 input 或 derived')
        columns = {}
        for j, field in enumerate(sequence(item['columns'], path + '.columns', 1, 6)):
            at = f'{path}.columns[{j}]'
            shape(field, ('name', 'type'), at)
            label = identifier(field['name'], at + '.name')
            kind = field['type']
            if not isinstance(kind, str) or kind not in TYPES or label in columns:
                invalid(at, '字段名须唯一，类型须为 text、int 或 bool')
            columns[label] = kind
        result[name] = Relation(name, role, tuple(columns.items()))
    return dict(sorted(result.items()))
