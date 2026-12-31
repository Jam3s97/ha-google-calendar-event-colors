# Plan: Google Calendar per-event colour split for Home Assistant

A custom `google` integration (HACS, overriding core) that turns Google Calendar event colours into separate calendar entities, so existing dashboard cards can colour events per family member.

Status, 2026-10-18: repo setup (section 0), the read spike and the write spike are done. The split **reads** Google's event labels, with `colorId` as a fallback, and **writes** `eventLabelId`. Writing a label needs the query parameter `eventLabelVersion=1`. The first write spike left it out and wrongly concluded that labels are read-only (section 5).

## 0. Repo setup: done

- Base: core `google` integration at HA **2026.12.0** since 2026-12-06 (unmodified copy: commit `66473a8`). Before that, 2026.11.0 (commit `2555cde`) and 2026.10.1 (commit `6ce6cd2`).
- Overriding the `google` domain works. Hassfest passes with the expected "domain collides" warning, and all 145 core tests pass as a custom component. **Decision: override, not a companion integration.**
- Every difference from core is tracked in [DIFFERENCES_FROM_CORE.md](DIFFERENCES_FROM_CORE.md).
- The dev HA runs in the devcontainer and is logged in to the real Google account. Its credentials and data live in `config/`, which git ignores.

## 1. Background and why the split is needed

**Example setup** (the motivating use case; the integration isn't specific to it)
- One shared Google Calendar (HA entity `calendar.family`) that two adults both add events to.
- The event colour shows who an event belongs to: for example Parent1, Parent2, Child1, Child2, Child3, plus "Family" for events involving several people.
- Dashboard card: `custom:daylight-calendar-card` (HACS). The same card also shows other calendars (for example a school calendar), which are out of scope and must not change.

**The problem**
1. Core's integration doesn't expose per-event colour. Entity events only carry summary, start, end, description and location.
2. Dashboard cards get their data from HA's calendar events API, which returns a fixed set of fields, so a per-event colour can't reach the card.
3. Earlier upstream work doesn't solve this. PR #156585 (closed) exposed the colour of the *current* event only. #161295 (merged) added calendar-level colour, which is a different feature.
4. Cards (Daylight, atomic-calendar-revue and the built-in card) already support a colour per **entity**.

**Why a split rather than the alternatives**
- *A separate Google calendar per person*: rejected. Events for several people would need duplicating, and every new event becomes a "which calendar?" decision.
- *A custom card that reads the colour*: the colour can't reach the frontend through the standard events API.
- *Split by colour in the integration* (chosen): keeps the single Google calendar and the current workflow (just pick a colour). Every existing card colours the entities natively.

## 2. Target behaviour

**Decision (2026-10-18): Google Calendar is the single source of truth for labels. HA has no mapping step.**

- The user names colours in Google Calendar (labels such as "Child1", "Medical", "Everyone"). The integration creates **one virtual calendar entity per label automatically**, named after the label.
  - Named label → entity named after the label: `calendar.family_child1`, `calendar.family_medical`.
  - Unnamed label that is in use → entity named after the colour (`calendar.family_radicchio`). The integration suggests naming it (section 6).
  - Events with no colour **inherit the calendar's default colour**. They go to the entity for that colour's label, named or not; for example, if the calendar is Grape and Grape is named "Everyone", they go to `calendar.family_everyone` (or `calendar.family_grape` if unnamed), together with events explicitly set to Grape. That matches how they look in Google.
  - If the calendar uses a custom colour, events with no colour go to **"Other"**: `calendar.family_other`. Other also catches unknown labels and colours, and is only created when something can land there (decision 2026-10-25; it used to be created for every split calendar, which gave named-default calendars a second, empty entity for the default colour).
  - Users who are happy with colour names can tick **Don't remind me to name colours** (options, or from the Repairs issue) to stop the reminders (section 6).
- Every event appears on exactly one virtual entity, so no event is ever dropped.
- Each virtual entity's colour (shown by cards that support entity colours) is its label's colour.
- The real `calendar.family` entity stays as it is, unfiltered.
- Creating an event on a virtual entity writes it to the real Google calendar with that entity's colour (section 5).

## 3. Packaging

- `custom_components/google/` is a copy of core's integration at the tag matching the installed HA version. `hacs.json` names it "Google Calendar (event colours)".
- `manifest.json` adds `version`. Requirements use a range starting at core's version and capped below the next major (for example `gcal-sync>=9.2.2,<10`), because hassfest rejects exact pins. Details are in DIFFERENCES_FROM_CORE.md.
- Install through HACS as a custom repository, category Integration. HA logs a warning that the custom integration overrides the built-in one; this is expected.

## 4. Read path: spike done

### Findings (spike, 2026-10-17, against the real family calendar)

- **gcal_sync 9.2.0 already reads both colour fields**: `Event.color_id` (`colorId`) and `Event.event_label_id` (`eventLabelId`). Both are in its request fields, both are saved in the local sync store, and instances of a repeating event are deep copies of the parent, so they inherit its colour. **Reads need no wrapping of gcal_sync and no raw API calls.**
- Reads don't need `eventLabelVersion=1`: `events.list` returns the same `colorId` and `eventLabelId` with or without it (write spike, 2026-10-18).
- **Google has two colour systems:**
  - `colorId` 1–11: the legacy fixed palette.
  - `eventLabelId`: per-calendar labels. The family calendar has **24 labels**, one for each colour in Google Calendar's current picker. None has a name yet.
  - The **original 11 colours** have both a label and a `colorId`, and they map one to one: for example Banana = colorId 5 = Banana's label.
  - The **13 newer colours** (Radicchio, Cherry blossom, Pumpkin, Mango, Citron, Avocado, Pistachio, Eucalyptus, Cobalt, Wisteria, Amethyst, Birch, Cocoa) have a label only and **no `colorId`**.
- Family calendar data: 126 events. 87 have both a label and a `colorId`, 14 have a label only (Radicchio 8, Amethyst 3, Mango 2, Pumpkin 1), and 25 have neither.
- **Splitting on `colorId` alone would misfile the 14 newer-colour events as uncoloured.** Split on `eventLabelId` and fall back to `colorId` when there is no label.
- Label definitions (id, `backgroundColor`, optional `name`) come from `calendars.get` → `labelProperties`, which is `GoogleCalendarService.async_get_calendar()` in gcal_sync. Core doesn't call this. It costs **one extra API call at setup**, not one per refresh.
- `GET /colors` still returns the *legacy* colour codes (for example Banana `#fbd75b`, while its label is `#f6bf26`). Don't match labels to the legacy palette by colour code. Use a built-in table of label colour code → colour name for the fallback names.

### Design

- Bucket key for an event: `event_label_id`, else `color_id` mapped to its label (via the one-to-one mapping for the 11 legacy colours), else the **calendar's default colour** mapped to its label (named or not), else "Other".
- The calendar's default colour comes from `calendarList` (`colorId` 1–24 in the legacy *calendar* palette, which core already fetches). It maps to the label colours via a built-in table (reference below). For example, calendar colour 23 (`#cd74e6`) = Grape = label colour `#8e24aa`. A custom calendar colour (`backgroundColor` not in the palette) means no match, so these events go to "Other".
- The calendar colour is **set per user** in Google: each account picks its own colour for a shared calendar. The integration uses the colour of the account HA is logged in with; document this.
- Entity unique ID: `<calendar unique id>-label-<label id>` (and `-other`). It's keyed on the label ID, not the name, so renaming a label in Google updates the entity's name but keeps the entity (HA keeps its entity ID).
- Virtual entities **share the real calendar's coordinator** and filter in `_event_filter`. Core's birthdays and working-location entities are a template (`dataclasses.replace` on the entity description), but core gives each of those its own coordinator and sync. Don't copy that part; one sync per real calendar keeps API use at core levels.
- Recurring events: instances inherit the parent's label. Edited instances are stored as their own events and keep their own label.
- All-day, multi-day, declined and transparent events: keep core's `_event_filter` behaviour, then apply the colour filter.

## 5. Write path: spike done

Requirement: adding an event through a virtual entity must land on the single real Google calendar with the right colour.

### Docs

Google's [Labels guide](https://developers.google.com/workspace/calendar/api/guides/labels) and the [Events reference](https://developers.google.com/workspace/calendar/api/v3/reference/events) say `eventLabelId` is writable on `insert`, `import`, `update` and `patch`, but **only when the request has the query parameter `eventLabelVersion=1`**. With that parameter, `colorId` is ignored. Labels have been generally available since 2026-07-07 (release notes). Setting one needs writer access or above. The label definitions (`labelProperties`) can be edited with `calendars.update`, by the calendar owner only.

### Findings (spikes, 2026-10-18, on the HA_test calendar)

First spike, **without** `eventLabelVersion=1`:

| Request | Result |
|--|--|
| Create with `eventLabelId` only (Banana renamed "Parent1", and Radicchio), via gcal_sync and via the raw API | HTTP 200, event created **with no colour**. The label is ignored. |
| Create with `colorId` only (7 Peacock) | Event gets `colorId=7` **and** Google adds the matching Peacock label itself. |
| Create with both (label Parent1 + `colorId` 7) | `colorId` wins: Peacock. The label is ignored. |
| Edit an existing event with `eventLabelId` | 200, no change. |
| Edit with `colorId` 5 | `colorId=5`, and Google sets the "Parent1" (Banana) label. |

Re-run **with** `eventLabelVersion=1`:

| Request | Result |
|--|--|
| Create with label Parent1 (Banana, a legacy colour) | Label set. Google also sets the matching `colorId=5`. |
| Create with label Parent2 (Radicchio, a newer colour) | Label set, no `colorId`. |
| Create with label Parent1 + `colorId` 7 | The label wins: Banana, `colorId=5`. `colorId` is ignored. |
| Create with `colorId` 7 only | `colorId` is ignored: no colour. |
| PATCH `eventLabelId` on an existing event | Label set. |
| PATCH other fields, no `eventLabelId` (with or without the parameter) | Label kept. |
| PUT without `eventLabelId`, without the parameter | Label kept. |
| PUT without `eventLabelId`, **with** the parameter | **Label removed.** |
| PATCH `eventLabelId: ""` with the parameter | Label removed. |
| Create through gcal_sync with the `GoogleCalendarService` subclass below (Peacock, Radicchio) | Both labels set. |

- Re-checked independently on HA_test (2026-10-18): the same Radicchio-label create returned no label without the parameter and the label with `eventLabelVersion=1`. Both test events were deleted.
- **All 24 labels can be written**, including the 13 newer colours that have no `colorId`.
- Send the parameter **only when writing a label**. Without it, every request behaves as before. With it, `colorId` is ignored, and a PUT that leaves out `eventLabelId` clears the label.
- gcal_sync 9.2.0 can't send the parameter: `async_create_event` and `async_patch_event` take no query parameters. Still true in 9.2.2 (checked 2026-12-06).
- Label names belong to each calendar, and the same colour has a different label ID on each calendar. Read labels per calendar.
- Events left on the calendar's **default colour** carry no `colorId` and no label in the API. Naming the matching label in Google (for example Grape → "Everyone") does **not** tag them. The integration bridges this itself (section 2).

### Design

- **The colour is chosen by choosing the calendar, not through a colour field.** HA's create-event dialog and the generic `calendar.create_event` action have a fixed set of fields (summary, start, end, description, location, rrule), and an integration can't add to them. Instead, each colour entity appears in the dialog's calendar picker (for example "Family Child1", "Family Medical"), and picking one creates the event in Google with that colour. The Daylight card does the same through the entity its create action targets.
- Implement `CalendarEntityFeature.CREATE_EVENT` on virtual entities. Both the Daylight card's create action and `google.create_event` go through the entity. Checked on production 2026-10-18: creating from the Daylight card on a colour entity works.
- The real calendar entity (`calendar.family`) stays writable. Events created there get no colour, so they follow the calendar default and land on the default colour's entity.
- **Optional: a `label` field on `google.create_event`.** This integration owns that action's schema, so it can take an optional label name (for example `label: Medical`) that is resolved to the label's ID. Useful for automations; the card doesn't need it. Reject unknown label names with a clear error.
- When creating: set `event_label_id` on the gcal_sync `Event` to the entity's label ID. Every label entity gets `CREATE_EVENT`, including the newer colours.
- Sending the parameter: subclass `GoogleCalendarService` in `api.py` and override `async_create_event`. When `event.event_label_id` is set, post the same body with `params={"eventLabelVersion": "1"}` through the integration's own `ApiAuthImpl`; otherwise call the parent. Keep a reference to the auth object in the subclass instead of using gcal_sync's private `_auth`. `store_service.async_add_event` just calls `async_create_event`, so both the entity create and `google.create_event` pick this up. Track it in DIFFERENCES_FROM_CORE.md, and offer gcal_sync an upstream change so the override can be dropped later.
- "Other", and the entity for the label that matches the calendar's default colour, both write **no label** (and so no parameter), so the event follows the calendar's default colour, as if it had been created in Google without picking a colour.
- When the calendar's colour matches a label, an uncoloured event lands on that label's entity, not on Other, so **Other is read-only** in that case. It's writable only when the calendar has a custom colour (then uncoloured events do land on Other).
- Delete: core's delete works unchanged on colour entities, because they share the real calendar's coordinator and store. **Update: core has no update-event support**, so there is none here either. Changing an event's colour is out of scope for v1 (it would move the event to a different virtual entity); do it in Google. If update is added later, use PATCH without the parameter so the event keeps its label.
- After writing, refresh the shared coordinator so the event appears on the right entity.
- Test the write path against a **separate test calendar in the same Google account**, never the family calendar.

## 6. Config and UX

- **No label mapping in HA**, because Google Calendar owns the labels. The options flow on the existing config entry only picks **which calendar(s) to split**.
- Re-read the label definitions on startup and reload, so renames and new labels in Google show up. Add entities for new labels and remove entities for labels that no longer exist or are no longer used.
- **Suggest naming labels.** When an unnamed label is in use, show it with its colour name and raise a Repairs issue (or a note in the options flow) suggesting the user name it in Google. Document the steps in the README:
  > In Google Calendar on the web, create or edit an event, open the colour drop-down, and click the pencil icon next to a colour to give it a name (for example "Child1" or "Medical"). Then reload the integration in Home Assistant.
- Optional later: name a label from HA (for example from the Repairs issue) by writing it to Google with `calendars.update`. Google stays the single source of truth. This only works when HA is logged in as the calendar's owner. Read the calendar, change the one label, and write the whole list back, so other labels aren't overwritten.
- Each colour entity has a `color` state attribute with its Google colour (hex), so the user can copy it into cards that set colours in their own config (the Daylight card does). The README has a Daylight config example. Card-agnostic: the integration doesn't target one card.
- README: explain that in HA you choose an event's colour by choosing its calendar in the create dialog.
- Entity naming: the entity name is "<calendar name> <label name>". If a label shares the calendar's name (for example a "Family" label on a calendar called "Family"), the entity ID becomes `calendar.family_family`. That's harmless, and the user can rename the entity ID in HA. Don't special-case it.
- Keep every existing entity ID for the real calendars, so current dashboards keep working.

## 7. Testing

- Unit tests with mocked API responses covering: an event with a label and `colorId`, label only (newer colour), `colorId` only, no colour, a named label, an unnamed label in use, a renamed label (same entity), a recurring event with an edited instance, all-day and multi-day events.
- Write path: assert the request body contains the expected `eventLabelId` and the request has `eventLabelVersion=1`; for "Other", assert there is neither.
- Manual: confirm each colour shows only on the right virtual entity and in the Daylight card. Create an event from the card and confirm its colour in Google Calendar on web and phone.
- Confirm other calendars and the real `calendar.family` are unaffected.

## 8. Risks and open questions

- Overriding a core integration can break on HA upgrades. Re-base deliberately using DIFFERENCES_FROM_CORE.md.
- Minimum Home Assistant version: **2026.12.0** from v1.2.0 (set in `hacs.json`): the 2026.12.0 base's coordinator uses `DataUpdateCoordinator.data_or_none`, new in 2026.12.0. v1.1.1 (checked 2026-12-06) also works on 2026.12.0: the tests pass, and the dev HA started cleanly with the colour entities, so users can upgrade Home Assistant before this integration. On 2026.12 it runs with gcal-sync 9.2.2, which leaves out the label field of events without a label, so v1.1.1's stale-store check fully re-syncs such calendars at each restart (harmless; v1.2.0 drops the check). v1.2.0 migrates the event cache to core's store version 2; v1.1.1 can't read that, so going back needs `.storage/google.<entry id>` deleted (checked: v1.1.1 then re-syncs cleanly). Earlier, for v1.1.0: **2026.11.0**: the 2026.11.0 base uses `async_unload_platforms_or_raise` and returns `None` from setup and unload, both new in 2026.11.0. v1.0.0 (checked 2026-11-06) also starts cleanly on 2026.11.0, so users can upgrade Home Assistant before this integration. Earlier, for v1.0.0 (checked 2026-10-18): **2026.10.0**. Core's Google integration is identical in 2026.10.0 to 2026.10.2 (tests pass on all three). In 2026.9.x it differs, and our code fails to import there (`CalendarEventStatus` was added to the calendar component in 2026.10.0; core's Google code also moved to `probatio`, first shipped in 2026.9.0). Core's Google code changed in 29 of the 103 stable releases from 2025.1 to 2026.10.2, including patch releases, so check the weekly core-diff job before each upgrade.
- The create override duplicates gcal_sync's `async_create_event` (section 5). Check it when upgrading gcal_sync, and drop it if gcal_sync adds the parameter.
- Labels have been generally available only since 2026-07-07. Keep the `colorId` fallback on reads.
- An event can carry only one colour. The convention is a dedicated "Everyone" label. Optional later: a title tag (for example `[Child1]`) that also shows the event on a second label's entity.
- One extra `calendars.get` call at setup; the per-refresh API use stays at core levels.

## 9. Order of work

1. ~~Repo setup, baseline commit, dev HA running.~~ Done.
2. ~~Spike: read colour per event.~~ Done: works out of the box, and labels are the primary key (section 4).
3. ~~Name the labels on the dev family calendar.~~ Done 2026-10-18: 7 named labels.
4. ~~Spike: write colour.~~ Done: labels can be written with `eventLabelVersion=1` (section 5).
5. ~~Implement virtual entities (read only) on the shared coordinator: label fetch, automatic per-label entities, "Other", and an options flow that picks the calendar(s) to split.~~ Done (see DIFFERENCES_FROM_CORE.md). Checked live in the dev HA on 2026-10-18: Family and HA_test split, the expected entities were created, and the log was clean.
6. ~~Add CREATE_EVENT (with the `GoogleCalendarService` override), then pass update/delete through.~~ Done 2026-10-18: create and delete on colour entities (core has no update). `LabelCalendarService` checked live against the test calendar, and from the dev HA's UI: creating on a named legacy colour, a named newer colour and an unnamed colour set the right label in Google, delete removed the event, and the family calendar was untouched. Daylight card's create action checked on production 2026-10-18. Optional, not done: `label` field on `google.create_event`.
7. ~~Repairs suggestion for unnamed labels, README setup guide (naming colours in Google).~~ Done 2026-10-18: an info-only Repairs issue per split calendar lists unnamed colours in use with event counts and up to 3 sample events (upcoming first). It comes back as a new issue when the set of unnamed colours changes. The options form notes unnamed colours in split calendars, and ticking a calendar that uses unnamed colours asks **Split now** or **Wait** (because entity IDs keep the colour name). Wait is the default and is followed by a confirmation page. The README has the setup guide.
8. ~~Tests, HACS packaging, install on production HA, point the Daylight card at the new entities.~~ Released v0.1.0 on 2026-10-18 for the production test, then v0.1.1 (adds the `color` attribute), then v1.0.0 on 2026-10-25 (the "Don't remind me to name colours" option, and Other only when needed), then v1.1.0 (re-based on core 2026.11.0, minimum Home Assistant 2026.11.0), then v1.1.1 (re-syncs events stored without colour labels, and adds colour details to diagnostics; #3), then v1.2.0 (re-based on core 2026.12.0, minimum Home Assistant 2026.12.0; calendars on every page of the calendar list can be split), then v1.2.1 (allows ical 15 and 16, which Home Assistant 2027.1 needs). Installed on production 2026-10-18; after a restart the log was clean (only the expected custom-integration warning). The Daylight card was pointed at the colour entities, with colours set by hand in its config, and creating from it works.

## 10. Acceptance criteria

- An event given a colour or label in Google appears only on the matching virtual entity, and every event appears on exactly one virtual entity, including the newer colours that have no `colorId`.
- The Daylight Calendar Card shows a distinct colour per virtual entity in month, week and agenda views.
- Creating an event from the card on any label's virtual entity, including the newer colours, produces an event in the single Google calendar with the right colour.
- Renaming a label in Google and reloading renames the entity without breaking dashboards.
- No change to existing entity IDs, other calendars or the real `calendar.family`.

## Reference: label colours (Google Calendar picker)

| Colour | Label colour code | Legacy `colorId` |
|--|--|--|
| Lavender | `#7986cb` | 1 |
| Sage | `#33b679` | 2 |
| Grape | `#8e24aa` | 3 |
| Flamingo | `#e67c73` | 4 |
| Banana | `#f6bf26` | 5 |
| Tangerine | `#f4511e` | 6 |
| Peacock | `#039be5` | 7 |
| Graphite | `#616161` | 8 |
| Blueberry | `#3f51b5` | 9 |
| Basil | `#0b8043` | 10 |
| Tomato | `#d50000` | 11 |
| Radicchio | `#ad1457` | none |
| Cherry blossom | `#d81b60` | none |
| Pumpkin | `#ef6c00` | none |
| Mango | `#f09300` | none |
| Citron | `#e4c441` | none |
| Avocado | `#c0ca33` | none |
| Pistachio | `#7cb342` | none |
| Eucalyptus | `#009688` | none |
| Cobalt | `#4285f4` | none |
| Wisteria | `#b39ddb` | none |
| Amethyst | `#9e69af` | none |
| Birch | `#a79b8e` | none |
| Cocoa | `#795548` | none |

The legacy `colorId` column is only used on reads, as the fallback for events without a label; writes use the label. The legacy `colorId` mappings for 1, 2, 3, 4, 5, 7, 9 and 10 were confirmed against live events. 6, 8 and 11 are inferred from the colour codes (no events use them yet). The names of the 13 newer colours come from Google Calendar's colour picker; confirm them when naming the labels.

## Reference: calendar default colours (`calendarList.colorId`)

The API reports a calendar's colour as a legacy *calendar-palette* ID with legacy colour codes. Map it to the label colour by name:

| Calendar `colorId` | Legacy colour code | Colour |
|--|--|--|
| 1 | `#ac725e` | Cocoa |
| 2 | `#d06b64` | Flamingo |
| 3 | `#f83a22` | Tomato |
| 4 | `#fa573c` | Tangerine |
| 5 | `#ff7537` | Pumpkin |
| 6 | `#ffad46` | Mango |
| 7 | `#42d692` | Eucalyptus |
| 8 | `#16a765` | Basil |
| 9 | `#7bd148` | Pistachio |
| 10 | `#b3dc6c` | Avocado |
| 11 | `#fbe983` | Citron |
| 12 | `#fad165` | Banana |
| 13 | `#92e1c0` | Sage |
| 14 | `#9fe1e7` | Peacock |
| 15 | `#9fc6e7` | Cobalt |
| 16 | `#4986e7` | Blueberry |
| 17 | `#9a9cff` | Lavender |
| 18 | `#b99aff` | Wisteria |
| 19 | `#c2c2c2` | Graphite |
| 20 | `#cabdbf` | Birch |
| 21 | `#cca6ac` | Radicchio |
| 22 | `#f691b2` | Cherry blossom |
| 23 | `#cd74e6` | Grape |
| 24 | `#a47ae2` | Amethyst |

Only 23 = Grape is confirmed against a live calendar. The rest follow the order of Google's colour palette. Verify them in the spike before relying on them; a mismatch only affects which entity default-colour events go to.
