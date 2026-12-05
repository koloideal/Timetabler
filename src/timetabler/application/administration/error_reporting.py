import logging
from collections.abc import Hashable

from timetabler.application.exceptions import NotificationError
from timetabler.application.ports import CreatorNotifier


class ErrorReporter:
    def __init__(
        self,
        notifier: CreatorNotifier,
        reported: set[tuple[Hashable, ...]] | None = None,
    ) -> None:
        self.notifier = notifier
        self._reported = reported if reported is not None else set()
        self._logger = logging.getLogger(__name__)

    async def report_once(
        self, key: tuple[Hashable, ...], title: str, details: str = ""
    ) -> None:
        if key in self._reported:
            return
        if len(self._reported) > 500:
            self._reported.clear()
        self._reported.add(key)
        try:
            await self.notifier.notify_error(title, details)
        except NotificationError:
            self._logger.exception("Cannot send error notice to creator")
