"""Optional reverse geocoding that only leaves the machine when enabled.

Local First is preserved: geocoding is disabled by default and a disabled
configuration never performs a network request. When it is explicitly enabled,
only the coordinate pair is sent; photos, file paths and metadata stay local.
"""

import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Mapping, Optional

DEFAULT_ENDPOINT = "https://nominatim.openstreetmap.org/reverse"
DEFAULT_USER_AGENT = "PhotoLibrary/0.1 (local personal photo library)"
DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MIN_INTERVAL_SECONDS = 1.0

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

FetchJson = Callable[[str, Mapping[str, str], float], object]

_POI_KEYS = (
    "tourism",
    "attraction",
    "amenity",
    "shop",
    "leisure",
    "building",
    "office",
    "historic",
)
_NAME_KEYS = _POI_KEYS + (
    "road",
    "pedestrian",
    "suburb",
    "neighbourhood",
    "village",
    "town",
    "city",
    "county",
    "state",
    "country",
)
_REGION_KEYS = ("state", "region", "province")
_CITY_KEYS = ("city", "town", "village", "municipality", "hamlet")
_DISTRICT_KEYS = (
    "city_district",
    "district",
    "suburb",
    "neighbourhood",
    "quarter",
    "borough",
)


class GeocodingError(RuntimeError):
    """A reverse geocoding request or response failed."""


class GeocodingDisabledError(GeocodingError):
    """Reverse geocoding is disabled by configuration."""


@dataclass(frozen=True)
class GeocodingConfig:
    enabled: bool = False
    endpoint: str = DEFAULT_ENDPOINT
    user_agent: str = DEFAULT_USER_AGENT
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS

    def validate(self) -> None:
        parsed = urllib.parse.urlsplit(self.endpoint.strip())
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise ValueError(
                f"PHOTOLIBRARY_GEOCODING_ENDPOINT 不是有效的 HTTP(S) 地址: {self.endpoint!r}"
            )
        if parsed.scheme != "https" and (parsed.hostname or "").lower() not in _LOCAL_HOSTS:
            raise ValueError("联网逆地理编码必须使用 https；只有本机地址允许 http")
        if not self.user_agent.strip():
            raise ValueError("PHOTOLIBRARY_GEOCODING_USER_AGENT 不能为空")
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("PHOTOLIBRARY_GEOCODING_TIMEOUT_SECONDS 必须大于 0")
        if not math.isfinite(self.min_interval_seconds) or self.min_interval_seconds < 0:
            raise ValueError(
                "PHOTOLIBRARY_GEOCODING_MIN_INTERVAL_SECONDS 不能为负数"
            )


@dataclass(frozen=True)
class GeocodedPlace:
    name: str
    country: Optional[str] = None
    region: Optional[str] = None
    city: Optional[str] = None
    district: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


def _read_text(
    environ: Mapping[str, str], name: str, default: Optional[str]
) -> Optional[str]:
    raw = environ.get(name)
    if raw is None:
        return default
    text = raw.strip()
    return default if not text else text


def _read_number(
    environ: Mapping[str, str],
    name: str,
    default: float,
    *,
    minimum: float,
    allow_minimum: bool,
) -> float:
    raw = _read_text(environ, name, None)
    if raw is None:
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} 必须是数字: {raw!r}") from error
    if not math.isfinite(value) or (
        value < minimum if allow_minimum else value <= minimum
    ):
        raise ValueError(f"{name} 超出允许范围: {raw!r}")
    return value


def load_geocoding_config(
    environ: Optional[Mapping[str, str]] = None,
) -> GeocodingConfig:
    values = os.environ if environ is None else environ
    enabled_text = _read_text(values, "PHOTOLIBRARY_GEOCODING_ENABLED", "0") or "0"
    config = GeocodingConfig(
        enabled=enabled_text.casefold() in _TRUE_VALUES,
        endpoint=_read_text(
            values, "PHOTOLIBRARY_GEOCODING_ENDPOINT", DEFAULT_ENDPOINT
        )
        or DEFAULT_ENDPOINT,
        user_agent=_read_text(
            values, "PHOTOLIBRARY_GEOCODING_USER_AGENT", DEFAULT_USER_AGENT
        )
        or DEFAULT_USER_AGENT,
        timeout_seconds=_read_number(
            values,
            "PHOTOLIBRARY_GEOCODING_TIMEOUT_SECONDS",
            DEFAULT_TIMEOUT_SECONDS,
            minimum=0.0,
            allow_minimum=False,
        ),
        min_interval_seconds=_read_number(
            values,
            "PHOTOLIBRARY_GEOCODING_MIN_INTERVAL_SECONDS",
            DEFAULT_MIN_INTERVAL_SECONDS,
            minimum=0.0,
            allow_minimum=True,
        ),
    )
    config.validate()
    return config


def _default_fetch_json(
    url: str, headers: Mapping[str, str], timeout: float
) -> object:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            body = response.read().decode(charset)
    except urllib.error.HTTPError as error:
        raise GeocodingError(f"逆地理编码返回 HTTP {error.code}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise GeocodingError(f"逆地理编码网络错误: {error}") from error
    try:
        return json.loads(body)
    except ValueError as error:
        raise GeocodingError("逆地理编码返回的不是有效 JSON") from error


def _address_text(address: Mapping[str, object], keys: tuple) -> Optional[str]:
    for key in keys:
        value = address.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _coordinate(value: object, minimum: float, maximum: float) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < minimum or number > maximum:
        return None
    return number


def parse_reverse_geocoding_payload(
    payload: object, latitude: float, longitude: float
) -> GeocodedPlace:
    """Map a Nominatim-style reverse response to a GeocodedPlace."""
    if not isinstance(payload, dict):
        raise GeocodingError("逆地理编码返回格式无效")
    error = payload.get("error")
    if isinstance(error, str) and error.strip():
        raise GeocodingError(f"逆地理编码无结果: {error.strip()}")

    address = payload.get("address")
    if not isinstance(address, dict):
        address = {}

    name = _address_text(address, _NAME_KEYS)
    if name is None:
        display_name = payload.get("display_name")
        if isinstance(display_name, str) and display_name.strip():
            name = display_name.split(",", 1)[0].strip() or None
    if name is None:
        name = f"{latitude:.5f}, {longitude:.5f}"

    place_latitude = _coordinate(payload.get("lat"), -90.0, 90.0)
    place_longitude = _coordinate(payload.get("lon"), -180.0, 180.0)
    if place_latitude is None or place_longitude is None:
        place_latitude = None
        place_longitude = None

    return GeocodedPlace(
        name=name,
        country=_address_text(address, ("country",)),
        region=_address_text(address, _REGION_KEYS),
        city=_address_text(address, _CITY_KEYS),
        district=_address_text(address, _DISTRICT_KEYS),
        latitude=place_latitude,
        longitude=place_longitude,
    )


class GeocodingClient:
    """Rate-limited reverse geocoder with an injectable HTTP layer for tests."""

    def __init__(
        self,
        config: GeocodingConfig,
        *,
        fetch_json: Optional[FetchJson] = None,
        sleep: Optional[Callable[[float], None]] = None,
        monotonic: Optional[Callable[[], float]] = None,
    ) -> None:
        config.validate()
        self.config = config
        self._fetch_json: FetchJson = fetch_json or _default_fetch_json
        self._sleep = sleep or time.sleep
        self._monotonic = monotonic or time.monotonic
        self._last_request_at: Optional[float] = None

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def reverse(self, latitude: float, longitude: float) -> GeocodedPlace:
        if not self.config.enabled:
            raise GeocodingDisabledError(
                "逆地理编码未启用：设置 PHOTOLIBRARY_GEOCODING_ENABLED=1"
            )
        if not math.isfinite(latitude) or not -90.0 <= latitude <= 90.0:
            raise ValueError(f"纬度超出范围: {latitude!r}")
        if not math.isfinite(longitude) or not -180.0 <= longitude <= 180.0:
            raise ValueError(f"经度超出范围: {longitude!r}")

        self._wait_for_rate_limit()
        headers = {
            "User-Agent": self.config.user_agent,
            "Accept": "application/json",
        }
        self._last_request_at = self._monotonic()
        payload = self._fetch_json(
            self._build_url(latitude, longitude),
            headers,
            self.config.timeout_seconds,
        )
        return parse_reverse_geocoding_payload(payload, latitude, longitude)

    def _build_url(self, latitude: float, longitude: float) -> str:
        query = urllib.parse.urlencode(
            {
                "format": "jsonv2",
                "lat": f"{latitude:.7f}",
                "lon": f"{longitude:.7f}",
            }
        )
        separator = "&" if urllib.parse.urlsplit(self.config.endpoint).query else "?"
        return self.config.endpoint + separator + query

    def _wait_for_rate_limit(self) -> None:
        if self._last_request_at is None or self.config.min_interval_seconds <= 0:
            return
        elapsed = self._monotonic() - self._last_request_at
        remaining = self.config.min_interval_seconds - elapsed
        if remaining > 0:
            self._sleep(remaining)
            self._last_request_at = self._monotonic()
