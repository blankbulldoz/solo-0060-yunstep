from dataclasses import dataclass

from .errors import Problem
from .validation import invalid

DEFAULT_LIMIT = 800000
MAX_LIMIT = 2000000
MAX_MODEL_ROWS = 50000
MAX_STAGE_ROUNDS = 600


def validate_limit(value):
    if type(value) is not int or not 1 <= value <= MAX_LIMIT:
        invalid('limit', f'预算须为 1 到 {MAX_LIMIT} 的整数')
    return value


@dataclass
class Meter:
    limit: int
    work: int = 0

    def spend(self, where):
        if self.work >= self.limit:
            raise Problem('work_limit', f'已尝试 {self.work} 次候选检查，计算未收敛', where)
        self.work += 1
