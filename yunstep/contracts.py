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
class Rule:
    name: str
    head: Atom
    body: tuple[Atom, ...]


@dataclass(frozen=True)
class Program:
    """编译期规则清单：只含关系声明与规则，与原始事实解耦。"""
    relations: dict[str, Relation]
    rules: tuple[Rule, ...]


@dataclass(frozen=True)
class Facts:
    """运行期事实：一份事实版本，可在同一编译产物上反复装载。"""
    rows: dict[str, frozenset[Row]]
