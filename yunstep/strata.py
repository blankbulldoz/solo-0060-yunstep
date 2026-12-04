from collections import defaultdict
from dataclasses import dataclass

from .errors import Problem


@dataclass(frozen=True, order=True)
class Dependency:
    subject: str
    needs: str
    negative: bool
    measure: bool = False


def dependencies(program):
    edges = {Dependency(rule.head.relation, atom.relation, atom.negative)
             for rule in program.rules for atom in rule.body}
    for measure in program.measures:
        edges.add(Dependency(measure.target, measure.source.relation, False, True))
        for atom in measure.scope:
            edges.add(Dependency(measure.target, atom.relation, False, False))
    return sorted(edges)


def clause_edges(program):
    """返回带子句归属的边：每条 (起点, 终点, 严格, 子句标识)。"""
    edges = []
    for rule in program.rules:
        for atom in rule.body:
            edges.append((rule.head.relation, atom.relation, atom.negative, rule.name))
    for measure in program.measures:
        edges.append((measure.target, measure.source.relation, True, measure.name))
        for atom in measure.scope:
            edges.append((measure.target, atom.relation, False, measure.name))
    return edges


def _trace(adjacent, start):
    """从 start 沿带严格边的路径回到 start，返回途经的节点和子句标识。"""
    stack = [(start, [start], [])]
    seen_routes = set()
    while stack:
        node, path, clauses = stack.pop()
        for child, strict_edge, clause in adjacent.get(node, ()):
            route = (node, child, clause)
            if route in seen_routes:
                continue
            seen_routes.add(route)
            next_path = [*path, child]
            next_clauses = [*clauses, clause]
            if child == start:
                return next_path, next_clauses
            if child in path:
                continue
            stack.append((child, next_path, next_clauses))
    return None, None


def assert_stratifiable(program):
    edges = clause_edges(program)
    adjacent = defaultdict(list)
    for subject, needs, strict_edge, clause in edges:
        adjacent[subject].append((needs, strict_edge, clause))
    strict_starts = sorted({subject for subject, _, strict_edge, _ in edges if strict_edge})
    measure_clause = {measure.name for measure in program.measures}
    for start in strict_starts:
        path, clauses = _trace(adjacent, start)
        if path is None:
            continue
        if any(name in measure_clause for name in clauses):
            raise Problem(
                'count_cycle',
                '计数依赖位于递归环中，计数只能在贡献关系闭合后使用；参与规则：'
                + '、'.join(dict.fromkeys(clauses)),
                ' → '.join(path) + '（' + '、'.join(dict.fromkeys(clauses)) + '）')
        raise Problem(
            'negative_cycle', '负依赖位于递归环中，无法分层；参与规则：'
            + '、'.join(dict.fromkeys(clauses)),
            ' → '.join(path) + '（' + '、'.join(dict.fromkeys(clauses)) + '）')


def relation_levels(names, edges):
    adjacent = defaultdict(set)
    for edge in edges:
        adjacent[edge.subject].add(edge.needs)
    for edge in edges:
        if not edge.negative and not edge.measure:
            continue
        pending = [edge.needs]
        seen = set(pending)
        while pending:
            current = pending.pop()
            if current == edge.subject:
                raise Problem('negative_cycle', '严格依赖位于递归环中，无法分层',
                              f'{edge.subject} → {edge.needs}')
            for child in adjacent[current] - seen:
                seen.add(child)
                pending.append(child)
    levels = dict.fromkeys(names, 0)
    for _ in names:
        changed = False
        for edge in edges:
            needed = levels[edge.needs] + int(edge.negative or edge.measure)
            if levels[edge.subject] < needed:
                levels[edge.subject] = needed
                changed = True
        if not changed:
            break
    return levels
