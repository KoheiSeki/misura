from misura.evals.keyword_methods import KEYWORD_METHODS


def test_the_keyword_methods_are_the_current_one_and_the_two_candidates() -> None:
    assert KEYWORD_METHODS == ("tfidf", "pgroonga", "sudachi")
