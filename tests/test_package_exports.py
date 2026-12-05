"""The package root should expose the public names the README documents."""

import chicago_traffic

PUBLIC_NAMES = [
    "TrafficClient",
    "TrafficSegment",
    "CrashRecord",
    "CrashInjuries",
    "CrashLocation",
    "InjurySeverity",
    "TrafficAPIError",
]


def test_public_names_are_importable_from_the_package_root() -> None:
    missing = [name for name in PUBLIC_NAMES if not hasattr(chicago_traffic, name)]

    assert missing == []


def test_traffic_client_import_used_in_the_readme_works() -> None:
    from chicago_traffic import TrafficClient  # noqa: F401
