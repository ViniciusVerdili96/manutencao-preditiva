"""Encerra os testes como o programa: destruir os objetos do Qt na saída às vezes derruba o Python."""

import pytest

exit_status = 0


def pytest_sessionfinish(exitstatus) -> None:
    global exit_status
    exit_status = int(exitstatus)


@pytest.hookimpl(trylast=True)
def pytest_unconfigure() -> None:
    from preditiva.__main__ import end_process

    end_process(exit_status)
