"""My Food Bag custom integration."""
from homeassistant.const import Platform
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.start import async_at_started
from .const import DOMAIN
from .api import Client
from .coordinator import Coordinator

PLATFORMS = [Platform.CALENDAR, Platform.SENSOR, Platform.BINARY_SENSOR, Platform.TODO]


async def async_setup_entry(hass, entry):
    client = Client(async_get_clientsession(hass), entry.data["email"], entry.data["password"])
    coordinator = Coordinator(hass, entry, client)
    entry.runtime_data = coordinator
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.platform == DOMAIN and (
            (entity.domain == "sensor" and entity.unique_id.endswith(("_status", "_discount")))
            or (entity.domain == "binary_sensor" and entity.unique_id.endswith("_paid"))
        ):
            registry.async_remove(entity.entity_id)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def refresh_after_start(hass):
        entry.async_create_background_task(
            hass, coordinator.async_refresh(), "My Food Bag initial refresh"
        )

    entry.async_on_unload(async_at_started(hass, refresh_after_start))
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass, entry):
    """Remove local promotion check-offs when the account is removed."""
    from homeassistant.helpers.storage import Store

    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.promotions").async_remove()
