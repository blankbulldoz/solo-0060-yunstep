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
    relations: dict[str, Relation]
    rules: tuple[Rule, ...]
    facts: dict[str, frozenset[Row]]
