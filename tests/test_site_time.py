from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from preditiva.site_time import (
    describe_difference,
    format_clock,
    format_date_time,
    format_utc_offset,
    format_weekday_and_date,
    format_zone,
    format_zone_name,
)

BRAZIL = timedelta(hours=-3)
INDIA = timedelta(hours=5, minutes=30)


def test_utc_offset_keeps_half_hours_and_signs():
    assert format_utc_offset(INDIA) == "UTC+05:30"
    assert format_utc_offset(BRAZIL) == "UTC−03:00"
    assert format_utc_offset(timedelta(hours=-3, minutes=-30)) == "UTC−03:30"
    assert format_utc_offset(timedelta(0)) == "UTC+00:00"


def test_difference_keeps_half_hours_and_direction():
    assert describe_difference(INDIA, BRAZIL) == "8h30 à frente do seu horário"
    assert describe_difference(BRAZIL, INDIA) == "8h30 atrás do seu horário"
    assert describe_difference(timedelta(hours=1), BRAZIL) == "4h à frente do seu horário"
    assert describe_difference(INDIA, INDIA) == "Mesmo horário que o seu"


def test_india_time_is_calculated_from_utc():
    moment = datetime(2026, 11, 1, 20, 0, 5, tzinfo=timezone.utc).astimezone(ZoneInfo("Asia/Kolkata"))

    assert format_clock(moment) == "01:30:05"
    assert format_date_time(moment) == "02/11/2026 01:30:05"
    assert format_zone(moment) == "IST (UTC+05:30)"


def test_zones_without_an_abbreviation_show_only_the_offset():
    moment = datetime(2026, 11, 1, 20, 0, tzinfo=timezone.utc).astimezone(ZoneInfo("America/Sao_Paulo"))

    assert format_zone_name(moment) == "UTC−03:00"
    assert format_zone(moment) == "UTC−03:00"


def test_weekday_is_in_portuguese():
    assert format_weekday_and_date(datetime(2026, 11, 2)) == "seg, 02/11/2026"
    assert format_weekday_and_date(datetime(2026, 11, 7)) == "sáb, 07/11/2026"
