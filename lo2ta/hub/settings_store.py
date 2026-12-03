"""Read/write hub settings stored in the `settings` table."""

from sqlalchemy.orm import Session

from lo2ta.core.models import DEFAULT_SETTINGS, Setting


def get_setting(session: Session, key: str):
    row = session.get(Setting, key)
    return row.value if row is not None else DEFAULT_SETTINGS.get(key)


def set_setting(session: Session, key: str, value) -> None:
    row = session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value
