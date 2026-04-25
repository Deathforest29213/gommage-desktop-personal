from playhouse.sqlite_ext import SqliteExtDatabase

db = SqliteExtDatabase(None)  # Defer initialization


def init_db(path: str | None = None) -> None:
    """Initializes the database connection."""
    from utils import get_datadir, init_files

    if not db.is_closed():
        db.close()

    db_path = path if path else f"{get_datadir()}/insumos.db"

    if not path or path != ":memory:":
        init_files()

    db.init(db_path)
    db.connect()
