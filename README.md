# Defro Opti 400V

## Installation via HACS

In Home Assistant, open **HACS → Integrations → ⋮ → Custom repositories**.
Add `https://github.com/krystiankolota/ha-defro-opti` and select **Integration**
as the category. Find **Defro Opti** in the HACS Market, select **Download**,
restart Home Assistant, then go to **Settings → Devices & services → Add
integration** and add **Defro Opti**.

## Manual installation

This custom integration connects directly to the eModul cloud API; the old
Tech-entity wrapper is no longer used. Copy `custom_components/defro_opti` into
Home Assistant's `config/custom_components/` directory, restart Home Assistant,
then add **Defro Opti** from Settings → Devices & services → Add integration.

Enter the eModul **user ID** and **API token** (`EMODUL_USER_ID` and
`EMODUL_API_TOKEN` in account/API documentation), then select the module when
more than one is available. The optional service PIN enables the MS menu.
The token is stored in the Home Assistant config entry and is never logged.

The integration polls eModul every 60 seconds. Visible temperature and widget
tiles, the MI filter table, MU schedules, and recent alarm history are exposed
as sensors. Writable menu items are surfaced only when the API reports
`access: true`; switch, number, select, and command writes use the selected
module's menu endpoint. HTTP 401/403 responses are surfaced through Home
Assistant's authentication or service-error handling, including 403 responses
where the token lacks permission.

The **Fixed Boost** button is available only when both `Zmiana biegu` controls
are accessible and the select offers `Bieg 3`. It writes number value `15`,
waits five seconds, refreshes/rechecks access, then writes the `Bieg 3` option.
If the second write fails, the first write has already taken effect; there is
no rollback.

The separate Tech integration may remain installed for MS access or existing
automations. This integration does not depend on Tech entities or alter them.
