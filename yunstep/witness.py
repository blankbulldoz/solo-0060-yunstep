from dataclasses import dataclass

from .contracts import Row, RuleOrigin


@dataclass(frozen=True)
class Reference:
    relation: str
    row: Row


@dataclass(frozen=True)
class Witness:
    rule: str
    stratum: int
    round: int
    positive: tuple[Reference, ...]
    absent: tuple[Reference, ...]
    origin: RuleOrigin | None = None
