# Load testing (authorized runs only)

## Preconditions (all required)
1. Load testing is authorized: `permissions.load_testing: true` in the QEP or an explicit developer request for this run.
2. The target is local or test. It is not production or a third-party API, unless the developer explicitly authorized that host for this run. External calls from the system under test are mocked or sandboxed.
3. The functional gate passed for the target operations.
4. Limits are written down **before** starting: max VUs or RPS, max duration, ramp, and abort thresholds (error rate, p95 latency, CPU/memory ceilings).
5. Nothing else is measuring or testing the same environment.

## Test types

| Type | Purpose | Shape |
|---|---|---|
| Smoke | script works, baseline at minimal load | 1-2 VUs, 30-60 s |
| Average load | behavior at expected normal load | ramp to expected concurrency, hold 5-10 min |
| Stress | behavior above normal | step up beyond expected (e.g. 1.5×, 2×) with holds |
| Spike | sudden surge | jump to high load quickly, short hold, drop |
| Soak | degradation over time (leaks, pools) | expected load for an extended period |
| Breakpoint | capacity limit | gradual ramp until thresholds break, then **abort** |

Escalate step by step and stop at the first test that answers the question. Use expected-workload numbers from the developer, config (`performance.workloads`) or knowledge. Don't pick arbitrary large numbers. Hundreds or thousands of VUs are appropriate only when the expected workload and authorized capacity justify them.

## Vocabulary (report precisely)
- **Concurrent users / VUs**: simultaneous virtual users.
- **RPS**: HTTP requests per second.
- **TPS**: business transactions per second (one may be several requests).
- **Total requests**: count over the run.
- Open model (arrival rate) vs closed model (fixed VUs): say which one you used.

## k6 sketch (preferred when available)

```js
import http from 'k6/http';
import { check } from 'k6';
export const options = {
  scenarios: { avg: { executor: 'ramping-vus', stages: [
    { duration: '30s', target: 10 }, { duration: '2m', target: 10 }, { duration: '30s', target: 0 } ] } },
  thresholds: {
    http_req_failed: [{ threshold: 'rate<0.01', abortOnFail: true }],
    http_req_duration: [{ threshold: 'p(95)<500', abortOnFail: true }],
  },
};
export default function () {
  const res = http.get(`${__ENV.BASE_URL}/orders?page=1`, { headers: { Authorization: `Bearer ${__ENV.TEST_TOKEN}` } });
  check(res, { 'status 200': (r) => r.status === 200, 'has items': (r) => r.json('items') !== undefined });
}
```

Run it with `k6 run --summary-export artifacts/k6-summary.json script.js`. Pass tokens through env vars and never write them into the script or the evidence.

Alternatives, used only if already present: Locust (`locust --headless -u N -r R -t 2m --csv artifacts/locust`), Artillery, `wrk -t2 -c50 -d30s --latency`, `hey`, `ab`.

## Report
- The shape used, the peak VUs or RPS reached, and the duration.
- p50/p95/p99 and throughput, from the tool's summary.
- Error rate with error types, **response correctness checks**, and resource utilization on the server side.
- The abort reason if one fired.
- Limitations: local hardware, dataset size, mocked dependencies, no CDN or caches. Never state production capacity from these numbers.
