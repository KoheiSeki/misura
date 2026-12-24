import pytest
from sqlalchemy.exc import OperationalError

from misura.core.config import get_settings
from misura.db.engine import dispose_engine


@pytest.mark.integration
async def test_check_database_succeeds_against_the_real_database() -> None:
    from misura.api.health import check_database

    if not get_settings().database_url:
        pytest.skip("MISURA_DATABASE_URL is not configured")
    try:
        await check_database()
    except OperationalError, OSError, TimeoutError:
        pytest.skip("PostgreSQL is not reachable at MISURA_DATABASE_URL")
    finally:
        await dispose_engine()
