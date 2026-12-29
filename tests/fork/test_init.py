"""Tests for setting up and unloading the hOn integration."""

# pylint: disable=protected-access

import importlib
import json
import logging
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pyhon.exceptions import HonAuthenticationError, HonConnectionError
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hon import UNSUPPORTED_HA_ISSUE
from custom_components.hon.const import DOMAIN

from .conftest import PASSWORD, FakeHon, login_url_error

EN_JSON = Path(__file__).parents[2] / "custom_components/hon/translations/en.json"


async def test_older_home_assistant_is_refused_with_a_repair_issue(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    config_entry.add_to_hass(hass)
    with (
        patch("custom_components.hon.MINOR_VERSION", 10),
        patch("custom_components.hon.HA_VERSION", "2026.10.4"),
    ):
        assert not await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    assert fake_hon.notify is None  # stopped before logging in to hOn
    issue = ir.async_get(hass).async_get_issue(DOMAIN, UNSUPPORTED_HA_ISSUE)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.ERROR
    assert issue.translation_placeholders == {
        "required": "2026.11.0",
        "installed": "2026.10.4",
    }
    text = json.loads(EN_JSON.read_text(encoding="utf-8"))["issues"][
        UNSUPPORTED_HA_ISSUE
    ]
    for placeholder in ("{required}", "{installed}"):
        assert placeholder in text["description"]


async def test_supported_home_assistant_clears_the_repair_issue(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        UNSUPPORTED_HA_ISSUE,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=UNSUPPORTED_HA_ISSUE,
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    assert ir.async_get(hass).async_get_issue(DOMAIN, UNSUPPORTED_HA_ISSUE) is None


async def test_unload_stops_the_mqtt_connection(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert config_entry.data["refresh_token"] == "refresh-token"

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert DOMAIN not in hass.data
    fake_hon.close.assert_awaited_once()


async def test_rejected_login_starts_reauth(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    fake_hon.create_error = HonAuthenticationError("Can't login")
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_unreachable_hon_retries_without_reauth(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_hon: FakeHon
) -> None:
    # pyhon makes this a subclass of HonAuthenticationError
    fake_hon.create_error = HonConnectionError("hOn answered 503")
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.reason == "Cannot connect to hOn (hOn answered 503)"
    assert not hass.config_entries.flow.async_progress()
    await hass.config_entries.async_unload(config_entry.entry_id)


async def test_connection_error_retries_without_logging_password(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_hon: FakeHon,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    fake_hon.create_error = login_url_error()
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert "ContentTypeError" in caplog.text
    assert PASSWORD not in caplog.text
    await hass.config_entries.async_unload(config_entry.entry_id)


def test_failed_pyhon_import_still_imports_the_integration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The fork's own modules (export, pyhon_fixes) import pyhon as well; none of
    # them may load outside the guard, or the restart repair never shows (#130)
    package = sys.modules["custom_components"]
    monkeypatch.setattr(package, "hon", sys.modules["custom_components.hon"])
    # Cached submodules import without their parent, so block them all
    for name in [name for name in sys.modules if name.split(".")[0] == "pyhon"]:
        monkeypatch.setitem(sys.modules, name, None)
    for name in [
        name for name in sys.modules if name.startswith("custom_components.hon")
    ]:
        monkeypatch.delitem(sys.modules, name)
    module = importlib.import_module("custom_components.hon")
    assert isinstance(module._pyhon_import_error, ImportError)
