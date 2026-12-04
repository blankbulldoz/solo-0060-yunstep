import re

from .budget import DEFAULT_LIMIT
from .document import parse, serialize
from .errors import Problem
from .fingerprints import input_identity, result_identity
from .fixpoint import evaluate
from .planning import compile_program
from .validation import invalid, shape

FORMAT = 'yunstep-receipt:v1'


def issue(model, input_hash, result_hash):
    return {'format': FORMAT, 'document': serialize(model.plan.program, model.facts),
            'input_hash': input_hash, 'result_hash': result_hash}


def replay(receipt, limit=DEFAULT_LIMIT):
    shape(receipt, ('format', 'document', 'input_hash', 'result_hash'), 'receipt')
    if receipt['format'] != FORMAT:
        invalid('receipt.format', '不支持此复算凭证格式')
    for field in ('input_hash', 'result_hash'):
        if not isinstance(receipt[field], str) or not re.fullmatch('[a-f0-9]{64}', receipt[field]):
            invalid('receipt.' + field, '指纹须为 64 位小写十六进制')
    program, facts = parse(receipt['document'])
    input_hash = input_identity(program, facts)
    if input_hash != receipt['input_hash']:
        raise Problem('input_mismatch', '凭证输入与输入指纹不一致', 'receipt.input_hash', 409)
    model = evaluate(compile_program(program), facts, limit)
    result_hash = result_identity(model)
    if result_hash != receipt['result_hash']:
        raise Problem('result_mismatch', '复算结果与凭证指纹不一致', 'receipt.result_hash', 409)
    return model, input_hash, result_hash
