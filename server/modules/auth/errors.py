class AuthenticationError(PermissionError):
    pass


class OriginRejectedError(PermissionError):
    pass


class CsrfRejectedError(PermissionError):
    pass
