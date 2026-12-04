"""去重计数的单遍聚合：贡献关系只扫一次，空组由分组范围补零。"""
from collections import defaultdict

from .binding import extend
from .witness import MeasureWitness, Reference


def _scope_groups(measure, ordered, meter):
    """连接 scope 正体，产出每个分组的绑定与范围见证。"""
    def walk(index, bindings, refs):
        if index == len(measure.scope):
            yield dict(bindings), refs
            return
        atom = measure.scope[index]
        for row in ordered[atom.relation]:
            meter.spend(measure.name)
            extension = extend(atom.terms, row, bindings)
            if extension is not None:
                yield from walk(index + 1, extension, (*refs, Reference(atom.relation, row)))

    groups = {}
    for bindings, refs in walk(0, {}, ()):
        key = tuple(bindings[variable.name] for variable in measure.group)
        groups.setdefault(key, (bindings, refs))
    return groups


def aggregate(measure, target_columns, ordered, meter, stratum):
    """返回 (目标行集合, 见证映射, 扫描行数, 分组数)。"""
    groups = _scope_groups(measure, ordered, meter)
    buckets = defaultdict(set)
    examples = {}
    source_atom = measure.source
    group_names = [variable.name for variable in measure.group]
    distinct_name = measure.distinct.name
    distinct_index = next(index for index, variable in enumerate(source_atom.terms)
                          if variable.name == distinct_name)
    scanned = 0
    for source_row in ordered[source_atom.relation]:
        scanned += 1
        meter.spend(measure.name)
        bindings = {}
        for term, value in zip(source_atom.terms, source_row):
            bindings[term.name] = value
        key = tuple(bindings[name] for name in group_names)
        if key not in groups:
            continue
        distinct_value = source_row[distinct_index]
        if distinct_value not in buckets[key]:
            buckets[key].add(distinct_value)
            examples[(key, distinct_value)] = Reference(source_atom.relation, source_row)
    count_index = next(index for index, (label, _) in enumerate(target_columns)
                       if label == measure.count_label)
    result = set()
    witnesses = {}
    for key, (bindings, refs) in groups.items():
        values = sorted(buckets.get(key, ()))
        row = [None] * len(target_columns)
        ordered_group_positions = [position for position, (label, _) in enumerate(target_columns)
                                   if label != measure.count_label]
        for position, variable in zip(ordered_group_positions, measure.group):
            row[position] = bindings[variable.name]
        row[count_index] = len(values)
        row = tuple(row)
        result.add(row)
        example_refs = tuple(examples[(key, value)] for value in values)
        witnesses[row] = MeasureWitness(measure.name, stratum, refs, tuple(values), example_refs)
    return result, witnesses, scanned, len(groups)
