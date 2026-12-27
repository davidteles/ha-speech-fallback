<img src="docs/images/icon.png" alt="" width="96" align="right">

# Speech Fallback

Use **Azure Speech** for Home Assistant's voice assistant, and fall back to your **local speech engines** (for example Whisper and Piper) automatically when Azure is unreachable, too slow, out of free quota or refuses the key.

- **One speech-to-text and one text-to-speech entity** that you pick in an Assist pipeline, like any other engine.
- **Every language Azure has** works straight away, with an automatic Azure voice. Setup asks only for the key and region.
- **Fallback engines are any STT/TTS entities you already have.** Set default fallbacks for all languages, and optionally a voice or other fallbacks per language. All in the UI.
- **Or local first.** Separately for speech-to-text and text-to-speech, your local engine can go first with Azure as the backup.
- **Skips Azure for a while after a failure,** so an outage costs one timeout, not one per request.
- **Pronunciation list** per language, for words the Azure voice says wrong.
- **Optional comparison log** of what Azure and the local engine each heard. Off by default.

Home Assistant has no built-in fallback for speech engines yet; this was asked for in the community ([WTH is there no STT or TTS fall back when internet connectivity issues?](https://community.home-assistant.io/t/wth-is-there-no-stt-or-tts-fall-back-when-internet-connectivity-issues/807987)). This integration is one way to get it today.

## How it works

**Speech-to-text.** When you stop talking, the audio goes to Azure's short-audio recognition for the pipeline's language. If a fallback is set, the same audio also goes to it at the same time (you can turn that off). Azure's text is used when it answers in time; otherwise the fallback's text is used, so a failure costs no extra wait.

**Text-to-speech.** The answer is spoken by an Azure neural voice. If Azure fails, the fallback engine speaks it instead, in the same language.

**By default this is Azure first, not local first.** While Azure is in use, every voice command's audio and every spoken answer's text go to Azure. The fallback engines don't stop that; they only take over when Azure fails. You can turn that around, see [Local first](#local-first). If no speech may ever leave your home, use the local engines in your pipeline directly instead of this integration.

**When what goes where, with Azure first:**

| Situation | Speech-to-text audio goes to | Text-to-speech text goes to |
|---|---|---|
| Normal, with a fallback STT and *Run the fallback speech-to-text at the same time* on (the default) | Azure **and** the local fallback, at the same time | Azure |
| Normal, with that option off, or no fallback STT set | Azure only; the fallback gets the audio only if Azure fails | Azure |
| Azure fails (network, timeout, rate limit or free quota used up, server error, refused key) | The fallback, which already has the audio | The fallback |
| During the skip time after such a failure | The fallback only: Azure isn't contacted | The fallback only |
| Azure answers but hears no speech, or rejects one request (HTTP 400) | Azure was used; the fallback's text is used instead. This doesn't start the skip time | — |
| No fallback set for that language | Azure only; when Azure fails, Assist gets no text | Azure only; when Azure fails, Assist gets no audio |

### Local first

Under **Configure → General settings** you choose what goes first, separately for speech-to-text and text-to-speech. With **Local first, Azure as backup**:

| Situation | Speech-to-text audio goes to | Text-to-speech text goes to |
|---|---|---|
| The local engine answers | The local engine only | The local engine only |
| The local engine fails, takes too long (the fallback speech-to-text timeout; 20 s for text-to-speech), hears nothing or gives empty audio | The local engine, then Azure | The local engine, then Azure |
| Azure fails too, or is being skipped | Assist gets no text | Assist gets no audio |
| No local engine set for that language | Azure only | Azure only |

- **A local engine can't tell that it heard a word wrong.** Azure steps in only when there is no text at all, so local first is only as good as your local speech-to-text.
- A false wake with nothing said counts as "hears nothing", so that audio goes to Azure.
- Switching the text-to-speech choice is heard straight away, also for sentences spoken before.

**Find out what your local engine gets wrong.** Turn on the **Comparison log** and **Local first: also ask Azure, for the comparison log**. The local text is still the one used, with no extra wait; Azure hears the same audio afterwards and both texts are saved side by side. Use it to add aliases or custom sentences, or to choose another local model. While it's on, the audio of **every** voice command goes to Azure and uses its quota, so turn it off when you're done. With Azure first you don't need it: the log already has both.

Besides voice requests, the integration contacts Azure to check the key when you set it up and to load Azure's voice list when Home Assistant starts. No audio or text of yours is sent then.

**Skip rule.** After an outage (no network, timeout, rate limit, server error or a refused key) both entities go straight to the fallback for 5 minutes (configurable, 0 = never skip), with a single warning in the log. When the time is up Azure is tried again, and the log says when it's back. Azure hearing nothing (silence) is not an outage.

**Languages.** A pipeline asks for a language as `pt`, `pt-PT` or `pt_PT`; all work. A bare `pt` uses a language you customized, else the language's home country (`pt-PT`, `de-DE`, `fr-FR`), `en-US` for English, else the first Azure locale alphabetically. The fallback engines get the language the way they spell it (`pt` for Whisper, `pt_PT` for Piper), found from the languages they list.

## Requirements

- Home Assistant **2025.3** or newer (the minimum in `hacs.json`). The automatic tests run on 2025.3 and on a current release; the author uses it daily on the latest stable release. The icon shows under *Devices & services* from **2026.3**.
- An Azure account with a **Speech** resource (the free **F0** tier is enough for a home).
- Internet access for Azure. The fallback engines are what keep working without it.
- Optional but recommended: local engines for the fallback, for example the **Whisper** and **Piper** apps (Wyoming).

## Install

Speech Fallback is in the default catalog, so you can find it by searching.

**Home Assistant 2026.11 or newer (built-in Marketplace):**

1. **Settings → Marketplace**, search for **Speech Fallback** and open it.
2. Select **Install**. Restart Home Assistant if a repair asks you to.

**Home Assistant 2025.3 to 2026.10 (HACS):**

1. In HACS, search for **Speech Fallback** and open it.
2. Select **Download** and restart Home Assistant.

**By hand:** copy `custom_components/speech_fallback` from the [latest release](https://github.com/davidteles/ha-speech-fallback/releases/latest) into the `custom_components` folder of your config folder, and restart Home Assistant. You then update by hand too.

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
| General settings | First choice for speech-to-text, and for text-to-speech | Azure first for both |
| General settings | Local speech-to-text / text-to-speech: the fallback engines (any STT/TTS entity) | none: Azure only |
| General settings | Azure speech-to-text timeout, counted from when you stop talking | 5 s |
| General settings | Azure text-to-speech timeout | 6 s |
| General settings | Fallback speech-to-text timeout | 20 s |
| General settings | Skip Azure after a failure for | 5 min |
| General settings | Run the fallback speech-to-text at the same time (Azure first only) | on |
| General settings | Comparison log, and its file under the config folder | off, `speech_fallback/compare.tsv` |
| General settings | Local first: also ask Azure, for the comparison log | off |
| Customize a language | Azure voice; fallback engines, their language and voice | automatic / the defaults |
| Customize a language | Pronunciation list | empty |

A pipeline's own voice choice always wins over the voice set here.

### Fix how a word is said

If the Azure voice says a word wrong, write it the way it should sound:

1. On the integration, **Configure → Customize a language** (or **Change a customized language**) and pick the language.
2. In **Pronunciation list**, add one line per word: `word = spoken`. For example, `GIF = jiff`.
3. Submit, and play the sentence again.

It matches whole words, in upper or lower case, and a rule can have several words. Only the text sent to the Azure voice changes: the text Assist shows stays as written, and so does what the fallback engine speaks, because another engine needs other spellings. The list applies to every Azure voice of that language. Finding the right spelling takes some trying, and it can differ from voice to voice.

Sentences already spoken are made again with the new list, so after a change each one goes to Azure once more.

If Azure refuses the key later (for example after you regenerate it), Home Assistant asks for the new one; the fallback keeps Assist working meanwhile.

### Check that it works

1. **Settings → Devices & services → Speech Fallback** shows the entry as loaded, with two entities: one speech-to-text and one text-to-speech.
2. On the entry, **⋮ → Download diagnostics**. Under `azure`, `voices_loaded` is more than 0, `skipping_now` is `false` and `last_error` is empty. The file has no key in it.
3. **Settings → Voice assistants**, open the pipeline, **⋮ → Debug**, and run a voice command (or type one and play the answer). The run shows the Speech Fallback entities, and you hear the Azure voice.
4. To try the fallback, cut Home Assistant off from Azure for a moment. For example, block `*.speech.microsoft.com` in your DNS filter, or disconnect the internet. Then repeat. The first command waits for the Azure timeout, then the fallback engine answers. The log has one warning that the fallback engines are used for the next few minutes. Undo the block afterwards.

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

- With Azure first (the default), everything you say to Assist, and every answer, goes to Microsoft Azure while Azure is used. With [local first](#local-first) only what the local engine couldn't handle goes there, unless you turn on comparing. Read Azure's privacy terms before you use it. The fallback engines keep it local.
- The **comparison log** is **off by default**. When you turn it on, it adds lines to a tab-separated file under your config folder (`speech_fallback/compare.tsv` unless you change it), to help you tune local sentences or compare accuracy:
  - **Speech-to-text:** one line per voice command, with the time (UTC), the language, which engine's text was used, how long Azure and the fallback each took, and **what each of them heard, word for word**. With the log on, a fallback that runs at the same time finishes even when Azure answered, so both texts are there. When the fallback doesn't run at the same time, the line has the fallback's text only when Azure failed. With local first, the line has Azure's text only when Azure was asked.
  - **Text-to-speech:** one line only when the second choice spoke, with why the first one failed and the answer's length in characters. The answer's text isn't saved.
  - No audio, key, user name or device is saved.
- Keep that file private: don't commit it to a repository, share it or put it in public backups.
- **To turn the log off:** on the integration, **Configure → General settings**, clear **Comparison log**, then **Submit**. Nothing more is written. The file isn't deleted, so delete it yourself if you don't want to keep it.
- Diagnostics never include the key or the log. They do include your settings, with the pronunciation lists.

## Without internet

With no internet, the first request waits for the Azure timeout (5 s for speech-to-text, 6 s for text-to-speech) and then uses the fallback; the next ones go straight to the fallback while the skip time lasts. Without fallback engines, Assist can't hear or speak until Azure is back.

## Limitations

- Speech-to-text uses Azure's **short-audio** API: up to about 60 seconds per request, which suits voice commands, not dictation.
- Only 16 kHz, 16-bit mono audio (what Assist sends).
- One Azure resource per region in Home Assistant.
- The voice list is loaded from Azure and saved, so the languages keep working when Azure is down at startup. A brand-new install needs Azure once.
- It doesn't stream: the answer is spoken when the whole audio is ready.
- Home Assistant saves spoken sentences and plays the saved audio the next time. Audio from your second choice is forgotten after about half a minute instead, so after an outage the same sentence gets your first choice's voice again. Sentences saved by version 1.2.0 or older keep the voice they have until you run the action **Text-to-speech: Clear TTS cache** once.

## Remove it

1. Switch your pipelines to other speech engines first (**Settings → Voice assistants**).
2. **Home Assistant 2026.11 or newer:** **Settings → Marketplace →** Speech Fallback **→ ⋮ → Uninstall**, and choose **Delete and uninstall** to remove the setup with it. **HACS:** **Settings → Devices & services →** Speech Fallback **→ ⋮ → Delete**, then uninstall it in HACS. **By hand:** delete the setup the same way, then delete `custom_components/speech_fallback`.
3. Restart Home Assistant when a repair asks you to.
4. Delete the comparison log file if you turned it on, and the Azure resource if you no longer need it.

## Go back to an earlier version

Take a backup before you update. If an update misbehaves, **restore that backup**: the Marketplace documentation advises against using *Install another version* to go back after an update. Without a backup, reinstall the earlier version from its [release](https://github.com/davidteles/ha-speech-fallback/releases) by hand and restart. Your key, options and entities are kept, because the setup stays the same across versions.

## Support

[Open an issue](https://github.com/davidteles/ha-speech-fallback/issues/new/choose). Never paste your key or lines from the comparison log. Changes and releases: [CHANGELOG.md](CHANGELOG.md).

Not affiliated with Microsoft. Azure is a trademark of Microsoft.
