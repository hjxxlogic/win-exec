# Path And Shell Rules

## Path Mapping

- Use `wslpath -w` to convert WSL paths into Windows paths.
- Expect Linux-home paths such as `/home/...` to map to UNC paths like `\\wsl.localhost\Ubuntu-18.04\...`.
- Expect `/mnt/c/...` paths to map to normal drive-letter paths such as `C:\...`.
- Prefer setting the Windows process working directory from the WSL cwd and let relative paths stay relative when possible.
- Convert absolute WSL paths before passing them to Windows tools.
- Convert relative filesystem paths that contain `/` when they refer to real local files or directories.
- The wrapper auto-converts standalone argv tokens that look like paths and conservative `option=value` forms such as `-DKEY=/mnt/e/...` or `--output=./file`.
- It still does not rewrite shell command strings or arbitrary embedded text fragments.

## Parsing Layers

- There are up to three parsing layers:
  - bash in WSL
  - `win_exec.py` argv normalization
  - the target Windows shell, if `--command` is used
- A path can be correct for Windows and still be broken before it reaches Windows if bash consumed backslashes first.
- Prefer reasoning about which layer owns each token before changing quoting.

## Shell Choice

- Use argv form for normal executable launches:
  - `python3 scripts/win_exec.py -- msbuild project.sln`
- Use `--command` only when the caller truly needs shell parsing:
  - PowerShell pipeline
  - cmd conditional operators
  - environment expansion inside the shell
- Prefer `--shell powershell` for PowerShell syntax.
- Prefer `--shell cmd` for `.bat`/`.cmd` syntax or `cmd.exe` built-ins.

## Quoting Rules

- Do not embed extra quotes around argv items unless the target program requires literal quotes.
- Treat `.bat` and `.cmd` files as cmd-backed entrypoints.
- Treat `.ps1` files as PowerShell-backed entrypoints.
- If a command fails only in shell-string form, retry with argv form.
- In bash argv form, prefer `E:/work/project` over `E:\work\project`.
- If you must use backslashes in bash argv form, quote the token:
  - `'E:\work\project'`
  - `"E:\\work\\project"`
- In PowerShell `--command` strings, prefer single-quoted Windows paths:
  - `python3 scripts/win_exec.py --shell powershell --command "Test-Path 'E:\work\project'"`
- In `cmd` `--command` strings, prefer double quotes:
  - `python3 scripts/win_exec.py --shell cmd --command "dir \"E:\work\project\""`
- Prefer split option/value tokens when a CLI accepts them:
  - good: `cmake -S E:/src/app -B E:/src/app/build`
  - weaker: `cmake -DROOT=E:/src/app`
  - supported: `cmake -DROOT=/mnt/e/src/app`
  - still unsupported in auto-conversion: shell snippets and non-`=` embedded path syntaxes

## Workspace Caveats

- Many Windows tools work fine against files under `\\wsl.localhost\...`, but some older tools behave better on drive-letter paths.
- If a tool rejects UNC paths, move the checkout under `/mnt/c/...` or use a Windows-side mirror of the repo.
- Do not assume path normalization fixes tool-specific UNC limitations.
