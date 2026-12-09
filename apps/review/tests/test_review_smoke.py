import listening_core


def test_review_can_import_core() -> None:
    assert listening_core.__name__ == "listening_core"
