import listening_core


def test_pipeline_can_import_core() -> None:
    assert listening_core.__name__ == "listening_core"
