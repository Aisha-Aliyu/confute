import tenacity


def test_a_function_plus_a_strategy():
    wait = (lambda retry_state: 1) + tenacity.wait_fixed(2)

    assert wait(retry_state=None) == 3
