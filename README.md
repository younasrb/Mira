# Mira — Personal AI Voice Assistant

A real-time voice assistant with a full dashboard: a **MIRA**-style home screen where a full-body 3D character — **male or female, matching the assistant's voice** — answers out loud from the centre of the screen while floating cards show system status, quick actions, suggested phrases, recent activity and your apps. Talk to it, type to it, show it your screen; it moves its mouth, blinks and gestures as it speaks, and it can run apps, search the web, manage files, set reminders and more. Runs on **Windows, macOS and Linux** and is powered by the **Gemini Live API**.

![Mira dashboard](docs/screenshot.png)

<p align="center"><img src="docs/talking.gif" width="300" alt="The avatar talking"></p>

---

## Highlights

| | |
|---|---|
| **Gendered 3D character** | No file needed: a built-in full-body character (male or female) appears automatically, matching the assistant's **voice** — Charon/Puck/Fenrir → male, Kore/Aoede → female. Change the voice and the character switches live. |
| **3D character avatar** | Or load any rigged **GLB / VRM** character of your own — full body, head to toe — and it lip-syncs, blinks, looks around, breathes and gestures in real 3D (three.js). Understands ARKit blendshapes, Oculus visemes and VRoid/VRM face shapes out of the box. See *3D character avatar* below. |
| **Talking photo avatar** | Your own portrait as the face of the assistant. The jaw opens and closes with the words, the mouth interior and lip spread follow the speech, and the eyes blink (and half-close while it is *thinking* or *asleep*). Switch to the holographic head any time. |
| **Real-time voice** | Low-latency conversation in any language through Gemini Live, with a live waveform. Interrupt it by pressing **Esc**. |
| **Four looks** | *Mira* (default) — the full MIRA dashboard shown below; *Glass* — the avatar fills the window with floating glass panels; *Professional* — a clean dark split layout; *Classic* — the original cyan sci-fi HUD. |
| **Controls your computer** | Open apps, adjust volume/brightness/WiFi, manage files and windows, browse, play YouTube, send messages, all by voice. |
| **Sees your screen and camera** | Ask it to look at your screen or webcam and describe or act on what it sees. |
| **Remembers you** | Long-term memory you can inspect and delete from the UI. |
| **Safe by design** | Shutdown, restart and WiFi changes need a button **you** press. Recent file operations and setting changes can be undone. |
| **Extensible** | Drop a single `.py` file into `plugins/` to teach it a new skill. |

### Built-in skills

Web search (news / research / price / compare) · weather · reminders (OS-native scheduling) · flight lookup · game updates (Steam / Epic) · file reading and summarising · code help · browser control · YouTube control · messaging (WhatsApp, Telegram…) · desktop and window control · system monitoring with voice alerts · morning briefing · background topic watching · clipboard helper (Translate / Summarise / Explain / Fix) · phone remote dashboard.

---

## Requirements

| | |
|---|---|
| **OS** | Windows 10/11, macOS, or Linux |
| **Python** | 3.11, 3.12 or 3.13 |
| **Microphone & speakers** | For voice |
| **Gemini API key** | Free key from [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) |
| **GPU** | Not needed for the photo / hologram avatars (drawn in software). The 3D character uses WebGL; a normal PC has it, and it falls back to software rendering if not |
| **3D avatars (optional)** | `PyQt6-WebEngine` (installed for you by the launcher / `setup.py`) and a rigged GLB or VRM character with face shapes |

---

## Quick start

**Windows** — double-click **`start_windows.bat`**.
**macOS / Linux** — run `./start_linux_mac.sh`.

The launcher creates a virtual environment, installs the dependencies once (a few minutes, needs internet) and starts the app. On the first launch a dialog asks for your **Gemini API key** and your OS; the key is stored locally in `config/api_keys.json`.

Prefer to do it by hand?

```bash
python setup.py     # installs what your OS needs + the browser automation engine
python main.py
```

**Linux extras:** `libportaudio2` and `libxcb-cursor0` (e.g. `sudo apt install libportaudio2 libxcb-cursor0`).

---

## Using it

| Action | How |
|---|---|
| Talk | Speak, or type in the **Command input** box and press Enter |
| Push-to-talk | Enable in **⚙ → Push-to-talk**, then hold **Ctrl+Space** |
| Wake word (optional) | **⚙ → Wake word** downloads a small local model; then say *"Hey Mira"* |
| Mute / unmute mic | **F4** or the microphone button |
| Interrupt the assistant | **Esc** or the **Interrupt** button |
| Fullscreen | **F11** |
| Give it a file | Drag a file onto the upload area or click it |

The **⚙ menu** holds everything else: remote control, desktop shortcut, auto-start, assistant customisation, morning brief, HUD style, avatar, audio devices, memory, plugins and theme.

---

## Customising

| Setting | Where |
|---|---|
| Assistant name (default **Mira**), your name (default **Muhammad Younas**), voice, accent colour | **⚙ → Customise assistant** |
| Theme: *Mira* / *Glass* / *Professional* / *Classic* | **⚙ → Theme** (cycles, applies on next launch), or `"ui_theme": "mira"` / `"glass"` / `"pro"` / `"classic"` in `config/api_keys.json`, or the environment variable `MARK_UI_THEME=classic` |
| Avatar: *3D* / *Photo* / *Hologram* | **⚙ → Avatar** cycles them instantly, or set `"avatar": "3d"` / `"photo"` / `"hologram"` in `config/api_keys.json`. 3D needs the Mira or Glass theme; without a loaded GLB it shows the built-in gendered character |
| HUD centrepiece: animated face / reactor core | **⚙ → HUD** |

### Use your own photo for the avatar

Any sharp, front-facing portrait with a closed mouth and open eyes works. Run the helper in a throw-away virtual environment (it needs OpenCV's *contrib* build, which must not share an environment with the app's regular `opencv-python`):

```bash
python -m venv .avatar-venv
.avatar-venv/bin/pip install opencv-contrib-python numpy        # Windows: .avatar-venv\Scripts\pip
.avatar-venv/bin/python tools/make_avatar.py my_photo.jpg       # Windows: .avatar-venv\Scripts\python
```

This writes `assets/avatar/photo.jpg` (a 4:5 head-and-shoulders crop) and `assets/avatar/face.json` (mouth, jaw and eye landmarks). Restart the app. The two detector models (~57 MB) are downloaded once into `tools/.models/`. The photo stays on your machine.

The animation is a 2D warp of the photo, not a video model, so it looks best with a neutral, well-lit, frontal picture.

---

## The MIRA dashboard (default)

A full-screen home dashboard in the style of a product like MIRA: a header with the assistant's
name, tagline and clock; a left-hand nav (Home, Chat, Voice, Tools, Apps, Files, Knowledge, Settings);
system status and quick actions; a greeting card; a "Try saying..." card with example commands;
a recent-activity feed built from your real conversation; a popular-apps grid; and two quote cards —
all floating over the full-body 3D character.

* **The nav** re-uses the app's real features: *Voice* mutes/unmutes, *Tools* opens the plugin
  manager, *Files* opens the file picker, *Knowledge* opens memory, *Settings* opens the full
  settings drawer (remote control, theme, avatar, wake word, plugins, everything below).
* **Quick Actions**, the **apps grid**, and **"Try saying"** send their phrase to the assistant like
  you typed it, so they actually open the browser, Notepad, YouTube, and so on.
* **Recent Activity** is not decorative — it fills in live from what you actually say and the
  assistant's replies.
* Switch to *Glass* (⚙ → Theme) for the same 3D stage with a simpler, more compact panel layout, or
  *Professional* / *Classic* for the original split-screen HUD.

---

## 3D character avatar

The Glass theme can render a **rigged 3D character** as a full-window stage behind the panels. It is three.js running in an embedded browser (QtWebEngine); the *same* lip-sync engine as the photo and hologram avatars drives it, so the mouth follows the actual audio.

**Load one:** **⚙ → Load 3D avatar (.glb / .vrm)**. The file is copied to `assets/avatar3d/avatar.glb` and shown immediately. From then on **⚙ → Avatar** cycles *3D → Photo → Hologram*.

**What it needs:** a GLB or VRM with a skeleton and **face shapes (blendshapes / morph targets)**. These naming schemes are recognised automatically:

| Face rig | Typical source | Used for |
|---|---|---|
| ARKit blendshapes (`jawOpen`, `mouthFunnel`, `eyeBlinkLeft` / `eyeBlink_L` …) | Most selfie-to-avatar tools, Blender / Character Creator exports | jaw, lip round / spread, blink, brows, gaze |
| Oculus visemes (`viseme_aa`, `viseme_PP` …) | Avatars exported in the "Ready Player Me" style | lip-sync through visemes, blink |
| VRoid / VRM 0.x (`Fcl_MTH_A/I/U/E/O`, `Fcl_EYE_Close`) and VRM 1.0 expressions | VRoid Studio | vowels, blink |
| A single mouth-open shape, or a jaw bone | Simple models | basic mouth movement |

The app tells you in the activity log which rig it found. A model with no face shapes still loads (the head moves), but the lips can't.

**Full body:** a humanoid character is shown head to toe by default, standing on a soft floor glow. T-pose arms are relaxed automatically, and — unless your file has its own idle animation (then that plays) — it gets a procedural idle: breathing, a gentle weight shift, arm sway and small speech gestures that follow the voice. Skeleton names from Mixamo / Ready Player Me, VRM, Unreal, Blender, Character Creator and Daz are understood, so no rig setup is needed. **⚙ → 3D view** switches between *Full body*, *Bust* and *Head* (handy when you want to see the lips up close).

**Framing:** the character is fitted between the top bar and the status pill. **Mouse wheel** zooms, **drag** moves it up / down, **double-click** resets; your framing and view are remembered in `assets/avatar3d/avatar3d.json`.

**Where to get a character:** any tool that exports a rigged GLB with face shapes works — for example VRoid Studio (free, stylised, exports VRM), Blender or Character Creator, or a selfie-to-avatar service that exports GLB. Services change; check the current terms and the licence of the avatar you download. (Ready Player Me closed on 31 Jan 2026, but avatars you already exported keep working here.) A stylised or realistic look is decided entirely by the file you load.

**Limits:** the character's look, quality and licence come from your file; body gestures are deliberately subtle (there is no full motion-capture retargeting); a character without a recognisable humanoid skeleton is shown as a static model; MToon (anime-style) VRM materials are shown with plain PBR shading; very heavy models (tens of MB, many materials) need a real GPU to stay smooth.

**No GPU / virtual machine / remote desktop?** Set `MARK_WEBGL_SOFTWARE=1` before launching to force software WebGL. If the 3D stage can't start, the app tells you and falls back to the photo avatar automatically.

---

## Plugins

Copy `plugins/_template.py`, rename it (no leading underscore) and fill in two things: a `PLUGIN` dict describing the tool to Gemini, and a `run(parameters, player=None, session_memory=None)` function that returns a short sentence to be spoken. It is discovered automatically at the next launch — no other file changes. Manage plugins from **⚙ → Plugins**.

---

## Project structure

```
main.py                 Gemini Live session, audio I/O, tool routing
ui.py                   The desktop UI (Professional + Classic themes)
setup.py                OS-aware dependency installer
start_windows.bat       One-click launcher (Windows)
start_linux_mac.sh      One-click launcher (macOS / Linux)
actions/                Built-in skills (one file per skill)
plugins/                Drop-in skills (see _template.py)
core/
  photo_avatar.py       Talking-photo avatar (jaw, mouth, blinks)
  web_avatar.py         3D character stage (three.js in QtWebEngine) + its lip-sync driver
  avatar.py             Holographic head + shared lip-sync model
  viseme.py             Audio/transcript → mouth shapes
  wake_word.py hotkey.py echo.py confirm.py undo.py audio_devices.py …
memory/                 Long-term memory and config helpers
dashboard/              Phone remote dashboard
assets/avatar/          photo.jpg + face.json for the photo avatar
assets/avatar3d/        3D stage: viewer.html / viewer.js / vendor (three.js) + your avatar.glb
tools/make_avatar.py    Builds the avatar assets from any portrait
```

---

## Privacy & your data

There is no account and no server operated by this project. Data stays on your machine except where noted.

| What | Where it goes |
|---|---|
| Gemini API key, plugin credentials | `config/api_keys.json` — **plaintext**; treat it like a password file |
| Long-term memory | `memory/long_term.json` — delete the file to make it forget everything |
| Dashboard certificate and key | `config/certs/` — generated locally, self-signed |
| **Voice, typed commands, memory facts in the prompt** | Streamed to **Google's Gemini API** while a session is open |
| **Screen / webcam frames, dropped files** | Sent to Gemini when the assistant uses the vision or file tools |
| 3D avatar file | Stays on your machine. The embedded browser gets it from a tiny read-only server bound to `127.0.0.1` (not reachable from the network) that serves only `assets/avatar3d/` |
| Search queries | Sent to the search provider (Gemini grounded search, DuckDuckGo fallback) and to sites you ask it to open |

**Free-tier note:** on Google's unpaid Gemini tier, submitted content may be used to improve Google's products and reviewed by humans. Enabling billing on the key's Cloud project changes that. Avoid speaking or showing anything sensitive on a free key.

**Phone dashboard:** it starts with the app and listens on the local network. Pairing needs a one-time key generated when you press **⚙ → Remote control** (valid for 10 minutes). On Windows the app may ask for administrator rights to open a firewall port. Don't run it on untrusted networks such as public WiFi.

The assistant can control your computer. Review what it is asked to do, especially with untrusted content on screen.

---

## Troubleshooting

| Problem | Try |
|---|---|
| Launcher window closes immediately | Open a terminal in the folder and run `python setup.py` to see the error |
| `Python` not found | Install Python 3.12 from python.org and tick **Add python.exe to PATH** |
| No sound / mic not heard | Check OS sound settings and pick devices in **⚙ → Audio devices**; allow microphone access |
| Qt "xcb" plugin error on Linux | `sudo apt install libxcb-cursor0` |
| `ModuleNotFoundError` for an OS-specific package | `pip install <module>` inside the `.venv` |
| 3D avatar does not appear | Check the activity log. Run the launcher again (it installs `PyQt6-WebEngine` if missing); on a PC/VM without a GPU set `MARK_WEBGL_SOFTWARE=1`; make sure the theme is *Glass* |
| Lips don't move on the 3D character | The file has no face shapes (blendshapes / morph targets); pick a model with ARKit, Oculus or VRM face shapes |
| Avatar shows the hologram instead of the photo | Check that `assets/avatar/photo.jpg` and `face.json` exist, and that **⚙ → Avatar** says *Photo* |

---

## Settings

The gear icon opens one **Settings** panel, grouped by topic, and **Ctrl+K** finds any page or action by typing a few letters. Everything lives inside Mira: there is no browser page and no web server.

| Page | What is there |
|---|---|
| **Dashboard** | How many AIs work right now and which answered last, what needs attention (with a Fix button), what is coming up on the schedule, and an **Ask the AI** box that shows *which AI* answered and how long it took |
| **Get started** | One-click **presets** (morning briefing, research assistant, code assistant, private mode, free and fast, folder watcher). Each shows exactly what will change before you press Apply, and can be reverted |
| **General / Voice / Look** | Remote control, auto-start, morning brief; wake word, push-to-talk, audio devices; theme and avatar |
| **Schedule / Agents** | Tasks that run by themselves, and the four agents (see below) |
| **AI & coding** | AI providers, which AI is working, the coder |
| **Health & usage** | The setup check and a 7-day usage chart per AI |
| **Logs** | **Activity** (what Mira did), **AI errors**, **Coder** and **Schedule** summaries, with a filter and *Copy this log* (send that when something goes wrong). Prompts and replies are never shown |
| **Memory & plugins** | Memory and plugins |

## Agents

Helpers that do a whole job, not one step (gear -> **Agents**, or just ask by voice). Three ways to use each: **on demand**, **on a schedule**, and **always on** (a Watcher, for as long as Mira is open).

| Agent | What it does |
|---|---|
| **Daily digest** | A spoken briefing: today's scheduled tasks, news on your topics and the weather. *"Give me a digest for Karachi with AI and cricket news."* |
| **Deep research** | Plans several searches, reads the best pages, writes a report where every claim carries a source number, and saves it as a markdown file (`~/Documents/Mira/Research`). Source numbers that do not exist are removed, and a report with no citations is flagged. |
| **Watcher** | Watches a **web page**, a **folder** or a **news topic**, remembers what it saw last time, and speaks up only when something changed (what changed, in plain words). |
| **Task helper** | Thinks, picks a safe tool (search, news, read a page, read a project file, run the project's tests), looks at the result and decides the next step (at most 6 steps). |

- **Schedule any of them:** *"every morning at 8 give me a digest for Karachi"*, *"watch my Downloads folder every 10 minutes"*. In the Schedule page choose **Run an agent**. Limits protect your free AI quota (digest and research at most hourly, task helper every 30 minutes, watcher every 10).
- **Safe by design:** agents only read. They never change files, install anything or run shell commands, and the page fetcher refuses everything that is not a public internet address (your own PC, your home network and cloud-metadata addresses), including through redirects.
- **Built for small models:** Python runs the plan and the tools; the model is asked for one small thing at a time (a list of queries, a report from numbered sources, one next step).
- Writing and fixing code is the **Coder** (see above); chat is the normal voice conversation.

## Schedule

Tasks that run by themselves while Mira is open (gear -> **Schedule**, or just say it: *"every day at 8, remind me to stretch"*, *"every weekday at 9 ask the AI for three AI news headlines, with a web search"*, *"every day at 6 pm run my tests"*).

- **Three kinds:** *Remind me* (a message), *Ask the AI* (optionally with a fresh web search) and *Run my tests* (your project's own tests; she only speaks up when something fails).
- **Plain words:** `every day at 8am`, `every Monday 9:30`, `weekdays at 7`, `every 2 hours`, `in 10 minutes`, `tomorrow at 7pm`, and Roman Urdu such as `roz subah 8 baje` or `somwar ko subah 9 baje`. The page shows what was understood and when the first run will be, before you add the task.
- **If Mira was closed:** a task that was due within the last 12 hours runs once when she starts; older ones are skipped and wait for their next time (an 8 AM task is never run at midnight).
- **Guard rails:** at most 50 tasks, "every N minutes" is at least 5, a task that asks the AI repeats at most every 15 minutes (it cannot eat your free quota), a failing task is reported once and never retried in a loop.
- Results reach you in the activity log, as a desktop notification and (when connected and she is not already talking) by voice. Tasks are stored in `~/.mira/schedule.json`.
- Not the same as the **Reminder** tool: that sets one alarm in the operating system and works even when Mira is closed; the scheduler repeats and can *do* things.

## Health, usage and privacy

- **Health & usage** (gear -> Health & usage): a setup check (Gemini key, backup AIs, packages, microphone, wake word, coder folder, disk, key-file safety) where every problem has a **Fix** button that takes you to the right place, plus a **7-day usage chart per AI** (calls, success rate, speed). Only which AI, how long and whether it worked is stored (`~/.mira/telemetry.db`), never what you asked. Same checks without the window: `python tools/doctor.py` (add `--live` to test the internet and every AI).
- **Command palette** (**Ctrl+K**, anywhere): type a few letters of any setting or action and press Enter. Recently used actions come first.
- **Privacy** (in *AI providers*): passwords, API keys, tokens, private keys and database URLs are **hidden before text goes to a cloud AI** (on by default; shown as `[HIDDEN:api-key]`; only the kind and count are logged). Optionally also emails, phone numbers, card numbers (checksum-verified) and CNIC numbers. **Private mode** sends side tasks only to AIs on this PC (Ollama / LM Studio). During coding only real token formats are hidden, so edits still match your files.
- **Smart order** (in *AI providers -> Which AI goes first*): learns from the last calls which AI is fastest and most reliable and tries it first (every 8th call it tries the least-used one so a new or recovered AI gets a chance).
- Every finished coding task logs which AIs answered, e.g. `[groq x2, nvidia x1]`.

## Backup AI providers

When Gemini hits its free limit, Mira carries on with other companies' free APIs
(Groq, Cerebras, SambaNova, NVIDIA NIM, GitHub Models, OpenRouter, Mistral, Hugging Face, Together, Cohere, local Ollama / LM Studio, or any other OpenAI-compatible service).

1. Open the gear icon (top right), then **AI & coding -> Add or edit AI providers**.
2. Paste an API key, press **TEST KEYS**, then **SAVE**. A model id is optional: left blank, Mira asks the company for its model list and picks a suitable one (free models first), and moves to the next if a model turns out to be paid or unavailable.
3. Local models (Ollama, LM Studio) need no key: just type the model id.
4. Any other OpenAI-style API goes into one of the four **My API** slots (name, base URL, key, model id).
5. The **AI now** button on the **AI & coding** page opens a live list of every AI: green = working, amber = limit reached (and when it is back), red = dead with the reason (wrong key, wrong model id, not answering), with how many calls each has answered. **Check all now** sends one tiny request to each AI so you can see which are alive. Say *"check my AIs"* to do the same by voice. Your live voice chat always uses Gemini Live; the list is for summaries, coding and drafts.
6. *Which AI goes first* (in the same form): **Gemini first** (default, the others are backup) or **Rotate**, which spreads calls over every working AI so each company's free limit is used.

Only text goes to these providers. Screenshots and Google-grounded search stay on Gemini.
Anything a call sends goes to whichever company answers it, so read each free tier's terms before using private text.

## Coder

Ask Mira to work inside an existing project: *"in my WebApp project, fix the login bug and run the tests"*.
She searches and reads the code, edits files, runs tests, reads the errors and fixes them.

- Set a starting folder under **gear -> AI & coding -> Coder settings** (or say the folder in your request).
- Every changed file is backed up to `~/.mira/backups`; say **undo** to revert, **stop** to cancel.
- `.env` files, keys and `api_keys.json` are never read. Tests, builds and read-only git run by themselves;
  anything else (installs, running scripts) waits for **CONFIRM** on the HUD.
- Add a `MIRA.md` to the project (how to run tests, style rules) and she reads it before every task.
- **Made for small models.** The default *guided* style lets Python find the relevant code (BM25 ranking, the lines a failing test points at), asks the model for one plain SEARCH/REPLACE edit (no JSON), applies it even if the copy is imperfect, runs the tests, and sends back only what failed. Usually 1-3 AI calls. If that does not finish, the step-by-step agent takes over. Change it under *Coder settings -> How she works*.
- **A bigger model just for coding:** under *Coder settings -> Preferred AI for coding* write a backup provider you added (`nvidia`), optionally with a model (`groq:model-id`), or `gemini:gemini-2.5-pro`. It is tried first for coding only; the others stay behind it.
- **"Done" is checked, not trusted:** if the project has tests and they have not passed since the last edit, Python runs them before accepting "done".
- **Free lint:** after every edit of a `.py` file a missing import or a mistyped name is reported at once.
- **Undo that survives a restart:** say *"undo the code changes"* any time; every task also saves its full diff in `~/.mira/backups/<project>/<time>/changes.diff`.
- Every task is logged to `~/.mira/logs/coder_<date>.jsonl` (what was asked, answered and run): send that file when something goes wrong.
- To save API calls, Python does the cheap work first: local search, a local test run for bug tasks,
  syntax checks, shrinking long output, and several actions per model reply.

## Credits & license

**Mira** — Copyright (c) 2026 **Muhammad Younas**.
