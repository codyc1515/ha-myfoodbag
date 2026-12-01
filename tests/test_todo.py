"""Verify real Home Assistant to-do objects and persisted local changes."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components.todo import TodoItemStatus
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import UpdateFailed

from mfb.api import ApiError, AuthError
from mfb.promotions import Promotion
from mfb.todo import PromotionsCoordinator, PromotionsTodo, async_setup_entry


@pytest.mark.asyncio
async def test_check_off_edit_delete_persist_and_do_not_call_account(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    coordinator = PromotionsCoordinator(hass, None, Mock())
    coordinator.async_set_updated_data([Promotion('one', 'Offer', 'Steps'), Promotion('two', 'Promo', 'Details')])
    entry = SimpleNamespace(entry_id='test')
    store = Store(hass, 1, 'test.promotions')
    entity = PromotionsTodo(coordinator, entry, store, {})
    entity.async_write_ha_state = Mock()
    try:
        await entity.async_update_todo_item(replace(entity.todo_items[0], status=TodoItemStatus.COMPLETED))
        await entity.async_delete_todo_items(['two'])
        reloaded = PromotionsTodo(coordinator, entry, store, await store.async_load())
        reloaded.async_write_ha_state = Mock()
        assert len(reloaded.todo_items) == 1
        assert reloaded.todo_items[0].status == TodoItemStatus.COMPLETED
        coordinator.async_set_updated_data([Promotion('one', 'Offer', 'Updated steps'), Promotion('two', 'Promo', 'Details')])
        assert reloaded.todo_items[0].description == 'Updated steps'
        await reloaded.async_update_todo_item(replace(reloaded.todo_items[0], summary='My note',
                                                     description='My steps', status=TodoItemStatus.NEEDS_ACTION))
        assert reloaded.todo_items[0].summary == 'My note'
        assert reloaded.todo_items[0].status == TodoItemStatus.NEEDS_ACTION
        saved = await store.async_load()
        assert saved['one']['description'] == 'My steps'
        coordinator.client.get.assert_not_called()
        coordinator.client.get_messages.assert_not_called()
        coordinator.async_set_updated_data([])
        assert reloaded.todo_items == []
    finally:
        await coordinator.async_shutdown()
        await hass.async_stop()


@pytest.mark.asyncio
async def test_unknown_until_first_refresh_and_failed_write_does_not_change_list(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    coordinator = PromotionsCoordinator(hass, None, Mock())
    store = SimpleNamespace(async_save=AsyncMock(side_effect=OSError('Disk full')))
    entity = PromotionsTodo(coordinator, SimpleNamespace(entry_id='test'), store, {})
    try:
        assert entity.todo_items is None
        coordinator.async_set_updated_data([Promotion('one', 'Offer', 'Steps')])
        with pytest.raises(OSError):
            await entity.async_delete_todo_items(['one'])
        assert len(entity.todo_items) == 1
    finally:
        await coordinator.async_shutdown()
        await hass.async_stop()


@pytest.mark.asyncio
@pytest.mark.parametrize('response', [None, {}, {'cancelSubscription': [], 'deliveryActions': None}])
async def test_invalid_messages_do_not_become_an_empty_success(tmp_path, response):
    hass = HomeAssistant(str(tmp_path))
    client = SimpleNamespace(get=AsyncMock(return_value=[]), get_messages=AsyncMock(return_value=response))
    coordinator = PromotionsCoordinator(hass, None, client)
    try:
        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()
    finally:
        await coordinator.async_shutdown()
        await hass.async_stop()


@pytest.mark.asyncio
@pytest.mark.parametrize('error,expected', [(ApiError('Unavailable'), UpdateFailed),
                                           (AuthError('Expired'), ConfigEntryAuthFailed)])
async def test_offer_errors_are_reported(tmp_path, error, expected):
    hass = HomeAssistant(str(tmp_path))
    client = SimpleNamespace(get=AsyncMock(return_value=[]), get_messages=AsyncMock(side_effect=error))
    coordinator = PromotionsCoordinator(hass, None, client)
    try:
        with pytest.raises(expected):
            await coordinator._async_update_data()
    finally:
        await coordinator.async_shutdown()
        await hass.async_stop()


@pytest.mark.asyncio
async def test_setup_defers_account_requests_until_started(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    client = SimpleNamespace(get=AsyncMock(), get_messages=AsyncMock())
    entry = SimpleNamespace(entry_id='test', runtime_data=SimpleNamespace(client=client),
                            async_on_unload=Mock(), async_create_background_task=Mock())
    added = Mock()
    with patch('mfb.todo.async_at_started', return_value=Mock()) as at_started:
        await async_setup_entry(hass, entry, added)
    entity = added.call_args.args[0][0]
    try:
        assert isinstance(entity, PromotionsTodo)
        client.get.assert_not_awaited()
        client.get_messages.assert_not_awaited()
        at_started.assert_called_once()
    finally:
        await entity.coordinator.async_shutdown()
        await hass.async_stop()
