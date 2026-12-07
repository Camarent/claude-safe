from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment


def test_batch_16_fragment_decides_every_file():
    fragment = FRAGMENT_DIR / "batch-16.md"
    assert fragment.is_file(), "fragment missing: batch-16.md"
    text = fragment.read_text(encoding="utf-8")
    manifest = MANIFEST.read_text(encoding="utf-8")
    assert check_fragment("16", text, manifest) == []
