# Examples

**All data here is illustrative.** It describes a fictional `src/orders` service, and the test outputs and artifact paths it references are synthetic. It is not the result of reviewing a real project. Every file validates against the shared schemas, and `tests/test_qdz.py` replays the flow end to end.

| Path | What it shows |
|---|---|
| [`coupon-review/qep.json`](coupon-review/qep.json) | Analyzer output: CHANGE scope, minimal context, risk, acceptance criteria, five assignments (one skipped with a reason), an E2E gate on functional readiness, and FIX_SELECTED remediation |
| [`coupon-review/results/`](coupon-review/results/) | Unified results from architecture (A1), functional (A2), static security (A3), and the responder fix (R1) |
| [`coupon-review/report.md`](coupon-review/report.md) | STANDARD report rendered by `qdz.py report` after the fix, including delta changes |
| [`knowledge-base/`](knowledge-base/) | A target project's `.qadozer/` engineering memory: index, policy, pattern, gotcha, watchpoint and activity line |
| [`config.minimal.json`](config.minimal.json), [`config.advanced.json`](config.advanced.json) | Project configuration (`.qadozer/config.json`) |

## Replay the example flow yourself

```bash
WS=$(mktemp -d); Q="python3 core/qdz.py --root $WS"; EX=examples/coupon-review
$Q new-run --id qdz-example-coupon
$Q put-qep $EX/qep.json --run qdz-example-coupon            # prints first runnable wave: A1, A2, A3
$Q put-result $EX/results/A1.json --run qdz-example-coupon   # automatic QUICK summary after each result
$Q put-result $EX/results/A3.json --run qdz-example-coupon
$Q put-result $EX/results/A2.json --run qdz-example-coupon   # functional FAILED -> "blocked: A5"
$Q report --run qdz-example-coupon --refresh                 # verdict FAIL
$Q queue --run qdz-example-coupon                            # FIX_SELECTED queue
$Q put-result $EX/results/R1.json --run qdz-example-coupon --allow-unplanned
$Q report --run qdz-example-coupon --refresh                 # FUN-001 CLOSED, delta section
```
