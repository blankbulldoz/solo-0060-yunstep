from dataclasses import dataclass

from .contracts import Row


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


@dataclass(frozen=True)
class MeasureWitness:
    measure: str
    stratum: int
    scope: tuple[Reference, ...]
    sources: tuple
    examples: tuple[Reference, ...]

    @property
    def positive(self):
        return self.examples

    @property
    def round(self):
        return 0

    @property
    def count(self):
        return len(self.sources)
