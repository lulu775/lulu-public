# 露露的启动器（真正的逻辑都在这儿）
# 桌面上那个「启动露露.bat」只是叫它一声。
# 用法：启动露露.bat          -> 8765
#       启动露露.bat 9000     -> 换端口
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Port = 8765
if ($args.Count -ge 1 -and $args[0]) { $Port = [int]$args[0] }
$HERE = "D:\AI大模型\自适应\2.1"

Write-Host ""
Write-Host "  露露 · 启动检查" -ForegroundColor Cyan

if (-not (Test-Path (Join-Path $HERE "server.py"))) {
    Write-Host "  [x] 找不到 $HERE\server.py" -ForegroundColor Red
    Write-Host "      项目挪过位置的话，改这个文件里的 `$HERE。"
    exit 1
}

# ---------- 1. 端口：旧实例自动关掉（它加载的是旧代码 + 旧图） ----------
$conn = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
        Select-Object -First 1
if ($conn) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($conn.OwningProcess)" -ErrorAction SilentlyContinue
    Write-Host "  端口 $Port 被占用：PID $($conn.OwningProcess)  $($proc.CommandLine)"
    if ($proc -and $proc.CommandLine -match "python" -and $proc.CommandLine -match "(server|main)\.py") {
        Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 900
        Write-Host "  已关掉旧实例（它内存里是旧图，留着会把新图覆盖回去）" -ForegroundColor Yellow
    } else {
        Write-Host "  占用者不是她，我不动它。" -ForegroundColor Red
        Write-Host "  换个端口启动即可：启动露露.bat 9000"
        exit 1
    }
}

# ---------- 2. 挑一个装了 flask + jieba 的 python ----------
$found = $null
# 原生命令往 stderr 写东西（jieba 每次 import 都会警告一行），Stop 会把它当异常
$ErrorActionPreference = "Continue"
foreach ($cand in @("python", "D:\Anaconda\python.exe")) {
    $null = & $cand -c "import flask, jieba" 2>&1
    if ($LASTEXITCODE -eq 0) { $found = $cand; break }
}
$ErrorActionPreference = "Stop"
if (-not $found) {
    Write-Host "  [x] 找不到装了 flask / jieba 的 python。" -ForegroundColor Red
    Write-Host "      装一下：python -m pip install flask jieba"
    exit 1
}
Write-Host "  用 $found"

# ---------- 3. 启动 ----------
Set-Location $HERE
$mb = [math]::Round((Get-Item (Join-Path $HERE "memory_graph.json")).Length / 1MB, 1)
Write-Host "  记忆图 memory_graph.json（$mb MB）"
Write-Host "  地址 http://127.0.0.1:$Port   —— 关掉窗口她就睡着，记忆都在磁盘上" -ForegroundColor Green
Write-Host ""

& $found "server.py" --port $Port
$rc = $LASTEXITCODE

Write-Host ""
if ($rc -ne 0) {
    Write-Host "  [x] 她退出了，返回码 $rc。上面最后几行是原因。" -ForegroundColor Red
} else {
    Write-Host "  她停了。记忆已落盘，下次启动接着长。" -ForegroundColor Green
}
exit $rc
