# Visual Studio Bootstrap

## Default Discovery Order

The bundled helper should resolve the Visual Studio developer environment in this order:

1. Explicit `--vs-devcmd` path if the caller provides one
2. `vswhere.exe` query for the latest installation with VC tools
3. Common fallback locations under `Program Files` and `Program Files (x86)`

## Expected Behavior

- `--vs-dev` should bootstrap the command through `VsDevCmd.bat`.
- The helper should capture the environment after `VsDevCmd.bat` runs and apply it to the real child process.
- The JSON result should include `vs_devcmd_path` so callers can confirm what was used.

## Common Failures

### `vswhere.exe` not found

- Verify the Visual Studio Installer exists.
- If Visual Studio is installed in a nonstandard location, pass an explicit `--vs-devcmd` path.

### VC tools not discovered

- Ensure the installation includes the C++ toolset.
- Check whether the requested workload is actually installed.

### `VsDevCmd.bat` path exists but bootstrap fails

- Run the same path manually in a Windows shell to inspect the actual batch error.
- Check for installation corruption or partially removed workloads.

### Command still cannot find `cl` or `msbuild`

- Inspect `stderr`, `warnings`, and `vs_devcmd_path` in the JSON result.
- Confirm the command ran with `--vs-dev`.
- Confirm the tool exists in the Visual Studio installation or on PATH after bootstrap.
