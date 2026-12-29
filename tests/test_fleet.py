from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from preditiva.customers import DEMO_CUSTOMERS
from preditiva.fleet import Fleet
from preditiva.globe import load_world_dots
from preditiva.site_time import format_zone, format_zone_name

LATITUDES, LONGITUDES, COUNTRIES = load_world_dots()
BY_ID = {customer.id: customer for customer in DEMO_CUSTOMERS}
MAHATIMA = BY_ID["mahatima"]
ANA = BY_ID["ana-souza"]


def nearest_dot_country(latitude_deg: float, longitude_deg: float) -> tuple[float, str]:
    """Distância em graus até o ponto mais próximo sobre terra firme, e o país dele."""
    latitude = np.radians(latitude_deg)
    delta = np.radians(LONGITUDES - longitude_deg)
    cos_angle = np.sin(latitude) * np.sin(np.radians(LATITUDES)) + np.cos(latitude) * np.cos(
        np.radians(LATITUDES)
    ) * np.cos(delta)
    nearest = int(np.argmax(cos_angle))
    return float(np.degrees(np.arccos(np.clip(cos_angle[nearest], -1, 1)))), str(COUNTRIES[nearest])


def test_customers_cover_the_requested_regions():
    assert {customer.region for customer in DEMO_CUSTOMERS} == {
        "Ásia",
        "Europa",
        "África",
        "Oceania",
        "América Central",
        "América Latina",
    }
    assert sum(customer.region == "Europa" for customer in DEMO_CUSTOMERS) >= 2


def test_regions_are_grouped_so_the_list_has_one_header_for_each():
    regions = [customer.region for customer in DEMO_CUSTOMERS]
    assert regions == sorted(regions, key=regions.index)


def test_customer_ids_are_unique_and_safe_for_file_names():
    ids = [customer.id for customer in DEMO_CUSTOMERS]
    assert len(ids) == len(set(ids))
    assert all(customer_id.isascii() and customer_id.replace("-", "").isalpha() for customer_id in ids)


@pytest.mark.parametrize("customer", DEMO_CUSTOMERS, ids=lambda customer: customer.id)
def test_every_customer_is_complete_and_visibly_fictional(customer):
    assert customer.fictional
    assert customer.name and customer.machine_type and customer.country
    assert customer.email.endswith("@example.com")
    digits_after_country_code = customer.phone.split(" ", 1)[1]
    assert set(digits_after_country_code) <= set("0 -")


@pytest.mark.parametrize("customer", DEMO_CUSTOMERS, ids=lambda customer: customer.id)
def test_every_customer_marker_lands_in_its_own_country(customer):
    distance, country = nearest_dot_country(customer.latitude_deg, customer.longitude_deg)

    assert distance < 3.0
    assert country == customer.country_code
    assert np.any(COUNTRIES == customer.country_code)


@pytest.mark.parametrize("customer", DEMO_CUSTOMERS, ids=lambda customer: customer.id)
def test_every_time_zone_exists_and_shows_a_readable_name(customer):
    moment = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc).astimezone(ZoneInfo(customer.timezone))

    assert format_zone(moment).count("UTC") == 1
    assert "-" not in format_zone_name(moment)


def test_first_customer_receives_the_sensor_by_default(tmp_path):
    assert Fleet(DEMO_CUSTOMERS, tmp_path).linked == DEMO_CUSTOMERS[0]


def test_link_survives_closing_the_program(tmp_path):
    Fleet(DEMO_CUSTOMERS, tmp_path).link_sensor(ANA)

    assert Fleet(DEMO_CUSTOMERS, tmp_path).linked == ANA


def test_unreadable_or_unknown_link_falls_back_to_the_default(tmp_path):
    link_path = tmp_path / "sensor_link.json"
    for contents in ("isto não é json", "[]", '{"customer_id": "ninguem"}'):
        link_path.write_text(contents, encoding="utf-8")
        assert Fleet(DEMO_CUSTOMERS, tmp_path).linked == DEMO_CUSTOMERS[0]


def test_fault_goes_only_to_the_linked_customer(tmp_path):
    fleet = Fleet(DEMO_CUSTOMERS, tmp_path)
    fleet.link_sensor(ANA)

    fleet.register_fault()

    assert fleet.fault_log(ANA).record.occurrences == 1
    assert fleet.fault_log(MAHATIMA).record is None


def test_each_customer_keeps_its_own_first_error_after_a_restart(tmp_path):
    fleet = Fleet(DEMO_CUSTOMERS, tmp_path)
    fleet.register_fault()
    fleet.link_sensor(ANA)
    fleet.register_fault()
    fleet.register_fault()

    reopened = Fleet(DEMO_CUSTOMERS, tmp_path)

    assert reopened.fault_log(MAHATIMA).record.occurrences == 1
    assert reopened.fault_log(ANA).record.occurrences == 2
