---
name: win-exec
description: Execute Windows-host commands from WSL2 through a bundled bridge, including Visual Studio, MSVC, MSBuild, devenv, batch files, and other Windows-only tooling. Use when Codex is running in WSL but needs to build, test, inspect, or launch tools on Windows, especially for Visual Studio toolchain bootstrap, path conversion, and Windows/WSL interoperability troubleshooting.
---

# Win Exec

Use this skill when work is happening in WSL2 but the real command must run on the Windows host.

## Required Flow

1. Classify the request as one of:
   - raw Windows execution
   - Visual Studio or MSVC-backed execution
   - CMake configure/build, especially projects that also depend on a specific Windows Python environment
   - troubleshooting for path mapping, shell quoting, or toolchain discovery
2. Prefer the bundled `scripts/win_exec.py` wrapper over handwritten `powershell.exe` one-liners.
3. Resolve the working directory from WSL to Windows before execution.
4. If the command needs Visual Studio or MSVC tools, run with `--vs-dev` so the wrapper auto-discovers `vswhere.exe` and `VsDevCmd.bat`.
5. For CMake projects, inspect the top-level `CMakeLists.txt` first for `find_package(Python...)`, `nanobind`, `pybind11`, or other host-installed dependencies before picking the configure command.
6. For Python-backed CMake builds, verify the intended Windows interpreter explicitly and pass it into CMake with cache entries such as `Python3_EXECUTABLE`, `Python_EXECUTABLE`, and dependency-specific hints like `nanobind_DIR` when needed.
7. Detect whether the project already has an intended build directory and prefer reusing that directory unless the user asks for a new one or the existing cache is clearly unusable for the requested toolchain/environment.
8. Keep the result structured. Read the JSON fields instead of scraping mixed shell output.
9. If execution fails before the child command starts, inspect the structured error and read the troubleshooting reference instead of guessing.
10. If the failure is clearly about quoting, shell choice, or path mapping, read `references/path-and-shell-rules.md`.
11. If the failure is about Visual Studio discovery or toolchain setup, read `references/visual-studio-bootstrap.md`.

## Quick Start

Run a Windows executable directly from WSL:

```bash
python3 scripts/win_exec.py -- cmd.exe /c echo hello
```

Run a PowerShell command string on Windows:

```bash
python3 scripts/win_exec.py --shell powershell --command "Get-ChildItem Env:Path"
```

Run an MSBuild command with Visual Studio environment bootstrap:

```bash
python3 scripts/win_exec.py --vs-dev -- msbuild .\\MySolution.sln /t:Build /p:Configuration=Debug
```

Run a batch file stored in the WSL workspace:

```bash
python3 scripts/win_exec.py -- ./tools/build.cmd
```

Configure a Windows CMake project against a specific Windows venv:

```bash
python3 scripts/win_exec.py --vs-dev -- cmake -S E:/src/app -B E:/src/app/build -G "Visual Studio 17 2022" -A x64 -D Python3_EXECUTABLE=E:/venv314/Scripts/python.exe -D Python_EXECUTABLE=E:/venv314/Scripts/python.exe
```

## Execution Rules

- Treat `scripts/win_exec.py` as the WSL entrypoint and `scripts/invoke_win_exec.ps1` as the Windows-side helper.
- Prefer `--command` only for real shell snippets. Prefer argv form after `--` for normal process execution.
- Distinguish the parsing layers:
  - The Linux shell parses your command first.
  - `win_exec.py` can normalize standalone argv path tokens.
  - If you use `--command`, the Windows shell parses the string again.
- When invoking Windows programs from bash argv, prefer forward-slash paths like `E:/work/project` or quote backslash paths so bash does not eat them. Bare `E:\work\project` is unsafe in bash.
- Leave relative paths relative when Windows can resolve them from `--cwd`. Convert absolute WSL paths and relative filesystem paths that contain `/` and exist locally.
- Automatic argv path normalization covers standalone path tokens and conservative `option=value` forms such as `-DKEY=/mnt/e/...` or `--flag=./path`. It still does not rewrite shell command strings or arbitrary embedded text.
- Do not assume Windows executables are on the WSL `PATH`. The wrapper discovers standard absolute launcher paths itself.
- Do not hand-roll Visual Studio environment setup. Use `--vs-dev` unless the user explicitly needs a custom bootstrap path.
- For CMake configure/build flows, prefer absolute Windows source/build paths so the child process does not depend on the wrapper's UNC working directory behavior.
- For CMake and similar CLIs, prefer split option/value pairs like `-S E:/src/app -B E:/src/app/build` instead of embedding paths into a single token when you want the invocation to stay unambiguous.
- In PowerShell `--command` strings, prefer single-quoted Windows paths like `'E:\work\project'`. In `cmd` command strings, prefer double quotes like `"E:\work\project"`.
- If CMake reports a missing Python package config, do not blindly retry. First verify which Windows interpreter was selected and whether the required module can answer queries like `python -m nanobind --cmake_dir`.
- Treat `stdout`, `stderr`, `exit_code`, `warnings`, and `vs_devcmd_path` in the JSON result as the source of truth.

## Common Routes

| Request | Action |
| --- | --- |
| Build with `cl`, `link`, `msbuild`, or `devenv` | Run `scripts/win_exec.py --vs-dev -- ...` |
| Run a Windows-only CLI from WSL | Run `scripts/win_exec.py -- ...` |
| Execute a PowerShell snippet on Windows | Run `scripts/win_exec.py --shell powershell --command "..."` |
| Execute a batch file or cmd snippet | Run `scripts/win_exec.py --shell cmd --command "..."` or pass the `.bat` path as argv |
| Configure/build a Windows CMake project that embeds Python | Inspect `CMakeLists.txt`, verify the intended Windows Python, reuse the project's existing build directory when appropriate, then run `scripts/win_exec.py --vs-dev -- cmake ... -D Python3_EXECUTABLE=...` and add dependency hints such as `nanobind_DIR` if configure shows they are required |
| Diagnose path conversion or quoting issues | Read `references/path-and-shell-rules.md` |
| Diagnose missing Visual Studio bootstrap | Read `references/visual-studio-bootstrap.md` |

## Output Contract

Expect JSON output with at least:

- `ok`
- `exit_code`
- `stdout`
- `stderr`
- `cwd_wsl`
- `cwd_windows`
- `launcher`
- `vs_devcmd_path`
- `command`
- `timing_ms`
- `warnings`

Use these fields to decide next steps. Do not infer success from the absence of visible terminal noise.
