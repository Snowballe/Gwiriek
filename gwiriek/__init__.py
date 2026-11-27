"""Gwiriek: free, self-hosted PPE management for small rope access companies."""


def get_version() -> str:
    """Return the installed version of Gwiriek, ``"0"`` when running from a bare tree."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("gwiriek")
    except PackageNotFoundError:  # pragma: no cover - running from an uninstalled tree
        return "0"
