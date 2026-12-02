from .contracts import Variable


def extend(terms, row, bindings):
    matched = bindings.copy()
    for term, value in zip(terms, row):
        if isinstance(term, Variable):
            if matched.setdefault(term.name, value) != value:
                return None
        elif term != value:
            return None
    return matched


def project(terms, bindings):
    return tuple(bindings[term.name] if isinstance(term, Variable) else term for term in terms)
