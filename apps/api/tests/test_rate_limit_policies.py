from misura.api.rate_limits import AI_RETRY, CAPTURE_CREATE, DEFAULT, SEARCH


def test_the_policies_have_the_decided_limits() -> None:
    assert CAPTURE_CREATE.windows == ("10/minute", "200/hour")
    assert AI_RETRY.windows == ("5/minute", "60/hour")
    assert SEARCH.windows == ("30/minute", "600/hour")
    assert DEFAULT.windows == ("120/minute",)


def test_the_policies_have_different_names() -> None:
    # 名前は、カウンターのキーの一部。同じ名前の 2 つの規則は、カウンターを共有してしまう
    names = [policy.name for policy in (CAPTURE_CREATE, AI_RETRY, SEARCH, DEFAULT)]

    assert len(set(names)) == 4
