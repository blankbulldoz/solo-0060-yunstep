from dataclasses import dataclass

from .compile_rules import validate_measures, validate_rules
from .strata import assert_stratifiable, dependencies, relation_levels


@dataclass(frozen=True)
class Step:
    kind: str
    index: int
    name: str
    rules: tuple = ()
    measures: tuple = ()


@dataclass(frozen=True)
class Stage:
    index: int
    relations: tuple
    rules: tuple
    measures: tuple
    steps: tuple


@dataclass(frozen=True)
class Plan:
    program: object
    edges: tuple
    levels: dict
    stages: tuple

    def describe(self):
        return {
            'relations': [{'name': name, 'role': relation.role, 'stratum': self.levels[name],
                           'columns': [{'name': label, 'type': kind} for label, kind in relation.columns]}
                          for name, relation in self.program.relations.items()],
            'dependencies': [{'from': edge.subject, 'to': edge.needs,
                              'negative': edge.negative, 'measure': edge.measure}
                             for edge in self.edges],
            'measures': [{'name': measure.name, 'target': measure.target,
                          'source': measure.source.relation,
                          'scope': [atom.relation for atom in measure.scope],
                          'distinct': '?' + measure.distinct.name,
                          'group': ['?' + variable.name for variable in measure.group],
                          'count_label': measure.count_label,
                          'stratum': self.levels[measure.target]}
                         for measure in self.program.measures],
            'strata': [{'index': stage.index, 'relations': stage.relations,
                        'rules': [rule.name for rule in stage.rules],
                        'measures': [measure.name for measure in stage.measures],
                        'steps': [{'kind': step.kind, 'name': step.name,
                                   'rules': [rule.name for rule in step.rules],
                                   'measures': [measure.name for measure in step.measures]}
                                  for step in stage.steps]}
                       for stage in self.stages],
        }


def compile_program(program):
    validate_rules(program)
    validate_measures(program)
    assert_stratifiable(program)
    edges = dependencies(program)
    levels = relation_levels(program.relations, edges)
    stages = []
    for index in sorted(set(levels.values())):
        relations = tuple(name for name, level in levels.items() if level == index)
        stage_rules = tuple(rule for rule in program.rules if levels[rule.head.relation] == index)
        stage_measures = tuple(measure for measure in program.measures if levels[measure.target] == index)
        steps = []
        # 同层内计数先于规则求值：规则读到的计数关系已是闭合后的完整结果。
        for measure in stage_measures:
            steps.append(Step('measure', index, measure.name, (), (measure,)))
        if stage_rules:
            steps.append(Step('rules', index, f'rules@{index}', stage_rules))
        stages.append(Stage(index, relations, stage_rules, stage_measures, tuple(steps)))
    return Plan(program, tuple(edges), levels, tuple(stages))
