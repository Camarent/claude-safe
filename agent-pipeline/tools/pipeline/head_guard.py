"""Tell the pipeline's own HEAD moves in the main checkout from anything else (ptest's head-moved guard)."""

from . import gitx
from .configuration import GIT_REFLOG_PIPELINE


def foreign_head_move(main_dir, old_head, new_head) -> bool:
    """True when the HEAD of MAIN_DIR moved from OLD_HEAD to NEW_HEAD (short hashes) by anything but the pipeline.

    Some HEAD reflog entry since OLD_HEAD lacks the pipeline action (the driver merges other jobs while tests run).
    Also True when the reflog cannot show the way back to OLD_HEAD.
    """
    if old_head == new_head:
        return False
    for line in gitx.try_text(main_dir, "log", "-g", "--format=%h%x09%gs", "HEAD").splitlines():
        short, _, action = line.partition("\t")
        if short == old_head:
            return False
        if not action.startswith(f"{GIT_REFLOG_PIPELINE}:"):
            break
    return True
