from pathlib import Path

from tools.make_env import render

TEMPLATE = "# secrets\nAPI_KEY=\nPORT=8000\nPLATFORM_HOST_ROOT=\n"


def values(text):
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def test_empty_secrets_get_random_values_and_settings_are_kept():
    first, second = (values(render(TEMPLATE, Path("/repo"))) for _ in range(2))
    assert len(first["API_KEY"]) == 48 and first["API_KEY"] != second["API_KEY"]
    assert first["PORT"] == "8000" and first["PLATFORM_HOST_ROOT"] == "/repo"


def test_an_existing_file_only_gains_what_it_lacks():
    existing = "API_KEY=mine\nPORT=\n"
    result = render(TEMPLATE, Path("/repo"), existing)
    assert result.startswith(existing)
    assert result.count("API_KEY=") == 1 and result.count("PORT=") == 1
    assert "PLATFORM_HOST_ROOT=/repo" in result
