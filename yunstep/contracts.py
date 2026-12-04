from dataclasses import dataclass
from typing import Literal

Scalar = str | int | bool
Row = tuple[Scalar, ...]


@dataclass(frozen=True)
class SourceLoc:
    """一处原始来源位置：文件标签、JSON Pointer 路径与 1 基行列。"""
    file: str = ''
    path: str = ''
    line: int | None = None
    column: int | None = None

    def label(self):
        if self.line:
            return f'{self.file}:{self.line}:{self.column or 1}'
        if self.path:
            return f'{self.file}#{self.path}' if self.file else self.path
        return self.file


@dataclass(frozen=True)
class FieldTrace:
    """公开有序字段签名中第 index 个字段的名称、类型与声明位置。"""
    index: int
    name: str
    type: str
    location: SourceLoc | None = None


@dataclass(frozen=True)
class RuleOrigin:
    """合并后规则回溯到某个维护方规则单元的原始身份与字段位置。"""
    unit: str
    maintainer: str
    rule_id: str
    location: SourceLoc
    head_fields: tuple[FieldTrace, ...] = ()
    head_terms: tuple[SourceLoc, ...] = ()


@dataclass(frozen=True)
class RelationTrace:
    """合并后关系回溯到规则单元内的原始声明与有序字段位置。"""
    unit: str
    maintainer: str
    local_name: str
    visibility: str
    public_name: str | None
    declaration: SourceLoc
    fields: tuple[FieldTrace, ...] = ()
    contributors: tuple[str, ...] = ()


@dataclass(frozen=True)
class Relation:
    name: str
    role: Literal['input', 'derived']
    columns: tuple[tuple[str, str], ...]
    trace: RelationTrace | None = None


@dataclass(frozen=True)
class Variable:
    name: str


@dataclass(frozen=True)
class Atom:
    relation: str
    terms: tuple[Variable | Scalar, ...]
    negative: bool = False


@dataclass(frozen=True)
class Rule:
    name: str
    head: Atom
    body: tuple[Atom, ...]
    origin: RuleOrigin | None = None


@dataclass(frozen=True)
class Program:
    relations: dict[str, Relation]
    rules: tuple[Rule, ...]
    facts: dict[str, frozenset[Row]]
