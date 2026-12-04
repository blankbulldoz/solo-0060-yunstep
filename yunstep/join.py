from .binding import extend, project
from .compile_rules import GUARD_OPS
from .contracts import Variable
from .witness import Reference


def _term_value(term, bindings):
    return bindings[term.name] if isinstance(term, Variable) else term


def guard_holds(rule, bindings):
    for guard in rule.guards:
        left = _term_value(guard.left, bindings)
        right = _term_value(guard.right, bindings)
        if not GUARD_OPS[guard.operator](left, right):
            return False
    return True


def candidates(rule, rows, ordered, meter):
    positives = tuple(atom for atom in rule.body if not atom.negative)
    negatives = tuple(atom for atom in rule.body if atom.negative)

    def join(index, bindings, positive):
        if index < len(positives):
            atom = positives[index]
            for row in ordered[atom.relation]:
                meter.spend(rule.name)
                extension = extend(atom.terms, row, bindings)
                if extension is not None:
                    yield from join(index + 1, extension, (*positive, Reference(atom.relation, row)))
            return
        meter.spend(rule.name)
        if not guard_holds(rule, bindings):
            return
        absent = []
        for atom in negatives:
            row = project(atom.terms, bindings)
            meter.spend(rule.name)
            if row in rows[atom.relation]:
                return
            absent.append(Reference(atom.relation, row))
        yield project(rule.head.terms, bindings), positive, tuple(absent)

    yield from join(0, {}, ())
