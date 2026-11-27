# collab-t3

An Agent Skill that lets you control Google Colab GPUs directly from **T3 Code** (or Claude Code / Codex / Antigravity) in plain language, without touching the Colab browser interface.

It includes an automatic **30-minute idle watchdog** that runs inside the Colab cloud computer, so forgotten GPU sessions shut themselves down even if your MacBook sleeps or loses Wi-Fi.

---

## What it does

* **Guided first-time setup:** Checks your Mac, asks before installing Google's official `google-colab-cli` or creating an SSH key, walks you through a one-time Google sign-in, and verifies your Compute Unit (**CU**) balance.
* **Run models from Hugging Face and more:** Test open-weight language models, serve a live local API (`127.0.0.1`) for coding tools or chat apps, generate images/audio/video, run batch Python jobs, or fine-tune models.
* **Protects your Compute Units:**
  * Checks your balance and flags any already-running session before starting a paid GPU.
  * Picks the cheapest GPU that fits the job (`T4`, `L4`, `G4` 96 GB VRAM, `A100`, or TPUs).
  * Uses auto-stopping one-shot runs (`colab run`) for finite tasks.
  * Arms an in-Colab **30-minute idle watchdog** on every live server so Google deletes the runtime automatically after 30 minutes of inactivity.
  * Provides `stop-all` to kill both CLI sessions and forgotten browser sessions in one command.

---

## Requirements

* **macOS** or **Linux** (on Windows, use WSL2).
* A **Google account**.
  * **Tip:** Paid **Google AI Pro** ($20/mo) and **Google AI Ultra** plans include monthly Colab Compute Units in supported countries and unlock high-VRAM GPUs such as the `G4` (NVIDIA RTX PRO 6000 Blackwell, 96 GB VRAM). Free Google accounts still work on `CPU` and `T4` when available.

---

## Install

### Option A: One command (recommended)

```bash
npx skills add laikrodiz/collab-t3
```

### Option B: Manual install for T3 Code (Codex, Claude Code, Antigravity)

```bash
git clone https://github.com/laikrodiz/collab-t3.git ~/.agents/skills/colab-operator
mkdir -p ~/.codex/skills ~/.claude/skills ~/.gemini/config/skills
ln -sfn ~/.agents/skills/colab-operator ~/.codex/skills/colab-operator
ln -sfn ~/.agents/skills/colab-operator ~/.claude/skills/colab-operator
ln -sfn ~/.agents/skills/colab-operator ~/.gemini/config/skills/colab-operator
```

---

## First-time setup (inside T3 Code)

After installing the skill, open a new T3 Code thread and type:

> *"Set up Colab"*

T3 Code will automatically:
1. Run `scripts/colab_guard.py doctor` to check your Mac.
2. Ask your permission before installing `google-colab-cli` (and generating `~/.ssh/id_ed25519` if you do not already have an SSH key).
3. Show a private Google Sign-In card once — click the link, approve access with your Google account, and paste the authorization code into the card (the code never appears in chat history, and macOS saves your login token in Keychain).
4. Print your live Compute Unit balance and confirm everything is ready.

---

## How to use it (plain-English examples)

You never need to open Colab in a browser or remember CLI flags. Type what you want in any T3 Code thread:

* **Quickly test a Hugging Face model and shut down:**
  > *"Run `<Hugging Face model link>` on Colab, test it with these 3 prompts, show me the answers, and shut Colab down."*
* **Run a live model server for your Mac apps or coding tools:**
  > *"Start `<model name>` on a Colab G4 GPU, expose an OpenAI-compatible API on localhost, and give me the URL and model ID."*
* **Generate images, video, or audio and save them locally:**
  > *"Run `<model>` on Colab to generate `<description>`, download the output files into this folder, and stop Colab."*
* **Check your balance and running sessions:**
  > *"Check Colab"*
* **Keep a live server running longer:**
  > *"Extend Colab by 60 minutes"*
* **Shut down everything immediately (including browser tabs):**
  > *"Stop all Colab"*

---

## Good to know

* **Idle shutdown works while your Mac sleeps:** The 30-minute watchdog runs inside the Colab computer. It resets its timer whenever the GPU is active (`> 5%`), a model is downloading (`> 1 MB/s`), or CPU load is sustained (`> 60%`). After 30 minutes of silence, Colab unassigns itself and stops billing.
* **Colab disks are temporary:** When a runtime stops, Google deletes everything on its disk. Re-starting a large model later downloads the weights again on Google's data-center internet (usually 1–2 minutes for small models, 5–10 minutes for very large models). Always ask T3 Code to download any files you want to keep before stopping.
* **Gated Hugging Face models:** Models that require accepting a license (such as Llama or Gemma) need a Hugging Face access token. T3 Code will ask for it through a private secret box when needed.

---

## Repository structure

```text
collab-t3/
├── README.md                  # This guide
├── LICENSE                    # MIT license
├── SKILL.md                   # Agent skill instructions and workflows
└── scripts/
    └── colab_guard.py         # Portable setup checker, balance check, idle watchdog, and stop-all
```
