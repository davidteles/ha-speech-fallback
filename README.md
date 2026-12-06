<img src="docs/images/icon.png" alt="" width="96" align="right">

# Speech Fallback

Use **Azure Speech** for Home Assistant's voice assistant, and fall back to your **local speech engines** (for example Whisper and Piper) automatically when Azure is unreachable, too slow, out of free quota or refuses the key.

- **One speech-to-text and one text-to-speech entity** that you pick in an Assist pipeline, like any other engine.
- **Every language Azure has** works straight away, with an automatic Azure voice. Setup asks only for the key and region.
- **Fallback engines are any STT/TTS entities you already have.** Set default fallbacks for all languages, and optionally a voice or other fallbacks per language. All in the UI.
- **Skips Azure for a while after a failure,** so an outage costs one timeout, not one per request.
- **Optional comparison log** of what Azure and the local engine each heard. Off by default.

Home Assistant has no built-in fallback for speech engines yet; this was asked for in the community ([WTH is there no STT or TTS fall back when internet connectivity issues?](https://community.home-assistant.io/t/wth-is-there-no-stt-or-tts-fall-back-when-internet-connectivity-issues/807987)). This integration is one way to get it today.

## How it works

**Speech-to-text.** When you stop talking, the audio goes to Azure's short-audio recognition for the pipeline's language. If a fallback is set, the same audio also goes to it at the same time (you can turn that off). Azure's text is used when it answers in time; otherwise the fallback's text is used, so a failure costs no extra wait.

**Text-to-speech.** The answer is spoken by an Azure neural voice. If Azure fails, the fallback engine speaks it instead, in the same language.

**Skip rule.** After an outage (no network, timeout, rate limit, server error or a refused key) both entities go straight to the fallback for 5 minutes (configurable, 0 = never skip), with a single warning in the log. When the time is up Azure is tried again, and the log says when it's back. Azure hearing nothing (silence) is not an outage.

**Languages.** A pipeline asks for a language as `pt`, `pt-PT` or `pt_PT`; all work. A bare `pt` uses a language you customized, else the language's home country (`pt-PT`, `de-DE`, `fr-FR`), `en-US` for English, else the first Azure locale alphabetically. The fallback engines get the language the way they spell it (`pt` for Whisper, `pt_PT` for Piper), found from the languages they list.

## Requirements

- Home Assistant **2025.2** or newer. The icon shows under *Devices & services* from **2026.3**.
- An Azure account with a **Speech** resource (the free **F0** tier is enough for a home).
- Internet access for Azure. The fallback engines are what keep working without it.
- Optional but recommended: local engines for the fallback, for example the **Whisper** and **Piper** apps (Wyoming).

## Install

1. In HACS, open **⋮ → Custom repositories**, add `https://github.com/davidteles/ha-speech-fallback` with type **Integration**.
2. Install **Speech Fallback** and restart Home Assistant.

## Create the Azure Speech resource

1. In the [Azure portal](https://portal.azure.com), create a **Speech service** resource. Pick a region near you and the **Free F0** pricing tier. If a region refuses new resources, pick another one nearby.
2. When it's deployed, open **Keys and Endpoint**. You need **Key 1** and the **Location/Region** code (for example `westeurope`).

Set up the cost guardrails below before you use it.

## Set it up

1. **Settings → Devices & services → Add integration → Speech Fallback.**
2. Paste the key and the region code. That's all: the integration checks the key with Azure and adds two entities, *Azure first, local fallback STT* and *Azure first, local fallback TTS*.
3. **Settings → Voice assistants**, open a pipeline and pick them as **Speech-to-text** and **Text-to-speech**. Pick the Azure voice there too if you like.
4. **Configure** (on the integration) → **General settings** to choose the fallback engines. Without them it uses Azure only.

### Options

| Where | Setting | Default |
|---|---|---|
| General settings | Fallback speech-to-text / text-to-speech (any STT/TTS entity) | none: Azure only |
| General settings | Azure speech-to-text timeout, counted from when you stop talking | 5 s |
| General settings | Azure text-to-speech timeout | 6 s |
| General settings | Fallback speech-to-text timeout | 20 s |
| General settings | Skip Azure after a failure for | 5 min |
| General settings | Run the fallback speech-to-text at the same time | on |
| General settings | Comparison log, and its file under the config folder | off, `speech_fallback/compare.tsv` |
| Customize a language | Azure voice; fallback engines, their language and voice | automatic / the defaults |

A pipeline's own voice choice always wins over the voice set here.

If Azure refuses the key later (for example after you regenerate it), Home Assistant asks for the new one; the fallback keeps Assist working meanwhile.

## Costs and guardrails

The **free F0 tier** covered, when this was written, **5 audio hours of speech-to-text** and **0.5 million characters of neural text-to-speech per month**, with a limit on requests per minute. Check Azure's pricing page for the current numbers. A home's voice assistant usually stays well inside that; when the free quota runs out, Azure refuses requests and this integration falls back to the local engines, so it can't run up a bill on F0.

Still, set these up in the Azure portal:

- **A budget with email alerts** (*Cost Management → Budgets*): for example a few euros or dollars a month, alerting on any actual cost and on a forecast of the full amount.
- **Keep the spending limit on** while you're on a free or trial account. Don't upgrade the subscription unless you mean to pay.
- **A Delete lock** on the resource group, so the resource isn't removed by accident. Use *Delete*, not *Read-only*: a read-only lock also blocks reading the keys.
- **Multi-factor authentication** on the Azure account.
- **The key only in Home Assistant.** If it ever leaks, regenerate it (*Keys and Endpoint → Regenerate*) and enter the new one when Home Assistant asks.

HD and other premium voices cost more and may not be in the free tier; the automatic voice is always a standard neural voice.

## Privacy

- Everything you say to Assist, and every answer, goes to Microsoft Azure while Azure is used. Read Azure's privacy terms before you use it. The fallback engines keep it local.
- The **comparison log** is **off by default**. When you turn it on, it saves **what people said** (both engines' text) with times, in a file under your config folder, to help you tune local sentences or compare accuracy. Keep that file private: don't commit it to a repository, share it or put it in public backups.
- Diagnostics never include the key.

## Without internet

With no internet, the first request waits for the Azure timeout (5 s for speech-to-text, 6 s for text-to-speech) and then uses the fallback; the next ones go straight to the fallback while the skip time lasts. Without fallback engines, Assist can't hear or speak until Azure is back.

## Limitations

- Speech-to-text uses Azure's **short-audio** API: up to about 60 seconds per request, which suits voice commands, not dictation.
- Only 16 kHz, 16-bit mono audio (what Assist sends).
- One Azure resource per region in Home Assistant.
- The voice list is loaded from Azure and saved, so the languages keep working when Azure is down at startup. A brand-new install needs Azure once.
- It doesn't stream: the answer is spoken when the whole audio is ready.

## Remove it

Settings → Devices & services → Speech Fallback → ⋮ → **Delete**, then remove it in HACS. Switch your pipelines to other engines first. Delete the comparison log file if you turned it on, and the Azure resource if you no longer need it.

## Support

[Open an issue](https://github.com/davidteles/ha-speech-fallback/issues/new/choose). Never paste your key or lines from the comparison log. Changes and releases: [CHANGELOG.md](CHANGELOG.md).

Not affiliated with Microsoft. Azure is a trademark of Microsoft.
