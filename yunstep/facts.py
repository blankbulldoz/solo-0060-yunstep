from .contracts import Facts
from .declarations import declarations
from .validation import identifier, invalid, row, sequence, shape

MAX_INPUT_ROWS = 12000


def build_facts(value, relations):
    """按已核验的输入关系声明解析事实映射。"""
    if not isinstance(value, dict):
        invalid('facts', '原始事实须按关系名提供')
    result = {name: frozenset() for name, relation in relations.items() if relation.role == 'input'}
    supplied = 0
    for name, items in value.items():
        identifier(name, 'facts')
        if name not in result:
            invalid(f'facts.{name}', '只有已声明的输入关系可接收原始事实')
        items = sequence(items, f'facts.{name}', maximum=MAX_INPUT_ROWS)
        supplied += len(items)
        if supplied > MAX_INPUT_ROWS:
            invalid('facts', f'原始事实合计须在 {MAX_INPUT_ROWS} 行内')
        result[name] = frozenset(row(item, relations[name], f'facts.{name}[{i}]')
                                 for i, item in enumerate(items))
    return Facts(result)


def fact_source(value, plan):
    """校验独立事实来源与编译产物同构，返回可直接装载的运行期事实。

    同名同列数但字段次序或字段类型不合的来源在运行前拒绝；
    只允许给出已声明输入关系的子集，缺失的关系按空事实处理。
    """
    shape(value, ('relations', 'facts'), 'source')
    declared = declarations(value['relations'])
    inputs = {name: relation for name, relation in plan.program.relations.items()
              if relation.role == 'input'}
    for name, relation in declared.items():
        if name not in inputs:
            invalid(f'source.relations.{name}', '事实来源只能声明编译计划中的输入关系')
        expected = inputs[name]
        if relation.role != 'input':
            invalid(f'source.relations.{name}', '事实来源中的关系角色须为 input')
        if relation.columns != expected.columns:
            invalid(f'source.relations.{name}',
                    '字段次序或字段类型与编译计划不一致，拒绝装载此事实来源')
    source = build_facts(value['facts'], declared)
    rows = {name: source.rows.get(name, frozenset()) for name in inputs}
    if sum(map(len, rows.values())) > MAX_INPUT_ROWS:
        invalid('source.facts', f'原始事实合计须在 {MAX_INPUT_ROWS} 行内')
    return Facts(rows)
