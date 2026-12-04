"""独立验证入口：python3 -m verification [selfcheck|all]

从干净环境（仅 Python 标准库）启动真实 HTTP 服务，所有检查只经公开入口
POST /api/yunstep/<动作> 完成。退出码 0 表示全部通过，非 0 表示发现反例。
"""
import inspect
import sys
import time

from . import fixtures
from .checks import (CHECK_ERROR, NO_CLOSED_MODEL, ORACLE_MISMATCH, RECEIPT_FAULT,
                     REJECTED_INPUT, WRONG_ROWS, WRONG_WITNESS, Failure,
                     check_budget_exhaustion, check_hand_anchors, check_input_rejections,
                     check_negative_cycle, check_receipt_roundtrip, check_rows,
                     check_witnesses)
from .client import EngineClient
from .oracle import evaluate as oracle_evaluate
from .selfcheck import selfcheck
from .transforms import run_changing, run_preserving

STEPS = []


def step(name):
    def register(fn):
        STEPS.append((name, fn))
        return fn
    return register


@step('人工锚点钉住预言机（递归轮次/重复变量/否定分层）')
def s_hand_anchors(client):
    check_hand_anchors('tiny')
    check_hand_anchors('typed')


@step('tiny：预言机逐行核对 + 独立结果指纹')
def s_tiny_rows(client):
    document = fixtures.tiny_document()
    expected = oracle_evaluate(document)
    run_body = _execute_ok(client, document)
    check_rows(client, document, expected, run_body)
    return run_body, expected, document


@step('tiny：全部派生行的见证屏障（同轮/高层/缺席层级）')
def s_tiny_witness(client, context):
    run_body, expected, document = context
    check_witnesses(client, document, expected, run_body)


@step('typed：text/int/bool 严格区分与常量匹配')
def s_typed(client):
    document = fixtures.typed_document()
    expected = oracle_evaluate(document)
    run_body = _execute_ok(client, document)
    check_rows(client, document, expected, run_body)
    check_witnesses(client, document, expected, run_body)


@step('保持语义的变换：该不变的行一行不变')
def s_preserve(client):
    run_preserving(client)


@step('改变语义的变换：该变的行恰好变化，其余不动')
def s_change(client):
    run_changing(client)


@step('凭证签发与接收方独立复算（含指纹篡改拒绝）')
def s_receipt(client, context):
    run_body, expected, document = context
    check_receipt_roundtrip(client, document, expected, run_body)


@step('预算在终轮确认前耗尽：无封闭模型、无部分模型泄漏')
def s_budget(client):
    check_budget_exhaustion(client)


@step('负依赖成环：不可分层，不发布运行')
def s_negative_cycle(client):
    check_negative_cycle(client)


@step('类型/安全性非法输入：输入层拒绝并给出位置')
def s_rejections(client):
    check_input_rejections(client)


def _execute_ok(client, document):
    status, body = client.call('execute', {'document': document})
    if status != 200:
        raise Failure(NO_CLOSED_MODEL, f'合法输入执行失败: {body}')
    return body


def _takes_context(fn):
    return len(inspect.signature(fn).parameters) == 2


def main(run_selfcheck=True):
    failures = []
    started = time.perf_counter()
    with EngineClient() as client:
        context = None
        for name, fn in STEPS:
            try:
                result = fn(client, context) if _takes_context(fn) else fn(client)
                if name.startswith('tiny：预言机'):
                    context = result
                print(f'  PASS  {name}')
            except Failure as failure:
                failures.append((name, failure.category, failure.detail))
                print(f'  FAIL  [{failure.category}] {name}\n        {failure.detail}')
            except Exception as exc:  # noqa: BLE001 - 验证器自身缺陷也要显式分类
                failures.append((name, CHECK_ERROR, repr(exc)))
                print(f'  ERROR [{CHECK_ERROR}] {name}\n        {exc!r}')

        if run_selfcheck:
            print('故障注入自检（每个反例都必须被对应检查抓住）：')
            try:
                for name, category, detail in selfcheck(client):
                    print(f'  CAUGHT [{category}] {name}')
            except Exception as exc:  # noqa: BLE001
                failures.append(('故障注入自检', ORACLE_MISMATCH, repr(exc)))
                print(f'  ERROR 自检未能抓住反例: {exc!r}')

    elapsed = time.perf_counter() - started
    total = len(STEPS)
    if failures:
        print(f'\n失败 {len(failures)} 项 / 共 {total} 项主检查，用时 {elapsed:.1f}s')
        for name, category, detail in failures:
            print(f'  - [{category}] {name}: {detail}')
        return 1
    print(f'\n全部 {total} 项主检查与全部故障注入反例均通过，用时 {elapsed:.1f}s')
    print('失败分类约定：',
          ', '.join((WRONG_ROWS, WRONG_WITNESS, NO_CLOSED_MODEL, REJECTED_INPUT,
                     RECEIPT_FAULT, ORACLE_MISMATCH)))
    return 0
