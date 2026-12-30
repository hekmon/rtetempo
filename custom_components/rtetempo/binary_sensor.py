"""Binary sensors for linkytic integration."""
from __future__ import annotations

import datetime
import logging

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api_worker import APIWorker
from .const import (
    API_ATTRIBUTION,
    DEVICE_MANUFACTURER,
    DEVICE_MODEL,
    DEVICE_NAME,
    DOMAIN,
    FRANCE_TZ,
    HOUR_OF_CHANGE,
    OFF_PEAK_START,
)

_LOGGER = logging.getLogger(__name__)


# config flow setup
async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Modern (thru config entry) sensors setup."""
    # Retrieve the API Worker object
    try:
        api_worker = hass.data[DOMAIN][config_entry.entry_id]
    except KeyError:
        _LOGGER.error(
            "%s: can not set up binary sensors: failed to get the API worker object",
            config_entry.title,
        )
        return
    # Init sensors
    sensors = [
        OffPeakHours(config_entry.entry_id),
        PPDaySignal(config_entry.entry_id, api_worker, 1),
        PPDaySignal(config_entry.entry_id, api_worker, 2),
    ]
    # Add the entities to HA
    async_add_entities(sensors, True)


class OffPeakHours(BinarySensorEntity):
    """Serial connectivity to the Linky TIC serial interface."""

    # Generic properties
    #   https://developers.home-assistant.io/docs/core/entity#generic-properties
    _attr_has_entity_name = True
    _attr_name = "Heures Creuses"
    _attr_should_poll = True
    _attr_icon = "mdi:cash-clock"

    # Binary sensor properties
    #   https://developers.home-assistant.io/docs/core/entity/binary-sensor/#properties
    # _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, config_id: str) -> None:
        """Initialize the OffPeakHours binary sensor."""
        # Generic entity properties
        self._attr_unique_id = f"{DOMAIN}_{config_id}_off_peak"
        # Sensor entity properties
        self._attr_native_value: datetime.datetime | None = None
        # RTE Tempo Calendar entity properties
        self._config_id = config_id

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device info."""
        return DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, self._config_id)},
            name=DEVICE_NAME,
            manufacturer=DEVICE_MANUFACTURER,
            model=DEVICE_MODEL,
        )

    @callback
    def update(self) -> None:
        """Update/Recompute the value of the sensor."""
        localized_now = datetime.datetime.now(tz=FRANCE_TZ)
        if localized_now.hour >= OFF_PEAK_START or localized_now.hour < HOUR_OF_CHANGE:
            self._attr_is_on = True
        else:
            self._attr_is_on = False


class PPDaySignal(BinarySensorEntity):
    """PP (peak period) signal of an upcoming calendar day.

    Since November 2026 Tempo red days are PP days (unless an Ecowatt alert
    triggered after 10:30 the day before), and RTE may signal a PP day from
    D-2 12:00, a day before the Tempo color. Unknown until RTE signals the day.
    """

    # Generic properties
    #   https://developers.home-assistant.io/docs/core/entity#generic-properties
    _attr_has_entity_name = True
    _attr_attribution = API_ATTRIBUTION
    _attr_should_poll = True
    _attr_icon = "mdi:transmission-tower-export"

    def __init__(self, config_id: str, api_worker: APIWorker, days_ahead: int) -> None:
        """Initialize the PP day binary sensor."""
        # Generic entity properties
        if days_ahead == 1:
            self._attr_name = "Jour PP demain"
            self._attr_unique_id = f"{DOMAIN}_{config_id}_pp_tomorrow"
        else:
            self._attr_name = "Jour PP après-demain"
            self._attr_unique_id = f"{DOMAIN}_{config_id}_pp_day_after_tomorrow"
        # RTE Tempo Calendar entity properties
        self._config_id = config_id
        self._api_worker = api_worker
        self._days_ahead = days_ahead

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device info."""
        return DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={(DOMAIN, self._config_id)},
            name=DEVICE_NAME,
            manufacturer=DEVICE_MANUFACTURER,
            model=DEVICE_MODEL,
        )

    @callback
    def update(self) -> None:
        """Update the value of the sensor from the thread object memory cache."""
        # Unavailable when the RTE application is not subscribed to the Signal API
        self._attr_available = self._api_worker.pp_signal_available
        day = datetime.datetime.now(FRANCE_TZ).date() + datetime.timedelta(
            days=self._days_ahead
        )
        pp_day = self._api_worker.get_pp_day(day)
        self._attr_is_on = None if pp_day is None else pp_day.Value
        self._attr_extra_state_attributes = {
            "date": day.isoformat(),
            "updated": None if pp_day is None else pp_day.Updated.isoformat(),
        }
