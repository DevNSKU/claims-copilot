"""Make an API key: python -m claims_copilot.keys b.chen "Bo Chen" --role adjuster"""

import argparse

from claims_copilot.config import Settings
from claims_copilot.db.session import make_engine, make_session_factory
from claims_copilot.db.users import PostgresUserStore
from claims_copilot.domain.models import UserRole


def main() -> None:
    parser = argparse.ArgumentParser(description="Add a user if needed and make an API key.")
    parser.add_argument("username")
    parser.add_argument("display_name")
    parser.add_argument("--role", type=UserRole, choices=list(UserRole), default=UserRole.VIEWER)
    options = parser.parse_args()
    engine = make_engine(Settings().database_url)
    store = PostgresUserStore(make_session_factory(engine))
    key = store.add_key(store.add_missing(options.username, options.display_name, options.role))
    engine.dispose()
    print(f"{key}\nKeep this key safe. It is not shown again.")


if __name__ == "__main__":
    main()
