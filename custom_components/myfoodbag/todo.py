"""Account promotions with locally stored check-offs and dismissals."""
import asyncio
from datetime import timedelta
import logging

import aiohttp
from homeassistant.components.todo import (
    TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature,
)
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator, UpdateFailed

from .api import ApiError, AuthError
from .const import DOMAIN
from .promotions import build_promotions

_LOGGER = logging.getLogger(__name__)


class PromotionsCoordinator(DataUpdateCoordinator):
    """Keep optional offer requests independent of delivery availability."""

    def __init__(self, hass, entry, client):
        super().__init__(hass, _LOGGER, name="My Food Bag promotions", config_entry=entry,
                         update_interval=timedelta(minutes=30))
        self.client = client

    async def _async_update_data(self):
        try:
            subscriptions = await self.client.get("/subscriptions/orders")
            if not isinstance(subscriptions, list):
                raise ApiError("Unexpected subscriptions response")
            messages = await self.client.get_messages(subscriptions)
            if not isinstance(messages, dict) or not all(
                isinstance(messages.get(key), list) for key in ("cancelSubscription", "deliveryActions")
            ):
                raise ApiError("Unexpected account messages response")
            return build_promotions(subscriptions, messages)
        except AuthError as err:
            raise ConfigEntryAuthFailed("My Food Bag login must be renewed") from err
        except (ApiError, aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError, AttributeError) as err:
            raise UpdateFailed("Unable to retrieve My Food Bag promotions") from err


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = PromotionsCoordinator(hass, entry, entry.runtime_data.client)
    store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.promotions")
    saved = await store.async_load() or {}
    async_add_entities([PromotionsTodo(coordinator, entry, store, saved)])

    @callback
    def refresh_after_start(hass):
        entry.async_create_background_task(
            hass, coordinator.async_refresh(), "My Food Bag promotions initial refresh")

    entry.async_on_unload(async_at_started(hass, refresh_after_start))


class PromotionsTodo(CoordinatorEntity, TodoListEntity):
    """Generated reminders; editing an item never changes the account."""

    _attr_has_entity_name = True
    _attr_name = "My Food Bag promotions"
    _attr_supported_features = (
        TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(self, coordinator, entry, store, saved):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_promotions"
        self._store = store
        self._saved = saved
        self._lock = asyncio.Lock()

    @property
    def todo_items(self):
        if self.coordinator.data is None:
            return None
        items = []
        for promotion in self.coordinator.data:
            local = self._saved.get(promotion.uid, {})
            if local.get("deleted"):
                continue
            items.append(TodoItem(
                uid=promotion.uid,
                summary=local.get("summary", promotion.summary),
                description=local.get("description", promotion.description),
                status=TodoItemStatus(local.get("status", TodoItemStatus.NEEDS_ACTION)),
            ))
        return items

    async def async_update_todo_item(self, item):
        async with self._lock:
            promotion = next((p for p in self.coordinator.data or [] if p.uid == item.uid), None)
            if promotion is None or self._saved.get(item.uid, {}).get("deleted"):
                raise HomeAssistantError("Promotion item no longer exists")
            local = {"status": item.status or TodoItemStatus.NEEDS_ACTION}
            for field in ("summary", "description"):
                value = getattr(item, field)
                if value != getattr(promotion, field):
                    local[field] = value
            saved = {**self._saved, item.uid: local}
            await self._store.async_save(saved)
            self._saved = saved
        self.async_write_ha_state()

    async def async_delete_todo_items(self, uids):
        async with self._lock:
            saved = {**self._saved, **{uid: {"deleted": True} for uid in uids}}
            await self._store.async_save(saved)
            self._saved = saved
        self.async_write_ha_state()
