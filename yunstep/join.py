from .binding import extend, project
from .witness import Reference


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
        absent = []
        for atom in negatives:
            row = project(atom.terms, bindings)
            meter.spend(rule.name)
            if row in rows[atom.relation]:
                return
            absent.append(Reference(atom.relation, row))
        yield project(rule.head.terms, bindings), positive, tuple(absent)

    yield from join(0, {}, ())
