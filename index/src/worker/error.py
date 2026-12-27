class IngestionError(Exception):
    def __init__(
        self, code: str, message: str, *, retryable: bool = False, retry_after: float = 0
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.retry_after = retry_after


class LostLease(Exception):
    pass


class InvalidDelivery(Exception):
    pass
