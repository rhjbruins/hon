import logging
from importlib.metadata import version
from pathlib import Path
from typing import Any

import awscrt
from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_EMAIL,
    CONF_PASSWORD,
    EVENT_HOMEASSISTANT_STOP,
    MAJOR_VERSION,
    MINOR_VERSION,
    __version__ as HA_VERSION,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers import (
    aiohttp_client,
    config_validation as cv,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from . import dashboard_card
from .const import (
    CONF_INTEGRATION,
    CONF_REFRESH_TOKEN,
    DOMAIN,
    INTEGRATION,
    MOBILE_ID,
    PLATFORMS,
)

_LOGGER = logging.getLogger(__name__)

# A failed pyhon import is raised from async_setup_entry, so that the awscrt
# version check runs first: with the old awscrt still loaded, importing the
# new awscrt.mqtt5 fails already here.
_pyhon_import_error: ImportError | None = None
try:
    from pyhon import Hon
    from pyhon.exceptions import HonAuthenticationError, HonConnectionError

    from . import pyhon_fixes, wine_cellar
    from .export import HonDataArchiveView

    pyhon_fixes.apply()
except ImportError as err:
    _pyhon_import_error = err

# pyhon logs every record twice; the HA log gets only the anonymized pyhon_ha copy.
# The NullHandler stops Python's last-resort handler printing raw records to stderr.
logging.getLogger("pyhon").addHandler(logging.NullHandler())
logging.getLogger("pyhon").propagate = False
logging.getLogger("pyhon_ha").propagate = True

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)  # pylint: disable=invalid-name

# Home Assistant 2026.11 renamed the climate temperature properties to
# native_*, and older versions don't know the new names
MIN_HA_VERSION = (2026, 11)
UNSUPPORTED_HA_ISSUE = "unsupported_home_assistant"
ISSUE_RESTART_REQUIRED = "restart_required"

# 0.19.2.1 and 0.19.2.2 read the probe battery and signal from the probe in
# use, which reports 0 and -128 while the probe sits in its holder
RENAMED_PROBE_KEYS = {
    "chargeEmployedProbe1": "chargeAvailableProbe1",
    "signalEmployedProbe1": "signalAvailableProbe1",
}
# Entities this fork no longer provides, as (platform, unique ID suffix)
REMOVED_ENTITIES = (
    # 0.19.2.3 only: stays 0 when the probe reaches its target
    ("binary_sensor", "tempStatusEmployedProbe1"),
    # Test versions of 0.22.0.1 only: part of the program duration now
    ("number", "settings.prTime"),
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    # Serves the zip of the "Create Data Archive" button
    if _pyhon_import_error is None:
        hass.http.register_view(HonDataArchiveView)
    await dashboard_card.async_register_path(hass)
    return True


async def check_awscrt_version(hass: HomeAssistant) -> None:
    # HA upgrades awscrt when installing pyhon after another integration
    # (e.g. cloud via botocore) has already loaded the old binary
    loaded = awscrt.__version__
    installed = await hass.async_add_executor_job(version, "awscrt")
    if loaded == installed:
        ir.async_delete_issue(hass, DOMAIN, ISSUE_RESTART_REQUIRED)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_RESTART_REQUIRED,
        is_fixable=True,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_RESTART_REQUIRED,
        translation_placeholders={"loaded": loaded, "installed": installed},
    )
    raise ConfigEntryError(
        f"awscrt {installed} was installed while {loaded} was already loaded, "
        "restart Home Assistant"
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    check_ha_version(hass)
    await check_awscrt_version(hass)
    if _pyhon_import_error is not None:
        raise _pyhon_import_error
    # A dedicated session keeps the hOn login cookies out of the shared one.
    # Home Assistant detaches it when the entry is unloaded.
    session = aiohttp_client.async_create_clientsession(hass)
    if (config_dir := hass.config.config_dir) is None:
        raise ValueError("Missing Config Dir")
    try:
        hon = await Hon(
            email=entry.data[CONF_EMAIL],
            password=entry.data[CONF_PASSWORD],
            mobile_id=MOBILE_ID,
            session=session,
            test_data_path=Path(config_dir),
            refresh_token=entry.data.get(CONF_REFRESH_TOKEN, ""),
        ).create()
    except HonConnectionError as error:
        # A subclass of HonAuthenticationError; its message never has the login URL
        raise ConfigEntryNotReady(f"Cannot connect to hOn ({error})") from None
    except HonAuthenticationError as error:
        raise ConfigEntryAuthFailed("hOn rejected the login") from error
    except (ClientError, TimeoutError) as error:
        # Some aiohttp errors include the login URL, which carries the
        # credentials, so only the error type is reported
        raise ConfigEntryNotReady(
            f"Cannot connect to hOn ({type(error).__name__})"
        ) from None

    # Save the new refresh token; entries created before the marker get it here
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_REFRESH_TOKEN: hon.api.auth.refresh_token,
            CONF_INTEGRATION: INTEGRATION,
        },
    )

    coordinator: DataUpdateCoordinator[dict[str, Any]] = DataUpdateCoordinator(
        hass, _LOGGER, config_entry=entry, name=DOMAIN
    )

    hon.subscribe_updates(coordinator.async_set_updated_data)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.unique_id] = {"hon": hon, "coordinator": coordinator}

    async def async_stop(_: Event) -> None:
        await hon.close()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, async_stop)
    )

    await async_migrate_entities(hass, entry)
    wine_cellar.async_prepare_devices(hass, entry, hon.appliances)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if any(device.appliance_type == "HW" for device in hon.appliances):
        await dashboard_card.async_add_card(hass)

    return True


def check_ha_version(hass: HomeAssistant) -> None:
    """Stop with a Repairs issue on Home Assistant older than MIN_HA_VERSION."""
    if (MAJOR_VERSION, MINOR_VERSION) >= MIN_HA_VERSION:
        ir.async_delete_issue(hass, DOMAIN, UNSUPPORTED_HA_ISSUE)
        return
    required = f"{MIN_HA_VERSION[0]}.{MIN_HA_VERSION[1]}.0"
    ir.async_create_issue(
        hass,
        DOMAIN,
        UNSUPPORTED_HA_ISSUE,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=UNSUPPORTED_HA_ISSUE,
        translation_placeholders={"required": required, "installed": HA_VERSION},
    )
    raise ConfigEntryError(
        f"hOn needs Home Assistant {required} or newer, this is {HA_VERSION}"
    )


async def async_migrate_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove dropped entities and give renamed ones their new unique ID."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if any(
            entity.domain == platform and entity.unique_id.endswith(suffix)
            for platform, suffix in REMOVED_ENTITIES
        ):
            registry.async_remove(entity.entity_id)

    @callback
    def migrate(entity: er.RegistryEntry) -> dict[str, Any] | None:
        for old, new in RENAMED_PROBE_KEYS.items():
            if not entity.unique_id.endswith(old):
                continue
            unique_id = entity.unique_id.removesuffix(old) + new
            # Left alone if the new ID is taken, e.g. after a downgrade
            if registry.async_get_entity_id(entity.domain, DOMAIN, unique_id) is None:
                return {"new_unique_id": unique_id}
        return None

    await er.async_migrate_entries(hass, entry.entry_id, migrate)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hon: Hon = hass.data[DOMAIN][entry.unique_id]["hon"]

    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_REFRESH_TOKEN: hon.api.auth.refresh_token}
    )
    unload = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload:
        # Stops MQTT and the maintenance refresh; a reload would leave them running
        await hass.data[DOMAIN].pop(entry.unique_id)["hon"].close()
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN, None)
    return unload
