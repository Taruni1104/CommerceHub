class CommerceHubError(Exception):
    """Base exception for expected business-rule failures."""


class InsufficientStockError(CommerceHubError):
    pass


class InvalidStateTransitionError(CommerceHubError):
    pass
