from realtor.config import Settings, get_settings


def test_settings_defaults_and_env_override(monkeypatch):
    monkeypatch.setenv("ORS_API_KEY", "k")
    get_settings.cache_clear()
    s = Settings()
    assert s.ors_api_key == "k"
    assert s.ntfy_server == "https://ntfy.sh"
    assert s.listing_request_delay_seconds == 3.0


def test_login_off_by_default(monkeypatch):
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    monkeypatch.delenv("AUTH_DIR", raising=False)
    s = Settings(_env_file=None)
    assert s.auth_enabled is False
    assert s.auth_dir == "/data/auth"
    monkeypatch.setenv("AUTH_ENABLED", "true")
    assert Settings(_env_file=None).auth_enabled is True
