"""One synchronous psycopg pool per application lifespan."""

from psycopg_pool import ConnectionPool

from vantage_point.appconfig import AppConfig


def create_pool(config: AppConfig) -> ConnectionPool:
    # Connections are acquired on demand so process health does not require Postgres.
    return ConnectionPool(
        conninfo=str(config.database_url),
        min_size=0,
        max_size=config.db_pool_max_size,
        timeout=config.db_pool_timeout,
        open=False,
    )
