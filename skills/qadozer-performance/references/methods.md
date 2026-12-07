# Measurement methods (cheapest first)

## 1. Query counting (N+1 / duplicate queries)

| Stack | How |
|---|---|
| Laravel | `DB::enableQueryLog()` + `count(DB::getQueryLog())` in a test; or `DB::listen` |
| Django | `assertNumQueries(n)` / `CaptureQueriesContext(connection)` |
| Rails | `ActiveSupport::Notifications.subscribe("sql.active_record")` |
| SQLAlchemy | `event.listen(engine, "before_cursor_execute", ...)` counter |
| Hibernate/JPA | `hibernate.generate_statistics=true` → `getPrepareStatementCount()` |
| Node (Prisma/Knex/TypeORM/Sequelize) | query event/logging hooks |
| Go (database/sql) | wrap driver / use sqlhooks in a test |
| Any DB | per-test DB statement stats (e.g. `pg_stat_statements` delta on a test DB) |

Assert the count for n=1 and n=10 items. Growth with n is the N+1 signal.

## 2. Code benchmarks
- Use the native harness: `pytest-benchmark`, `go test -bench . -benchmem -count=5`, JMH, BenchmarkDotNet, `phpbench`, `vitest bench` or `tinybench`, or `hyperfine --warmup 3 -r 10 '<cmd>'` for whole commands.
- Fix the input data, warm up, run ≥5 repetitions, and report median, min/max or stddev, plus allocations where the harness provides them.
- Compare before vs after on the same machine, back to back. Report the % change and whether it exceeds the run-to-run noise.

## 3. Database
- `EXPLAIN` (estimate, safe). `EXPLAIN ANALYZE` / `EXPLAIN (ANALYZE, BUFFERS)` executes the statement. Use it only on test or local data, and wrap writes in `BEGIN; ... ROLLBACK;`.
- Look for sequential scans on large tables, rows examined ≫ rows returned, sorts or filesorts on large sets, missing composite indexes, and offset pagination on deep pages.
- Also check connection pool size vs workers, transaction duration (locks held), and lock waits during concurrent tests.

## 4. Server resources (USE method)
- For CPU, memory, disk, network, DB connections, threads/workers and queues, record:
  - utilization (% busy)
  - saturation (queueing, run queue, waiting connections)
  - errors
- Tools: `pidstat`, `vmstat`, `iostat`, `ps -o rss`, `docker stats`, the runtime's own metrics (heap, GC), and existing APM (OpenTelemetry, Jaeger, Datadog, New Relic). Reuse existing tracing. Don't install new infrastructure.
- In containers, check cgroup CPU throttling (`nr_throttled`) and memory limits.

## 5. Cross-layer calls
- Trace a single request (APM, OTel, or logs with request ids). Count service and DB calls, look for repeated identical calls, sequential calls that could be batched safely, and over-fetching.
- Watch for retry amplification: retries × fan-out × timeouts.

## 6. Client-side (browser)
- Use a real browser via Playwright or Chrome DevTools (MCP or script), or `lighthouse <url> --output=json --quiet` for lab metrics.
- Metrics: LCP, CLS, INP (or the interaction-latency proxy in the lab), TBT and long tasks, JS heap over repeated interactions, request count and total transfer, largest assets, render and layout cost.
- Throttling: state the CPU and network throttling used. Emulation is not a real device.
- Separate runs from functional E2E when instrumentation could change timing.

## 7. Resource lifecycle / leaks
- Repeat the operation N times, e.g. 50, with sampling.
- Memory should plateau. Steady growth that survives GC suggests a leak.
- Connections and file descriptors should return to baseline (`lsof -p`, pool stats).
- Event listeners and DOM nodes should be stable over repeated navigations (DevTools heap snapshots or `performance.memory` where available).
- Background jobs or queue depth should drain.

## 8. AI/token and external cost
- Tokens per operation (provider usage fields), calls per operation, cache hit rate. Multiply by the expected volume for a cost estimate, and label it as an estimate.
