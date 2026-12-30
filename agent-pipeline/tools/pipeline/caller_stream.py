"""A text stream that captures the output of one thread and lets every other thread write through (driver.orch_inproc)."""

import io
import threading


class CallerStream(io.TextIOBase):
    """Stand-in for sys.stdout or sys.stderr during an in-process orch call. The calling thread's writes go to buf; every other
    thread's writes (a step thread's progress or heartbeat line, a live-events line) go to real, so they reach the process stream."""

    def __init__(self, real, buf):
        super().__init__()
        self.real = real
        self.buf = buf
        self.owner = threading.get_ident()

    def _target(self):
        return self.buf if threading.get_ident() == self.owner else self.real

    def write(self, s) -> int:
        return self._target().write(s)

    def flush(self) -> None:
        self._target().flush()
