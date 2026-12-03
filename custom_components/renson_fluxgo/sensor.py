"""Sensors for Renson Flux Go."""

import logging
from datetime import timedelta

import requests
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)

from . import DOMAIN
from .const import CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL

_LOGGER = logging.getLogger(__name__)
WHOLE_NUMBER_FIELDS = (
    "relative_humidity",
    "absolute_humidity",
    "exhaust_fan_flow_rate",
    "supply_fan_flow_rate",
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities):
    config = hass.data[DOMAIN][entry.entry_id]
    api = config["api"]
    host = config["host"]
    update_interval = timedelta(
        minutes=entry.options.get(CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL)
    )

    async def async_create_coordinator(key, path, name):
        async def async_update():
            try:
                return await hass.async_add_executor_job(api.get, path)
            except (requests.RequestException, ValueError) as exc:
                raise UpdateFailed(f"Cannot read Flux Go {name}: {exc}") from exc

        coordinator = DataUpdateCoordinator(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"Renson Flux Go {host} {name}",
            update_method=async_update,
            update_interval=update_interval,
        )
        config[key] = coordinator
        await coordinator.async_refresh()
        return coordinator

    coordinator = await async_create_coordinator(
        "sensor_coordinator", "/decision/sensor_values", "sensor values"
    )
    status_coordinator = await async_create_coordinator(
        "status_coordinator", "/decision/status", "status"
    )
    boost_coordinator = await async_create_coordinator(
        "boost_coordinator", "/decision", "boost"
    )
    filter_coordinator = await async_create_coordinator(
        "filter_coordinator", "/filter/current_lifetime", "filter lifetime"
    )

    value_entities = [
        FluxGoSensor(coordinator, entry, "relative_humidity", "Humidity (relative) indoor", "mdi:water-percent", "%"),
        FluxGoSensor(coordinator, entry, "absolute_humidity", "Humidity (absolute) indoor", "mdi:water-percent", "g/kg"),
        FluxGoSensor(coordinator, entry, "supply_fan_flow_rate", "Flow rate supply", "mdi:fan", "m³/h"),
        FluxGoSensor(coordinator, entry, "exhaust_fan_flow_rate", "Flow rate exhaust", "mdi:fan", "m³/h"),
        FluxGoSensor(coordinator, entry, "supply_fan_rpm", "RPM supply fan", "mdi:fan", "rpm"),
        FluxGoSensor(coordinator, entry, "exhaust_fan_rpm", "RPM exhaust fan", "mdi:fan", "rpm"),
        FluxGoSensor(coordinator, entry, "exhaust_fan_power", "Power of exhaust fan", "mdi:flash", "W", SensorDeviceClass.POWER),
        FluxGoSensor(coordinator, entry, "supply_fan_power", "Power of supply fan", "mdi:flash", "W", SensorDeviceClass.POWER),
        FluxGoSensor(coordinator, entry, "indoor_temperature", "Extract air temperature (ETA)", "mdi:thermometer", "°C", SensorDeviceClass.TEMPERATURE),
        FluxGoSensor(coordinator, entry, "outdoor_temperature", "Outdoor air temperature (ODA)", "mdi:thermometer", "°C", SensorDeviceClass.TEMPERATURE),
        FluxGoSensor(coordinator, entry, "exhaust_temperature", "Exhaust air temperature (EHA)", "mdi:thermometer", "°C", SensorDeviceClass.TEMPERATURE),
        FluxGoSensor(coordinator, entry, "supply_temperature", "Supply air temperature (SUP)", "mdi:thermometer", "°C", SensorDeviceClass.TEMPERATURE),
        
    ]
    status_entities = [
        FluxGoBoostSensor(boost_coordinator, entry),
        FluxGoFilterLifetimeSensor(filter_coordinator, entry),
    ]
    async_add_entities(value_entities)
    async_add_entities([
        FluxGoBreezeSensor(status_coordinator, entry),
        FluxGoBypassSensor(status_coordinator, entry),
        FluxGoFrostProtectionSensor(status_coordinator, entry),
    ])
    async_add_entities(status_entities)


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    """Describe the single ventilation unit belonging to this config entry."""
    host = entry.data["host"]
    return DeviceInfo(
        # Use the config entry identity; the IP address and API key can change.
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"Flux Go ({host})",
        manufacturer="Renson",
        model="Flux Go",
        configuration_url=f"http://{host}",
    )


class FluxGoBaseSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry: ConfigEntry, key, name, icon):
        super().__init__(coordinator)
        host = entry.data["host"]
        self._attr_device_info = _device_info(entry)
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"renson_flux_{host}_{key}"


class FluxGoSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry: ConfigEntry, field, name, icon, unit=None, device_class=None):
        super().__init__(coordinator)
        host = entry.data["host"]
        self._attr_device_info = _device_info(entry)
        # Preserve unique IDs for existing Home Assistant entity registry entries.
        key = {"indoor_co2": "co2", "indoor_voc": "voc", "relative_humidity": "humidity"}.get(field, field)
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"renson_flux_{host}_{key}"
        self.field = field
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        if field not in ("indoor_co2", "indoor_voc", "relative_humidity"):
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        value = self.coordinator.data.get(self.field) if self.coordinator.data else None
        if value is not None and self.field in WHOLE_NUMBER_FIELDS:
            return round(value)
        return value


class FluxGoBoostSensor(FluxGoBaseSensor):
    def __init__(self, coordinator, entry: ConfigEntry):
        super().__init__(coordinator, entry, "mode", "Boost Status", "mdi:fan")

    def _boost_values(self):
        data = self.coordinator.data or {}
        room = data.get("room", {}).get("0", {})
        extract = room.get("extract", {}).get("boost", {})
        supply = room.get("supply", {}).get("boost", {})
        return extract, supply

    @property
    def native_value(self):
        if self.coordinator.data is None:
            return None
        return "Boost" if any(boost.get("enable") for boost in self._boost_values()) else "No boost"

    @property
    def extra_state_attributes(self):
        extract, supply = self._boost_values()
        if extract.get("enable") or supply.get("enable"):
            return {
                "extract_level": extract.get("level") if extract.get("enable") else None,
                "supply_level": supply.get("level") if supply.get("enable") else None,
                "extract_remaining_seconds": extract.get("remaining"),
                "supply_remaining_seconds": supply.get("remaining"),
            }
        return {}


class FluxGoStatusSensor(CoordinatorEntity, SensorEntity):
    """Read a status field from the shared decision status response."""

    def __init__(self, coordinator, entry: ConfigEntry, field, name, icon):
        super().__init__(coordinator)
        host = entry.data["host"]
        self._attr_device_info = _device_info(entry)
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"renson_flux_{host}_{field}"
        self.field = field

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return (data.get(self.field) or "unknown").title()


class FluxGoBreezeSensor(FluxGoStatusSensor):
    def __init__(self, coordinator, entry: ConfigEntry):
        super().__init__(coordinator, entry, "breeze", "Breeze Status", "mdi:weather-windy")


class FluxGoBypassSensor(FluxGoStatusSensor):
    def __init__(self, coordinator, entry: ConfigEntry):
        super().__init__(coordinator, entry, "bypass", "Bypass Status", "mdi:valve")


class FluxGoFrostProtectionSensor(FluxGoStatusSensor):
    def __init__(self, coordinator, entry: ConfigEntry):
        super().__init__(coordinator, entry, "frost_protection", "Frost Protection Status", "mdi:snowflake")


class FluxGoFilterLifetimeSensor(FluxGoBaseSensor):
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, entry: ConfigEntry):
        super().__init__(
            coordinator, entry, "filter_current_lifetime", "Filter change in (days)", "mdi:air-filter"
        )

    @property
    def native_value(self):
        hours = self.coordinator.data
        return hours // 24 if hours is not None else None
