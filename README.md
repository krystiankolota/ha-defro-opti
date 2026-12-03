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
as sensors. Most writable menu items are surfaced only when the API reports
`access: true`; switch, number, select, and command writes use the selected
module's menu endpoint. HTTP 401/403 responses are surfaced through Home
Assistant's authentication or service-error handling, including 403 responses
where the token lacks permission.

The two fan gear tiles are exposed as unitless integer sensors (0–3). The
`Zmiana biegu` select controls the fan gear; its displayed current option is
read from the supply-fan gear tile. This specific control is available even
when eModul reports `access: false`. Selecting a gear first writes the
override duration, then changes the gear. **Gear override remaining** reports
the countdown in minutes when that widget is present.

### Weekly schedule controls

Supported eModul weekly schedule days have native **Time** and **Number**
entities, enabled by default. Names include the day and period, plus the
translated column name (such as gear or temperature) where available. A day
with five periods has four time controls and five gear number controls. The
schedule temperature column is not writable on this unit; it is shown only in
the day sensor attributes.

Each time control moves the end of one period and the start of the next
together. Use quarter-hour times without seconds, strictly between the
neighboring boundaries. The day starts at `00:00` and ends at `23:59` as
represented by eModul. Gear numbers must match their column's limits and step.
Pass numeric values, not booleans, to `number.set_value`: Home Assistant
converts service inputs to numbers before this integration sees them.
Only accessible, contiguous full days in the supported eModul format can
be edited. These controls don't add or remove periods. If access or the
period count changes in eModul, reload the integration to discover any
new controls.

Every edit reads the latest schedule and writes the **entire selected day**
back to eModul. It changes only the chosen boundary or number and preserves
other values from that read. Writes from this integration are serialized,
but another Home Assistant instance, the eModul app, or another client can
still change the schedule between the read and write. Avoid simultaneous
edits from other clients.

### Fixed Boost

The **Fixed Boost** button is available when the accessible override-duration
number accepts `15` minutes and the `Zmiana biegu` select offers `Bieg 3`. It
writes number value `15`, waits five seconds, refreshes/rechecks access, then
writes the `Bieg 3` option. If the second write fails, the first write has
already taken effect; there is no rollback.

The separate Tech integration may remain installed for MS access or existing
automations. This integration does not depend on Tech entities or alter them.
