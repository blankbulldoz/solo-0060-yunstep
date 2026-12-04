from .contracts import Program, Variable
from .declarations import declarations
from .facts import facts
from .measures import measures
from .syntax import rules
from .validation import shape


def parse(value):
    shape(value, ('relations', 'rules', 'facts'), 'document', ('measures',))
    relations = declarations(value['relations'])
    program = Program(relations, rules(value['rules']),
                      facts(value['facts'], relations),
                      measures(value.get('measures', ()), relations))
    return program


def term_document(term):
    if isinstance(term, Variable):
        return '?' + term.name
    if isinstance(term, str) and term.startswith('?'):
        return {'const': term}
    return term


def atom_document(atom):
    result = {'relation': atom.relation, 'terms': [term_document(term) for term in atom.terms]}
    if atom.negative:
        result['not'] = True
    return result


def guard_document(guard):
    return {'left': term_document(guard.left), 'operator': guard.operator,
            'right': term_document(guard.right)}


def measure_document(measure):
    return {
        'name': measure.name,
        'target': measure.target,
        'source': atom_document(measure.source),
        'scope': [atom_document(atom) for atom in measure.scope],
        'distinct': '?' + measure.distinct.name,
        'group': ['?' + variable.name for variable in measure.group],
        'count_label': measure.count_label,
    }


def serialize(program):
    document = {
        'relations': [{'name': name, 'role': relation.role,
                       'columns': [{'name': label, 'type': kind} for label, kind in relation.columns]}
                      for name, relation in program.relations.items()],
        'rules': [{'id': rule.name, 'head': atom_document(rule.head),
                   'body': [atom_document(atom) for atom in rule.body],
                   **({'guards': [guard_document(guard) for guard in rule.guards]}
                      if rule.guards else {})} for rule in program.rules],
        'facts': {name: [list(row) for row in sorted(rows)] for name, rows in program.facts.items()},
    }
    if program.measures:
        document['measures'] = [measure_document(measure) for measure in program.measures]
    return document
