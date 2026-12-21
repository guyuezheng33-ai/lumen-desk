# 一键跑：Mock 全流程（不需要任何账号）
# 用法：pwsh -File run_all.ps1            （默认 5 次重复）
#       pwsh -File run_all.ps1 -Runs 10   （要出正式数字就跑 10 次）
#       pwsh -File run_all.ps1 -Llm dual  （有 API key 时用双家族真模型）
#       pwsh -File run_all.ps1 -Mode live -Llm dual  （真连 Meko MCP，需 MEKO_API_KEY + MEKO_DATAPACK_ID）
#
# 诚实边界：默认 Mode=mock / Llm=stub，产物会带 live=false 标记，页面会显示 MOCK 横幅。
# 这两处都不是"效果证据"，只证明管线与指标定义可用。

param(
    [int]$Runs = 5,
    [string]$Mode = "mock",
    [string]$Llm = "stub"
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

Write-Host "=== 0/10 单元测试 + 环境自检 ===" -ForegroundColor Cyan
python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "单元测试未通过，已中止" }
python -m src.config
if ($LASTEXITCODE -ne 0) { throw "环境自检未通过（检查 .env 格式），已中止" }

Write-Host "=== 1/10 生成并校验数据集（48 张 / 16 根因 / 12 条断言）===" -ForegroundColor Cyan
python -m scripts.build_tickets_v2
python -m scripts.validate_dataset
if ($LASTEXITCODE -ne 0) { throw "数据集校验未通过，已中止" }

Write-Host "=== 2/10 动作覆盖词表自检（标准答案必须 1.00，串根因必须 <=0.34）===" -ForegroundColor Cyan
python -m src.coverage
if ($LASTEXITCODE -ne 0) { throw "覆盖词表自检未通过（可能照抄根因也能得高分），已中止" }

Write-Host "=== 3/10 统计自检（identity / scale / cluster 池化 / null）===" -ForegroundColor Cyan
python -m src.stats
if ($LASTEXITCODE -ne 0) { throw "统计自检未通过，区间不可信，已中止" }

Write-Host "=== 4/10 三臂实验（$Mode / $Llm，每组 $Runs 次）===" -ForegroundColor Cyan
python scripts\run_experiment.py --mode $Mode --llm $Llm --runs $Runs
if ($LASTEXITCODE -ne 0) { throw "三臂实验未通过" }

Write-Host "=== 5/10 覆盖率独立复算（用词表重判 runs.csv，必须 0 不一致）===" -ForegroundColor Cyan
python scripts\rescore_coverage.py
if ($LASTEXITCODE -ne 0) { throw "覆盖率复算出现不一致，评分口径不可信，已中止" }

Write-Host "=== 6/10 七类记忆事故注入 ===" -ForegroundColor Cyan
python scripts\run_faults.py --llm $Llm

Write-Host "=== 7/10 MemoryBench-CS 排行榜 + 工程附录页 ===" -ForegroundColor Cyan
python scripts\run_benchmark.py --runs $Runs --llm $Llm

Write-Host "=== 8/10 记忆 x 工单 SQL join（SQLite 执行同一份 DDL，未连 AMP）===" -ForegroundColor Cyan
python scripts\sql_join.py

Write-Host "=== 9/10 replay 自检 + 生成客服台 + 页面行为自检 ===" -ForegroundColor Cyan
python scripts\replay.py
python -m src.desk
python scripts\check_desk.py
if ($LASTEXITCODE -eq 3) {
    Write-Host "  [SKIP] 未安装 playwright，页面行为自检跳过（产物 web\desk.html 已生成，可直接双击打开）" -ForegroundColor Yellow
    Write-Host "         装好再跑：pip install playwright ; python -m playwright install chromium" -ForegroundColor Yellow
} elseif ($LASTEXITCODE -ne 0) {
    throw "页面行为自检未通过"
}

Write-Host "=== 10/10 产出 ===" -ForegroundColor Cyan
Get-ChildItem outputs, web -File | Select-Object Name, Length | Format-Table -AutoSize

Write-Host "  outputs\metrics.md              08 的五列表 + 误差棒"
Write-Host "  outputs\run_meta.json           本次跑的 mode/llm/live/cache/runs（页面横幅按它判定）"
Write-Host "  outputs\audit_report.md         07 的审计报告"
Write-Host "  outputs\explain_card.md         07 的 2 分钟解释卡"
Write-Host "  outputs\contamination_demo.md   冲销与污染半径"
Write-Host "  outputs\faults.md               七类事故注入结果"
Write-Host "  outputs\leaderboard.md          基准排行榜（成本比带 95% CI）"
Write-Host "  outputs\sql_join.md             记忆 x 工单 join（半径/覆盖/陷阱/版本）"
Write-Host "  outputs\runs.csv                逐次原始记录"
Write-Host "  web\desk.html                   产品页：客服工作台（L1/L2 双视角 + 记忆审批）"
Write-Host "  web\appendix.html               工程页：五系统横评 + 七类事故"