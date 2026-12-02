from dataclasses import dataclass

from .compile_rules import validate_rules
from .strata import dependencies, relation_levels


@dataclass(frozen=True)
class Stage:
    index: int
    relations: tuple
    rules: tuple


@dataclass(frozen=True)
class Plan:
    program: object
    edges: tuple
    levels: dict
    stages: tuple[Stage, ...]

    def describe(self):
        return {
            'relations': [{'name': name, 'role': relation.role, 'stratum': self.levels[name],
                           'columns': [{'name': label, 'type': kind} for label, kind in relation.columns]}
                          for name, relation in self.program.relations.items()],
            'dependencies': [{'from': edge.subject, 'to': edge.needs, 'negative': edge.negative}
                             for edge in self.edges],
            'strata': [{'index': stage.index, 'relations': stage.relations,
                        'rules': [rule.name for rule in stage.rules]} for stage in self.stages],
        }


def compile_program(program):
    validate_rules(program)
    edges = dependencies(program)
    levels = relation_levels(program.relations, edges)
    stages = tuple(Stage(index, tuple(name for name, level in levels.items() if level == index),
                         tuple(rule for rule in program.rules if levels[rule.head.relation] == index))
                   for index in sorted(set(levels.values())))
    return Plan(program, tuple(edges), levels, stages)
