"""commentator.llm: circuit breaker, warm-up and text cleaning."""

from commentator import llm
from commentator.llm import Breaker, clean


def test_breaker_opens_after_repeated_errors_and_half_opens_after_the_cooldown():
    b = Breaker(fails=2, cooldown=60)
    boom = lambda: 1 / 0
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is None
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is not None
    assert b.call(lambda: "ok", lambda: "fb") == "fb"  # open: the LLM is not called at all
    b.opened -= 61
    assert b.call(lambda: "ok", lambda: "fb") == "ok" and b.opened is None  # half-open -> closed


def test_clean_strips_markdown_and_think_blocks():
    assert clean("**Radio:** Leclerc è `in testa`") == "Radio: Leclerc è in testa"
    assert clean("<think>\nhm</think>\nVai!") == "Vai!"


class _Client:
    def __init__(self, *errors):
        self.errors, self.calls = list(errors), 0

    def chat(self, **kw):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)


def test_warm_up_retries_while_the_model_loads_and_skips_when_there_is_no_llm(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    loading = _Client(TimeoutError(), TimeoutError())
    assert llm.warm_up(loading) is True and loading.calls == 3  # two timeouts while loading, then ready
    absent = _Client(ConnectionError())
    assert llm.warm_up(absent) is False and absent.calls == 1  # no ollama container: no waiting
