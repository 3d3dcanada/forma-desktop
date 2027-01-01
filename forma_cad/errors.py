"""What a failed CAD operation says. No kernel import, so every module can use it."""
from __future__ import annotations


class OpError(RuntimeError):
    """A geometry operation failed; the caller should revert to the prior snapshot.

    `hint` is one sentence that says what to do about it."""

    kind = "op_failed"

    def __init__(self, message: str = "", *, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


class InputError(OpError):
    """The request itself is wrong (an unknown key, a missing file, text where a number goes).
    Nothing was built. The message is already written for a person."""

    kind = "bad_input"


class NotFound(InputError):
    kind = "not_found"


class OpTimeout(OpError):
    """A geometry operation exceeded its time budget; the caller should revert
    to the prior snapshot. The underlying OCCT call may still be running in the
    background — there is no way to forcibly cancel a blocking C++ call from a
    Python thread, so this bounds the HTTP response, not the CPU work itself."""

    kind = "op_timeout"
