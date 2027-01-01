"""The brief of a first look for the tests that read its text."""

from pipeline import exam_looks


def first_brief(a, cfg, sid):
    """-> the brief of an examiner session that holds the one first look SID, for a stage without packs."""
    return exam_looks.brief(a, cfg, [exam_looks.first_look(a, sid, [], "", {}, "why", "")], exam_looks.first_head(a, cfg))
