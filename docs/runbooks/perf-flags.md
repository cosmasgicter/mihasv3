# Performance Feature Flags

There are no performance cache flags any more. The system-performance-hardening spec added three flag-gated caches: `PERF_CACHE_CAPABILITIES` (the admin scope and capabilities endpoints), `PERF_CACHE_DASHBOARD` (the admin dashboard) and `PERF_CACHE_CATALOG` (the catalogue reads). Platform-simplification tasks 16.1 and 16.2 removed all three, with their flags, invalidation signals and the shared `scoped_cache` module (decision D7 option A, 2026-11-21). Setting those names now does nothing. Every one of those endpoints computes its response on each request, which is what every configured environment already did, because the flags defaulted to off.

## Why they were removed

- **No environment turned them on.** No production host exists to check (D14), so the check used the configuration the next server will be built from: `deploy/docker-compose.prod.yml`, `backend/config/settings/prod.py` and the tracked env templates. None of them sets any `PERF_CACHE_*` name, and neither do `staging.py`, `harness.py` or the harness compose file. `base.py` defaulted all three to off.
- **The catalogue cache saved about 10 ms per request.** It was measured on the local harness with the same 14-request mix with the cache on and off, in the order off, on, off, on, with 200 passes each after a warm-up (2,800 requests per phase).
  - Per request type, the cache cut the median time by 10.2 ms in the first pair and 10.4 ms in the second: that is the median of the 14 per-type savings. The middle half of the types saved 7.3 to 10.9 ms and 7.4 to 11.9 ms, and the range was 0.8 to 13.9 ms.
  - Eight of the 14 types saved 10 to 14 ms: the programme, intake, subject and assignment-preview reads of an anonymous visitor on the neutral context and of a student. A tenant admin's intake list saved 0.8 and 1.3 ms.
  - With the cache on, the programme, intake and subject reads among those eight took about 5 ms, and every other read about 16 to 20 ms. Because of those two groups, the median of all requests pooled together moved by less, 6.2 and 6.4 ms (about 30%); the pooled mean moved by 9.3 and 9.6 ms (about 43%).
  - The bar, written down before the run, compared those pooled medians: at least 25% and at least 10 ms lower. The cut followed that rule as written. A phone round trip of 100 to 300 ms dwarfs a saving of about 10 ms.
  - The numbers come from the run's raw timings (`results-*.json` of the finish-2026-11-21 run, outside git), recomputed per request type on 2026-12-01 (fixall F3.10, finding W3-R2-1).

## Production values

No P0_Ops_Check ever recorded a production value for these flags. Previously claimed, and never shown by anything in the repository: `PERF_CACHE_CATALOG` `true` since 2026-07-04 (Performance Gate closure), and `PERF_CACHE_DASHBOARD` `false`.

## If a cache is wanted again

Reintroducing one is a new decision. Measure first with the same request mix on the stack it is meant for, record the result, and enable it in the configuration production is built from. The removed code is in git history before the 16.1 and 16.2 commits.
