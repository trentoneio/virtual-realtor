from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import sessionmaker

from realtor.config import get_settings


def make_engine(url: str) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"options": "-c timezone=utc"},
    )


SessionLocal = sessionmaker(
    bind=make_engine(get_settings().database_url),
    expire_on_commit=False,
)
