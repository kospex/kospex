"""Write an output file so that an existing one is only replaced by a complete one."""
import contextlib
import os
import secrets
import stat


@contextlib.contextmanager
def atomic_output(path, newline):
    """A UTF-8 text file whose contents reach `path` only if the block succeeds.

    They are written to a temporary file beside the target and renamed over it.
    On any error, including Ctrl-C, the temporary file is removed and `path` is
    left as it was. A symlink is followed, and a replaced file keeps its
    permissions. A device or pipe (/dev/stdout) cannot be renamed over, so it
    is written to directly. An OSError names `path`, not the temporary file.
    """
    target = os.path.realpath(path)
    try:
        mode = os.stat(path).st_mode
    except FileNotFoundError:
        mode = None

    if mode is not None and not stat.S_ISREG(mode):
        with open(path, "w", encoding="utf-8", newline=newline) as handle:
            yield handle
        return

    temp = os.path.join(os.path.dirname(target),
                        f".kospex-{secrets.token_hex(8)}.tmp")
    try:
        # "x": never follow or truncate something already there (CWE-377)
        handle = open(temp, "x", encoding="utf-8", newline=newline)
    except OSError as exc:
        raise OSError(exc.errno, exc.strerror, str(path)) from exc
    try:
        with handle:
            if mode is not None:
                os.chmod(temp, stat.S_IMODE(mode))
            yield handle
        os.replace(temp, target)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.remove(temp)
        raise
