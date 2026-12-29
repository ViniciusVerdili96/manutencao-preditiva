import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from preditiva.customers import DEMO_CUSTOMERS
from preditiva.globe import (
    FOCUS_ZOOM,
    IDLE_TILT_DEG,
    GlobeCamera,
    GlobeWidget,
    SpherePoints,
    load_world_dots,
    wrap_longitude,
)
from preditiva.theme import STATUS_CRITICAL, STATUS_GOOD

MAHATIMA = DEMO_CUSTOMERS[0]
ANA = next(customer for customer in DEMO_CUSTOMERS if customer.id == "ana-souza")
LATITUDES, LONGITUDES, COUNTRIES = load_world_dots()


def nearest_dot(latitude_deg: float, longitude_deg: float) -> tuple[float, str]:
    """Distância em graus até o ponto mais próximo sobre terra firme, e o país dele."""
    latitude = np.radians(latitude_deg)
    delta = np.radians(LONGITUDES - longitude_deg)
    cos_angle = np.sin(latitude) * np.sin(np.radians(LATITUDES)) + np.cos(latitude) * np.cos(
        np.radians(LATITUDES)
    ) * np.cos(delta)
    nearest = int(np.argmax(cos_angle))
    return float(np.degrees(np.arccos(np.clip(cos_angle[nearest], -1, 1)))), str(COUNTRIES[nearest])


def create_globe(linked=MAHATIMA, size: int = 240) -> GlobeWidget:
    QApplication.instance() or QApplication([])
    globe = GlobeWidget(DEMO_CUSTOMERS, linked)
    globe.resize(size, size)
    return globe


def settle(globe: GlobeWidget) -> None:
    for _ in range(200):
        globe.camera.advance(0.033)


def point_camera_at(globe: GlobeWidget, longitude_deg: float) -> None:
    globe.camera.focused = False
    globe.camera.longitude_deg = longitude_deg
    globe.camera.tilt_deg = 0.0
    globe.camera.zoom = 1.0


def count_pixels_like(image, color_name: str) -> int:
    color = QColor(color_name)
    matches = 0
    for y in range(image.height()):
        for x in range(image.width()):
            pixel = image.pixelColor(x, y)
            if (
                abs(pixel.red() - color.red()) < 10
                and abs(pixel.green() - color.green()) < 10
                and abs(pixel.blue() - color.blue()) < 10
            ):
                matches += 1
    return matches


@pytest.mark.parametrize(
    "latitude, longitude, country",
    [(20, 78, "IND"), (-10, -50, "BRA"), (40, -100, "USA"), (26, 30, "EGY"), (-25, 135, "AUS")],
)
def test_world_map_has_land_in_the_right_countries(latitude, longitude, country):
    distance, found = nearest_dot(latitude, longitude)

    assert distance < 2.0
    assert found == country


@pytest.mark.parametrize("latitude, longitude", [(0, -30), (-30, 80), (0, -150), (30, -45)])
def test_world_map_has_no_land_in_the_middle_of_the_oceans(latitude, longitude):
    distance, _ = nearest_dot(latitude, longitude)

    assert distance > 5.0


def test_longitude_wraps_around_the_globe():
    assert wrap_longitude(190.0) == -170.0
    assert wrap_longitude(-190.0) == 170.0
    assert wrap_longitude(45.0) == 45.0


def test_camera_spins_eastward_until_an_alert():
    camera = GlobeCamera(13.3, 75.8)
    start = camera.longitude_deg

    camera.advance(1.0)

    assert camera.longitude_deg < start


def test_camera_turns_to_the_customer_and_zooms_during_an_alert():
    camera = GlobeCamera(13.3, 75.8)
    camera.focused = True

    for _ in range(200):
        camera.advance(0.033)

    assert camera.longitude_deg == pytest.approx(75.8, abs=0.1)
    assert camera.tilt_deg == pytest.approx(13.3, abs=0.1)
    assert camera.zoom == pytest.approx(FOCUS_ZOOM, abs=0.01)


def test_camera_can_change_the_customer_in_focus():
    camera = GlobeCamera(13.3, 75.8)
    camera.set_focus(-21.2, -45.0)
    camera.focused = True

    for _ in range(200):
        camera.advance(0.033)

    assert camera.longitude_deg == pytest.approx(-45.0, abs=0.1)
    assert camera.tilt_deg == pytest.approx(-21.2, abs=0.1)


def test_camera_takes_the_shortest_way_across_the_date_line():
    camera = GlobeCamera(0.0, 170.0)
    camera.longitude_deg = -170.0
    camera.focused = True

    camera.advance(0.1)

    assert camera.longitude_deg > 170.0 or camera.longitude_deg < -170.0


def test_camera_resumes_spinning_after_the_alert():
    camera = GlobeCamera(13.3, 75.8)
    camera.focused = True
    for _ in range(100):
        camera.advance(0.033)

    camera.focused = False
    for _ in range(200):
        camera.advance(0.033)

    assert camera.zoom == pytest.approx(1.0, abs=0.01)
    assert camera.tilt_deg == pytest.approx(IDLE_TILT_DEG, abs=0.1)
    assert camera.longitude_deg != pytest.approx(75.8, abs=5.0)


def test_projection_puts_the_focused_point_in_the_center_and_hides_the_opposite_side():
    points = SpherePoints(np.array([13.3, -13.3]), np.array([75.8, -104.2]))

    x, y, depth = points.project(75.8, 13.3)

    assert x[0] == pytest.approx(0.0, abs=1e-9)
    assert y[0] == pytest.approx(0.0, abs=1e-9)
    assert depth[0] == pytest.approx(1.0)
    assert depth[1] == pytest.approx(-1.0)


def test_all_customers_are_green_until_an_alert():
    globe = create_globe()
    settle(globe)
    image = globe.grab().toImage()

    assert count_pixels_like(image, STATUS_CRITICAL) == 0


def test_customer_countries_on_every_side_of_the_globe_are_painted_green():
    globe = create_globe()

    for longitude in (-90, 10, 80, 150):
        point_camera_at(globe, longitude)
        assert count_pixels_like(globe.grab().toImage(), STATUS_GOOD) > 5, longitude


def test_customer_in_focus_gets_a_label_and_the_others_never_have_a_fixed_one(monkeypatch):
    globe = create_globe()
    labels = []
    monkeypatch.setattr(globe, "_draw_label", lambda painter, position, text: labels.append(text))

    for longitude in range(-180, 180, 30):
        globe.camera.longitude_deg = longitude
        globe.grab()
    assert not labels

    globe.set_condition(alert=False, focused=True)
    settle(globe)
    globe.grab()
    assert labels == [MAHATIMA.place]


def test_alert_paints_only_the_linked_country_in_the_critical_color():
    globe = create_globe()
    globe.set_condition(alert=True, focused=True)
    settle(globe)
    assert count_pixels_like(globe.grab().toImage(), STATUS_CRITICAL) > 20

    # Com a Índia fora de vista, as Américas continuam só com o verde.
    point_camera_at(globe, -70)
    image = globe.grab().toImage()
    assert count_pixels_like(image, STATUS_CRITICAL) == 0
    assert count_pixels_like(image, STATUS_GOOD) > 5


def test_alert_follows_the_customer_linked_to_the_sensor():
    globe = create_globe()
    globe.set_linked_customer(ANA)
    globe.set_condition(alert=True, focused=True)
    settle(globe)

    assert globe.camera.longitude_deg == pytest.approx(ANA.longitude_deg, abs=0.1)
    assert count_pixels_like(globe.grab().toImage(), STATUS_CRITICAL) > 20


def test_globe_can_be_drawn_at_any_angle_even_with_the_country_on_the_far_side():
    globe = create_globe(size=120)

    for longitude in range(-180, 180, 15):
        globe.camera.longitude_deg = longitude
        assert not globe.grab().isNull()


def test_cached_surface_follows_the_rotation_and_stays_put_during_the_alert():
    globe = create_globe(size=200)
    first = globe.grab().toImage()

    globe.camera.advance(3.0)
    assert globe.grab().toImage() != first

    globe.set_condition(alert=True, focused=True)
    for _ in range(400):
        globe.camera.advance(0.04)
    calls = []
    original = globe._draw_surface
    globe._draw_surface = lambda *args: (calls.append(True), original(*args))

    globe.grab()
    globe.grab()

    assert len(calls) <= 1


def test_globe_only_animates_while_visible():
    globe = create_globe()
    assert not globe._timer.isActive()

    globe.show()
    assert globe._timer.isActive()

    globe.hide()
    assert not globe._timer.isActive()
