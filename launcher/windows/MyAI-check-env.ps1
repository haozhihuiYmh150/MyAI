$ErrorActionPreference = "SilentlyContinue"

$MinRamGb = if ($env:MYAI_PREFLIGHT_MIN_RAM_GB) { [double]$env:MYAI_PREFLIGHT_MIN_RAM_GB } else { 7.0 }
$MinDiskGb = if ($env:MYAI_PREFLIGHT_MIN_DISK_GB) { [double]$env:MYAI_PREFLIGHT_MIN_DISK_GB } else { 10.0 }
$MinVramGb = if ($env:MYAI_PREFLIGHT_MIN_VRAM_GB) { [double]$env:MYAI_PREFLIGHT_MIN_VRAM_GB } else { 8.0 }

$lines = New-Object System.Collections.Generic.List[string]
$pass = $true

if (-not [Environment]::Is64BitOperatingSystem) {
    $pass = $false
    $lines.Add("系统架构: Windows 32-bit    要求: Windows x64    FAIL")
} else {
    $lines.Add("系统架构: Windows x64    要求: Windows x64    PASS")
}

$cpu = Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Select-Object -First 1
$cpuName = if ($cpu -and $cpu.Name) { ([string]$cpu.Name).Trim() } elseif ($env:PROCESSOR_IDENTIFIER) { $env:PROCESSOR_IDENTIFIER } else { "unknown" }
$cores = if ($cpu -and $cpu.NumberOfLogicalProcessors) { [int]$cpu.NumberOfLogicalProcessors } else { [Environment]::ProcessorCount }
$threads = [Math]::Max(1, [Math]::Min(16, [int]($cores / 2)))
$lines.Add("CPU: $cpuName，$cores 个逻辑核（默认推理线程约 $threads）")

$totalRam = 0.0
$availRam = 0.0
$osInfo = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
if ($osInfo) {
    $totalRam = [Math]::Round([double]$osInfo.TotalVisibleMemorySize / 1048576, 2)
    $availRam = [Math]::Round([double]$osInfo.FreePhysicalMemory / 1048576, 2)
}
if ($availRam -lt $MinRamGb) {
    $pass = $false
    $lines.Add(("内存: 总容量 {0:F2} GiB，当前可用 {1:F2} GiB（要求可用 >= {2:0.##} GiB）FAIL" -f $totalRam, $availRam, $MinRamGb))
} else {
    $lines.Add(("内存: 总容量 {0:F2} GiB，当前可用 {1:F2} GiB（要求可用 >= {2:0.##} GiB）PASS" -f $totalRam, $availRam, $MinRamGb))
}

$diskTotal = 0.0
$diskAvail = 0.0
try {
    $root = [System.IO.Path]::GetPathRoot((Get-Location).Path)
    $drive = New-Object System.IO.DriveInfo -ArgumentList $root
    $diskTotal = [Math]::Round([double]$drive.TotalSize / 1GB, 2)
    $diskAvail = [Math]::Round([double]$drive.AvailableFreeSpace / 1GB, 2)
} catch {}
if ($diskAvail -lt $MinDiskGb) {
    $pass = $false
    $lines.Add(("磁盘（当前目录）: 总容量 {0:F2} GiB，当前可用 {1:F2} GiB（建议 >= {2:0.##} GiB）FAIL" -f $diskTotal, $diskAvail, $MinDiskGb))
} else {
    $lines.Add(("磁盘（当前目录）: 总容量 {0:F2} GiB，当前可用 {1:F2} GiB（建议 >= {2:0.##} GiB）PASS" -f $diskTotal, $diskAvail, $MinDiskGb))
}

$gpuFound = $false
$gpuName = "未检测到 NVIDIA 显卡"
$gpuTotalMb = 0.0
$gpuFreeMb = 0.0
$nvidiaSmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($nvidiaSmi) {
    $raw = @(& $nvidiaSmi.Source --query-gpu=index,name,memory.total,memory.free --format=csv,noheader,nounits 2>$null)
    foreach ($line in $raw) {
        $parts = $line -split ','
        if ($parts.Count -lt 4) { continue }
        $name = $parts[1].Trim()
        try {
            $total = [double]$parts[2].Trim()
            $free = [double]$parts[3].Trim()
        } catch {
            continue
        }
        if ((-not $gpuFound) -or ($free -gt $gpuFreeMb)) {
            $gpuFound = $true
            $gpuName = $name
            $gpuTotalMb = $total
            $gpuFreeMb = $free
        }
    }
}
$gpuTotalGb = [Math]::Round($gpuTotalMb / 1024, 2)
$gpuFreeGb = [Math]::Round($gpuFreeMb / 1024, 2)
$gpuOk = $false
if ($gpuFound) {
    if ($gpuFreeGb -ge $MinVramGb) {
        $gpuOk = $true
        $lines.Add(("NVIDIA GPU: {0}，显存总容量 {1:F2} GiB，当前空闲 {2:F2} GiB（CUDA 门槛 >= {3:0.##} GiB）PASS" -f $gpuName, $gpuTotalGb, $gpuFreeGb, $MinVramGb))
    } else {
        $lines.Add(("NVIDIA GPU: {0}，显存总容量 {1:F2} GiB，当前空闲 {2:F2} GiB（CUDA 门槛 >= {3:0.##} GiB）未达到，将回退 CPU" -f $gpuName, $gpuTotalGb, $gpuFreeGb, $MinVramGb))
    }
} else {
    $lines.Add("NVIDIA GPU: 未检测到 nvidia-smi 或显卡（可选；无 GPU 将使用 CPU）")
}

if (-not $pass) {
    $conclusion = "不通过：先处理上面标记 FAIL 的项目，再下载完整包"
} elseif ($gpuOk) {
    $conclusion = "通过（预计使用 NVIDIA GPU CUDA 加速）"
} elseif ($gpuFound) {
    $conclusion = "通过（显卡空闲显存不足 $MinVramGb GiB，预计使用 CPU）"
} else {
    $conclusion = "通过（未检测到可用 NVIDIA GPU，预计使用 CPU）"
}
$lines.Add("结论: $conclusion")
$lines.Add("说明: 这是启动前检查，不代表模型一定能加载，也不代表实际任务耗时。")
$report = ($lines -join "`r`n")

if ([Console]::IsOutputRedirected -eq $false) {
    Write-Output $report
}

if ($env:MYAI_CHECK_ENV_NO_GUI -ne "1" -and [Environment]::UserInteractive) {
    $title = if ($pass) { "MyAI 环境预检 - 通过" } else { "MyAI 环境预检 - 不通过" }
    try {
        Add-Type -AssemblyName System.Windows.Forms
        Add-Type -AssemblyName System.Drawing
        $form = New-Object System.Windows.Forms.Form
        $form.Text = $title
        $form.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen
        $form.ClientSize = New-Object System.Drawing.Size(900, 620)
        $form.MinimumSize = New-Object System.Drawing.Size(720, 480)
        $form.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 10)
        $form.TopMost = $true

        $text = New-Object System.Windows.Forms.TextBox
        $text.Multiline = $true
        $text.ReadOnly = $true
        $text.ScrollBars = [System.Windows.Forms.ScrollBars]::Vertical
        $text.WordWrap = $true
        $text.Location = New-Object System.Drawing.Point(12, 12)
        $text.Size = New-Object System.Drawing.Size(876, 540)
        $text.Anchor = ([System.Windows.Forms.AnchorStyles]::Top -bor [System.Windows.Forms.AnchorStyles]::Bottom -bor [System.Windows.Forms.AnchorStyles]::Left -bor [System.Windows.Forms.AnchorStyles]::Right)
        $text.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 10.5)
        $text.Text = $report

        $close = New-Object System.Windows.Forms.Button
        $close.Text = "关闭"
        $close.Size = New-Object System.Drawing.Size(110, 32)
        $close.Location = New-Object System.Drawing.Point(778, 568)
        $close.Anchor = ([System.Windows.Forms.AnchorStyles]::Bottom -bor [System.Windows.Forms.AnchorStyles]::Right)
        $close.Add_Click({ $this.FindForm().Close() })

        $form.Controls.Add($text)
        $form.Controls.Add($close)
        $form.AcceptButton = $close
        $form.CancelButton = $close
        $form.ShowDialog() | Out-Null
    } catch {
        try {
            [System.Windows.Forms.MessageBox]::Show($report, $title) | Out-Null
        } catch {}
    }
}

if ($pass) { exit 0 } else { exit 1 }
