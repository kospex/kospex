"""A transaction that holds the write lock from the start."""
from contextlib import contextmanager


@contextmanager
def write_transaction(db):
    """db.atomic(), but holding the write lock from the start.

    A transaction that reads first and writes later fails in WAL mode, with no
    wait, if another connection committed in between. Use this wherever a
    transaction reads before it writes.
    """
    if db.conn.in_transaction:
        with db.atomic():  # already inside one: a savepoint
            yield db
        return
    db.conn.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.conn.execute("COMMIT")
    except BaseException:
        db.conn.rollback()
        raise
