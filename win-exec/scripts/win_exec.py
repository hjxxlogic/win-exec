#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

POWERSHELL_CANDIDATES = [
    Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"),
    Path("/mnt/c/Program Files/PowerShell/7/pwsh.exe"),
]
CMD_CANDIDATES = [
    Path("/mnt/c/Windows/System32/cmd.exe"),
]
VSWHERE_CANDIDATES = [
    Path("/mnt/c/Program Files (x86)/Microsoft Visual Studio/Installer/vswhere.exe"),
    Path("/mnt/c/Program Files/Microsoft Visual Studio/Installer/vswhere.exe"),
]


@dataclass(frozen=True)
class Launcher:
    kind: str
    wsl_path: Path

    @property
    def windows_path(self) -> str:
        return wsl_to_windows_path(self.wsl_path)


class WinExecError(RuntimeError):
    pass


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Execute Windows-host commands from WSL2 and return structured JSON.",
    )
    parser.add_argument(
        "--shell",
        choices=["powershell", "cmd"],
        default="powershell",
        help="Shell to use with --command. Ignored for argv execution.",
    )
    parser.add_argument(
        "--command",
        dest="command_string",
        help="Run a shell command string instead of argv execution.",
    )
    parser.add_argument(
        "--cwd",
        default=os.getcwd(),
        help="WSL working directory to map into Windows. Defaults to the current directory.",
    )
    parser.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Extra environment variable to inject into the Windows child process.",
    )
    parser.add_argument(
        "--json-out",
        help="Write the final JSON result to this WSL path as well as stdout.",
    )
    parser.add_argument(
        "--vs-dev",
        action="store_true",
        help="Bootstrap the child command through VsDevCmd.bat before execution.",
    )
    parser.add_argument(
        "--vs-devcmd",
        help="Optional explicit WSL or Windows path to VsDevCmd.bat.",
    )
    parser.add_argument(
        "--vswhere",
        help="Optional explicit WSL or Windows path to vswhere.exe.",
    )
    parser.add_argument(
        "--skip-arg-path-normalization",
        action="store_true",
        help="Do not rewrite local WSL-looking argv tokens into Windows paths.",
    )
    parser.add_argument(
        "command_argv",
        nargs=argparse.REMAINDER,
        help="Command argv to execute after --",
    )
    args = parser.parse_args(argv)
    if args.command_argv and args.command_argv[0] == "--":
        args.command_argv = args.command_argv[1:]
    if bool(args.command_string) == bool(args.command_argv):
        parser.error("provide either --command or argv after --")
    return args


def parse_env_assignments(values: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in values:
        if "=" not in item:
            raise WinExecError(f"invalid env assignment {item!r}; expected KEY=VALUE")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise WinExecError(f"invalid env assignment {item!r}; missing key")
        parsed[key] = value
    return parsed


def run_checked(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        check=True,
        capture_output=True,
        text=True,
    )


def decode_windows_text(data: bytes) -> str:
    if not data:
        return ""
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "cp936", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def wsl_to_windows_path(path: str | Path) -> str:
    value = str(path)
    result = run_checked(["wslpath", "-w", value])
    return result.stdout.strip()


def looks_like_windows_path(value: str) -> bool:
    return len(value) >= 3 and value[1] == ":" and value[2] in ("\\", "/")


def maybe_convert_user_path(value: str | None) -> str | None:
    if not value:
        return None
    if looks_like_windows_path(value) or value.startswith("\\\\"):
        return value
    candidate = Path(value)
    if candidate.exists():
        return wsl_to_windows_path(candidate.resolve())
    return value


def find_launcher(kind: str) -> Launcher:
    candidates = POWERSHELL_CANDIDATES if kind == "powershell" else CMD_CANDIDATES
    for candidate in candidates:
        if candidate.exists():
            return Launcher(kind=kind, wsl_path=candidate)
    raise WinExecError(f"could not find a Windows {kind} launcher in the standard locations")


def resolve_local_path_candidate(token: str, cwd: Path) -> Path | None:
    if looks_like_windows_path(token) or token.startswith("\\\\"):
        return None
    posix_token = token.replace("\\", "/")
    if posix_token.startswith("/"):
        candidate = Path(posix_token)
        return candidate.resolve() if candidate.exists() else None
    if posix_token in (".", ".."):
        return (cwd / posix_token).resolve()
    if posix_token.startswith("./") or posix_token.startswith("../") or "/" in posix_token:
        candidate = cwd / posix_token
        return candidate.resolve() if candidate.exists() else None
    candidate = cwd / posix_token
    if token.startswith("-") or token.startswith("/"):
        return None
    if candidate.exists() and bool(Path(posix_token).suffix):
        return candidate.resolve()
    return None


def normalize_embedded_arg_path(token: str, cwd: Path) -> str:
    if "=" not in token:
        return token
    prefix, value = token.split("=", 1)
    if not prefix or not (prefix.startswith("-") or prefix.startswith("/")):
        return token
    candidate = resolve_local_path_candidate(value, cwd)
    if candidate is None:
        return token
    return f"{prefix}={wsl_to_windows_path(candidate)}"


def normalize_argv_paths(argv: list[str], cwd: Path) -> list[str]:
    normalized: list[str] = []
    for token in argv:
        candidate = resolve_local_path_candidate(token, cwd)
        if candidate is not None:
            normalized.append(wsl_to_windows_path(candidate))
            continue
        normalized.append(normalize_embedded_arg_path(token, cwd))
    return normalized


def build_request(args: argparse.Namespace) -> dict[str, Any]:
    cwd_wsl = str(Path(args.cwd).resolve())
    cwd_windows = wsl_to_windows_path(cwd_wsl)
    helper_path = Path(__file__).with_name("invoke_win_exec.ps1")
    request: dict[str, Any] = {
        "cwd_wsl": cwd_wsl,
        "cwd_windows": cwd_windows,
        "env": parse_env_assignments(args.env),
        "vs_dev": bool(args.vs_dev),
        "vs_devcmd_path": maybe_convert_user_path(args.vs_devcmd),
        "vswhere_path": maybe_convert_user_path(args.vswhere),
        "helper_wsl": str(helper_path),
        "helper_windows": wsl_to_windows_path(helper_path),
    }
    if args.command_string:
        request["shell"] = args.shell
        request["command"] = args.command_string
    else:
        command_argv = list(args.command_argv)
        if not args.skip_arg_path_normalization:
            command_argv = normalize_argv_paths(command_argv, Path(cwd_wsl))
        request["command"] = command_argv
    return request


def write_json(path: str | Path, payload: dict[str, Any]) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def error_result(message: str, **extra: Any) -> dict[str, Any]:
    result = {
        "ok": False,
        "exit_code": 1,
        "stdout": "",
        "stderr": message,
        "warnings": [],
        "timing_ms": 0,
    }
    result.update(extra)
    return result


def invoke_windows_bridge(request: dict[str, Any]) -> dict[str, Any]:
    launcher = find_launcher("powershell")
    request_file = tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".json",
        prefix="win-exec-",
        encoding="utf-8",
        delete=False,
    )
    request_path = Path(request_file.name)
    try:
        json.dump(request, request_file)
        request_file.write("\n")
        request_file.close()
        windows_request_path = wsl_to_windows_path(request_path)
        command = [
            str(launcher.wsl_path),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            request["helper_windows"],
            "-RequestPath",
            windows_request_path,
        ]
        started = time.time()
        completed = subprocess.run(command, capture_output=True, text=False)
        elapsed_ms = int((time.time() - started) * 1000)
        stdout_text = decode_windows_text(completed.stdout)
        stderr_text = decode_windows_text(completed.stderr)
        if completed.returncode != 0 and not stdout_text.strip():
            return error_result(
                "Windows bridge execution failed before returning JSON",
                cwd_wsl=request["cwd_wsl"],
                cwd_windows=request["cwd_windows"],
                launcher=launcher.windows_path,
                command=request["command"],
                stderr=stderr_text.strip(),
                timing_ms=elapsed_ms,
            )
        stdout = stdout_text.strip()
        try:
            result = json.loads(stdout)
        except json.JSONDecodeError as exc:
            return error_result(
                f"failed to parse JSON from Windows bridge: {exc}",
                cwd_wsl=request["cwd_wsl"],
                cwd_windows=request["cwd_windows"],
                launcher=launcher.windows_path,
                command=request["command"],
                stdout=stdout_text,
                stderr=stderr_text,
                timing_ms=elapsed_ms,
            )
        result.setdefault("cwd_wsl", request["cwd_wsl"])
        result.setdefault("cwd_windows", request["cwd_windows"])
        result.setdefault("launcher", launcher.windows_path)
        result.setdefault("command", request["command"])
        result.setdefault("timing_ms", elapsed_ms)
        result.setdefault("warnings", [])
        return result
    finally:
        try:
            request_path.unlink(missing_ok=True)
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    try:
        request = build_request(args)
        result = invoke_windows_bridge(request)
    except WinExecError as exc:
        result = error_result(str(exc))
    except subprocess.CalledProcessError as exc:
        result = error_result(
            f"subprocess failed while preparing Windows execution: {' '.join(exc.cmd)}",
            stdout=exc.stdout or "",
            stderr=exc.stderr or "",
        )
    except Exception as exc:  # pragma: no cover - defensive fallback
        result = error_result(f"unexpected error: {exc}")

    if args.json_out:
        write_json(args.json_out, result)
    sys.stdout.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return int(result.get("exit_code", 1))


if __name__ == "__main__":
    raise SystemExit(main())
