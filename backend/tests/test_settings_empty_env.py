from app.core.config import Settings


def test_empty_env_values_fall_back_to_defaults(monkeypatch):
    for name in (
        "MAPS_DISCOVERY_PROVIDER",
        "GOSOM_TIMEOUT_SECONDS",
        "GOSOM_POLL_INTERVAL_SECONDS",
        "GOSOM_JOB_MAX_TIME_SECONDS",
        "GOSOM_DEPTH",
        "GOSOM_LANGUAGE",
    ):
        monkeypatch.setenv(name, "")
    settings = Settings(_env_file=None)
    defaults = Settings.model_fields
    assert settings.maps_discovery_provider == defaults["maps_discovery_provider"].default
    assert settings.gosom_depth == defaults["gosom_depth"].default
    assert settings.gosom_language == defaults["gosom_language"].default
