from django.conf import settings


def test_timezone_is_brussels():
    assert settings.TIME_ZONE == "Europe/Brussels"


def test_raw_data_dir_is_private():
    assert settings.RAW_DATA_DIR.parts[-2:] == ("data", "raw")
