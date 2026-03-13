param(
    [Parameter(Mandatory = $true)]
    [string]$RequestPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Join-Path $env:SystemRoot "System32")

function ConvertTo-QuotedCommandLineArgument {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Value
    )

    if ($Value.Length -eq 0) {
        return '""'
    }

    if ($Value -notmatch '[\s"]') {
        return $Value
    }

    $builder = New-Object System.Text.StringBuilder
    [void]$builder.Append('"')
    $backslashes = 0
    foreach ($char in $Value.ToCharArray()) {
        if ($char -eq '\') {
            $backslashes += 1
            continue
        }
        if ($char -eq '"') {
            [void]$builder.Append(('\' * ($backslashes * 2 + 1)))
            [void]$builder.Append('"')
            $backslashes = 0
            continue
        }
        if ($backslashes -gt 0) {
            [void]$builder.Append(('\' * $backslashes))
            $backslashes = 0
        }
        [void]$builder.Append($char)
    }
    if ($backslashes -gt 0) {
        [void]$builder.Append(('\' * ($backslashes * 2)))
    }
    [void]$builder.Append('"')
    return $builder.ToString()
}

function ConvertTo-ArgumentLine {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$Arguments
    )

    if ($Arguments.Count -eq 0) {
        return ""
    }

    $quoted = foreach ($arg in $Arguments) {
        ConvertTo-QuotedCommandLineArgument -Value $arg
    }
    return [string]::Join(" ", $quoted)
}

function Get-DefaultVswhereCandidates {
    return @(
        "C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe",
        "C:\Program Files\Microsoft Visual Studio\Installer\vswhere.exe"
    )
}

function Get-DefaultVsDevCmdFallbacks {
    return @(
        "C:\Program Files\Microsoft Visual Studio\2022\Enterprise\Common7\Tools\VsDevCmd.bat",
        "C:\Program Files\Microsoft Visual Studio\2022\Professional\Common7\Tools\VsDevCmd.bat",
        "C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat",
        "C:\Program Files\Microsoft Visual Studio\2022\BuildTools\Common7\Tools\VsDevCmd.bat",
        "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\Common7\Tools\VsDevCmd.bat"
    )
}

function Resolve-CommandPath {
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet("powershell", "cmd")]
        [string]$Kind
    )

    if ($Kind -eq "powershell") {
        $candidates = @(
            "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
            "C:\Program Files\PowerShell\7\pwsh.exe"
        )
    } else {
        $candidates = @(
            "C:\Windows\System32\cmd.exe"
        )
    }

    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) {
            return $candidate
        }
    }

    throw "Could not find a Windows $Kind launcher."
}

function Resolve-VsDevCmdPath {
    param(
        [Parameter(Mandatory = $true)]
        [pscustomobject]$Request,
        [Parameter(Mandatory = $true)]
        [AllowEmptyCollection()]
        [System.Collections.Generic.List[string]]$Warnings
    )

    if ($Request.vs_devcmd_path) {
        if (Test-Path -LiteralPath $Request.vs_devcmd_path) {
            return $Request.vs_devcmd_path
        }
        $Warnings.Add("Explicit vs_devcmd_path was provided but not found.")
    }

    $vswhereCandidates = @()
    if ($Request.vswhere_path) {
        $vswhereCandidates += $Request.vswhere_path
    }
    $vswhereCandidates += Get-DefaultVswhereCandidates

    $vswherePath = $null
    foreach ($candidate in $vswhereCandidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate)) {
            $vswherePath = $candidate
            break
        }
    }

    if ($vswherePath) {
        $installationPath = & $vswherePath -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath 2>$null
        if ($LASTEXITCODE -eq 0 -and $installationPath) {
            $devCmd = Join-Path $installationPath.Trim() "Common7\Tools\VsDevCmd.bat"
            if (Test-Path -LiteralPath $devCmd) {
                return $devCmd
            }
            $Warnings.Add("vswhere located a Visual Studio installation but VsDevCmd.bat was missing.")
        } else {
            $Warnings.Add("vswhere did not find a Visual Studio installation with VC tools.")
        }
    } else {
        $Warnings.Add("vswhere.exe was not found in the standard locations.")
    }

    foreach ($fallback in Get-DefaultVsDevCmdFallbacks) {
        if (Test-Path -LiteralPath $fallback) {
            $Warnings.Add("Using fallback VsDevCmd.bat path because discovery was incomplete.")
            return $fallback
        }
    }

    return $null
}

function Get-BootstrappedEnvironment {
    param(
        [Parameter(Mandatory = $true)]
        [string]$VsDevCmdPath
    )

    $cmdPath = Resolve-CommandPath -Kind cmd
    $devCmdInvocation = '"' + $VsDevCmdPath + '" -no_logo && set'
    $lines = & $cmdPath /d /s /c $devCmdInvocation 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "VsDevCmd bootstrap failed: $($lines -join [Environment]::NewLine)"
    }

    $environment = @{}
    foreach ($line in $lines) {
        if ($line -match '^([^=]+)=(.*)$') {
            $environment[$matches[1]] = $matches[2]
        }
    }
    return $environment
}

function Invoke-ChildProcess {
    param(
        [Parameter(Mandatory = $true)]
        [string]$FileName,
        [Parameter(Mandatory = $true)]
        [string]$Arguments,
        [Parameter(Mandatory = $true)]
        [string]$WorkingDirectory,
        [Parameter(Mandatory = $true)]
        [hashtable]$Environment
    )

    if ($WorkingDirectory.StartsWith("\\")) {
        $WorkingDirectory = Join-Path $env:SystemRoot "System32"
    }

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FileName
    $psi.Arguments = $Arguments
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true

    foreach ($entry in $Environment.GetEnumerator()) {
        $psi.Environment[$entry.Key] = [string]$entry.Value
    }

    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $psi
    [void]$process.Start()
    $stdout = $process.StandardOutput.ReadToEnd()
    $stderr = $process.StandardError.ReadToEnd()
    $process.WaitForExit()

    return [pscustomobject]@{
        ExitCode = $process.ExitCode
        StdOut = $stdout
        StdErr = $stderr
        FileName = $FileName
        Arguments = $Arguments
    }
}

function Resolve-Invocation {
    param(
        [Parameter(Mandatory = $true)]
        [pscustomobject]$Request
    )

    if ($Request.command -is [string]) {
        if ($Request.shell -eq "cmd") {
            return [pscustomobject]@{
                FileName = Resolve-CommandPath -Kind cmd
                Arguments = '/d /s /c "' + $Request.command.Replace('"', '\"') + '"'
            }
        }
        return [pscustomobject]@{
            FileName = Resolve-CommandPath -Kind powershell
            Arguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command ' + (ConvertTo-QuotedCommandLineArgument -Value $Request.command)
        }
    }

    if ($Request.command.Count -lt 1) {
        throw "Command argv was empty."
    }

    $argv = @($Request.command)
    $fileName = [string]$argv[0]
    $ext = [System.IO.Path]::GetExtension($fileName).ToLowerInvariant()
    $rest = @()
    if ($argv.Count -gt 1) {
        $rest = @($argv[1..($argv.Count - 1)])
    }

    if ($ext -eq ".bat" -or $ext -eq ".cmd") {
        $line = ConvertTo-ArgumentLine -Arguments $argv
        return [pscustomobject]@{
            FileName = Resolve-CommandPath -Kind cmd
            Arguments = '/d /s /c "' + $line.Replace('"', '\"') + '"'
        }
    }

    if ($ext -eq ".ps1") {
        $argumentLine = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File ' + (ConvertTo-QuotedCommandLineArgument -Value $fileName)
        if ($rest.Count -gt 0) {
            $argumentLine += " " + (ConvertTo-ArgumentLine -Arguments $rest)
        }
        return [pscustomobject]@{
            FileName = Resolve-CommandPath -Kind powershell
            Arguments = $argumentLine
        }
    }

    return [pscustomobject]@{
        FileName = $fileName
        Arguments = ConvertTo-ArgumentLine -Arguments $rest
    }
}

try {
    $request = Get-Content -LiteralPath $RequestPath -Raw | ConvertFrom-Json
    $warnings = New-Object 'System.Collections.Generic.List[string]'
    $environment = @{}

    if (-not (Test-Path -LiteralPath $request.cwd_windows)) {
        throw "Working directory does not exist on Windows: $($request.cwd_windows)"
    }

    if ($request.vs_dev) {
        $vsDevCmdPath = Resolve-VsDevCmdPath -Request $request -Warnings $warnings
        if (-not $vsDevCmdPath) {
            throw "Visual Studio bootstrap was requested but VsDevCmd.bat could not be discovered."
        }
        $environment = Get-BootstrappedEnvironment -VsDevCmdPath $vsDevCmdPath
    } else {
        $vsDevCmdPath = $null
    }

    if ($request.env) {
        foreach ($property in $request.env.PSObject.Properties) {
            $environment[$property.Name] = [string]$property.Value
        }
    }

    if ($request.cwd_windows.StartsWith("\\")) {
        $warnings.Add("UNC working directory detected; child processes start from a local Windows directory, so prefer absolute input paths.")
    }

    $invocation = Resolve-Invocation -Request $request
    $start = [System.Diagnostics.Stopwatch]::StartNew()
    $child = Invoke-ChildProcess -FileName $invocation.FileName -Arguments $invocation.Arguments -WorkingDirectory $request.cwd_windows -Environment $environment
    $start.Stop()

    $result = [ordered]@{
        ok = ($child.ExitCode -eq 0)
        exit_code = $child.ExitCode
        stdout = $child.StdOut
        stderr = $child.StdErr
        cwd_wsl = $request.cwd_wsl
        cwd_windows = $request.cwd_windows
        launcher = Resolve-CommandPath -Kind powershell
        vs_devcmd_path = $vsDevCmdPath
        command = $request.command
        timing_ms = [int]$start.ElapsedMilliseconds
        warnings = @($warnings)
        child_file = $child.FileName
        child_arguments = $child.Arguments
    }
    $result | ConvertTo-Json -Depth 8 -Compress
} catch {
    $details = $_ | Out-String
    $failure = [ordered]@{
        ok = $false
        exit_code = 1
        stdout = ""
        stderr = ($_.Exception.Message + [Environment]::NewLine + $details.Trim())
        cwd_wsl = $null
        cwd_windows = $null
        launcher = $null
        vs_devcmd_path = $null
        command = $null
        timing_ms = 0
        warnings = @()
    }
    $failure | ConvertTo-Json -Depth 8 -Compress
    exit 1
}
