import tenacity


def test_no_wait_between_tries():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 2:
            raise ValueError("boom")
        return "ok"

    retry = tenacity.Retrying(wait=None, stop=tenacity.stop_after_attempt(3))
    assert retry(flaky) == "ok"
