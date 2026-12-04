# 本地一条命令自查：每项打印 PASS/FAIL，任一 FAIL 则退出码非零。
$failed = $false

function Report($name, $ok, $detail) {
    if ($ok) { Write-Host "PASS  $name  $detail" }
    else { Write-Host "FAIL  $name  $detail"; $script:failed = $true }
}

python -c "import fastapi,uvicorn,pydantic" 2>&1 | Out-Null
Report "deps" ($LASTEXITCODE -eq 0) "fastapi/uvicorn/pydantic"

$out = & python -m unittest discover -s tests_unit -t . 2>&1
$last = ($out | Select-Object -Last 1)
Report "tests" ($LASTEXITCODE -eq 0) "$last"

$db = & python -c "import sys;sys.path.insert(0,'demo');import store;print(store.DB_PATH)" 2>&1
Report "store.DB_PATH" ($LASTEXITCODE -eq 0 -and $db) "$db"

$hit = Select-String -Pattern 'open\(AUDIT_FILE' -Path demo/server.py -Quiet
Report "audit single source" (-not $hit) "open(AUDIT_FILE) 应为 false"

if (-not (Test-Path demo/data/tokens.json)) {
    Write-Host "WARN  demo/data/tokens.json 不存在：当前 AUTH=off"
}

if ($failed) { exit 1 }
Write-Host "PASS  preflight 全部通过"
exit 0
