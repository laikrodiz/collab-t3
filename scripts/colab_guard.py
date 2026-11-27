#!/usr/bin/env python3
"""Portable safety guard and setup checker for Google Colab CLI sessions.

Subcommands:
  doctor
  status
  install-watchdog <session> [--idle-minutes 30] [--poll-seconds 15]
  stop-all
"""

from __future__ import annotations

import argparse
import base64
import glob
import os
import platform
import shlex
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Optional


WATCHDOG_TEMPLATE = textwrap.dedent(
    """\
    import os
    import signal
    import subprocess
    import sys
    import time
    import urllib.request

    IDLE_SECONDS = {idle_seconds!r}
    POLL_SECONDS = {poll_seconds!r}
    RUNTIME_ADDR = os.environ.get("TBE_RUNTIME_ADDR", "")
    PID_FILE = "/tmp/colab_watchdog.pid"
    LOG_FILE = "/tmp/colab_watchdog.log"
    TOUCH_FILE = "/tmp/colab_watchdog.touch"


    def log(msg: str) -> None:
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"[{{ts}}] {{msg}}\\n")


    def read_cpu_totals():
        with open("/proc/stat", "r", encoding="utf-8") as fh:
            parts = fh.readline().split()[1:]
        vals = [int(x) for x in parts]
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        return sum(vals), idle


    def read_ext_net_bytes() -> int:
        total = 0
        with open("/proc/net/dev", "r", encoding="utf-8") as fh:
            for line in fh.readlines()[2:]:
                if ":" not in line:
                    continue
                iface, rest = line.split(":", 1)
                if iface.strip() == "lo":
                    continue
                cols = rest.split()
                if len(cols) >= 9:
                    total += int(cols[0]) + int(cols[8])
        return total


    def gpu_busy() -> bool:
        try:
            out = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=utilization.gpu",
                    "--format=csv,noheader,nounits",
                ],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            )
        except Exception:
            return False
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                if float(line) > 5.0:
                    return True
            except ValueError:
                continue
        return False


    def unassign_runtime() -> None:
        url = f"http://{{RUNTIME_ADDR}}/unassign"
        req = urllib.request.Request(url, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            log(f"Unassign POST {{url}} -> HTTP {{resp.status}}")


    def main() -> int:
        if not RUNTIME_ADDR:
            log("ERROR: TBE_RUNTIME_ADDR is unset; exiting.")
            return 1
        with open(PID_FILE, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
        log(
            f"Watchdog started pid={{os.getpid()}} idle_seconds={{IDLE_SECONDS}} "
            f"poll_seconds={{POLL_SECONDS}}"
        )

        last_active = time.monotonic()
        last_touch = (
            os.path.getmtime(TOUCH_FILE) if os.path.exists(TOUCH_FILE) else None
        )
        prev_cpu = read_cpu_totals()
        prev_net = read_ext_net_bytes()
        prev_time = time.monotonic()
        high_cpu_streak = 0

        while True:
            time.sleep(POLL_SECONDS)
            now = time.monotonic()
            dt = max(now - prev_time, 1e-3)

            reasons = []

            if os.path.exists(TOUCH_FILE):
                mtime = os.path.getmtime(TOUCH_FILE)
                if last_touch is None or mtime != last_touch:
                    last_touch = mtime
                    reasons.append("touch")

            if gpu_busy():
                reasons.append("gpu>5%")

            cur_cpu = read_cpu_totals()
            total_delta = cur_cpu[0] - prev_cpu[0]
            idle_delta = cur_cpu[1] - prev_cpu[1]
            if total_delta > 0:
                cpu_pct = 100.0 * (total_delta - idle_delta) / total_delta
                if cpu_pct > 60.0:
                    high_cpu_streak += 1
                    if high_cpu_streak >= 2:
                        reasons.append(f"cpu={{cpu_pct:.1f}}%")
                else:
                    high_cpu_streak = 0
            prev_cpu = cur_cpu

            cur_net = read_ext_net_bytes()
            net_bps = (cur_net - prev_net) / dt
            if net_bps > 1_000_000:
                reasons.append(f"net={{net_bps/1e6:.2f}}MB/s")
            prev_net = cur_net
            prev_time = now

            if reasons:
                last_active = now
                log(f"Active ({{', '.join(reasons)}}); idle timer reset.")
                continue

            idle_for = now - last_active
            if idle_for >= IDLE_SECONDS:
                log(f"Idle for {{idle_for:.1f}}s >= {{IDLE_SECONDS}}s; unassigning VM.")
                try:
                    unassign_runtime()
                except Exception as exc:
                    log(f"ERROR during unassign: {{exc}}")
                    return 1
                return 0


    if __name__ == "__main__":
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        sys.exit(main())
    """
)


def find_colab_bin() -> Optional[Path]:
    found = shutil.which("colab")
    if found:
        return Path(found)

    home = Path.home()
    candidates = [
        home / ".local" / "bin" / "colab",
        Path("/opt/homebrew/bin/colab"),
        Path("/usr/local/bin/colab"),
    ]
    for pattern in (
        str(home / "Library" / "Python" / "*" / "bin" / "colab"),
        str(home / ".local" / "share" / "uv" / "tools" / "google-colab-cli" / "bin" / "colab"),
    ):
        for match in sorted(glob.glob(pattern), reverse=True):
            candidates.append(Path(match))

    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def find_colab_python(colab_bin: Path) -> Optional[Path]:
    try:
        first_line = colab_bin.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
    except Exception:
        return None
    if not first_line.startswith("#!"):
        return None
    parts = shlex.split(first_line[2:].strip())
    if not parts:
        return None
    if Path(parts[0]).name == "env" and len(parts) >= 2:
        resolved = shutil.which(parts[1])
        return Path(resolved) if resolved else None
    interp = Path(parts[0])
    return interp if interp.is_file() and os.access(interp, os.X_OK) else None


def ensure_colab_cli_runtime() -> None:
    try:
        import colab_cli  # noqa: F401
        return
    except ImportError:
        pass

    colab_bin = find_colab_bin()
    if colab_bin is None:
        print(
            "ERROR: google-colab-cli ('colab') is not installed. Run 'doctor' first.",
            file=sys.stderr,
        )
        sys.exit(2)

    if os.environ.get("COLAB_GUARD_REEXEC") == "1":
        print(
            f"ERROR: Found {colab_bin} but could not import colab_cli.",
            file=sys.stderr,
        )
        sys.exit(1)

    target_python = find_colab_python(colab_bin)
    if target_python is None:
        print(
            f"ERROR: Could not determine Python interpreter for {colab_bin}.",
            file=sys.stderr,
        )
        sys.exit(1)

    env = os.environ.copy()
    env["COLAB_GUARD_REEXEC"] = "1"
    os.execve(str(target_python), [str(target_python), str(Path(__file__).resolve()), *sys.argv[1:]], env)


def recommend_install_command() -> str:
    if shutil.which("uv"):
        return "uv tool install google-colab-cli"
    if shutil.which("pipx"):
        return "pipx install google-colab-cli"
    if shutil.which("brew"):
        return "brew install uv && uv tool install google-colab-cli"
    return "curl -LsSf https://astral.sh/uv/install.sh | sh && ~/.local/bin/uv tool install google-colab-cli"


def find_ssh_key() -> Optional[Path]:
    ssh_dir = Path.home() / ".ssh"
    for name in ("id_ed25519", "id_ecdsa"):
        priv = ssh_dir / name
        pub = ssh_dir / f"{name}.pub"
        if priv.is_file() and pub.is_file():
            return priv
    return None


def check_auth_non_blocking(colab_bin: Path) -> tuple[str, str]:
    """Check Colab auth without ever hanging on interactive OAuth stdin."""
    target_python = find_colab_python(colab_bin)
    if target_python is not None:
        probe = subprocess.run(
            [
                str(target_python),
                "-c",
                (
                    "from colab_cli import auth; "
                    "tok = auth._get_token_from_keyring(); "
                    "print('HAS_TOKEN' if tok else 'NO_TOKEN')"
                ),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if probe.returncode == 0 and "NO_TOKEN" in probe.stdout:
            return ("NEEDS_LOGIN", "No cached OAuth token in OS keyring.")

    try:
        res = subprocess.run(
            [str(colab_bin), "usage"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except subprocess.TimeoutExpired:
        return ("NEEDS_LOGIN", "Timed out checking auth (login required).")

    combined = f"{res.stdout}\n{res.stderr}"
    if "To authorize colab-cli" in combined or "Enter the authorization code" in combined:
        return ("NEEDS_LOGIN", "Interactive Google sign-in required.")
    if res.returncode != 0:
        detail = res.stderr.strip() or res.stdout.strip() or f"exit code {res.returncode}"
        return ("NEEDS_LOGIN", detail.splitlines()[-1])

    first_line = next((ln.strip() for ln in res.stdout.splitlines() if ln.strip()), "Signed in")
    return ("OK", first_line)


def cmd_doctor(_args: argparse.Namespace) -> int:
    needs_action = False

    os_name = platform.system()
    if os_name not in ("Darwin", "Linux"):
        print(f"OS: UNSUPPORTED ({os_name}) — google-colab-cli requires macOS or Linux (use WSL2 on Windows).")
        return 2
    print(f"OS: OK ({os_name})")

    colab_bin = find_colab_bin()
    if colab_bin is None:
        needs_action = True
        print("CLI: MISSING (google-colab-cli not found)")
        print(f"CLI_INSTALL_CMD: {recommend_install_command()}")
    else:
        ver_res = subprocess.run(
            [str(colab_bin), "version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
        ver = (ver_res.stdout.strip() or ver_res.stderr.strip() or "installed").splitlines()[0]
        print(f"CLI: OK ({colab_bin} — {ver})")

    ssh_key = find_ssh_key()
    if ssh_key is None:
        needs_action = True
        print("SSH_KEY: MISSING (no ~/.ssh/id_ed25519 or ~/.ssh/id_ecdsa keypair)")
        print('SSH_KEY_CMD: ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""')
    else:
        print(f"SSH_KEY: OK ({ssh_key})")

    if colab_bin is not None:
        auth_state, auth_detail = check_auth_non_blocking(colab_bin)
        print(f"AUTH: {auth_state} ({auth_detail})")
        if auth_state != "OK":
            needs_action = True
    else:
        print("AUTH: SKIPPED (install CLI first)")

    if needs_action:
        print("DOCTOR_STATUS: SETUP_REQUIRED")
        return 2
    print("DOCTOR_STATUS: READY")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    ensure_colab_cli_runtime()
    from colab_cli.common import state
    from colab_cli.consumption import format_consumption_status

    info = state.client.get_consumption_user_info()
    print(format_consumption_status(info))

    assignments = state.client.list_assignments()
    local_by_ep = {s.endpoint: s for s in state.store.list().values()}

    if not assignments:
        print("Active sessions: none")
        return 0

    print("Active sessions:")
    for assignment in assignments:
        local = local_by_ep.get(assignment.endpoint)
        name = local.name if local else "? (browser/untracked)"
        accel = getattr(assignment, "accelerator", "NONE")
        hw = "CPU" if accel == "NONE" else accel
        print(f"  - [{name}] {assignment.endpoint} | Hardware: {hw}")
    return 0


def cmd_stop_all(args: argparse.Namespace) -> int:
    ensure_colab_cli_runtime()
    from colab_cli.common import state
    from colab_cli.consumption import format_consumption_status
    from colab_cli.runtime import ColabRuntime

    assignments = state.client.list_assignments()
    local_sessions = dict(state.store.list())
    local_by_ep = {s.endpoint: s for s in local_sessions.values()}

    if not assignments and not local_sessions:
        print("No active Colab sessions found.")
        return cmd_status(args)

    for assignment in assignments:
        ep = assignment.endpoint
        local = local_by_ep.get(ep)
        if local is not None:
            print(f"Stopping CLI session '{local.name}' ({ep})...")
            try:
                rt = ColabRuntime(local.url, local.token, kernel_id=local.kernel_id)
                rt.stop(shutdown_kernel=True)
            except Exception:
                pass
            state.client.unassign(ep)
            state.store.remove(local.name)
        else:
            print(f"Unassigning untracked/browser session ({ep})...")
            state.client.unassign(ep)

    active_eps = {a.endpoint for a in assignments}
    for name, session in list(state.store.list().items()):
        if session.endpoint not in active_eps:
            state.store.remove(name)

    time.sleep(1)
    remaining = state.client.list_assignments()
    info = state.client.get_consumption_user_info()
    print(format_consumption_status(info))
    if remaining:
        print(
            f"ERROR: {len(remaining)} assignment(s) still active after stop-all.",
            file=sys.stderr,
        )
        return 1
    print("Confirmed: all Colab runtimes stopped.")
    return 0


def cmd_install_watchdog(args: argparse.Namespace) -> int:
    if args.idle_minutes <= 0:
        print("ERROR: --idle-minutes must be > 0.", file=sys.stderr)
        return 2

    colab_bin = find_colab_bin()
    if colab_bin is None:
        print(
            "ERROR: google-colab-cli ('colab') is not installed. Run 'doctor' first.",
            file=sys.stderr,
        )
        return 2

    idle_seconds = round(args.idle_minutes * 60.0, 2)
    poll_seconds = min(args.poll_seconds, max(1.0, idle_seconds / 4.0))

    watchdog_src = WATCHDOG_TEMPLATE.format(
        idle_seconds=idle_seconds,
        poll_seconds=poll_seconds,
    )
    encoded = base64.b64encode(watchdog_src.encode("utf-8")).decode("ascii")

    bootstrap = textwrap.dedent(
        f"""\
        import base64, os, signal, subprocess, sys, time

        runtime_addr = os.environ.get("TBE_RUNTIME_ADDR")
        if not runtime_addr:
            raise RuntimeError("TBE_RUNTIME_ADDR not found in Colab runtime environment.")

        pid_file = "/tmp/colab_watchdog.pid"
        if os.path.exists(pid_file):
            try:
                old_pid = int(open(pid_file).read().strip())
                os.kill(old_pid, signal.SIGTERM)
                time.sleep(0.3)
            except Exception:
                pass

        with open("/tmp/colab_watchdog.py", "wb") as fh:
            fh.write(base64.b64decode({encoded!r}))

        env = os.environ.copy()
        env["TBE_RUNTIME_ADDR"] = runtime_addr
        log_fh = open("/tmp/colab_watchdog.log", "a")
        proc = subprocess.Popen(
            [sys.executable, "/tmp/colab_watchdog.py"],
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=log_fh,
            env=env,
            start_new_session=True,
            close_fds=True,
        )
        time.sleep(0.6)
        if proc.poll() is not None:
            raise RuntimeError(f"Watchdog exited immediately with code {{proc.returncode}}")
        print(
            f"WATCHDOG_OK pid={{proc.pid}} idle_minutes={args.idle_minutes} "
            f"poll_seconds={poll_seconds:.2f}"
        )
        """
    )

    res = subprocess.run(
        [str(colab_bin), "exec", "-s", args.session],
        input=bootstrap,
        text=True,
        capture_output=True,
    )
    if res.stdout:
        print(res.stdout.strip())
    if res.returncode != 0:
        if res.stderr:
            print(res.stderr.strip(), file=sys.stderr)
        return res.returncode
    if "WATCHDOG_OK" not in res.stdout:
        print("ERROR: Watchdog did not confirm startup.", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Portable safety guard and setup checker for Google Colab CLI."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doctor = sub.add_parser(
        "doctor", help="Check OS, colab CLI installation, SSH key, and auth state."
    )
    p_doctor.set_defaults(func=cmd_doctor)

    p_status = sub.add_parser("status", help="Show CU balance and active runtimes.")
    p_status.set_defaults(func=cmd_status)

    p_stop = sub.add_parser(
        "stop-all", help="Stop all active CLI and browser Colab runtimes."
    )
    p_stop.set_defaults(func=cmd_stop_all)

    p_wd = sub.add_parser(
        "install-watchdog",
        help="Install an in-VM idle auto-unassign watchdog on a running session.",
    )
    p_wd.add_argument("session", help="Colab CLI session name.")
    p_wd.add_argument(
        "--idle-minutes",
        type=float,
        default=30.0,
        help="Idle minutes before VM unassigns itself (default: 30).",
    )
    p_wd.add_argument(
        "--poll-seconds",
        type=float,
        default=15.0,
        help="Polling interval in seconds (default: 15).",
    )
    p_wd.set_defaults(func=cmd_install_watchdog)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
