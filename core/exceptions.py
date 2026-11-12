"""
Domain exceptions raised by the service layer.

Services must not depend on HTTP or DRF, so they raise these plain exceptions.
`core.exception_handler` translates them into HTTP responses with the right
status code.
"""


class DomainError(Exception):
    """Base class for business errors. Subclasses define the HTTP status code."""

    status_code = 400

    def __init__(self, message: str, *, field: str | None = None):
        super().__init__(message)
        self.message = message
        # When set, the error is reported against a specific input field.
        self.field = field


class DomainValidationError(DomainError):
    """The request itself is invalid (e.g. a departure time in the past) -> 400."""

    status_code = 400


class BusinessConflict(DomainError):
    """The request is valid but conflicts with the current state of the data -> 409."""

    status_code = 409
