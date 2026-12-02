from collections import defaultdict
from dataclasses import dataclass

from .errors import Problem


@dataclass(frozen=True, order=True)
class Dependency:
    subject: str
    needs: str
    negative: bool


def dependencies(program):
    return sorted({Dependency(rule.head.relation, atom.relation, atom.negative)
                   for rule in program.rules for atom in rule.body})


def relation_levels(names, edges):
    adjacent = defaultdict(set)
    for edge in edges:
        adjacent[edge.subject].add(edge.needs)
    for edge in edges:
        if not edge.negative:
            continue
        pending = [edge.needs]
        seen = set(pending)
        while pending:
            current = pending.pop()
            if current == edge.subject:
                raise Problem('negative_cycle', '负依赖位于递归环中，无法分层', f'{edge.subject} → {edge.needs}')
            for child in adjacent[current] - seen:
                seen.add(child)
                pending.append(child)
    levels = dict.fromkeys(names, 0)
    for _ in names:
        changed = False
        for edge in edges:
            needed = levels[edge.needs] + int(edge.negative)
            if levels[edge.subject] < needed:
                levels[edge.subject] = needed
                changed = True
        if not changed:
            break
    return levels
