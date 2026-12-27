SESSION_DEAD = set()  # sites whose Cloudflare challenge was not passed in this process: later calls fail at once (each try costs minutes)


class Blocked(Exception):
    """A source answered 403/429 or a challenge page."""


class NotThisRun(Exception):
    """The source cannot be read in this kind of run (e.g. SeLoger with an expired cookie on a light run: only the deep sweep has a
    display for a browser). Expected, so it is neither a failure nor a reason for a phone alert."""


class HardBlocked(Blocked):
    """The site says outright that this visitor is restricted for a while (no challenge to solve): retrying now only digs deeper."""


class DriftError(Exception):
    """A source returned data but required fields are missing."""


class EmptyResult(Exception):
    """A source answered but returned no listings at all (usually a challenge page or a wrong zone id)."""
