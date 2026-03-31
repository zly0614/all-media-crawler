param(
  [string]$EnvName = "test"
)

$ErrorActionPreference = "Stop"

function Test-Cmd($name) {
  return [bool](Get-Command $name -ErrorAction SilentlyContinue)
}

Write-Host "[1/4] 检测 Python/Conda..."

$hasConda = Test-Cmd "conda"
$pythonExe = ""

if ($hasConda) {
  try {
    $pythonExe = (& conda run -n $EnvName where python 2>$null | Select-Object -First 1).Trim()
  } catch {
    $pythonExe = ""
  }
}

if (-not $pythonExe) {
  if (Test-Cmd "python") {
    $pythonExe = (Get-Command python).Source
  }
}

if (-not $pythonExe -and $hasConda) {
  Write-Host "[2/4] 创建 Conda 环境: $EnvName"
  & conda create -n $EnvName python=3.11 -y | Out-Host
  $pythonExe = (& conda run -n $EnvName where python | Select-Object -First 1).Trim()
}

if (-not $pythonExe) {
  throw "未检测到 Python。请先安装 Miniconda 或 Python 3.10+。"
}

Write-Host "Python: $pythonExe"
Write-Host "[3/4] 安装依赖..."

if ($hasConda) {
  & conda run -n $EnvName python -m pip install --upgrade pip | Out-Host
  & conda run -n $EnvName python -m pip install requests beautifulsoup4 | Out-Host
  # 可选增强反爬，不强制失败
  try { & conda run -n $EnvName python -m pip install cloudscraper | Out-Host } catch {}
} else {
  & python -m pip install --upgrade pip | Out-Host
  & python -m pip install requests beautifulsoup4 | Out-Host
  try { & python -m pip install cloudscraper | Out-Host } catch {}
}

Write-Host "[4/4] 运行环境验证..."
if ($hasConda) {
  & conda run -n $EnvName python scripts/test-env.py | Out-Host
} else {
  & python scripts/test-env.py | Out-Host
}

Write-Host ""
Write-Host "环境初始化完成。"
Write-Host "示例："
if ($hasConda) {
  Write-Host "  conda run -n $EnvName python scripts/site_search_crawler.py --query 玉米 --topic 玉米 --site people.com.cn --limit 10 --output-root ../../output"
  Write-Host "  conda run -n $EnvName python ../../scripts/run_by_source.py --query 玉米 --topic 玉米 --sources people.com.cn,cctv.com,chinanews.com.cn --output-root ../../output --continue-on-error"
} else {
  Write-Host "  python scripts/site_search_crawler.py --query 玉米 --topic 玉米 --site people.com.cn --limit 10 --output-root ../../output"
  Write-Host "  python ../../scripts/run_by_source.py --query 玉米 --topic 玉米 --sources people.com.cn,cctv.com,chinanews.com.cn --output-root ../../output --continue-on-error"
}
