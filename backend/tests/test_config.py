from realtor.config import Settings, get_settings


def test_settings_defaults_and_env_override(monkeypatch):
    monkeypatch.setenv("ORS_API_KEY", "k")
    get_settings.cache_clear()
    s = Settings()
    assert s.ors_api_key == "k"
    assert s.ntfy_server == "https://ntfy.sh"
    assert s.listing_request_delay_seconds == 3.0
