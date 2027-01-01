import pytest

from agents.tables import query


@pytest.fixture
def source(tmp_path):
    src = tmp_path / "usage.csv"
    src.write_text("team,kind,cost\na,sale,0.1\nb,sale,0.2\na,other,70\na,sale,0.2\n")
    return src


@pytest.mark.parametrize(
    ("op", "first"),
    [
        ("sum", "a,0.3"),
        ("mean", "b,0.2"),
        ("count", "a,2"),
        ("min", "b,0.2"),
        ("max", "a,0.2"),
    ],
)
def test_query(source, op, first):
    target = source.parent / "result.csv"
    result = query(source, "team", "cost", op, "kind", "sale", target)
    assert "3/4 rows" in result
    assert target.read_text().splitlines()[1] == first
    with pytest.raises(FileExistsError):
        query(source, "team", "cost", op, "kind", "sale", target)


def test_review_rejects_before_write(source):
    target = source.parent / "result.csv"
    with pytest.raises(ValueError, match="filter"):
        query(
            source,
            "team",
            "cost",
            "sum",
            output=target,
            review=lambda _: "missing filter",
        )
    assert not target.exists()


def test_bad_source_and_cancel(source):
    with pytest.raises(ValueError):
        query(source, "team", "kind", "sum")
    with pytest.raises(ValueError):
        query(source, "team", "cost", "sum", stopped=lambda: True)
    with pytest.raises(ValueError):
        query(source, "team", "cost", "sum", "kind", "missing")


def test_foreground_deadline():
    from Core.providers.gateway import _complete_with_deadline
    import threading
    import requests

    release = threading.Event()

    class Slow:
        def complete(self, **options):
            release.wait(2)

    try:
        with pytest.raises(requests.Timeout):
            _complete_with_deadline(Slow(), timeout=0.05)
    finally:
        release.set()


def test_unfamiliar_workspace_route():
    from Core.router.hybrid_router import router

    assert router.route("Reconcile the shipment lists in this folder").mode == "COMPLEX"
    assert router.route("What is a CSV file?").mode == "FAST"


def test_partial_progress(tmp_path, monkeypatch):
    from agents.mission import Mission

    monkeypatch.setenv("FRIDAY_STATE_DIR", str(tmp_path))
    mission = Mission("Prepare two documents", None)
    mission.state["created_files"] = ["/workspace/first.md"]
    assert "first.md" in mission.partial_result("Provider unavailable.")
    assert "first.md" in str(mission.memory.context()["saved_files"])
