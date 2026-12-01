-- Task 13.6, closure clause (v): "no hanging required job/outbox".
--
-- The instrument is task 13.5's canary dashboard S6 block plus its export
-- columns s6_outbox_failed / s6_outbox_stale (docs/v2-evidence/13.5/canary-dashboard.sql
-- lines 200-240 and 287-291). This file is that S6 block VERBATIM in behaviour,
-- with the window pinned to 1 hour so it runs unattended, plus the beat-sweep
-- liveness proxies, so 13.6 measures the same three numbers 13.5 named.
--
-- READ ONLY. Every session is pinned read-only by the caller; this file issues
-- no DDL and no DML.
--
-- WHAT THIS CANNOT ANSWER: `LLEN celery`. The broker queue depth is a Redis
-- command against a running broker, not a SQL query, and the only broker that
-- matters for the closure clause is production's — which this task may not
-- contact. See the 13.6 README clause (v).

SET default_transaction_read_only = on;

\echo '== 13.6 clause (v): required job/outbox ledger =='
SELECT current_database() AS database, now() AS sampled_at;

\echo '-- S6 jobs: the durable outbox ledger --'
SELECT
  'S6 jobs' AS signal,
  (SELECT count(*) FROM outbox_events WHERE status = 'pending')          AS outbox_pending,
  (SELECT count(*) FROM outbox_events WHERE status = 'failed')           AS s6_outbox_failed,
  (SELECT count(*) FROM outbox_events
    WHERE status = 'pending' AND created_at < now() - interval '15 minutes')
                                                                        AS s6_outbox_stale,
  (SELECT count(*) FROM outbox_events)                                   AS outbox_total,
  (SELECT coalesce(max(retry_count), 0) FROM outbox_events)              AS worst_retry_count,
  CASE
    WHEN (SELECT count(*) FROM outbox_events WHERE status = 'failed') > 0
      THEN 'FAIL - a committed outbox event has failed terminally'
    WHEN (SELECT count(*) FROM outbox_events
           WHERE status = 'pending' AND created_at < now() - interval '15 minutes') > 0
      THEN 'FAIL - a pending outbox event is older than 15 minutes'
    ELSE 'PASS - no hanging outbox event' END AS verdict;

\echo '-- S6 beat-sweep liveness proxies (the beat container log is authoritative) --'
SELECT
  'S6 beat proxies' AS signal,
  (SELECT max(last_checked_at) FROM institution_domains)                 AS domain_sweep_last_checked,
  (SELECT count(*) FROM institution_domains
    WHERE status = 'pending_dns' AND last_checked_at IS NULL
      AND created_at < now() - interval '1 hour')                        AS domain_backlog_over_1h,
  (SELECT count(*) FROM payments
    WHERE lower(coalesce(status, '')) = 'pending'
      AND created_at < now() - interval '24 hours')                      AS payment_sweep_overdue,
  (SELECT count(*) FROM email_queue
    WHERE status = 'processing' AND created_at < now() - interval '1 hour')
                                                                        AS email_sweep_wedged,
  (SELECT count(*) FROM email_queue WHERE status = 'failed')             AS email_failed,
  CASE WHEN (SELECT count(*) FROM institution_domains
              WHERE status = 'pending_dns' AND last_checked_at IS NULL
                AND created_at < now() - interval '1 hour') = 0
        AND (SELECT count(*) FROM payments
              WHERE lower(coalesce(status, '')) = 'pending'
                AND created_at < now() - interval '24 hours') = 0
        AND (SELECT count(*) FROM email_queue
              WHERE status = 'processing' AND created_at < now() - interval '1 hour') = 0
       THEN 'PASS - no sweep is visibly behind'
       ELSE 'FAIL - a sweep is behind; see the columns' END              AS verdict;
