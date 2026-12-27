$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$SessionId = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH-mm-ssZ") + "-" + ([guid]::NewGuid().ToString("N").Substring(0, 8))
$LogRoot = if ($env:MYAI_LOG_ROOT) { $env:MYAI_LOG_ROOT } else { Join-Path $Root "logs" }
$Session = Join-Path $LogRoot $SessionId
New-Item -ItemType Directory -Force -Path $Session | Out-Null
$Log = Join-Path $Session "launcher.log"

function Log([string]$message) {
    Add-Content -Path $Log -Value $message
    Write-Host $message
}

function Fail([string]$code) {
    Log "error=$code"
    $json = @{ code = $code } | ConvertTo-Json -Compress
    [System.IO.File]::WriteAllText((Join-Path $Session "error.json"), $json, (New-Object System.Text.UTF8Encoding($false)))
    exit 1
}

function Find-One([string]$directory, [string]$name) {
    if (-not (Test-Path $directory)) { return $null }
    return Get-ChildItem -Path $directory -Recurse -File -Filter $name -ErrorAction SilentlyContinue | Select-Object -First 1
}

$EnvMinDram = $env:MYAI_MIN_DRAM_GB
$EnvMinVram = $env:MYAI_MIN_VRAM_GB
$EnvKvType = $env:MYAI_KV_CACHE_TYPE
$EnvMap = @{}
$EnvPath = Join-Path $Root "config\runtime.env"
if (Test-Path $EnvPath) {
    foreach ($line in Get-Content -Path $EnvPath) {
        if ($line -match '^([^=]+)=(.*)$') {
            $EnvMap[$matches[1]] = $matches[2]
        }
    }
}
$ModelFile = $EnvMap["MYAI_MODEL_FILENAME"]
if (-not $ModelFile) { Fail "RUNTIME_ENV_MISSING" }
$ModelPath = Join-Path $Root (Join-Path "models" $ModelFile)
$Alias = if ($EnvMap["MYAI_MODEL_ALIAS"]) { $EnvMap["MYAI_MODEL_ALIAS"] } else { "myai-ornith-9b-q4" }
$MinDram = if ($EnvMinDram) { [double]$EnvMinDram } elseif ($EnvMap["MYAI_MIN_DRAM_GB"]) { [double]$EnvMap["MYAI_MIN_DRAM_GB"] } else { 16.0 }
$MinVram = if ($EnvMinVram) { [double]$EnvMinVram } elseif ($EnvMap["MYAI_MIN_VRAM_GB"]) { [double]$EnvMap["MYAI_MIN_VRAM_GB"] } else { 16.0 }
$KvType = if ($EnvKvType) { $EnvKvType } else { $EnvMap["MYAI_KV_CACHE_TYPE"] }
$SpecType = $EnvMap["MYAI_SPEC_TYPE"]
$SpecDraftN = if ($EnvMap["MYAI_SPEC_DRAFT_N_MAX"]) { $EnvMap["MYAI_SPEC_DRAFT_N_MAX"] } else { "3" }

$Llama = Find-One (Join-Path $Root "runtime\llama") "llama-server.exe"
$Opencode = Find-One (Join-Path $Root "runtime\opencode") "opencode.exe"
if (-not $Llama) { Fail "LLAMA_MISSING" }
if (-not $Opencode) { Fail "OPENCODE_MISSING" }
if (-not (Test-Path $ModelPath)) { Fail "MODEL_MISSING" }

foreach ($key in @("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy")) {
    Remove-Item "Env:$key" -ErrorAction SilentlyContinue
}
$env:NO_PROXY = "127.0.0.1,localhost"
$env:no_proxy = "127.0.0.1,localhost"
$env:OPENCODE_DISABLE_AUTOUPDATE = "1"
$env:OPENCODE_DISABLE_MODELS_FETCH = "1"
$env:OPENCODE_DISABLE_LSP_DOWNLOAD = "1"
$env:OPENCODE_DISABLE_EXTERNAL_SKILLS = "1"

$Cores = [Environment]::ProcessorCount
$Threads = if ($env:MYAI_THREADS) { [int]$env:MYAI_THREADS } else { [Math]::Max(1, [Math]::Min(16, [int]($Cores / 2))) }
$AvailGb = 0.0
try {
    $AvailGb = [math]::Round(((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1048576), 2)
} catch {
    $AvailGb = 0.0
}
if (($AvailGb * 0.75 -lt $MinDram) -or ($AvailGb -lt $MinDram)) { Fail "INSUFFICIENT_DRAM" }

$HasCuda = [bool](Get-ChildItem -Path (Join-Path $Root "runtime\llama") -Recurse -File -Filter "ggml-cuda.dll" -ErrorAction SilentlyContinue | Select-Object -First 1)
$Ngl = 0
$GpuIndex = $null
$BestFree = 0.0
if ($HasCuda) {
    $lines = & nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits 2>$null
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
        $Ngl = -1
        $env:CUDA_VISIBLE_DEVICES = "$GpuIndex"
    } else {
        Fail "CUDA_UNAVAILABLE"
    }
}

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
    gpu_layers = $Ngl
}
$Versions = [ordered]@{
    llama_cpp = $EnvMap["MYAI_LLAMA_VERSION"]
    opencode = $EnvMap["MYAI_OPENCODE_VERSION"]
}
$Utf8 = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $Session "hardware.json"), ($Hardware | ConvertTo-Json -Depth 5), $Utf8)
[System.IO.File]::WriteAllText((Join-Path $Session "selection.json"), ($Selection | ConvertTo-Json -Depth 5), $Utf8)
[System.IO.File]::WriteAllText((Join-Path $Session "versions.json"), ($Versions | ConvertTo-Json -Depth 5), $Utf8)

$Port = if ($env:MYAI_PORT) { [int]$env:MYAI_PORT } else { Get-Random -Minimum 18000 -Maximum 18999 }
$LlamaLog = Join-Path $Root "runtime\llama-server.log"
$LlamaErr = Join-Path $Root "runtime\llama-server.err.log"
Log "server_start"
$Arguments = @("-m", $ModelPath, "--alias", $Alias, "-c", "0", "-np", "1", "-ngl", "$Ngl", "-t", "$Threads")
if ($KvType -and $KvType -ne "f16") {
    $Arguments += @("-ctk", $KvType, "-ctv", $KvType)
}
if ($SpecType) {
    $Arguments += @("--spec-type", $SpecType, "--spec-draft-n-max", "$SpecDraftN")
}
$Arguments += @("--host", "127.0.0.1", "--port", "$Port")
$Process = Start-Process -FilePath $Llama.FullName -ArgumentList $Arguments -PassThru -WindowStyle Hidden -RedirectStandardOutput $LlamaLog -RedirectStandardError $LlamaErr
$ExitCode = 0
try {
    $Ready = $false
    $Deadline = (Get-Date).AddSeconds(240)
    while ((Get-Date) -lt $Deadline) {
        if ($Process.HasExited) { Fail "LLAMA_EXITED" }
        try {
            $health = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
            if ($health.Content -match '"status"\s*:\s*"ok"') {
                $Ready = $true
                break
            }
        } catch {}
        Start-Sleep -Seconds 1
    }
    if (-not $Ready) { Fail "LLAMA_TIMEOUT" }
    Log "server_ready"

    $props = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/props" -TimeoutSec 10
    $Context = [int]$props.default_generation_settings.n_ctx
    if ($Context -le 0) { Fail "CONTEXT_MISSING" }
    Log "context_tokens=$Context"

    $Workspace = if ($env:MYAI_WORKSPACE) { $env:MYAI_WORKSPACE } else { Join-Path $Root "workspace" }
    $HomeDir = if ($env:MYAI_HOME) { $env:MYAI_HOME } else { Join-Path $Root "home" }
    foreach ($dir in @($Workspace, $HomeDir, (Join-Path $HomeDir "AppData\Roaming"), (Join-Path $HomeDir "AppData\Local"), (Join-Path $HomeDir ".config"), (Join-Path $HomeDir ".local\share"), (Join-Path $HomeDir ".cache"))) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
    $env:USERPROFILE = $HomeDir
    $env:HOME = $HomeDir
    $env:APPDATA = Join-Path $HomeDir "AppData\Roaming"
    $env:LOCALAPPDATA = Join-Path $HomeDir "AppData\Local"
    $env:XDG_CONFIG_HOME = Join-Path $HomeDir ".config"
    $env:XDG_DATA_HOME = Join-Path $HomeDir ".local\share"
    $env:XDG_CACHE_HOME = Join-Path $HomeDir ".cache"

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
                        name = "Ornith 1.0 9B Q4_K_M"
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
    [System.IO.File]::WriteAllText((Join-Path $Workspace "opencode.json"), ($Config | ConvertTo-Json -Depth 12), $Utf8)

    if ($env:MYAI_CHECK -eq "1") {
        Log "check_ok"
    } else {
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
} catch {
    Log "error=LAUNCH_FAILED"
    [System.IO.File]::WriteAllText((Join-Path $Session "error.json"), '{"code":"LAUNCH_FAILED"}', $Utf8)
    $ExitCode = 1
} finally {
    if ($Process -and -not $Process.HasExited) {
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
        $Process.WaitForExit()
    }
    $ServerExit = if ($Process) { $Process.ExitCode } else { 0 }
    Log "server_exit=$ServerExit"
}
exit $ExitCode
