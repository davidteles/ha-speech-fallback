# Changelog

All notable changes to this project. Versions follow [semantic versioning](https://semver.org/); each entry links to its full release notes on GitHub, which also say how each change was tested.

## [1.2.1] — 2026-12-27

A sentence spoken by the second voice no longer keeps that voice ([#14](https://github.com/davidteles/ha-speech-fallback/pull/14)).

- **Fixed:** Home Assistant saves every sentence it speaks and plays the saved audio the next time. A sentence that the second voice spoke during a short outage kept that voice from then on, even with the first one working again. Audio from the second choice is now forgotten about half a minute after it was spoken, so the next time the first choice is asked again.
- Audio from the first choice stays saved, as before.
- **Tests:** 124 automated tests (4 new) on Home Assistant 2025.3.4 (the oldest supported), 2026.10.4 and 2026.12.3, through Home Assistant's own text-to-speech and its saved files, with a fake Azure. Not yet run in a real home.

_Upgrading:_ update, then restart when the repair asks. Sentences saved by an older version keep the voice they have until you run the action **Text-to-speech: Clear TTS cache** once.

## [1.2.0] — 2026-12-20

Choose what goes first: Azure or your local engine ([#11](https://github.com/davidteles/ha-speech-fallback/pull/11)). Azure first stays the default, so nothing changes until you switch.

- **New: local first.** In *Configure → General settings*, choose *Azure first* or *Local first, Azure as backup*, separately for speech-to-text and text-to-speech. With local first, Azure is only asked when the local engine fails, takes too long or gives nothing. A language without a local engine uses Azure.
- **Limit:** a local engine can't tell that it heard a word wrong, so Azure doesn't correct it.
- **New: compare with Azure (off by default).** With local first and the comparison log both on, Azure can also hear every command after the local text is used, and both texts are logged side by side, to see what the local engine gets wrong. **While it's on, the audio of every voice command goes to Azure** and uses its quota.
- **Renamed settings:** the two default fallback engines are now called *Local speech-to-text* and *Local text-to-speech*. They keep their values.
- **Docs:** what goes where with local first, its limits and privacy.
- **Tests:** 120 automated tests (21 new) on the current and the oldest supported Home Assistant (2025.3), with a fake Azure. Local first has not yet run in a real home.

_Upgrading:_ nothing to change. Update, then restart when the repair asks. Your key, options and entities stay the same; the entity names still say "Azure first", also with local first.

## [1.1.0] — 2026-12-20

Teach the Azure voice how to say a word ([#9](https://github.com/davidteles/ha-speech-fallback/pull/9)). Nothing changes until you add a word.

- **New: pronunciation list per language.** In *Configure → Customize a language* (or *Change a customized language*), write one `word = spoken` line per word, for example `GIF = jiff`. Whole words, upper or lower case; a rule can have several words.
- **Only the Azure voice changes:** the text on screen and what the fallback engine speaks stay as written.
- **Heard straight away:** Home Assistant reuses the audio of sentences it already spoke; after a change to the list it makes them again.
- **Diagnostics** now include the pronunciation lists, with the other settings. Still never the key or the log.
- **Tests:** 99 automated tests (21 new) on the current and the oldest supported Home Assistant (2025.3), with a fake Azure. Not yet run in a real home.

_Upgrading:_ nothing to change. Update, then restart when the repair asks. Your key, options and entities stay the same.

## [1.0.0] — 2026-12-18

First stable version, now listed in the default Home Assistant Marketplace / HACS catalog ([hacs/default#15871](https://github.com/hacs/default/pull/15871)). Release PR: [#8](https://github.com/davidteles/ha-speech-fallback/pull/8). No code change and nothing breaks: 1.0.0 marks the integration as stable.

- **Docs:** the install section now starts with searching for Speech Fallback in the Marketplace (Home Assistant 2026.11+) or in HACS (2025.3 to 2026.10), as the catalog review asked. The "not in the catalog yet" note and the *Add from link* / custom-repository steps are gone.
- **Tests:** the same automated tests; hassfest, HACS and the oldest supported Home Assistant in CI.

_Upgrading:_ nothing changes in Home Assistant. Update, then restart when the repair asks. If you added it from a link before it was listed, it keeps the same setup.

## [0.2.2] — 2026-12-07

Docs and checks for the Home Assistant Marketplace catalog ([#6](https://github.com/davidteles/ha-speech-fallback/pull/6)). No code change.

- **Docs:** install from the built-in Marketplace (Home Assistant 2026.11+) with *Add from link*, from HACS (2025.3 to 2026.10) or by hand. The README says plainly that adding it from a link is not a catalog listing.
- **Docs:** a table of when audio and text go to Azure and when they go to the local fallback. It is Azure first, not local first, and the fallback runs at the same time by default.
- **Docs:** what the comparison log saves (speech-to-text words, and for text-to-speech only the reason and length), and how to turn it off. The file is not deleted.
- **Docs:** how to check that it works, how to uninstall, and how to go back to an earlier version (restore a backup).
- **Checks:** the HACS check now runs every test, brands included, because the integration ships its own icon. The catalog doesn't accept skipped checks.
- **Tests:** the same 78 automated tests; hassfest, HACS (no checks skipped) and the oldest supported Home Assistant in CI.

_Upgrading:_ nothing changes in Home Assistant. Update, then restart when the repair asks.

## [0.2.1] — 2026-12-06

- **Fixed:** a cancelled voice request now stops the fallback speech-to-text too, instead of leaving it running until its own timeout.
- **Fixed:** when Azure answers and the comparison log is off, the fallback speech-to-text is stopped, and a failure there no longer shows as "Task exception was never retrieved" in the log.
- **Fixed:** a blank transcript from the fallback is reported as "nothing recognized", not as an empty success.
- **Fixed:** a comparison log that can't be written (for example a full disk or a wrong path) only logs a warning; before, it made the text-to-speech fallback fail and Assist stayed silent.
- **Tests:** an offline decision matrix for English and Portuguese: Azure in and out of its time window, Azure errors and empty answers, both engines failing, cancelled and simultaneous requests, text-to-speech fallback, and the comparison log.

## [0.2.0] — 2026-12-06

First public version.

- **Azure Speech first, local fallback:** one speech-to-text and one text-to-speech entity for Assist pipelines. When Azure is unreachable, too slow, out of free quota or refuses the key, your local engines (any STT/TTS entity) take over.
- **Setup asks only for the key and region.** Every language Azure has works straight away, with an automatic voice.
- **Everything else in the UI:** default fallback engines, timeouts, the skip rule, the comparison log, and optional per-language voice and fallbacks.
- **Skip rule:** after an outage, requests go straight to the fallback for 5 minutes (configurable), with one warning in the log.
- **Re-authentication** when Azure refuses the key; the fallback keeps Assist working meanwhile.
- **Comparison log off by default** (it stores what people said); file path under the config folder.
- The voice list is saved, so languages keep working when Azure is down at startup.
- Diagnostics without the key; the integration's own icon; listed under *AI & voice → Speech*.
- Same domain and entity ids as the first private version (0.1.0), so an existing install keeps its key, entities and pipelines.

[1.2.1]: https://github.com/davidteles/ha-speech-fallback/releases/tag/v1.2.1
[1.2.0]: https://github.com/davidteles/ha-speech-fallback/releases/tag/v1.2.0
[1.1.0]: https://github.com/davidteles/ha-speech-fallback/releases/tag/v1.1.0
[1.0.0]: https://github.com/davidteles/ha-speech-fallback/releases/tag/v1.0.0
[0.2.2]: https://github.com/davidteles/ha-speech-fallback/releases/tag/v0.2.2
[0.2.1]: https://github.com/davidteles/ha-speech-fallback/releases/tag/v0.2.1
[0.2.0]: https://github.com/davidteles/ha-speech-fallback/releases/tag/v0.2.0
