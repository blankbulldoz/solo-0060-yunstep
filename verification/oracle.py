"""独立参考求值器（预言机）。

本模块刻意不 import 任何 yunstep.* 内部模块，只使用 Python 标准库。
它从原始 JSON 输入文档出发，独立完成：

1. 声明/类型/安全性检查（与被测引擎的规则一致，但是独立实现）；
2. 带正负号的依赖分析与分层，并独立判定负环不可分层；
3. 按层、按轮的朴素半朴素风格求最小不动点；
4. 为每个派生元组独立记录首次成立的层、轮、规则与支持元组。

预言机的结果用于和经过公开 HTTP 入口取得的引擎结果逐行核对。
输入刻意保持小而可手工枚举，预期答案也能由人工直接复核。
"""
from dataclasses import dataclass

TYPES = {'text': str, 'int': int, 'bool': bool}


class OracleReject(Exception):
    """预言机独立判定输入不合法（含不可分层）。"""

    def __init__(self, kind, detail):
        super().__init__(f'{kind}: {detail}')
        self.kind = kind          # invalid_input | negative_cycle
        self.detail = detail


@dataclass(frozen=True)
class V:
    name: str


@dataclass
class Rel:
    name: str
    role: str
    columns: tuple                      # ((列名, 类型), ...)


@dataclass
class Atom:
    relation: str
    terms: tuple
    negative: bool


@dataclass
class Rule:
    name: str
    head: Atom
    body: tuple


@dataclass
class Expected:
    relations: dict                     # name -> Rel
    rules: tuple
    strata: dict                        # name -> 层号
    rows: dict                          # name -> set[tuple]
    rounds: dict                        # (relation, row) -> (层, 轮)
    rule_of: dict                       # (relation, row) -> 规则 id
    supports: dict                      # (relation, row) -> (正引用, 缺席引用)
    order: list                         # 层求值顺序


def _is_var(term):
    return isinstance(term, V)


def parse_document(document):
    """与引擎同语义的独立解析，任何结构问题都抛 OracleReject。"""
    if not isinstance(document, dict):
        raise OracleReject('invalid_input', '文档须为对象')
    for key in ('relations', 'rules', 'facts'):
        if key not in document:
            raise OracleReject('invalid_input', f'缺少 {key}')
    relations = {}
    for item in document['relations']:
        if not isinstance(item, dict) or set(item) != {'name', 'role', 'columns'}:
            raise OracleReject('invalid_input', '关系声明形状错误')
        name, role, columns_doc = item['name'], item['role'], item['columns']
        if not isinstance(name, str) or not name.isidentifier():
            raise OracleReject('invalid_input', f'关系名非法: {name!r}')
        if role not in ('input', 'derived') or name in relations:
            raise OracleReject('invalid_input', f'关系角色/唯一性错误: {name}')
        if not isinstance(columns_doc, list) or not 1 <= len(columns_doc) <= 6:
            raise OracleReject('invalid_input', f'{name} 字段数非法')
        columns = []
        seen_labels = set()
        for col in columns_doc:
            if not isinstance(col, dict) or set(col) != {'name', 'type'}:
                raise OracleReject('invalid_input', f'{name} 字段声明形状错误')
            label, kind = col['name'], col['type']
            if not isinstance(label, str) or not label.isidentifier() or label in seen_labels:
                raise OracleReject('invalid_input', f'{name} 字段名非法/重复')
            if kind not in TYPES:
                raise OracleReject('invalid_input', f'{name}.{label} 类型非法')
            seen_labels.add(label)
            columns.append((label, kind))
        relations[name] = Rel(name, role, tuple(columns))

    def parse_term(value):
        if isinstance(value, dict):
            if set(value) != {'const'}:
                raise OracleReject('invalid_input', '常量项形状错误')
            return value['const']
        if isinstance(value, str) and value.startswith('?'):
            name = value[1:]
            if not name.isidentifier():
                raise OracleReject('invalid_input', f'变量名非法: {value}')
            return V(name)
        return value

    rules = []
    rule_ids = set()
    for item in document['rules']:
        if not isinstance(item, dict) or set(item) != {'id', 'head', 'body'}:
            raise OracleReject('invalid_input', '规则形状错误')
        rid = item['id']
        if not isinstance(rid, str) or not rid.isidentifier() or rid in rule_ids:
            raise OracleReject('invalid_input', f'规则 id 非法/重复: {rid!r}')
        rule_ids.add(rid)

        def parse_atom(raw, allow_not):
            if not isinstance(raw, dict) or {'relation', 'terms'} - set(raw):
                raise OracleReject('invalid_input', '文字形状错误')
            extra = set(raw) - {'relation', 'terms', 'not'}
            if extra or ('not' in raw and not allow_not):
                raise OracleReject('invalid_input', '文字含非法字段')
            negative = raw.get('not', False)
            if not isinstance(negative, bool):
                raise OracleReject('invalid_input', '否定标记须为布尔')
            if raw['relation'] not in relations:
                raise OracleReject('invalid_input', f"未知关系 {raw['relation']}")
            terms = tuple(parse_term(t) for t in raw['terms'])
            return Atom(raw['relation'], terms, negative)

        head = parse_atom(item['head'], False)
        if not isinstance(item['body'], list) or not 1 <= len(item['body']) <= 8:
            raise OracleReject('invalid_input', f'规则 {rid} 体文字数非法')
        body = tuple(parse_atom(a, True) for a in item['body'])
        rules.append(Rule(rid, head, body))

    # 独立的类型与安全性检查
    for rule in rules:
        type_of = {}
        bound = set()

        def check(atom, is_head):
            rel = relations[atom.relation]
            if is_head and rel.role != 'derived':
                raise OracleReject('invalid_input', f'规则 {rule.name} 头不是派生关系')
            if len(rel.columns) != len(atom.terms):
                raise OracleReject('invalid_input', f'规则 {rule.name} 字段数不一致')
            for term, (_, kind) in zip(atom.terms, rel.columns):
                if _is_var(term):
                    if type_of.setdefault(term.name, kind) != kind:
                        raise OracleReject('invalid_input',
                                           f'规则 {rule.name} 变量 ?{term.name} 类型冲突')
                    if not is_head and not atom.negative:
                        bound.add(term.name)
                elif type(term) is not TYPES[kind]:
                    # bool 是 int 的子类，这里用 is 严格区分，独立复现严格类型
                    raise OracleReject('invalid_input',
                                       f'规则 {rule.name} 常量 {term!r} 不是 {kind}')

        for atom in rule.body:
            check(atom, False)
        check(rule.head, True)
        for atom in (rule.head, *(a for a in rule.body if a.negative)):
            free = sorted(t.name for t in atom.terms if _is_var(t) and t.name not in bound)
            if free:
                raise OracleReject('invalid_input',
                                   f'规则 {rule.name} 头/负体含未绑定变量: {free}')

    facts = {name: set() for name, rel in relations.items() if rel.role == 'input'}
    if not isinstance(document['facts'], dict):
        raise OracleReject('invalid_input', 'facts 须为对象')
    for name, rows_doc in document['facts'].items():
        if name not in facts:
            raise OracleReject('invalid_input', f'不能给 {name} 提供原始事实')
        if not isinstance(rows_doc, list):
            raise OracleReject('invalid_input', f'facts.{name} 须为数组')
        for raw in rows_doc:
            rel = relations[name]
            if not isinstance(raw, list) or len(raw) != len(rel.columns):
                raise OracleReject('invalid_input', f'facts.{name} 行宽错误')
            row = []
            for value, (_, kind) in zip(raw, rel.columns):
                if type(value) is not TYPES[kind]:
                    raise OracleReject('invalid_input',
                                       f'facts.{name} 值 {value!r} 不是 {kind}')
                row.append(value)
            facts[name].add(tuple(row))
    return relations, tuple(sorted(rules, key=lambda r: r.name)), facts


def _edges(relations, rules):
    edges = set()
    for rule in rules:
        for atom in rule.body:
            edges.add((rule.head.relation, atom.relation, atom.negative))
    return edges


def stratify(relations, rules):
    """独立分层：负边要求严格高一层，正边同层或更高；负环直接拒绝。"""
    edges = _edges(relations, rules)
    positive_adj = {name: set() for name in relations}
    for head, needs, negative in edges:
        if not negative:
            positive_adj[head].add(needs)

    # 对每条负边做可达性搜索，若沿（任意）依赖边能回到头关系，则负边在环上
    adj = {name: set() for name in relations}
    for head, needs, _ in edges:
        adj[head].add(needs)
    for head, needs, negative in edges:
        if not negative:
            continue
        seen = {needs}
        stack = [needs]
        while stack:
            current = stack.pop()
            if current == head:
                raise OracleReject('negative_cycle', f'{head} → {needs} 位于负依赖环')
            for nxt in adj[current] - seen:
                seen.add(nxt)
                stack.append(nxt)

    levels = {name: 0 for name in relations}
    for _ in range(len(relations) + 1):
        changed = False
        for head, needs, negative in edges:
            required = levels[needs] + (1 if negative else 0)
            if levels[head] < required:
                levels[head] = required
                changed = True
        if not changed:
            break
    else:  # pragma: no cover - 有限程序无负环时必然收敛
        raise OracleReject('negative_cycle', '分层迭代未收敛')
    return levels, edges, positive_adj


def _match(terms, row, bindings):
    next_bindings = dict(bindings)
    for term, value in zip(terms, row):
        if _is_var(term):
            if next_bindings.setdefault(term.name, value) != value:
                return None
        elif term != value:
            return None
    return next_bindings


def _project(terms, bindings):
    return tuple(bindings[t.name] if _is_var(t) else t for t in terms)


def evaluate(document):
    """主入口：解析、分层、逐层逐轮求最小不动点并记录见证信息。"""
    relations, rules, facts = parse_document(document)
    levels, edges, _ = stratify(relations, rules)

    rows = {name: (set(facts.get(name, ())) if rel.role == 'input' else set())
            for name, rel in relations.items()}
    rounds = {}                       # (rel, row) -> (层, 轮)
    rule_of = {}
    supports = {}

    for level in sorted(set(levels.values())):
        stage_rules = [r for r in rules if levels[r.head.relation] == level]
        if not stage_rules:
            continue
        round_index = 0
        while True:
            round_index += 1
            delta = {}
            for rule in stage_rules:
                positives = [a for a in rule.body if not a.negative]
                negatives = [a for a in rule.body if a.negative]

                def join(pos_index, bindings, positive_refs):
                    if pos_index < len(positives):
                        atom = positives[pos_index]
                        for candidate in sorted(rows[atom.relation]):
                            extended = _match(atom.terms, candidate, bindings)
                            if extended is None:
                                continue
                            yield from join(pos_index + 1, extended,
                                            (*positive_refs, (atom.relation, candidate)))
                        return
                    absent_refs = []
                    for atom in negatives:
                        candidate = _project(atom.terms, bindings)
                        if candidate in rows[atom.relation]:
                            return
                        absent_refs.append((atom.relation, candidate))
                    yield _project(rule.head.terms, bindings), positive_refs, tuple(absent_refs)

                for new_row, positive_refs, absent_refs in join(0, {}, ()):
                    target = rule.head.relation
                    if new_row in rows[target] or (target, new_row) in delta:
                        continue
                    delta[target, new_row] = (rule.name, positive_refs, absent_refs)
            if not delta:
                break
            for (name, new_row), (rid, positive_refs, absent_refs) in sorted(delta.items()):
                rows[name].add(new_row)
                rounds[(name, new_row)] = (level, round_index)
                rule_of[(name, new_row)] = rid
                supports[(name, new_row)] = (positive_refs, absent_refs)

    return Expected(relations=relations, rules=rules, strata=levels, rows=rows,
                    rounds=rounds, rule_of=rule_of, supports=supports,
                    order=sorted(set(levels.values())))


def expected_rows(expected, relation):
    return sorted(expected.rows[relation])
