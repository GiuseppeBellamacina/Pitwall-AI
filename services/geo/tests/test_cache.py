"""geo.sources.cache: atomic writes."""

from geo.sources.cache import write_atomic


def test_write_atomic_leaves_no_temp_file(tmp_path):
    write_atomic(tmp_path / "a.json", "[1]")
    write_atomic(tmp_path / "b.bin", b"\x00\x01")
    assert (tmp_path / "a.json").read_text() == "[1]" and (tmp_path / "b.bin").read_bytes() == b"\x00\x01"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.json", "b.bin"]
