"""Reverse geocoding configuration, parsing and injected HTTP behavior."""

import json
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from app.services.geocoding import (
    DEFAULT_ENDPOINT,
    DEFAULT_MIN_INTERVAL_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_USER_AGENT,
    GeocodingClient,
    GeocodingConfig,
    GeocodingDisabledError,
    GeocodingError,
    _default_fetch_json,
    load_geocoding_config,
    parse_reverse_geocoding_payload,
)


NOMINATIM_PAYLOAD = {
    "display_name": (
        "Fushimi Inari Taisha, 68, Fukakusa Yabunouchicho, Fushimi-ku, "
        "Kyoto, 612-0882, Japan"
    ),
    "address": {
        "tourism": "Fushimi Inari Taisha",
        "road": "Fukakusa Yabunouchicho",
        "suburb": "Fukakusa Yabunouchicho",
        "city_district": "Fushimi-ku",
        "city": "Kyoto",
        "state": "Kyoto",
        "postcode": "612-0882",
        "country": "Japan",
        "country_code": "jp",
    },
    "lat": "34.9671402",
    "lon": "135.7726717",
}


class GeocodingConfigTest(unittest.TestCase):
    def test_defaults_are_disabled_and_local_first(self) -> None:
        config = load_geocoding_config({})
        self.assertFalse(config.enabled)
        self.assertEqual(config.endpoint, DEFAULT_ENDPOINT)
        self.assertEqual(config.user_agent, DEFAULT_USER_AGENT)
        self.assertEqual(config.timeout_seconds, DEFAULT_TIMEOUT_SECONDS)
        self.assertEqual(config.min_interval_seconds, DEFAULT_MIN_INTERVAL_SECONDS)

    def test_enabled_flag_parsing(self) -> None:
        for value in ("1", "true", "YES", "On", " yes "):
            with self.subTest(value=value):
                self.assertTrue(
                    load_geocoding_config({"PHOTOLIBRARY_GEOCODING_ENABLED": value}).enabled
                )
        for value in ("0", "false", "no", "", "enabled"):
            with self.subTest(value=value):
                self.assertFalse(
                    load_geocoding_config({"PHOTOLIBRARY_GEOCODING_ENABLED": value}).enabled
                )

    def test_environment_overrides(self) -> None:
        config = load_geocoding_config(
            {
                "PHOTOLIBRARY_GEOCODING_ENABLED": "1",
                "PHOTOLIBRARY_GEOCODING_ENDPOINT": "https://geo.example.com/reverse",
                "PHOTOLIBRARY_GEOCODING_USER_AGENT": "PhotoLibrary test/2.0",
                "PHOTOLIBRARY_GEOCODING_TIMEOUT_SECONDS": "3.5",
                "PHOTOLIBRARY_GEOCODING_MIN_INTERVAL_SECONDS": "0",
            }
        )
        self.assertTrue(config.enabled)
        self.assertEqual(config.endpoint, "https://geo.example.com/reverse")
        self.assertEqual(config.user_agent, "PhotoLibrary test/2.0")
        self.assertEqual(config.timeout_seconds, 3.5)
        self.assertEqual(config.min_interval_seconds, 0.0)

    def test_invalid_configuration_is_rejected(self) -> None:
        invalid_environments = (
            {"PHOTOLIBRARY_GEOCODING_ENDPOINT": "ftp://example.com/reverse"},
            {"PHOTOLIBRARY_GEOCODING_ENDPOINT": "https://"},
            {"PHOTOLIBRARY_GEOCODING_ENDPOINT": "http://example.com/reverse"},
            {"PHOTOLIBRARY_GEOCODING_TIMEOUT_SECONDS": "0"},
            {"PHOTOLIBRARY_GEOCODING_TIMEOUT_SECONDS": "-1"},
            {"PHOTOLIBRARY_GEOCODING_TIMEOUT_SECONDS": "abc"},
            {"PHOTOLIBRARY_GEOCODING_MIN_INTERVAL_SECONDS": "-0.5"},
            {"PHOTOLIBRARY_GEOCODING_MIN_INTERVAL_SECONDS": "nan"},
        )
        for environ in invalid_environments:
            with self.subTest(environ=environ):
                with self.assertRaises(ValueError):
                    load_geocoding_config(environ)

    def test_localhost_http_endpoint_is_allowed(self) -> None:
        config = load_geocoding_config(
            {"PHOTOLIBRARY_GEOCODING_ENDPOINT": "http://127.0.0.1:8080/reverse"}
        )
        self.assertEqual(config.endpoint, "http://127.0.0.1:8080/reverse")


class GeocodingPayloadTest(unittest.TestCase):
    def test_nominatim_payload_is_mapped_to_place_levels(self) -> None:
        place = parse_reverse_geocoding_payload(NOMINATIM_PAYLOAD, 34.9671402, 135.7726717)
        self.assertEqual(place.name, "Fushimi Inari Taisha")
        self.assertEqual(place.country, "Japan")
        self.assertEqual(place.region, "Kyoto")
        self.assertEqual(place.city, "Kyoto")
        self.assertEqual(place.district, "Fushimi-ku")
        self.assertAlmostEqual(place.latitude, 34.9671402)
        self.assertAlmostEqual(place.longitude, 135.7726717)

    def test_name_falls_back_to_road_display_name_and_coordinates(self) -> None:
        road = parse_reverse_geocoding_payload(
            {"address": {"road": "Some Street"}}, 1.0, 2.0
        )
        self.assertEqual(road.name, "Some Street")

        display = parse_reverse_geocoding_payload(
            {"display_name": "Gion, Kyoto, Japan"}, 1.0, 2.0
        )
        self.assertEqual(display.name, "Gion")

        coordinates = parse_reverse_geocoding_payload({}, 34.9671402, 135.7726717)
        self.assertEqual(coordinates.name, "34.96714, 135.77267")
        self.assertIsNone(coordinates.country)

    def test_invalid_payloads_raise_geocoding_error(self) -> None:
        with self.assertRaises(GeocodingError):
            parse_reverse_geocoding_payload("not json", 1.0, 2.0)
        with self.assertRaises(GeocodingError):
            parse_reverse_geocoding_payload({"error": "Unable to geocode"}, 1.0, 2.0)

    def test_place_coordinates_require_both_valid_values(self) -> None:
        missing_longitude = parse_reverse_geocoding_payload(
            {"address": {"country": "Japan"}, "lat": "35.0"}, 1.0, 2.0
        )
        self.assertIsNone(missing_longitude.latitude)
        self.assertIsNone(missing_longitude.longitude)

        out_of_range = parse_reverse_geocoding_payload(
            {"address": {"country": "Japan"}, "lat": "95", "lon": "200"}, 1.0, 2.0
        )
        self.assertIsNone(out_of_range.latitude)
        self.assertIsNone(out_of_range.longitude)

        non_numeric = parse_reverse_geocoding_payload(
            {"address": {"country": "Japan"}, "lat": "abc", "lon": "2.0"}, 1.0, 2.0
        )
        self.assertIsNone(non_numeric.latitude)


class GeocodingClientTest(unittest.TestCase):
    def make_config(self, **changes: object) -> GeocodingConfig:
        fields = dict(
            enabled=True,
            endpoint="https://geo.example.com/reverse",
            user_agent="PhotoLibrary test/1.0",
            min_interval_seconds=0.0,
        )
        fields.update(changes)
        return GeocodingConfig(**fields)

    def test_disabled_client_never_calls_the_network(self) -> None:
        calls = []

        def fetch(url, headers, timeout):
            calls.append((url, headers, timeout))
            return NOMINATIM_PAYLOAD

        client = GeocodingClient(GeocodingConfig(enabled=False), fetch_json=fetch)
        with self.assertRaises(GeocodingDisabledError):
            client.reverse(34.9671402, 135.7726717)
        self.assertEqual(calls, [])

    def test_request_url_headers_and_query_only_coordinates(self) -> None:
        calls = []

        def fetch(url, headers, timeout):
            calls.append((url, dict(headers), timeout))
            return NOMINATIM_PAYLOAD

        client = GeocodingClient(self.make_config(), fetch_json=fetch)
        place = client.reverse(34.9671402, 135.7726717)
        self.assertEqual(place.name, "Fushimi Inari Taisha")
        self.assertEqual(len(calls), 1)
        url, headers, timeout = calls[0]
        self.assertTrue(url.startswith("https://geo.example.com/reverse?"))
        self.assertIn("format=jsonv2", url)
        self.assertIn("lat=34.9671402", url)
        self.assertIn("lon=135.7726717", url)
        self.assertEqual(headers["User-Agent"], "PhotoLibrary test/1.0")
        self.assertEqual(headers["Accept"], "application/json")
        self.assertEqual(timeout, DEFAULT_TIMEOUT_SECONDS)

    def test_coordinates_are_validated_before_network(self) -> None:
        calls = []

        def fetch(url, headers, timeout):
            calls.append(url)
            return NOMINATIM_PAYLOAD

        client = GeocodingClient(self.make_config(), fetch_json=fetch)
        for latitude, longitude in ((90.0001, 0.0), (-90.0001, 0.0),
                                    (0.0, 180.0001), (0.0, -180.0001)):
            with self.subTest(latitude=latitude, longitude=longitude):
                with self.assertRaises(ValueError):
                    client.reverse(latitude, longitude)
        self.assertEqual(calls, [])

    def test_rate_limit_waits_between_consecutive_requests(self) -> None:
        ticks = iter((0.0, 0.2, 1.0, 1.1))
        sleeps = []

        def fetch(url, headers, timeout):
            return NOMINATIM_PAYLOAD

        client = GeocodingClient(
            self.make_config(min_interval_seconds=1.0),
            fetch_json=fetch,
            sleep=sleeps.append,
            monotonic=lambda: next(ticks),
        )
        client.reverse(1.0, 2.0)
        client.reverse(3.0, 4.0)
        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], 0.8)

    def test_zero_interval_never_sleeps(self) -> None:
        sleeps = []
        client = GeocodingClient(
            self.make_config(min_interval_seconds=0.0),
            fetch_json=lambda url, headers, timeout: NOMINATIM_PAYLOAD,
            sleep=sleeps.append,
            monotonic=lambda: 100.0,
        )
        client.reverse(1.0, 2.0)
        client.reverse(3.0, 4.0)
        self.assertEqual(sleeps, [])

    def test_default_http_layer_wraps_network_errors(self) -> None:
        with patch(
            "app.services.geocoding.urllib.request.urlopen",
            side_effect=urllib.error.URLError("boom"),
        ):
            with self.assertRaises(GeocodingError):
                _default_fetch_json("https://example.com", {}, 1.0)

        http_error = urllib.error.HTTPError(
            "https://example.com", 429, "Too Many Requests", {}, None
        )
        with patch(
            "app.services.geocoding.urllib.request.urlopen", side_effect=http_error
        ):
            with self.assertRaises(GeocodingError) as raised:
                _default_fetch_json("https://example.com", {}, 1.0)
        self.assertIn("429", str(raised.exception))

    def test_default_http_layer_rejects_invalid_json(self) -> None:
        response = MagicMock()
        response.read.return_value = b"not json"
        response.headers.get_content_charset.return_value = "utf-8"
        context = MagicMock()
        context.__enter__.return_value = response
        with patch("app.services.geocoding.urllib.request.urlopen", return_value=context):
            with self.assertRaises(GeocodingError):
                _default_fetch_json("https://example.com", {}, 1.0)

    def test_default_http_layer_parses_json(self) -> None:
        response = MagicMock()
        response.read.return_value = json.dumps(NOMINATIM_PAYLOAD).encode("utf-8")
        response.headers.get_content_charset.return_value = "utf-8"
        context = MagicMock()
        context.__enter__.return_value = response
        with patch("app.services.geocoding.urllib.request.urlopen", return_value=context):
            payload = _default_fetch_json("https://example.com", {}, 1.0)
        self.assertEqual(payload["address"]["country"], "Japan")
