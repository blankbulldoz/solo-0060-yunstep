from .contracts import Program, Variable
from .declarations import declarations
from .facts import facts
from .syntax import rules
from .validation import shape


def parse(value):
    shape(value, ('relations', 'rules', 'facts'), 'document')
    relations = declarations(value['relations'])
    return Program(relations, rules(value['rules']), facts(value['facts'], relations))


def atom_document(atom):
    terms = []
    for term in atom.terms:
        if isinstance(term, Variable):
            terms.append('?' + term.name)
        elif isinstance(term, str) and term.startswith('?'):
            terms.append({'const': term})
        else:
            terms.append(term)
    result = {'relation': atom.relation, 'terms': terms}
    if atom.negative:
        result['not'] = True
    return result


def serialize(program):
    return {
        'relations': [{'name': name, 'role': relation.role,
                       'columns': [{'name': label, 'type': kind} for label, kind in relation.columns]}
                      for name, relation in program.relations.items()],
        'rules': [{'id': rule.name, 'head': atom_document(rule.head),
                   'body': [atom_document(atom) for atom in rule.body]} for rule in program.rules],
        'facts': {name: [list(row) for row in sorted(rows)] for name, rows in program.facts.items()},
    }
