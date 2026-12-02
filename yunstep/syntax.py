from .contracts import Atom, Rule, Variable
from .validation import cell, identifier, invalid, sequence, shape


def parse_term(value, path):
    if isinstance(value, dict):
        shape(value, ('const',), path)
        return cell(value['const'], path + '.const')
    if isinstance(value, str) and value.startswith('?'):
        return Variable(identifier(value[1:], path))
    return cell(value, path)


def parse_atom(value, path, head=False):
    shape(value, ('relation', 'terms'), path, () if head else ('not',))
    negative = value.get('not', False)
    if type(negative) is not bool:
        invalid(path + '.not', '否定标记须为布尔值')
    return Atom(identifier(value['relation'], path + '.relation'),
                tuple(parse_term(term, f'{path}.terms[{j}]') for j, term in
                      enumerate(sequence(value['terms'], path + '.terms', 1, 6))), negative)


def rules(items):
    result = {}
    for i, value in enumerate(sequence(items, 'rules', maximum=96)):
        path = f'rules[{i}]'
        shape(value, ('id', 'head', 'body'), path)
        name = identifier(value['id'], path + '.id')
        if name in result:
            invalid(path, '规则标识须唯一')
        head = parse_atom(value['head'], path + '.head', head=True)
        body = tuple(parse_atom(atom, f'{path}.body[{j}]') for j, atom in
                     enumerate(sequence(value['body'], path + '.body', 1, 8)))
        result[name] = Rule(name, head, body)
    return tuple(result[name] for name in sorted(result))
