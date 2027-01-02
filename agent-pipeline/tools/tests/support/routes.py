"""The provider routes of a test."""

from unittest import mock

from pipeline import providers


def patch_settings(case, **values):
    """Patch what the router reads for the test CASE: the setting PROVIDERS and the constants named in VALUES; the rest keep their values."""
    enabled = mock.patch.object(providers, "tool_setting", return_value=values.pop("PROVIDERS"))
    for patch in (enabled, *(mock.patch.object(providers, name, value) for name, value in values.items())):
        patch.start()
        case.addCleanup(patch.stop)
