"""规则单元（yunstep-unit:v1）的解析与单边合约检查。

一个单元自带 ``relations`` 声明、``rules`` 规则与 ``facts`` 原始事实，
另外可用 ``imports`` 声明它所依赖的公开有序字段签名。单元内部的关系名
是私有名空间：两个单元可以同名声明各自的 ``node`` 而互不冲突。

``check_unit_document`` / ``check_unit_file`` 只核验这一个维护方自己的
合约（语法、类型、变量贯通、事实形状、导入签名自洽）；跨单元的签名次序
与贡献许可在 :mod:`yunstep.linking` 中核对。
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .compile_rules import validate_rules
from .contracts import FieldTrace, Program, Relation, Rule, SourceLoc
from .errors import Problem
from .facts import facts
from .sourcemap import PositionIndex, load_json_text
from .syntax import parse_atom
from .validation import TYPES, identifier, invalid, sequence, shape

UNIT_FORMAT = 'yunstep-unit:v1'
MAX_UNITS = 12
MAX_IMPORTS = 24


@dataclass(frozen=True)
class UnitDecl:
    local_name: str
    relation: Relation
    visibility: str
    public_name: str
    contributors: tuple[str, ...]
    decl_loc: SourceLoc
    field_locs: tuple[FieldTrace, ...]


@dataclass(frozen=True)
class ImportSig:
    name: str
    from_unit: str | None
    columns: tuple[tuple[str, str], ...]
    loc: SourceLoc
    column_locs: tuple[SourceLoc, ...]


@dataclass(frozen=True)
class UnitRecord:
    index: int
    doc: dict
    uid: str
    maintainer_id: str
    maintainer_name: str
    file: str
    positions: PositionIndex | None
    declarations: dict[str, UnitDecl]
    imports: tuple[ImportSig, ...]
    rules: tuple[Rule, ...]
    rule_locs: dict[str, SourceLoc] = field(default_factory=dict)
    head_term_locs: dict[str, tuple[SourceLoc, ...]] = field(default_factory=dict)
    facts: dict[str, frozenset] = field(default_factory=dict)

    def loc(self, dot_path):
        return source_loc(self.file, dot_path, self.positions)


def pointer_of(path):
    """把引擎风格的点路径 ``rules[0].head`` 转成 JSON Pointer。"""
    return '/' + re.sub(r'\[(\d+)\]', r'/\1', path).replace('.', '/')


def source_loc(file, dot_path, positions):
    if positions is None:
        return SourceLoc(file=file, path=dot_path)
    hit = positions.loc(pointer_of(dot_path))
    if hit is None:
        return SourceLoc(file=file, path=dot_path)
    line, column = hit
    return SourceLoc(file=file, path=dot_path, line=line, column=column)


def enrich_problem(problem, file, positions):
    """把解析期 Problem 的点路径位置补上文件与行列。"""
    original = problem.location
    if not original:
        return problem
    if positions is not None:
        loc = source_loc(file, original, positions)
        if loc.line:
            problem.location = loc.label()
            return problem
    if file and not original.startswith(file):
        problem.location = f'{file} {original}'
    return problem


def _parse_columns(items, path, file, positions):
    columns = {}
    traces = []
    for j, item in enumerate(sequence(items, path + '.columns', 1, 6)):
        at = f'{path}.columns[{j}]'
        shape(item, ('name', 'type'), at)
        label = identifier(item['name'], at + '.name')
        kind = item['type']
        if not isinstance(kind, str) or kind not in TYPES or label in columns:
            invalid(at, '字段名须唯一，类型须为 text、int 或 bool')
        columns[label] = kind
        name_loc = source_loc(file, at + '.name', positions)
        traces.append(FieldTrace(j, label, kind, name_loc))
    return tuple(columns.items()), tuple(traces)


def _parse_declarations(items, file, positions):
    result = {}
    for i, item in enumerate(sequence(items, 'relations', 1, 40)):
        path = f'relations[{i}]'
        shape(item, ('name', 'role', 'columns'), path,
              optional=('visibility', 'public_name', 'contributors'))
        name = identifier(item['name'], path + '.name')
        role = item['role']
        if name in result or role not in ('input', 'derived'):
            invalid(path, '关系名须唯一，角色须为 input 或 derived')
        visibility = item.get('visibility', 'private')
        if visibility not in ('private', 'public'):
            invalid(path + '.visibility', '可见性须为 private 或 public')
        public_name = item.get('public_name', name)
        if visibility == 'public':
            public_name = identifier(public_name, path + '.public_name')
        elif 'public_name' in item:
            invalid(path + '.public_name', '只有 public 关系可以声明公开名')
        contributors = item.get('contributors', [])
        if not isinstance(contributors, list) or not all(isinstance(x, str) and x for x in contributors):
            invalid(path + '.contributors', '贡献许可须为单元标识字符串数组')
        if len(contributors) > MAX_UNITS or len(set(contributors)) != len(contributors):
            invalid(path + '.contributors', '贡献许可单元不得重复且数量受限')
        columns, traces = _parse_columns(item['columns'], path, file, positions)
        decl_loc = source_loc(file, path, positions)
        relation = Relation(name, role, columns)
        result[name] = UnitDecl(name, relation, visibility, public_name,
                                tuple(contributors), decl_loc, traces)
    return dict(sorted(result.items()))


def _parse_imports(items, file, positions, local_names):
    result = []
    seen = set()
    for i, item in enumerate(sequence(items, 'imports', 0, MAX_IMPORTS)):
        path = f'imports[{i}]'
        shape(item, ('name', 'columns'), path, optional=('from',))
        name = identifier(item['name'], path + '.name')
        if name in seen or name in local_names:
            invalid(path + '.name', f'导入公开关系名 {name} 不得与本单元声明同名或重复导入')
        seen.add(name)
        if 'from' in item and (not isinstance(item['from'], str) or not item['from']):
            invalid(path + '.from', '来源单元标识须为非空字符串')
        columns, traces = _parse_columns(item['columns'], path, file, positions)
        column_locs = tuple(t.location for t in traces)
        result.append(ImportSig(name, item.get('from'), columns,
                                source_loc(file, path, positions), column_locs))
    return tuple(result)


def _parse_rules(items, file, positions):
    parsed = {}
    locs = {}
    term_locs = {}
    for i, value in enumerate(sequence(items, 'rules', maximum=96)):
        path = f'rules[{i}]'
        shape(value, ('id', 'head', 'body'), path)
        name = identifier(value['id'], path + '.id')
        if name in parsed:
            invalid(path, '规则标识须唯一')
        head = parse_atom(value['head'], path + '.head', head=True)
        body = tuple(parse_atom(atom, f'{path}.body[{j}]') for j, atom in
                     enumerate(sequence(value['body'], path + '.body', 1, 8)))
        parsed[name] = Rule(name, head, body)
        locs[name] = source_loc(file, path, positions)
        term_locs[name] = tuple(source_loc(file, f'{path}.head.terms[{j}]', positions)
                                for j in range(len(head.terms)))
    return tuple(parsed[name] for name in sorted(parsed)), locs, term_locs


def parse_unit_document(doc, file='<inline>', text=None, positions=None, index=0):
    """解析一个单元文档（dict），返回尚未做跨单元核对的 UnitRecord。"""
    if positions is None and text is not None:
        _, positions = load_json_text(text)
    if not isinstance(doc, dict):
        invalid('unit', '规则单元须为 JSON 对象')
    shape(doc, ('format', 'unit', 'maintainer', 'relations', 'rules'), 'unit',
          optional=('description', 'imports', 'facts'))
    if doc['format'] != UNIT_FORMAT:
        invalid('unit.format', f'单元格式标记须为 {UNIT_FORMAT}')
    uid = identifier(doc['unit'], 'unit')
    maintainer = doc['maintainer']
    shape(maintainer, ('id', 'name'), 'unit.maintainer', optional=('contact',))
    mid = identifier(maintainer['id'], 'unit.maintainer.id')
    mname = maintainer['name']
    if not isinstance(mname, str) or not 1 <= len(mname) <= 80:
        invalid('unit.maintainer.name', '维护方名称须为 1 到 80 字符')
    declarations = _parse_declarations(doc['relations'], file, positions)
    imports = _parse_imports(doc.get('imports', []), file, positions, declarations.keys())
    rules, rule_locs, head_term_locs = _parse_rules(doc['rules'], file, positions)
    local_relations = {name: decl.relation for name, decl in declarations.items()}
    unit_facts = facts(doc.get('facts', {}), local_relations)
    return UnitRecord(index, doc, uid, mid, mname, file, positions, declarations,
                      imports, rules, rule_locs, head_term_locs, unit_facts)


def check_unit_document(doc, file='<inline>', text=None, positions=None, index=0):
    """解析并核验单个单元自己的合约，返回 UnitRecord。"""
    if positions is None and text is not None:
        _, positions = load_json_text(text)
    try:
        record = parse_unit_document(doc, file, text, positions, index)
    except Exception as problem:
        if hasattr(problem, 'code'):
            raise enrich_problem(problem, file, positions) from None
        raise
    validate_unit_contract(record)
    return record


def check_unit_file(path):
    """从磁盘读取单元文件并完成单边合约检查。"""
    path = Path(path)
    text = path.read_text(encoding='utf-8')
    file_label = str(path)
    try:
        doc, positions = load_json_text(text)
    except (ValueError, json.JSONDecodeError) as error:
        raise Problem('invalid_json', f'单元文件不是有效 JSON：{error}', file_label, 400) from None
    try:
        record = parse_unit_document(doc, file_label, text, positions)
    except Exception as problem:
        if hasattr(problem, 'code'):
            raise enrich_problem(problem, file_label, positions) from None
        raise
    try:
        validate_unit_contract(record)
    except Problem as problem:
        raise enrich_problem(problem, file_label, positions) from None
    return record


def validate_unit_contract(record):
    """用单元自己声明/导入的签名运行规则类型与变量贯通校验。"""
    relations = {name: decl.relation for name, decl in record.declarations.items()}
    for imp in record.imports:
        relations[imp.name] = Relation(imp.name, 'derived', imp.columns)
    program = Program(relations, record.rules, record.facts)
    validate_rules(program)
    return record


def unit_contract_report(record):
    """生成可 JSON 序列化的单边合约报告。"""
    return {
        'format': UNIT_FORMAT,
        'index': record.index,
        'unit': record.uid,
        'maintainer': {'id': record.maintainer_id, 'name': record.maintainer_name},
        'file': record.file,
        'relations': [
            {'name': decl.local_name, 'role': decl.relation.role,
             'visibility': decl.visibility, 'public_name': decl.public_name,
             'contributors': list(decl.contributors),
             'location': _loc_dict(decl.decl_loc),
             'columns': [{'index': f.index, 'name': f.name, 'type': f.type,
                          'location': _loc_dict(f.location)} for f in decl.field_locs]}
            for decl in record.declarations.values()],
        'imports': [
            {'name': imp.name, 'from': imp.from_unit,
             'columns': [{'index': j, 'name': name, 'type': kind}
                         for j, (name, kind) in enumerate(imp.columns)],
             'location': _loc_dict(imp.loc)}
            for imp in record.imports],
        'rules': [
            {'id': rule.name, 'location': _loc_dict(record.rule_locs.get(rule.name)),
             'head_relation': rule.head.relation,
             'head_terms': [_term_text(term) for term in rule.head.terms],
             'head_term_locations': [_loc_dict(loc) for loc in
                                     record.head_term_locs.get(rule.name, ())],
             'body_size': len(rule.body)}
            for rule in record.rules],
        'facts': {name: len(rows) for name, rows in record.facts.items()},
    }


def _loc_dict(loc):
    if loc is None:
        return None
    return {'file': loc.file, 'path': loc.path, 'line': loc.line, 'column': loc.column}


def _term_text(term):
    from .contracts import Variable
    if isinstance(term, Variable):
        return '?' + term.name
    if isinstance(term, str) and term.startswith('?'):
        return {'const': term}
    return term
