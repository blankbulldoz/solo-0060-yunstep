from .validation import identifier, invalid, row, sequence

MAX_INPUT_ROWS = 12000


def facts(value, relations):
    if not isinstance(value, dict):
        invalid('facts', '原始事实须按关系名提供')
    result = {name: frozenset() for name, relation in relations.items() if relation.role == 'input'}
    supplied = 0
    for name, rows in value.items():
        identifier(name, 'facts')
        if name not in result:
            invalid(f'facts.{name}', '只有已声明的输入关系可接收原始事实')
        items = sequence(rows, f'facts.{name}', 0, MAX_INPUT_ROWS)
        supplied += len(items)
        if supplied > MAX_INPUT_ROWS:
            invalid('facts', f'原始事实合计须在 {MAX_INPUT_ROWS} 行内')
        result[name] = frozenset(row(value, relations[name], f'facts.{name}[{i}]')
                                 for i, value in enumerate(items)) if items else frozenset()
    return result
