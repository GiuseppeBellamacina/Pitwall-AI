import pytest

from commentator import race_state


@pytest.fixture(autouse=True)
def clean_race():
    race_state.reset()
    yield
    race_state.reset()
