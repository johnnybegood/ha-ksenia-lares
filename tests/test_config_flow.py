"""Exercise the real HA flow manager, not isolated flow methods."""
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.ksenia_lares.const import DOMAIN


async def test_options_open_without_exposing_pin(hass, entry, panel):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "init"
    defaults = result["data_schema"]({})
    assert defaults["scenario_away"] == "Away"
    assert defaults["partition_away"] == ["Test partition"]
    assert "pin" not in defaults
    assert entry.options["pin"] == "739182"


async def test_options_save(hass, entry, panel):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    submitted = dict(entry.options, scenario_away="Home")
    result = await hass.config_entries.options.async_configure(result["flow_id"], submitted)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options == submitted


async def test_user_setup(hass, panel):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] == FlowResultType.FORM
    data = {"host": "panel.invalid", "port": 4202, "username": "test", "password": "test"}
    with patch("custom_components.ksenia_lares.async_setup_entry", new=AsyncMock(return_value=True)):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
        await hass.async_block_till_done()
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"] == {**data, "ssl": False}
    assert result["result"].unique_id == "test-panel"


@pytest.mark.parametrize(("response", "error"), [(None, "invalid_auth"), (RuntimeError("synthetic failure"), "unknown")])
async def test_user_failure(hass, panel, response, error):
    if isinstance(response, Exception):
        panel.info.side_effect = response
    else:
        panel.info.return_value = response
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "panel.invalid", "port": 4202, "username": "test", "password": "test"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"base": error}


@pytest.mark.parametrize(("host", "port", "ssl"), [
    ("192.0.2.10", 4202, False),
    ("panel", 8080, False),
    ("lares.example.com", 443, True),
    ("lares.example.com", 8443, True),
    ("lares.example.com", 4202, True),
    ("panel.local.", 4202, False),
    ("2001:db8::1", 8443, True),
])
async def test_connection_settings_saved(hass, panel, host, port, ssl):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    data = {"host": host, "port": port, "ssl": ssl, "username": "test", "password": "test"}
    with patch("custom_components.ksenia_lares.async_setup_entry", new=AsyncMock(return_value=True)):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
        await hass.async_block_till_done()
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"] == data


async def test_connection_form_defaults(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    data = result["data_schema"]({"host": "panel", "username": "test", "password": "test"})
    assert data["ssl"] is False
    assert data["port"] == 4202


@pytest.mark.parametrize("host", [
    "https://panel.local", "http://192.0.2.10", "panel.local:443",
    "192.0.2.10:4202", "panel.local/path", "panel.local/", "user:pass@panel.local",
    "panel.local?query", "panel.local#fragment", "panel.local\\path", "",
    " panel.local", "panel.local ", "panel local", "panel.local\n",
    "[2001:db8::1]:443", "[2001:db8::1]", "panel..local", "-panel.local",
    "panel-.local", "%70anel.local", ".", "a" * 64 + ".local", "\ud800",
])
async def test_invalid_host_rejected_before_connection(hass, panel, host):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"host": host, "port": 443, "ssl": True, "username": "test", "password": "test"},
    )
    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {"host": "invalid_host"}
    panel.info.assert_not_awaited()

    # The user can correct the field and finish setup in the same flow.
    with patch("custom_components.ksenia_lares.async_setup_entry", new=AsyncMock(return_value=True)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"host": "panel.local", "port": 443, "ssl": True, "username": "test", "password": "test"},
        )
        await hass.async_block_till_done()
    assert result["type"] == FlowResultType.CREATE_ENTRY
