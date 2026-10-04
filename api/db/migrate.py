"""Apply api/db/schema.sql. Usage: python -m api.db.migrate"""

from api.config import get_settings
from api.db import apply_schema


def main() -> None:
    apply_schema(get_settings().database_url)
    print("schema applied")


if __name__ == "__main__":
    main()
