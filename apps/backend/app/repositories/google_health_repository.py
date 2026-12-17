"""Owner-scoped persistence for Google Health authorization."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.demo import is_demo_database
from app.db.models import GoogleHealthConnection, User


class GoogleHealthRepository:
    def __init__(self, session: Session, owner: UUID) -> None:
        self.session = session
        self.owner = owner

    def is_demo(self) -> bool:
        return is_demo_database(self.session.scalar(sa.select(sa.func.current_database())))

    def get(self) -> GoogleHealthConnection | None:
        return self.session.get(GoogleHealthConnection, self.owner, populate_existing=True)

    @contextmanager
    def locked(self, *, create: bool = False) -> Iterator[GoogleHealthConnection | None]:
        """Serialize changes for this owner, including concurrent first attempts.

        The action owns the session transaction, which is already open after is_demo().
        Refresh any cached row after waiting for a different worker's transaction.
        """
        try:
            if create:
                self.session.execute(insert(User).values(id=self.owner).on_conflict_do_nothing())
                self.session.execute(
                    insert(GoogleHealthConnection)
                    .values(user_id=self.owner)
                    .on_conflict_do_nothing()
                )
            yield self.session.get(
                GoogleHealthConnection, self.owner, populate_existing=True, with_for_update=True
            )
            self.session.commit()
        except BaseException:
            self.session.rollback()
            raise
