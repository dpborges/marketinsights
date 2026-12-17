"""In-memory on/off switch for the response cache."""


class CacheSwitch:
    """Process-local flag read on every cache call.

    It applies only to the process holding it. With more than one worker or
    replica, move the flag to shared storage (Postgres, not Redis).
    """

    def __init__(self, enabled: bool = False) -> None:
        self._enabled = enabled

    @property
    def enabled(self) -> bool:
        return self._enabled

    def enable(self) -> None:
        self._enabled = True

    def disable(self) -> None:
        self._enabled = False

    def set(self, enabled: bool) -> None:
        self._enabled = enabled
