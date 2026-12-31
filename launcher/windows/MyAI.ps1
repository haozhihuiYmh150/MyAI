$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$TmpDir = if ($env:MYAI_TMP_DIR) { $env:MYAI_TMP_DIR } else { Join-Path $Root ".myai\tmp" }
New-Item -ItemType Directory -Force -Path $TmpDir | Out-Null
$env:TEMP = $TmpDir
$env:TMP = $TmpDir
$SessionId = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH-mm-ssZ") + "-" + ([guid]::NewGuid().ToString("N").Substring(0, 8))
$LogRoot = if ($env:MYAI_LOG_ROOT) { $env:MYAI_LOG_ROOT } else { Join-Path $Root "logs" }
$Session = Join-Path $LogRoot $SessionId
New-Item -ItemType Directory -Force -Path $Session | Out-Null
$Log = Join-Path $Session "launcher.log"

function Log([string]$message) {
    Add-Content -Path $Log -Value $message
    Write-Host $message
}

function Get-Ms {
    return [int64]((Get-Date).ToUniversalTime() - [datetime]'1970-01-01T00:00:00Z').TotalMilliseconds
}

function Fail([string]$code) {
    Log "error=$code"
    $json = @{ code = $code } | ConvertTo-Json -Compress
    [System.IO.File]::WriteAllText((Join-Path $Session "error.json"), $json, (New-Object System.Text.UTF8Encoding($false)))
    exit 1
}

$LaunchStart = Get-Ms

function Find-One([string]$directory, [string]$name) {
    if (-not (Test-Path $directory)) { return $null }
    return Get-ChildItem -Path $directory -Recurse -File -Filter $name -ErrorAction SilentlyContinue | Select-Object -First 1
}

function Test-AgentTool([string]$prompt, [string]$tool, [string]$expected) {
    $stdoutPath = Join-Path $Session "opencode-$tool.stdout.log"
    $stderrPath = Join-Path $Session "opencode-$tool.stderr.log"
    $summaryPath = Join-Path $Session "opencode-$tool.summary.json"
    $started = Get-Ms
    # A fixed title skips the extra title inference on the single smoke-test slot.
    $agentArgs = @("run", "--pure", "--auto", "--format", "json", "--model", "llama.cpp/$Alias", "--title", "myai-smoke-$tool")
    if ($env:MYAI_DEBUG) { $agentArgs += @("--print-logs", "--log-level", "DEBUG") }
    $agentArgs += $prompt
    $previousErrorAction = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Opencode.FullName @agentArgs 1> $stdoutPath 2> $stderrPath
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousErrorAction
    }
    $elapsed = (Get-Ms) - $started
    $output = @(Get-Content -LiteralPath $stdoutPath -ErrorAction SilentlyContinue)
    $jsonCount = 0
    $toolCount = 0
    $completedCount = 0
    $matched = $false
    $toolStatuses = @()
    foreach ($line in $output) {
        if ($line -notmatch '^\s*\{') { continue }
        try { $event = $line | ConvertFrom-Json } catch { continue }
        $jsonCount += 1
        if ($event.type -ne "tool_use") { continue }
        $toolCount += 1
        $part = $event.part
        if ($null -ne $part -and $null -ne $part.state) {
            $toolStatuses += "$($part.tool):$($part.state.status)"
        } else {
            $toolStatuses += "unknown"
        }
        if ($null -eq $part -or $part.tool -ne $tool -or $null -eq $part.state) { continue }
        if ($part.state.status -ne "completed") { continue }
        $completedCount += 1
        if (([string]$part.state.output).Contains($expected)) { $matched = $true; break }
    }
    $reason = "ok"
    if ($exitCode -ne 0) { $reason = "exit_code_$exitCode" }
    elseif (-not $matched -and $completedCount -eq 0) { $reason = "tool_not_completed" }
    elseif (-not $matched) { $reason = "tool_output_mismatch" }
    $stdoutBytes = if (Test-Path $stdoutPath) { (Get-Item -LiteralPath $stdoutPath).Length } else { 0 }
    $stderrBytes = if (Test-Path $stderrPath) { (Get-Item -LiteralPath $stderrPath).Length } else { 0 }
    $stdoutTail = ""
    if ($stdoutBytes -gt 0) {
        $stdoutLines = @(Get-Content -LiteralPath $stdoutPath -ErrorAction SilentlyContinue | Select-Object -Last 20)
        $stdoutTail = $stdoutLines -join "`n"
    }
    $stderrTail = ""
    if ($stderrBytes -gt 0) {
        $stderrLines = @(Get-Content -LiteralPath $stderrPath -ErrorAction SilentlyContinue | Select-Object -Last 20)
        $stderrTail = $stderrLines -join "`n"
    }
    $summary = [ordered]@{
        tool = $tool
        exit_code = $exitCode
        elapsed_ms = $elapsed
        json_events = $jsonCount
        tool_events = $toolCount
        tool_statuses = $toolStatuses
        completed_matching_tool_events = $completedCount
        matched = $matched
        reason = $reason
        stdout_bytes = $stdoutBytes
        stderr_bytes = $stderrBytes
        stdout_tail = $stdoutTail
        stderr_tail = $stderrTail
    }
    [System.IO.File]::WriteAllText($summaryPath, ($summary | ConvertTo-Json -Depth 5), (New-Object System.Text.UTF8Encoding($false)))
    Log "agent_tool_result tool=$tool exit_code=$exitCode elapsed_ms=$elapsed json_events=$jsonCount tool_events=$toolCount matched=$matched reason=$reason"
    return ($exitCode -eq 0 -and $matched)
}
function Set-LlamaLibPath([System.IO.FileInfo]$llama) {
    $llamaDir = Split-Path -Parent $llama.FullName
    $dirs = @($llamaDir)
    $cudaDirs = Get-ChildItem -Path $llamaDir -Recurse -File -Filter "cudart64*.dll" -ErrorAction SilentlyContinue | Select-Object -ExpandProperty DirectoryName -Unique
    if ($cudaDirs) { $dirs += $cudaDirs }
    $env:PATH = (($dirs | Select-Object -Unique) -join ";") + ";" + $env:PATH
}

function Start-Llama([string]$backend, [System.IO.FileInfo]$llama, [string]$ngl, [string]$fit, [int]$timeoutSeconds, [int]$context) {
    Set-LlamaLibPath $llama
    $llamaLog = Join-Path $RuntimeRoot "llama-server.log"
    $llamaErr = Join-Path $RuntimeRoot "llama-server.err.log"
    # Start-Process joins ArgumentList with spaces, so preserve quotes around paths.
    $cmdArgs = @("-m", "`"$ModelPath`"", "--alias", $Alias, "-np", "1", "-ngl", $ngl, "--fit", $fit, "-t", "$Threads")
    if ($context -gt 0) { $cmdArgs += @("-c", "$context") }
    if ($KvType -and $KvType -ne "f16") { $cmdArgs += @("-ctk", $KvType, "-ctv", $KvType) }
    if ($SpecType) { $cmdArgs += @("--spec-type", $SpecType, "--spec-draft-n-max", "$SpecDraftN") }
    if ($DraftPath) { $cmdArgs += @("--spec-draft-model", "`"$DraftPath`"") }
    $cmdArgs += @("--log-jsonl", "--log-timestamps", "--metrics", "--host", "127.0.0.1", "--port", "$Port")
    $script:Process = Start-Process -FilePath $llama.FullName -ArgumentList $cmdArgs -PassThru -WindowStyle Hidden -RedirectStandardOutput $llamaLog -RedirectStandardError $llamaErr
    $ready = $false
    $deadline = (Get-Date).AddSeconds($timeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if ($script:Process.HasExited) { break }
        try {
            $health = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
            if ($health.Content -match '"status"\s*:\s*"ok"') { $ready = $true; break }
        } catch {}
        Start-Sleep -Seconds 1
    }
    if (-not $ready) {
        if ($script:Process -and -not $script:Process.HasExited) {
            Stop-Process -Id $script:Process.Id -Force -ErrorAction SilentlyContinue
            $script:Process.WaitForExit()
        }
        $script:Process = $null
        return $false
    }
    return $true
}

function Stop-WebProcess {
    if ($script:WebProcess -and -not $script:WebProcess.HasExited) {
        Stop-Process -Id $script:WebProcess.Id -Force -ErrorAction SilentlyContinue
        try { $script:WebProcess.WaitForExit() } catch {}
    }
    $script:WebProcess = $null
}

function Start-WebUi([int]$port) {
    $webOut = Join-Path $Session "opencode-web.out.log"
    $webErr = Join-Path $Session "opencode-web.err.log"
    $webArgs = @("web", "--pure", "--hostname", "127.0.0.1", "--port", "$port")
    $script:WebProcess = Start-Process -FilePath $Opencode.FullName -ArgumentList $webArgs -WorkingDirectory $Workspace -PassThru -WindowStyle Hidden -RedirectStandardOutput $webOut -RedirectStandardError $webErr
    $started = Get-Ms
    $timeout = if ($env:MYAI_WEB_START_TIMEOUT) { [int]$env:MYAI_WEB_START_TIMEOUT } else { 30 }
    $deadline = (Get-Date).AddSeconds($timeout)
    $ready = $false
    while ((Get-Date) -lt $deadline) {
        if (-not $script:WebProcess -or $script:WebProcess.HasExited) { break }
        try {
            $resp = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$port/" -TimeoutSec 2
            if ($resp.StatusCode -eq 200 -and $resp.Content -match '<html|<!doctype html') {
                $ready = $true
                break
            }
        } catch {}
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) {
        Log "web_ui_failed"
        Stop-WebProcess
        return $false
    }
    Log "web_ui_ready"
    Log "bench_web_ready_ms=$((Get-Ms) - $started)"
    Write-Host "MyAI Web UI: http://127.0.0.1:$port/"
    return $true
}

$EnvMinDram = $env:MYAI_MIN_DRAM_GB
$EnvCpuMinDram = $env:MYAI_CPU_MIN_DRAM_GB
$EnvMinVram = $env:MYAI_MIN_VRAM_GB
$EnvKvType = $env:MYAI_KV_CACHE_TYPE
$EnvMap = @{}
$EnvPath = Join-Path $Root "runtime.env"
if (-not (Test-Path $EnvPath)) { $EnvPath = Join-Path $Root "config\runtime.env" }
if (Test-Path $EnvPath) {
    foreach ($line in Get-Content -Path $EnvPath) {
        if ($line -match '^([^=]+)=(.*)$') {
            $EnvMap[$matches[1]] = $matches[2]
        }
    }
}

$WorkspaceFile = Join-Path $Root "config\workspace"
$script:PickerUnavailable = $false
$script:PickerCancelled = $false

function Read-WorkspaceFile {
    if (-not (Test-Path $WorkspaceFile)) { return $null }
    foreach ($line in Get-Content -Path $WorkspaceFile -ErrorAction SilentlyContinue) {
        $value = $line.Trim().TrimStart([char]0xFEFF)
        if (-not $value -or $value.StartsWith("#")) { continue }
        return $value
    }
    return $null
}

function Resolve-WorkspacePath([string]$path) {
    $value = [Environment]::ExpandEnvironmentVariables($path.Trim())
    $profileDir = [Environment]::GetFolderPath("UserProfile")
    if ($value -eq "~") { $value = $profileDir }
    elseif ($value.StartsWith("~/") -or $value.StartsWith("~\")) { $value = Join-Path $profileDir $value.Substring(2) }
    if (-not [System.IO.Path]::IsPathRooted($value)) { $value = Join-Path $Root $value }
    try { return [System.IO.Path]::GetFullPath($value) } catch { return $value }
}

function Save-Workspace([string]$path) {
    $configDir = Split-Path -Parent $WorkspaceFile
    New-Item -ItemType Directory -Force -Path $configDir | Out-Null
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($WorkspaceFile, "$path`n", $utf8)
}

function Select-WorkspaceFolder {
    $script:PickerUnavailable = $false
    $script:PickerCancelled = $false
    if (-not [Environment]::UserInteractive) {
        $script:PickerUnavailable = $true
        return $null
    }
    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
        $dialog.Description = "选择 MyAI 工作区"
        $dialog.ShowNewFolderButton = $true
        $initial = Join-Path $Root "workspace"
        if (-not (Test-Path $initial)) { $initial = [Environment]::GetFolderPath("MyDocuments") }
        if ($initial -and (Test-Path $initial)) { $dialog.SelectedPath = $initial }
        $result = $dialog.ShowDialog()
        if ($result -eq [System.Windows.Forms.DialogResult]::OK -and $dialog.SelectedPath) {
            return $dialog.SelectedPath
        }
        $script:PickerCancelled = $true
        return $null
    } catch {
        $script:PickerUnavailable = $true
        return $null
    }
}

if ($env:MYAI_PICK_WORKSPACE -eq "1") {
    $selected = Select-WorkspaceFolder
    if ($selected) {
        $resolved = Resolve-WorkspacePath $selected
        if (-not (Test-Path -PathType Container -Path $resolved)) { Fail "WORKSPACE_NOT_FOUND" }
        Save-Workspace $resolved
        Log "workspace_saved"
        exit 0
    }
    if ($script:PickerCancelled) { Log "workspace_picker_cancelled"; exit 0 }
    Fail "WORKSPACE_PICKER_UNAVAILABLE"
}

$WorkspaceSource = "default"
$Workspace = Join-Path $Root "workspace"
$configuredWorkspace = $null
if ($env:MYAI_WORKSPACE) {
    $configuredWorkspace = $env:MYAI_WORKSPACE
    $WorkspaceSource = "env"
} else {
    $fileWorkspace = Read-WorkspaceFile
    if ($fileWorkspace) {
        $configuredWorkspace = $fileWorkspace
        $WorkspaceSource = "config"
    }
}
if ($configuredWorkspace) {
    $Workspace = Resolve-WorkspacePath $configuredWorkspace
    if (-not (Test-Path -PathType Container -Path $Workspace)) { Fail "WORKSPACE_NOT_FOUND" }
} elseif ([string]::IsNullOrEmpty($env:MYAI_CHECK) -and [string]::IsNullOrEmpty($env:CI)) {
    $selected = Select-WorkspaceFolder
    if ($selected) {
        $candidate = Resolve-WorkspacePath $selected
        if (Test-Path -PathType Container -Path $candidate) {
            $Workspace = $candidate
            $WorkspaceSource = "picker"
            Save-Workspace $Workspace
        } else {
            Log "workspace_picker_invalid"
        }
    } elseif ($script:PickerCancelled) {
        Log "workspace_picker_cancelled"
    }
}
Log "workspace_source=$WorkspaceSource"
if (-not (Test-Path -PathType Container -Path $Workspace)) {
    New-Item -ItemType Directory -Force -Path $Workspace | Out-Null
}
$ModelFile = $EnvMap["MYAI_MODEL_FILENAME"]
if (-not $ModelFile) { Fail "RUNTIME_ENV_MISSING" }
$ModelRoot = if (Test-Path (Join-Path $Root $ModelFile)) { $Root } else { Join-Path $Root "models" }
$ModelPath = Join-Path $ModelRoot $ModelFile
$Alias = if ($EnvMap["MYAI_MODEL_ALIAS"]) { $EnvMap["MYAI_MODEL_ALIAS"] } else { "myai-ornith-9b-q4" }
$MinDram = if ($EnvMinDram) { [double]$EnvMinDram } elseif ($EnvMap["MYAI_MIN_DRAM_GB"]) { [double]$EnvMap["MYAI_MIN_DRAM_GB"] } else { 16.0 }
$CpuMinDram = if ($EnvCpuMinDram) { [double]$EnvCpuMinDram } elseif ($EnvMap["MYAI_CPU_MIN_DRAM_GB"]) { [double]$EnvMap["MYAI_CPU_MIN_DRAM_GB"] } elseif ($EnvMinDram) { [double]$EnvMinDram } else { $MinDram }
$MinVram = if ($EnvMinVram) { [double]$EnvMinVram } elseif ($EnvMap["MYAI_MIN_VRAM_GB"]) { [double]$EnvMap["MYAI_MIN_VRAM_GB"] } else { 8.0 }
$KvType = if ($EnvKvType) { $EnvKvType } else { $EnvMap["MYAI_KV_CACHE_TYPE"] }
$SpecType = $EnvMap["MYAI_SPEC_TYPE"]
$SpecDraftN = if ($EnvMap["MYAI_SPEC_DRAFT_N_MAX"]) { $EnvMap["MYAI_SPEC_DRAFT_N_MAX"] } else { "3" }
$SpecDraftModel = $EnvMap["MYAI_SPEC_DRAFT_MODEL"]

if ($EnvMap["MYAI_MODEL_SHARDS"]) {
    foreach ($shard in $EnvMap["MYAI_MODEL_SHARDS"].Split(",")) {
        if (-not (Test-Path (Join-Path $ModelRoot $shard))) { Fail "MODEL_MISSING" }
    }
}
if (-not (Test-Path $ModelPath)) { Fail "MODEL_MISSING" }
$DraftPath = ""
if ($SpecDraftModel) {
    $DraftPath = Join-Path $ModelRoot $SpecDraftModel
    if (-not (Test-Path $DraftPath)) { Fail "DRAFT_MODEL_MISSING" }
}

if ((Test-Path (Join-Path $Root "runtime\llama")) -and (Test-Path (Join-Path $Root "runtime\opencode")) -and (Test-Path (Join-Path $Root "runtime\rg"))) {
    $RuntimeRoot = $Root
} else {
    $RuntimeBase = if ($env:MYAI_RUNTIME_DIR) { $env:MYAI_RUNTIME_DIR } else { Join-Path $Root ".myai\runtime" }
    $RuntimeId = $EnvMap["MYAI_RUNTIME_ID"]
    if (-not $RuntimeId) { Fail "RUNTIME_ENV_MISSING" }
    $RuntimeCache = Join-Path $RuntimeBase $RuntimeId
    if (-not (Test-Path (Join-Path $RuntimeCache ".ready"))) {
        $RuntimeExtractStart = Get-Ms
        $RuntimeArchiveName = $EnvMap["MYAI_RUNTIME_ARCHIVE"]
        if (-not $RuntimeArchiveName) { Fail "RUNTIME_ENV_MISSING" }
        $RuntimeArchive = Join-Path $Root $RuntimeArchiveName
        if (-not (Test-Path $RuntimeArchive)) { Fail "RUNTIME_ARCHIVE_MISSING" }
        $ExpectedSha = $EnvMap["MYAI_RUNTIME_SHA256"]
        if ($ExpectedSha) {
            $ActualSha = (Get-FileHash -Algorithm SHA256 -Path $RuntimeArchive).Hash.ToLower()
            if ($ActualSha -ne $ExpectedSha.ToLower()) { Fail "RUNTIME_SHA256_MISMATCH" }
        }
        New-Item -ItemType Directory -Force -Path $RuntimeBase | Out-Null
        $TempRuntime = Join-Path $RuntimeBase (".tmp-" + [guid]::NewGuid().ToString("N"))
        New-Item -ItemType Directory -Force -Path $TempRuntime | Out-Null
        $Tar = Get-Command tar.exe -ErrorAction SilentlyContinue
        if (-not $Tar) { Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $TempRuntime; Fail "RUNTIME_EXTRACTOR_MISSING" }
        & $Tar.Source -xzf $RuntimeArchive -C $TempRuntime
        if ($LASTEXITCODE -ne 0) { Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $TempRuntime; Fail "RUNTIME_EXTRACT_FAILED" }
        if (-not ((Test-Path (Join-Path $TempRuntime "runtime\opencode")) -and (Test-Path (Join-Path $TempRuntime "runtime\rg")) -and ((Test-Path (Join-Path $TempRuntime "runtime\llama")) -or (Test-Path (Join-Path $TempRuntime "runtime\llama-cpu")) -or (Test-Path (Join-Path $TempRuntime "runtime\llama-cuda")) -or (Test-Path (Join-Path $TempRuntime "runtime\llama-metal"))))) {
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $TempRuntime
            Fail "RUNTIME_EXTRACT_FAILED"
        }
        New-Item -ItemType File -Force -Path (Join-Path $TempRuntime ".ready") | Out-Null
        if (Test-Path $RuntimeCache) { Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $RuntimeCache }
        Move-Item -Path $TempRuntime -Destination $RuntimeCache
        Log "runtime_extracted"
        Log "bench_runtime_extract_ms=$((Get-Ms) - $RuntimeExtractStart)"
    }
    $RuntimeRoot = $RuntimeCache
}

$LlamaCpu = Find-One (Join-Path $RuntimeRoot "runtime\llama-cpu") "llama-server.exe"
$LlamaGpu = Find-One (Join-Path $RuntimeRoot "runtime\llama-cuda") "llama-server.exe"
if (-not $LlamaCpu -and -not $LlamaGpu) {
    $LegacyLlama = Find-One (Join-Path $RuntimeRoot "runtime\llama") "llama-server.exe"
    if ($LegacyLlama) {
        $LlamaCpu = $LegacyLlama
        if (Get-ChildItem -Path (Split-Path -Parent $LegacyLlama.FullName) -Recurse -File -Filter "ggml-cuda.dll" -ErrorAction SilentlyContinue | Select-Object -First 1) {
            $LlamaGpu = $LegacyLlama
        }
    }
}
if (-not $LlamaCpu -and -not $LlamaGpu) { Fail "LLAMA_MISSING" }
if (-not $LlamaCpu) { $LlamaCpu = $LlamaGpu }
$Opencode = Find-One (Join-Path $RuntimeRoot "runtime\opencode") "opencode.exe"
$Rg = Find-One (Join-Path $RuntimeRoot "runtime\rg") "rg.exe"
if (-not $Opencode) { Fail "OPENCODE_MISSING" }
if (-not $Rg) { Fail "RIPGREP_MISSING" }

foreach ($key in @("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy")) {
    Remove-Item "Env:$key" -ErrorAction SilentlyContinue
}
$env:NO_PROXY = "127.0.0.1,localhost"
$env:no_proxy = "127.0.0.1,localhost"
$OfficePythonRoot = Join-Path $RuntimeRoot "runtime\office-python\python"
$OfficePython = Join-Path $OfficePythonRoot "python.exe"
$OfficeReady = (Test-Path $OfficePython) -and (Test-Path (Join-Path $OfficePythonRoot "Lib\site-packages\openpyxl")) -and (Test-Path (Join-Path $OfficePythonRoot "Lib\site-packages\docx"))
if ($OfficeReady) {
    $env:PATH = "$(Split-Path -Parent $Rg.FullName);$OfficePythonRoot;$OfficePythonRoot\Scripts;$env:PATH"
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONNOUSERSITE = "1"
    Log "office_python_ready"
} else {
    $OfficePython = $null
    $env:PATH = "$(Split-Path -Parent $Rg.FullName);$env:PATH"
    Log "office_python_unavailable"
}

$Cores = [Environment]::ProcessorCount
$Threads = if ($env:MYAI_THREADS) { [int]$env:MYAI_THREADS } else { [Math]::Max(1, [Math]::Min(16, [int]($Cores / 2))) }
$AvailGb = 0.0
try {
    $AvailGb = [math]::Round(((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1048576), 2)
} catch {
    $AvailGb = 0.0
}
if ($AvailGb -lt $CpuMinDram) { Fail "INSUFFICIENT_DRAM" }

$GpuMode = ""
$GpuIndex = $null
$BestFree = 0.0
if ($LlamaGpu) {
    $HasCuda = [bool](Get-ChildItem -Path (Split-Path -Parent $LlamaGpu.FullName) -Recurse -File -Filter "ggml-cuda.dll" -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($HasCuda) {
        $NvidiaSmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
        $lines = @()
        if ($NvidiaSmi) {
            try {
                $lines = @(& $NvidiaSmi.Source --query-gpu=index,memory.free --format=csv,noheader,nounits 2>$null)
            } catch {
                $lines = @()
            }
        }
        foreach ($line in $lines) {
            $parts = $line -split ','
            if ($parts.Count -ge 2) {
                try {
                    $idx = $parts[0].Trim()
                    $free = [double]$parts[1].Trim()
                    if ($free -gt $BestFree) {
                        $BestFree = $free
                        $GpuIndex = $idx
                    }
                } catch {}
            }
        }
        if ($null -ne $GpuIndex -and ($BestFree / 1024) -ge $MinVram) {
            $GpuMode = "cuda"
        }
    }
    if ($GpuMode -ne "cuda") {
        $GpuIndex = $null
        $BestFree = 0.0
        Log "cuda_unavailable"
    }
}

$ModelContextMax = if ($EnvMap["MYAI_MODEL_CONTEXT"]) { [int]$EnvMap["MYAI_MODEL_CONTEXT"] } else { 0 }
$EnvContext = if ($env:MYAI_CONTEXT) { $env:MYAI_CONTEXT } elseif ($EnvMap["MYAI_CONTEXT"]) { $EnvMap["MYAI_CONTEXT"] } else { $null }
function Select-MyaiContext {
    if (-not $EnvContext -or "$EnvContext" -eq "0") { return 0 }
    $contextScript = Join-Path $Root "myai_context.py"
    $python = $OfficePython
    if (-not $python) {
        $py = Get-Command python.exe -ErrorAction SilentlyContinue
        if ($py) { $python = $py.Source }
    }
    if ($python -and (Test-Path $contextScript)) {
        $cliArgs = @($contextScript, "--model", $ModelPath, "--override", "$EnvContext")
        try {
            $out = & $python @cliArgs 2>$null
            if ($LASTEXITCODE -eq 0 -and "$out" -match '^\d+$') { return [int]$out }
        } catch {}
    }
    if ($ModelContextMax -le 0) { return 0 }
    $raw = ([string]$EnvContext).Trim().ToLower()
    $mult = 1
    if ($raw.EndsWith("k")) { $mult = 1024; $raw = $raw.Substring(0, $raw.Length - 1) }
    elseif ($raw.EndsWith("m")) { $mult = 1048576; $raw = $raw.Substring(0, $raw.Length - 1) }
    $target = 0
    try { $target = [int]([double]$raw * $mult) } catch { $target = 0 }
    if ($target -le 0) { return 0 }
    if ($target -gt $ModelContextMax) { $target = $ModelContextMax }
    return [int]$target
}
$ContextOverride = Select-MyaiContext
if ($EnvContext -and "$EnvContext" -ne "0" -and $ContextOverride -le 0) { Fail "CONTEXT_SELECTION_FAILED" }
Log "model_context_max=$(if ($ModelContextMax -gt 0) { $ModelContextMax } else { 'unknown' })"
Log "context_mode=$(if ($ContextOverride -gt 0) { 'override' } else { 'auto' })"
Log "context_override=$(if ($ContextOverride -gt 0) { $ContextOverride } else { 'auto' })"

$Hardware = [ordered]@{
    os = [ordered]@{ system = "Windows"; machine = $env:PROCESSOR_ARCHITECTURE }
    cpu = [ordered]@{ logical_cores = $Cores }
    dram_available_gb = $AvailGb
    gpu = [ordered]@{ selected_index = $GpuIndex; free_vram_gb = [math]::Round($BestFree / 1024, 2) }
}
$Selection = [ordered]@{
    model = if ($EnvMap["MYAI_MODEL_NAME"]) { $EnvMap["MYAI_MODEL_NAME"] } else { "ornith-9b-q4" }
    filename = $ModelFile
    threads = $Threads
    gpu_layers = if ($GpuMode) { -1 } else { 0 }
    backend = if ($GpuMode) { $GpuMode } else { "cpu" }
}
$Versions = [ordered]@{
    llama_cpp = $EnvMap["MYAI_LLAMA_VERSION"]
    opencode = $EnvMap["MYAI_OPENCODE_VERSION"]
    ripgrep = $EnvMap["MYAI_RIPGREP_VERSION"]
}
$Utf8 = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $Session "hardware.json"), ($Hardware | ConvertTo-Json -Depth 5), $Utf8)
[System.IO.File]::WriteAllText((Join-Path $Session "selection.json"), ($Selection | ConvertTo-Json -Depth 5), $Utf8)
[System.IO.File]::WriteAllText((Join-Path $Session "versions.json"), ($Versions | ConvertTo-Json -Depth 5), $Utf8)

$Port = if ($env:MYAI_PORT) { [int]$env:MYAI_PORT } else { Get-Random -Minimum 18000 -Maximum 18999 }
$Process = $null
$WebProcess = $null
$ExitCode = 0
$ActualBackend = if ($GpuMode) { $GpuMode } else { "cpu" }
$ActualGpuLayers = if ($GpuMode) { -1 } else { 0 }
try {
    $ServerStart = Get-Ms
    Log "server_start"
    if ($GpuMode) {
        if ($GpuMode -eq "cuda") { $env:CUDA_VISIBLE_DEVICES = "$GpuIndex" }
        if (-not (Start-Llama $GpuMode $LlamaGpu "auto" "on" 120 $ContextOverride)) {
            Log "gpu_start_failed"
            Remove-Item "Env:CUDA_VISIBLE_DEVICES" -ErrorAction SilentlyContinue
            $ActualBackend = "cpu"
            $ActualGpuLayers = 0
            if (-not (Start-Llama "cpu" $LlamaCpu "0" "on" 240 $ContextOverride)) { Fail "LLAMA_START_FAILED" }
        }
    } else {
        if (-not (Start-Llama "cpu" $LlamaCpu "0" "on" 240 $ContextOverride)) { Fail "LLAMA_START_FAILED" }
    }
    Log "server_ready"
    Log "bench_server_ready_ms=$((Get-Ms) - $ServerStart)"
    $Selection["backend"] = $ActualBackend
    $Selection["gpu_layers"] = $ActualGpuLayers
    [System.IO.File]::WriteAllText((Join-Path $Session "selection.json"), ($Selection | ConvertTo-Json -Depth 5), $Utf8)
    Log "backend=$ActualBackend"

    $props = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/props" -TimeoutSec 10
    $Context = [int]$props.default_generation_settings.n_ctx
    if ($Context -le 0) { Fail "CONTEXT_MISSING" }
    Log "context_tokens=$Context"

    $HomeDir = if ($env:MYAI_HOME) { $env:MYAI_HOME } else { Join-Path $Root "home" }
    foreach ($dir in @($Workspace, $HomeDir, (Join-Path $HomeDir "AppData\Roaming"), (Join-Path $HomeDir "AppData\Local"), (Join-Path $HomeDir ".config"), (Join-Path $HomeDir ".local\share"), (Join-Path $HomeDir ".local\state"), (Join-Path $HomeDir ".cache"))) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
    $env:USERPROFILE = $HomeDir
    $env:HOME = $HomeDir
    $env:APPDATA = Join-Path $HomeDir "AppData\Roaming"
    $env:LOCALAPPDATA = Join-Path $HomeDir "AppData\Local"
    $env:XDG_CONFIG_HOME = Join-Path $HomeDir ".config"
    $env:XDG_DATA_HOME = Join-Path $HomeDir ".local\share"
    $env:XDG_CACHE_HOME = Join-Path $HomeDir ".cache"
    $env:XDG_STATE_HOME = Join-Path $HomeDir ".local\state"

    $TsSource = Join-Path $RuntimeRoot "runtime\opentui\tree-sitter"
    $TsCache = Join-Path $env:XDG_DATA_HOME "opentui\tree-sitter"
    $TsMarker = Join-Path $TsCache ".myai-parsers-id"
    if (Test-Path $TsSource) {
        $TsId = if ($EnvMap["MYAI_RUNTIME_ID"]) { $EnvMap["MYAI_RUNTIME_ID"] } else { $RuntimeRoot }
        $TsCurrent = if (Test-Path $TsMarker) { [System.IO.File]::ReadAllText($TsMarker).Trim() } else { "" }
        if ($TsCurrent -ne $TsId) {
            try {
                New-Item -ItemType Directory -Force -Path (Join-Path $TsCache "languages"), (Join-Path $TsCache "queries") | Out-Null
                Copy-Item -Path (Join-Path $TsSource "languages\*") -Destination (Join-Path $TsCache "languages") -Recurse -Force
                Copy-Item -Path (Join-Path $TsSource "queries\*") -Destination (Join-Path $TsCache "queries") -Recurse -Force
                [System.IO.File]::WriteAllText($TsMarker, "$TsId`n", $Utf8)
                Log "opentui_parsers_ready"
            } catch {
                Log "opentui_parsers_copy_failed"
            }
        }
    }

    $OutputLimit = [Math]::Min(4096, [int]($Context / 4))
    $Config = [ordered]@{
        '$schema' = "https://opencode.ai/config.json"
        provider = [ordered]@{
            'llama.cpp' = [ordered]@{
                npm = "@ai-sdk/openai-compatible"
                name = "My AI local 9B"
                options = [ordered]@{ baseURL = "http://127.0.0.1:$Port/v1" }
                models = [ordered]@{
                    $Alias = [ordered]@{
                        name = "MyAI-9B"
                        limit = [ordered]@{ context = $Context; output = $OutputLimit }
                    }
                }
            }
        }
        model = "llama.cpp/$Alias"
        small_model = "llama.cpp/$Alias"
        enabled_providers = @("llama.cpp")
        permission = [ordered]@{ '*' = "ask"; read = "allow"; external_directory = "ask" }
    }
    $OpenCodeConfigDir = Join-Path $HomeDir ".config\opencode"
    New-Item -ItemType Directory -Force -Path $OpenCodeConfigDir | Out-Null
    $OpenCodeConfigPath = Join-Path $OpenCodeConfigDir "opencode.json"
    [System.IO.File]::WriteAllText($OpenCodeConfigPath, ($Config | ConvertTo-Json -Depth 12), $Utf8)
    $env:OPENCODE_CONFIG = $OpenCodeConfigPath
    $env:OPENCODE_DISABLE_PROJECT_CONFIG = "1"
    $OfficeGuide = Join-Path $RuntimeRoot "runtime\office-python\AGENTS.md"
    if (Test-Path $OfficeGuide) {
        Copy-Item -Path $OfficeGuide -Destination (Join-Path $OpenCodeConfigDir "AGENTS.md") -Force
    }
    Log "bench_startup_to_opencode_ms=$((Get-Ms) - $LaunchStart)"

    if ($env:MYAI_CHECK -eq "1") {
        & $Rg.FullName --version | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "RIPGREP_FAILED" }
        Log "ripgrep_ready"
        Log "check_ok"
    } elseif ($env:MYAI_CHECK -eq "web") {
        $webPort = if ($env:MYAI_WEB_PORT) { [int]$env:MYAI_WEB_PORT } else { Get-Random -Minimum 19000 -Maximum 19999 }
        if (-not (Start-WebUi $webPort)) { Fail "OPENCODE_WEB_FAILED" }
        Log "opencode_web_ok"
        Log "check_ok"
    } elseif ($env:MYAI_CHECK -eq "office") {
        if (-not $OfficeReady) { Fail "OFFICE_PYTHON_MISSING" }
        & $OfficePython -c "import openpyxl, docx, lxml, csv, json, sqlite3, sys; assert sys.version_info[:2] == (3, 12)" | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "OFFICE_PYTHON_FAILED" }
        $PythonOnPath = Get-Command python.exe -ErrorAction SilentlyContinue
        if (-not $PythonOnPath) { Fail "OFFICE_PYTHON_PATH_FAILED" }
        if ((Resolve-Path -LiteralPath $PythonOnPath.Source).Path -ne (Resolve-Path -LiteralPath $OfficePython).Path) { Fail "OFFICE_PYTHON_PATH_FAILED" }
        Log "office_python_smoke_ok"
        Log "check_ok"
    } elseif ($env:MYAI_CHECK -eq "agent") {
        & $Rg.FullName --version | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "RIPGREP_FAILED" }
        Log "ripgrep_ready"
        [System.IO.File]::WriteAllText((Join-Path $Workspace "myai-read-check.txt"), "hello, world!`n", $Utf8)
        [System.IO.File]::WriteAllText((Join-Path $Workspace "myai-rg-check.txt"), "alpha`nrg-needle-7c21`nomega`n", $Utf8)
        Push-Location $Workspace
        try {
            Log "opencode_agent_start"
            $AgentReadStart = Get-Ms
            if (-not (Test-AgentTool "Use the read tool to read myai-read-check.txt in the current directory. Then reply with exactly the file content and nothing else." "read" "hello, world!")) {
                Fail "OPENCODE_READ_FAILED"
            }
            Log "opencode_read_ok"
            Log "bench_opencode_read_ms=$((Get-Ms) - $AgentReadStart)"
            $AgentGrepStart = Get-Ms
            if (-not (Test-AgentTool "Use the grep tool to search for rg-needle-7c21 in the current directory. Then reply with the matching file name and line text and nothing else." "grep" "rg-needle-7c21")) {
                Fail "OPENCODE_RG_FAILED"
            }
            Log "opencode_rg_ok"
            Log "bench_opencode_grep_ms=$((Get-Ms) - $AgentGrepStart)"
            Log "check_ok"
        } finally {
            Pop-Location
        }
    } else {
        $UiMode = if ($env:MYAI_UI) { $env:MYAI_UI.ToLowerInvariant() } else { "auto" }
        $UsedWeb = $false
        if ($UiMode -ne "cli") {
            $webPort = if ($env:MYAI_WEB_PORT) { [int]$env:MYAI_WEB_PORT } else { Get-Random -Minimum 19000 -Maximum 19999 }
            if ($UiMode -eq "web") {
                if (-not (Start-WebUi $webPort)) { Fail "OPENCODE_WEB_FAILED" }
                Log "ui_mode=web"
                $WebProcess.WaitForExit()
                $ExitCode = $WebProcess.ExitCode
                Log "web_ui_exit=$ExitCode"
                $WebProcess = $null
                $UsedWeb = $true
            } elseif ([Environment]::UserInteractive -or $env:MYAI_FORCE_INTERACTIVE -eq "1") {
                if (Start-WebUi $webPort) {
                    Log "ui_mode=web"
                    $WebProcess.WaitForExit()
                    $ExitCode = $WebProcess.ExitCode
                    Log "web_ui_exit=$ExitCode"
                    $WebProcess = $null
                    $UsedWeb = $true
                } else {
                    Log "web_ui_fallback_cli"
                }
            } else {
                Log "web_ui_skipped_no_gui"
            }
        }
        if (-not $UsedWeb) {
            Log "ui_mode=cli"
            Log "opencode_start"
            Push-Location $Workspace
            try {
                & $Opencode.FullName
                $ExitCode = $LASTEXITCODE
            } finally {
                Pop-Location
            }
            Log "opencode_exit=$ExitCode"
        }
    }
} catch {
    $FailureMessage = [string]$_.Exception.Message
    $FailureType = $_.Exception.GetType().FullName
    Log "error=LAUNCH_FAILED"
    Log "launch_error_type=$FailureType"
    Log "launch_error=$FailureMessage"
    $Failure = [ordered]@{ code = "LAUNCH_FAILED"; error_type = $FailureType; message = $FailureMessage }
    [System.IO.File]::WriteAllText((Join-Path $Session "error.json"), ($Failure | ConvertTo-Json -Compress), $Utf8)
    $ExitCode = 1
} finally {
    if ($Workspace) {
        Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $Workspace "myai-read-check.txt"), (Join-Path $Workspace "myai-rg-check.txt")
    }
    if ($WebProcess) { Stop-WebProcess }
    if ($Process -and -not $Process.HasExited) {
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
        $Process.WaitForExit()
    }
    $ServerExit = if ($Process) { $Process.ExitCode } else { 0 }
    Log "server_exit=$ServerExit"
    if ($RuntimeRoot) {
        foreach ($LogName in @("llama-server.log", "llama-server.err.log")) {
            $LogSource = Join-Path $RuntimeRoot $LogName
            if (Test-Path -LiteralPath $LogSource) {
                Copy-Item -LiteralPath $LogSource -Destination (Join-Path $Session $LogName) -Force -ErrorAction SilentlyContinue
            }
        }
    }
}
exit $ExitCode
