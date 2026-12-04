from dataclasses import dataclass
from typing import Literal

Scalar = str | int | bool
Row = tuple[Scalar, ...]


@dataclass(frozen=True)
class Relation:
    name: str
    role: Literal['input', 'derived']
    columns: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Variable:
    name: str


@dataclass(frozen=True)
class Atom:
    relation: str
    terms: tuple[Variable | Scalar, ...]
    negative: bool = False


@dataclass(frozen=True)
class Guard:
    left: Variable | Scalar
    operator: str
    right: Variable | Scalar


@dataclass(frozen=True)
class Rule:
    name: str
    head: Atom
    body: tuple[Atom, ...]
    guards: tuple[Guard, ...] = ()


@dataclass(frozen=True)
class Measure:
    """对已封闭关系做去重计数：按 scope 分组，统计 source 中 distinct 的取值。"""
    name: str
    target: str
    source: Atom
    scope: tuple[Atom, ...]
    group: tuple[Variable, ...]
    distinct: Variable
    count_label: str


@dataclass(frozen=True)
class Program:
    relations: dict[str, Relation]
    rules: tuple[Rule, ...]
    facts: dict[str, frozenset[Row]]
    measures: tuple[Measure, ...] = ()
