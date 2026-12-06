# Changelog

All notable changes to this project. Versions follow [semantic versioning](https://semver.org/); each entry links to its full release notes on GitHub, which also say how each change was tested.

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

[0.2.1]: https://github.com/davidteles/ha-speech-fallback/releases/tag/v0.2.1
[0.2.0]: https://github.com/davidteles/ha-speech-fallback/releases/tag/v0.2.0
