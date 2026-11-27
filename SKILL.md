---
name: colab-operator
license: MIT
description: >-
  Operate Google Colab (also spelled Collab) GPU/TPU runtimes safely via the `colab` CLI
  and `scripts/colab_guard.py`. Use whenever the user asks to set up Colab, run models
  (e.g. Hugging Face LLMs, image/video/audio generation, fine-tuning), execute Python or
  shell on Colab, serve a local API from Colab, check compute units, or stop Colab sessions.
---

# Skill: Colab Operator (Safe Automation)

Operate Google Colab GPU/TPU runtimes from the terminal using `colab` (`google-colab-cli`) and the portable helper [colab_guard.py](scripts/colab_guard.py) located in the `scripts/` folder next to this `SKILL.md`.

Resolve `<GUARD>` to the absolute path of `scripts/colab_guard.py` beside this `SKILL.md` file before running commands.

## First-run onboarding (always check before running jobs)

Run the non-blocking setup check first whenever `colab` is not yet confirmed working on this machine:

```bash
python3 "<GUARD>" doctor
```

If `doctor` exits with `SETUP_REQUIRED`, handle each missing item **in order** and **ask the user for confirmation before installing software or creating SSH keys**:

1. **Unsupported OS (Windows outside WSL2):** Stop and tell the user `google-colab-cli` requires macOS or Linux (or WSL2 on Windows).
2. **`CLI: MISSING`:** Ask the user to approve running the exact `CLI_INSTALL_CMD` printed by `doctor` (prefers `uv tool install google-colab-cli`, then `pipx`, then installing `uv` via Homebrew or Astral's installer). Run it only after approval.
3. **`SSH_KEY: MISSING`:** Ask the user to approve running `SSH_KEY_CMD` (`ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""`) so `colab ssh` and local API port forwarding work. Run it only after approval.
4. **`AUTH: NEEDS_LOGIN` (one-time Google sign-in):**
   - **If `request_secret` is available (T3 Code):**
     1. Start `colab usage` attached to a private named pipe (`0600`) so it prints Google's OAuth consent URL without blocking:
        ```bash
        rm -f /tmp/colab_auth_pipe && mkfifo -m 600 /tmp/colab_auth_pipe && PYTHONUNBUFFERED=1 zsh -c 'exec 3<>/tmp/colab_auth_pipe; colab usage <&3'
        ```
     2. Call `request_secret` with `delivery: "file"`, `url` set to the exact Google consent URL printed by `colab usage`, and a clear instruction to sign in with their Google Account and paste the authorization code.
     3. Pipe the saved secret file into `/tmp/colab_auth_pipe` without printing or reading its contents:
        ```bash
        printf '%s\n' "$(tr -d '\r\n' < "<secret_file>")" > /tmp/colab_auth_pipe
        ```
     4. Wait for the background `colab usage` task to finish, then delete `/tmp/colab_auth_pipe`.
     5. Re-run `python3 "<GUARD>" doctor` to confirm `DOCTOR_STATUS: READY`.
   - **If `request_secret` is not available (standalone terminal agent):**
     Ask the user to run `colab usage` once in their own terminal, open the Google sign-in link, paste the authorization code there, and tell you when done. Then re-run `python3 "<GUARD>" doctor`.
   - Note: `google-colab-cli` stores the OAuth2 token in the OS keyring (macOS Keychain / Linux SecretService). Do **not** pass `--auth=adc` unless the user explicitly uses `gcloud` Application Default Credentials. Do **not** confuse `colab auth` (in-VM GCP credentials) with CLI login.

## Mandatory safety rules (always follow)

1. **Check before spending:** Before creating any paid GPU/TPU runtime, run:
   ```bash
   python3 "<GUARD>" status
   ```
   Report any already-running session, the chosen hardware, and the rough hourly Compute Unit (**CU**) cost before starting a paid GPU.
2. **Default to auto-stop (`colab run`):** For every finite task (scripts, quick Hugging Face prompt tests, transcription, image/video/audio generation, benchmarks), use `colab run`. It provisions, executes, and deletes the runtime automatically even on error.
3. **Never leave an unguarded persistent session:** Whenever you start a persistent runtime with `colab new -s <name>`, **immediately** arm the in-VM 30-minute idle watchdog (runs inside Colab, so it stops billing even if the user's computer sleeps or loses internet):
   ```bash
   python3 "<GUARD>" install-watchdog <name> --idle-minutes 30
   ```
   To extend or reset the idle timeout later, run `install-watchdog` again with the new `--idle-minutes` value.
4. **Download outputs before stopping:** Colab deletes the runtime disk when a session stops. Always download requested files (images, audio, logs, checkpoints) to the user's computer before stopping the runtime.
5. **Stop everything cleanly:** Whenever the user asks to stop Colab or clean up leftovers, run:
   ```bash
   python3 "<GUARD>" stop-all
   ```
   (Plain `colab stop` cannot stop `[?]` browser-created sessions; `stop-all` stops both CLI and browser runtimes and confirms `Active assignments: 0`.)

## Cost-smart hardware selection

Pick the cheapest accelerator that fits the workload (actual availability depends on the user's Google account tier and region):

| Accelerator | Spec | Approx. burn | Use for |
| :--- | :--- | :--- | :--- |
| `CPU` (omit `--gpu`) | Standard CPU | ~0.08 CU/hr | Light Python, testing scripts/watchdog |
| `--gpu T4` | 16 GB VRAM | ~1.2 CU/hr | Audio transcription (Whisper), tiny models, simple inference |
| `--gpu L4` | 24 GB VRAM | ~1.7 CU/hr | 7B–14B LLMs, quantized image models, medium batch jobs |
| `--gpu G4` | **96 GB VRAM** (RTX PRO 6000) + ~176 GB RAM | ~10 CU/hr | Large LLMs (32B–320B quantized), heavy video/image generation, fine-tuning |
| `--gpu A100` | 40–80 GB VRAM | ~6–13 CU/hr | Fallback if `G4` is unavailable |
| `--gpu H100` | 80 GB VRAM | ~18 CU/hr | High-tier plans only (e.g. Google AI Ultra) |
| `--tpu v5e1` / `v6e1` | TPU slice | ~3–4 CU/hr | JAX / TPU-native workloads |

**Gotcha:** A `400` error on `colab new --gpu <GPU>` means that GPU is unavailable on the user's plan or temporarily out of capacity. Report it clearly and fall back to a lower tier (`G4` → `A100` → `L4` → `T4` → `CPU`). Always pass `-s <name>` to `colab new`.

## Core workflows

### 1. One-shot compute, batch jobs, or quick Hugging Face model test (auto-stops)
- Prefer `colab run --gpu <GPU> script.py` for finite scripts.
- If you must download generated files before teardown: run `colab new -s <name> --gpu <GPU>`, immediately arm `install-watchdog <name> --idle-minutes 30`, run `colab exec -s <name> -f script.py`, copy outputs with `colab download -s <name> /content/<file> <local_path>`, then run `colab stop -s <name>`.
- For license-gated Hugging Face models (such as Llama or Gemma), request `HF_TOKEN` via `request_secret` (`delivery: "file"`) and pass it to the remote process without printing it.

### 2. Live LLM API server forwarded to the user's machine
1. Run `python3 "<GUARD>" status`.
2. Start runtime: `colab new -s llm --gpu G4` (or `L4`/`A100` for smaller models).
3. Immediately arm watchdog: `python3 "<GUARD>" install-watchdog llm --idle-minutes 30`.
4. Install and start the model server (`vLLM`, `llama.cpp`, `Ollama`, or custom engine) listening on `127.0.0.1:<port>` inside Colab, detached in background with logs in `/tmp/server.log`.
5. Forward the port locally via OpenSSH + `colab ssh --proxy-mode`:
   ```bash
   ssh -o "ProxyCommand=colab ssh --proxy-mode -s llm" \
       -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
       -N -L 18100:127.0.0.1:18100 root@colab-llm
   ```
6. Verify the local endpoint responds (`curl -sf http://127.0.0.1:18100/v1/models`) and give the user the exact local URL, port, and model ID.

### 3. Media generation (image, video, audio)
- Pick `L4` (24 GB) or `G4` (96 GB) based on model size.
- Start with `colab new` + `install-watchdog`, generate to `/content/out/`, download every output file with `colab download`, then run `colab stop -s <name>` immediately.

### 4. Model fine-tuning / training
- Arm `install-watchdog` (GPU utilization > 5% continuously resets the 30-minute timer while training runs, and auto-stops 30 minutes after training finishes or crashes).
- Save checkpoints periodically and download final weights/adapters before stopping.

### 5. Plain-English control phrases
- **"set up colab" / "check setup"** → `python3 "<GUARD>" doctor`
- **"check colab" / "colab balance"** → `python3 "<GUARD>" status`
- **"stop colab" / "stop all colab"** → `python3 "<GUARD>" stop-all`
- **"extend colab by X minutes"** → `python3 "<GUARD>" install-watchdog <session> --idle-minutes <X>`
- **"show colab logs"** → `colab log -s <session> -n 30` or `colab ssh -s <session> -- tail -n 50 /tmp/colab_watchdog.log`

## CLI reference & agent gotchas

- **Persistent kernel:** Imports and variables persist across `colab exec` calls in the same session; default working directory is `/content`.
- **Executing code:** Prefer `colab exec -s <name> -f script.py` for Python, and `colab ssh -s <name> -- '<cmd>'` for one-shot shell commands.
- **Never run interactive TTY commands from an agent:** Do not invoke `colab repl`, bare `colab ssh` without `-- CMD`, `colab auth`, or `colab drivemount`.
- **File transfer:** `colab upload -s <name> <local> /content/<remote>`, `colab download -s <name> /content/<remote> <local>`, `colab ls -s <name> /content`.
- **Parallel isolation:** Use `colab --config /tmp/<job>.json ...` when running independent parallel sessions.
- **Recovery:** On `404`/`Session not found`, the backend pruned the VM — run `status` and recreate if needed. On a wedged kernel, run `colab restart-kernel -s <name>`.
