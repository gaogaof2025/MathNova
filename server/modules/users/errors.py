class UserServiceError(Exception):
    """Base error for user service operations."""


class UserNotFoundError(UserServiceError):
    """Raised when a user is not found."""


class UserAlreadyExistsError(UserServiceError):
    """Raised when attempting to create a duplicate user."""


class SelfDeleteForbiddenError(UserServiceError):
    """Raised when an actor attempts to delete their own account."""


class LastDeveloperForbiddenError(UserServiceError):
    """Raised when an operation would leave no usable developer account."""


class HardDeleteBlockedError(UserServiceError):
    """Raised when protected business data still references the account."""
