SESSION_DEAD = set()  # sites whose Cloudflare challenge was not passed in this process: later calls fail at once (each try costs minutes)


class Blocked(Exception):
    """A source answered 403/429 or a challenge page."""


class HardBlocked(Blocked):
    """The site says outright that this visitor is restricted for a while (no challenge to solve): retrying now only digs deeper."""


class DriftError(Exception):
    """A source returned data but required fields are missing."""


class EmptyResult(Exception):
    """A source answered but returned no listings at all (usually a challenge page or a wrong zone id)."""
