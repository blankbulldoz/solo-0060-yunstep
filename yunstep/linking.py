"""多规则单元链接：签名约定、贡献许可、命名空间合并与全局收敛。

链接清单（``yunstep-link:v1``）引用若干规则单元（``yunstep-unit:v1``）。
合并规则：

* 单元私有关系以 ``<unit>__<local>`` 成为全局内部名，两个单元可以同名
  声明各自的 ``node``；
* 公开关系使用声明方给出的**有序字段签名**（名称与类型按位置），所有
  导入必须逐位一致，否则在导入位置给出定位；
* 公开关系的声明方通过 ``contributors`` 明确许可哪些单元可以提交头规则；
* 同一公开关系的多方规则合并进同一个 :class:`~yunstep.contracts.Program`，
  由既有分层与不动点引擎全局一起收敛；
* 每条合并规则和每个关系都带来源追踪，链接报告、计划与见证都能找回
  维护方原始规则与字段位置；
* :func:`flatten_document` 产出等价的普通单文档，可走原入口核对真值。
"""
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path

from .contracts import Program, Relation, RelationTrace, Rule, RuleOrigin
from .document import serialize
from .errors import Problem
from .fingerprints import canonical
from .planning import compile_program
from .provenance import field_dict, loc_dict, origin_dict
from .strata import Dependency, dependencies
from .units import (UNIT_FORMAT, UnitRecord, check_unit_document,
                    parse_unit_document, unit_contract_report)
from .validation import sequence, shape

LINK_FORMAT = 'yunstep-link:v1'
MAX_LINK_UNITS = 12


@dataclass(frozen=True)
class PublicContract:
    name: str
    owner: UnitRecord
    declaration: object
    columns: tuple[tuple[str, str], ...]
    field_locs: tuple
    contributors: frozenset[str]


@dataclass(frozen=True)
class Link:
    manifest: dict
    program: Program
    report: dict
    records: tuple[UnitRecord, ...]


# ---------------------------------------------------------------------------
# 名称编码
# ---------------------------------------------------------------------------

def _encoded(prefix, value):
    candidate = f'{prefix}__{value}'
    if len(candidate) <= 48:
        return candidate
    digest = hashlib.sha256(f'{prefix}\0{value}'.encode('utf-8')).hexdigest()[:32]
    return f'{prefix[:6]}{digest}'


def private_key(unit_id, local_name):
    return _encoded(unit_id, local_name)


def global_rule_id(unit_id, rule_id):
    return _encoded(unit_id, rule_id)


def display_key(report, key):
    for mapping in report['mappings']:
        if mapping['global'] == key:
            if mapping['visibility'] == 'public':
                return mapping['public_name'] or key
            return f"{mapping['unit']}/{mapping['local']}"
    return key


# ---------------------------------------------------------------------------
# 清单读取
# ---------------------------------------------------------------------------

def _read_json_file(path):
    path = Path(path)
    try:
        text = path.read_text(encoding='utf-8')
    except OSError as error:
        raise Problem('link_manifest', f'无法读取链接单元文件：{error}', str(path), 400) from None
    try:
        from .sourcemap import load_json_text
        return load_json_text(text), text
    except ValueError as error:
        raise Problem('invalid_json', f'JSON 文件无效：{error}', str(path), 400) from None


def _file_label(path):
    path = Path(path).resolve()
    try:
        return str(path.relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def _resolve_units(manifest, base_dir):
    refs = sequence(manifest.get('units'), 'units', 1, MAX_LINK_UNITS)
    records = []
    for i, ref in enumerate(refs):
        path_hint = f'units[{i}]'
        if isinstance(ref, str):
            ref = {'path': ref}
        if not isinstance(ref, dict):
            raise Problem('link_manifest', f'{path_hint} 须为单元路径或单元对象', path_hint)
        if ref.get('format') == UNIT_FORMAT:
            records.append(parse_unit_document(ref, file=f'units[{i}]', index=i))
            continue
        raw_path = ref.get('path')
        if not isinstance(raw_path, str) or not raw_path:
            raise Problem('link_manifest',
                          f'{path_hint} 须含 path，或直接内联 format={UNIT_FORMAT} 的单元',
                          path_hint)
        unit_path = Path(raw_path)
        if base_dir is not None and not unit_path.is_absolute():
            unit_path = base_dir / unit_path
        (doc, positions), _text = _read_json_file(unit_path)
        label = _file_label(unit_path)
        try:
            record = parse_unit_document(doc, file=label, positions=positions, index=i)
        except Exception as problem:
            if hasattr(problem, 'code'):
                from .units import enrich_problem
                raise enrich_problem(problem, label, positions) from None
            raise
        records.append(record)
    return tuple(records)


def load_link(path):
    """从磁盘读取链接清单（单元路径相对清单所在目录）并完成链接合并。"""
    manifest_path = Path(path).resolve()
    (manifest, _positions), _text = _read_json_file(manifest_path)
    return build_link(manifest, base_dir=manifest_path.parent, manifest_file=str(manifest_path))


# ---------------------------------------------------------------------------
# 签名核对
# ---------------------------------------------------------------------------

def _signature_mismatch(rec, imp, contract, index, expected_pair, actual_pair):
    exp_name, exp_type = expected_pair
    act_name, act_type = actual_pair
    if index < len(imp.column_locs):
        loc = imp.column_locs[index]
    else:
        loc = imp.loc
    expected_field = contract.field_locs[index] if index < len(contract.field_locs) else None
    details = {
        'relation': imp.name,
        'unit': rec.uid,
        'file': rec.file,
        'index': index,
        'expected': [{'name': name, 'type': kind} for name, kind in contract.columns],
        'actual': [{'name': name, 'type': kind} for name, kind in imp.columns],
        'expected_field': field_dict(expected_field),
        'actual_field': {'index': index, 'name': act_name, 'type': act_type,
                         'location': loc_dict(loc)},
        'declared_at': loc_dict(contract.declaration),
        'imported_at': loc_dict(imp.loc),
    }
    raise Problem(
        'signature_order_mismatch',
        f'导入公开关系 {imp.name} 的第 {index + 1} 个字段与公开有序签名不合：'
        f'声明方约定 {exp_name}:{exp_type}，导入写成 {act_name}:{act_type}；'
        f'字段次序必须逐位一致',
        loc.label(), 422, details)


def _reconcile_imports(rec, public):
    import_map = {}
    for imp in rec.imports:
        contract = public.get(imp.name)
        if contract is None:
            raise Problem(
                'unknown_public',
                f'单元 {rec.uid}（{rec.maintainer_name}）导入的公开关系 {imp.name} '
                f'没有任何已链接单元声明', imp.loc.label(), 422,
                {'unit': rec.uid, 'relation': imp.name, 'location': loc_dict(imp.loc)})
        if imp.from_unit and imp.from_unit != contract.owner.uid:
            raise Problem(
                'import_owner_mismatch',
                f'导入 {imp.name} 标注来源单元 {imp.from_unit}，但公开签名实际由 '
                f'{contract.owner.uid} 声明', imp.loc.label(), 422,
                {'unit': rec.uid, 'relation': imp.name,
                 'declared_owner': contract.owner.uid, 'stated_from': imp.from_unit})
        expected = contract.columns
        actual = imp.columns
        for j in range(max(len(expected), len(actual))):
            exp_pair = expected[j] if j < len(expected) else None
            act_pair = actual[j] if j < len(actual) else None
            if exp_pair != act_pair:
                if exp_pair is None:
                    exp_pair = ('<无>', '<无>')
                if act_pair is None:
                    act_pair = ('<缺失>', '<缺失>')
                _signature_mismatch(rec, imp, contract, j, exp_pair, act_pair)
        import_map[imp.name] = contract.name
    return import_map


# ---------------------------------------------------------------------------
# 合并
# ---------------------------------------------------------------------------

def build_link(manifest, base_dir=None, manifest_file=None):
    """把链接清单合并成带来源追踪的 :class:`Link`。"""
    shape(manifest, ('format', 'units'), 'link',
          optional=('id', 'name', 'description'))
    if manifest['format'] != LINK_FORMAT:
        from .validation import invalid
        invalid('link.format', f'链接清单格式标记须为 {LINK_FORMAT}')
    records = _resolve_units(manifest, base_dir)
    uids = {record.uid for record in records}
    if len(uids) != len(records):
        raise Problem('link_manifest', '同一链接中的单元标识 unit 须唯一', 'units')

    public = {}
    for rec in records:
        for decl in rec.declarations.values():
            if decl.visibility != 'public':
                continue
            name = decl.public_name
            if name in public:
                other = public[name]
                raise Problem(
                    'public_conflict',
                    f'公开关系 {name} 同时被单元 {rec.uid} 与 {other.owner.uid} 声明；'
                    f'同一公开关系只能有一个声明方',
                    decl.decl_loc.label(), 422,
                    {'relation': name,
                     'first_declaration': loc_dict(other.declaration),
                     'second_declaration': loc_dict(decl.decl_loc)})
            public[name] = PublicContract(
                name=name, owner=rec, declaration=decl.decl_loc,
                columns=decl.relation.columns, field_locs=decl.field_locs,
                contributors=frozenset(decl.contributors))

    for contract in public.values():
        for contributor in contract.contributors:
            if contributor not in uids:
                raise Problem(
                    'grant_unknown',
                    f'公开关系 {contract.name} 的贡献许可引用了未链接的单元 {contributor}',
                    contract.declaration.label(), 422,
                    {'relation': contract.name, 'unknown_contributor': contributor})

    relations = {}
    mappings = []
    merged_facts = {}
    merged_rules = []
    rule_origins = {}

    for rec in records:
        local_to_global = {}
        for local_name, decl in rec.declarations.items():
            if decl.visibility == 'public':
                key = decl.public_name
                visibility = 'public'
                public_name = decl.public_name
            else:
                key = private_key(rec.uid, local_name)
                visibility = 'private'
                public_name = None
            trace = RelationTrace(
                unit=rec.uid, maintainer=rec.maintainer_name, local_name=local_name,
                visibility=visibility, public_name=public_name,
                declaration=decl.decl_loc, fields=decl.field_locs,
                contributors=tuple(decl.contributors))
            relations[key] = Relation(key, decl.relation.role, decl.relation.columns, trace)
            local_to_global[local_name] = key
            mappings.append({
                'unit': rec.uid, 'maintainer': rec.maintainer_name,
                'local': local_name, 'global': key,
                'visibility': visibility, 'public_name': public_name,
                'declaration': loc_dict(decl.decl_loc)})

        import_map = _reconcile_imports(rec, public)

        for fact_name, rows in rec.facts.items():
            key = local_to_global[fact_name]
            merged_facts.setdefault(key, set()).update(rows)

        for rule in rec.rules:
            def resolve(atom):
                atom_name = atom.relation
                if atom_name in rec.declarations:
                    decl = rec.declarations[atom_name]
                    key = (decl.public_name if decl.visibility == 'public'
                           else private_key(rec.uid, atom_name))
                    return key, decl.field_locs
                if atom_name in import_map:
                    contract = public[atom_name]
                    return contract.name, contract.field_locs
                raise Problem(
                    'unresolved_relation',
                    f'单元 {rec.uid} 的规则 {rule.name} 引用了本单元未声明、'
                    f'也未导入的关系 {atom_name}',
                    rec.rule_locs.get(rule.name).label() if rule.name in rec.rule_locs
                    else f'{rec.file}#{rule.name}')

            head_key, head_fields = resolve(rule.head)
            head_local = rule.head.relation
            owner_uid = None
            if head_local in rec.declarations and \
                    rec.declarations[head_local].visibility == 'public':
                owner_uid = rec.uid
            elif head_local in import_map:
                owner_uid = public[head_local].owner.uid
            if owner_uid is not None and owner_uid != rec.uid:
                contract = public[head_local]
                if rec.uid not in contract.contributors:
                    raise Problem(
                        'contribution_denied',
                        f'公开关系 {contract.name} 由 {contract.owner.uid}'
                        f'（{contract.owner.maintainer_name}）声明，其贡献许可为 '
                        f'{sorted(contract.contributors) or "（空）"}；单元 {rec.uid} '
                        f'未被明确许可提交该关系的规则',
                        rec.rule_locs[rule.name].label(), 422,
                        {'relation': contract.name, 'contributing_unit': rec.uid,
                         'owner_unit': contract.owner.uid,
                         'allowed_contributors': sorted(contract.contributors),
                         'rule': {'unit': rec.uid, 'rule_id': rule.name,
                                  'location': loc_dict(rec.rule_locs[rule.name])},
                         'grant_declaration': loc_dict(contract.declaration)})

            new_head = replace(rule.head, relation=head_key)
            new_body = tuple(replace(atom, relation=resolve(atom)[0]) for atom in rule.body)
            global_id = global_rule_id(rec.uid, rule.name)
            origin = RuleOrigin(
                unit=rec.uid, maintainer=rec.maintainer_name, rule_id=rule.name,
                location=rec.rule_locs[rule.name], head_fields=head_fields,
                head_terms=rec.head_term_locs.get(rule.name, ()))
            merged_rules.append(Rule(global_id, new_head, new_body, origin))
            rule_origins[global_id] = origin_dict(origin)

    relations = dict(sorted(relations.items()))
    facts_out = {key: frozenset() for key, relation in relations.items()
                 if relation.role == 'input'}
    for key, rows in merged_facts.items():
        facts_out[key] = frozenset(rows)
    merged_rules = tuple(sorted(merged_rules, key=lambda rule: rule.name))
    program = Program(relations, merged_rules, facts_out)

    report = {
        'format': LINK_FORMAT,
        'id': manifest.get('id', ''),
        'name': manifest.get('name', ''),
        'description': manifest.get('description', ''),
        'manifest_file': manifest_file or '',
        'units': [unit_contract_report(record) for record in records],
        'public_relations': [
            {'name': contract.name,
             'owner_unit': contract.owner.uid,
             'owner_maintainer': contract.owner.maintainer_name,
             'declaration': loc_dict(contract.declaration),
             'signature': [field_dict(field) for field in contract.field_locs],
             'contributors': sorted(contract.contributors)}
            for contract in sorted(public.values(), key=lambda c: c.name)],
        'mappings': sorted(mappings, key=lambda item: (item['unit'], item['local'])),
        'rule_origins': rule_origins,
    }
    return Link(manifest, program, report, records)


# ---------------------------------------------------------------------------
# 组合后负环的带定位诊断
# ---------------------------------------------------------------------------

def _edge_detail(dep, origins, report):
    return {'from': dep.subject, 'to': dep.needs, 'negative': dep.negative,
            'from_label': display_key(report, dep.subject),
            'to_label': display_key(report, dep.needs),
            'origins': [origin_dict(origin) for origin in origins if origin is not None]}


def find_negative_cycle(link):
    """复刻 strata 的负环 DFS，但保留每条边对应的原始规则来源。

    返回 ``(negative_dep, negative_origins, path_steps)``；无环返回 None。
    path_steps 为从负边终点回到负边起点的有向路径上的 ``(Dependency, origins)``。
    """
    program = link.program
    edges = dependencies(program)
    annotations = defaultdict(list)
    for rule in program.rules:
        for atom in rule.body:
            annotations[Dependency(rule.head.relation, atom.relation, atom.negative)].append(
                rule.origin)
    adjacent = defaultdict(set)
    for edge in edges:
        adjacent[edge.subject].add(edge.needs)

    for negative in edges:
        if not negative.negative:
            continue
        parent = {negative.needs: None}
        pending = [negative.needs]
        seen = {negative.needs}
        while pending:
            current = pending.pop()
            if current == negative.subject:
                nodes = []
                node = current
                while node is not None:
                    nodes.append(node)
                    node = parent[node]
                nodes.reverse()
                path_steps = []
                for source, target in zip(nodes, nodes[1:]):
                    matched = [edge for edge in edges
                               if edge.subject == source and edge.needs == target]
                    for edge in matched:
                        path_steps.append((edge, annotations.get(edge, [])))
                return negative, annotations.get(negative, []), path_steps
            for child in adjacent[current]:
                if child not in seen:
                    seen.add(child)
                    parent[child] = current
                    pending.append(child)
    return None


def raise_if_negative_cycle(link):
    cycle = find_negative_cycle(link)
    if cycle is None:
        return
    negative, negative_origins, path_steps = cycle
    report = link.report
    cycle_edges = [_edge_detail(negative, negative_origins, report)]
    cycle_edges.extend(_edge_detail(edge, origins, report) for edge, origins in path_steps)
    neg_origin = negative_origins[0] if negative_origins else None
    if neg_origin is not None and neg_origin.location is not None:
        location = neg_origin.location.label()
        rule_label = f'{neg_origin.unit}/{neg_origin.rule_id}'
    else:
        location = f'{negative.subject} → {negative.needs}'
        rule_label = ''
    chain_parts = [cycle_edges[0]['from_label']]
    for item in cycle_edges:
        chain_parts.append('−(not)→' if item['negative'] else '+→')
        chain_parts.append(item['to_label'])
    chain = ' '.join(chain_parts)
    message = f'链接合并后检测到负依赖环，无法全局分层：{chain}'
    if rule_label:
        message += f'；负边来自维护方规则 {rule_label}'
    raise Problem('negative_cycle', message, location, 422,
                  {'cycle': cycle_edges,
                   'negative_rule': origin_dict(neg_origin),
                   'location_hint': '请在对应维护方单元中更换该规则后重新链接'})


def compile_link(link):
    """先给组合负环补上跨单元定位，再走既有编译（类型、分层、计划）。"""
    raise_if_negative_cycle(link)
    return compile_program(link.program)


def execute_link(link, limit=800000):
    from .fixpoint import evaluate
    return evaluate(compile_link(link), limit)


# ---------------------------------------------------------------------------
# 计划视图与平铺等价
# ---------------------------------------------------------------------------

def link_plan_view(link, plan):
    """标准计划描述 + 每条层内规则的多方来源 + 链接报告。"""
    view = plan.describe()
    origins = link.report['rule_origins']
    view['strata'] = [
        {'index': stage['index'], 'relations': stage['relations'],
         'rules': [{'id': rule_id, 'origin': origins.get(rule_id)}
                   for rule_id in stage['rules']]}
        for stage in view['strata']]
    view['link'] = link.report
    return view


def flatten_document(link):
    """把合并后的程序序列化为等价的普通单文档（原入口可直接执行）。"""
    serialized = serialize(link.program)
    return json.loads(canonical(serialized).decode('utf-8'))


def check_inline_unit(unit):
    """供 HTTP ``unit-check`` 使用：核验一份内联单元合约。"""
    return unit_contract_report(check_unit_document(unit, file='<inline-unit>'))
