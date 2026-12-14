class VideoGenerationError(Exception):
    """A generation operation failed, with metadata for the API error response."""

    def __init__(
        self,
        status_code: int,
        detail: str | dict,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(str(detail))
        self.status_code = status_code
        self.detail = detail
        self.headers = headers
