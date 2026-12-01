-- L7 measuring instrument. READ-ONLY (every session sets
-- default_transaction_read_only = on before running it).
-- Answers, in one place: how many communication_templates rows exist, how many
-- are the platform-wide fallback (institution_id IS NULL), how many of THOSE
-- carry a legacy tenant brand, which of the three known brand forms each row
-- carries, and whether any legacy-brand occurrence falls OUTSIDE those three
-- forms (uncovered_rows must be 0 for the forward script's closed-set claim to
-- hold).
\pset pager off
\pset format aligned

\echo '## 1. totals'
SELECT count(*)                                                            AS total,
       count(*) FILTER (WHERE institution_id IS NULL)                      AS platform_wide,
       count(*) FILTER (WHERE institution_id IS NOT NULL)                  AS tenant_scoped,
       count(*) FILTER (WHERE institution_id IS NULL
                          AND (subject_template ILIKE '%MIHAS%'
                               OR subject_template ILIKE '%KATC%'
                               OR body_template ILIKE '%MIHAS%'
                               OR body_template ILIKE '%KATC%'))           AS legacy_branded_fallbacks
FROM communication_templates;

\echo ''
\echo '## 2. the three known legacy-brand forms, and whether the set is closed'
SELECT count(*) FILTER (WHERE subject_template LIKE '%MIHAS Admissions — %')                   AS form1_subject_prefix,
       count(*) FILTER (WHERE body_template LIKE '%Best regards,<br>MIHAS Admissions</p>%')    AS form2_body_signoff,
       count(*) FILTER (WHERE body_template LIKE '%Welcome to MIHAS!%')                        AS form3_body_welcome,
       count(*) FILTER (WHERE subject_template ILIKE '%KATC%' OR body_template ILIKE '%KATC%') AS katc_rows,
       count(*) FILTER (WHERE (subject_template ILIKE '%MIHAS%' OR body_template ILIKE '%MIHAS%')
                          AND replace(replace(replace(
                                subject_template || '|' || body_template,
                                'MIHAS Admissions — ', ''),
                                'Best regards,<br>MIHAS Admissions</p>', ''),
                                'Welcome to MIHAS!', '') ILIKE '%MIHAS%')                      AS uncovered_rows
FROM communication_templates
WHERE institution_id IS NULL;

\echo ''
\echo '## 3. every distinct window around a legacy-brand occurrence (platform-wide rows)'
WITH src AS (
  SELECT 'subject' AS field, subject_template AS txt FROM communication_templates WHERE institution_id IS NULL
  UNION ALL
  SELECT 'body', body_template FROM communication_templates WHERE institution_id IS NULL
)
SELECT DISTINCT m[1] AS window
FROM src, LATERAL regexp_matches(txt, '(.{0,20}(?:MIHAS|KATC).{0,20})', 'gi') AS r(m)
ORDER BY 1;

\echo ''
\echo '## 4. per-row: which forms, and the subject as stored'
SELECT template_key,
       version,
       is_active,
       channel,
       (subject_template LIKE '%MIHAS Admissions — %')                 AS f1,
       (body_template LIKE '%Best regards,<br>MIHAS Admissions</p>%')  AS f2,
       (body_template LIKE '%Welcome to MIHAS!%')                      AS f3,
       left(subject_template, 72)                                      AS subject_as_stored
FROM communication_templates
ORDER BY template_key;

\echo ''
\echo '## 5. the two rows 13.4 gate 19 found already clean, in full'
SELECT template_key, subject_template, left(body_template, 200) AS body_head
FROM communication_templates
WHERE institution_id IS NULL
  AND subject_template NOT ILIKE '%MIHAS%' AND subject_template NOT ILIKE '%KATC%'
  AND body_template    NOT ILIKE '%MIHAS%' AND body_template    NOT ILIKE '%KATC%'
ORDER BY template_key;

\echo ''
\echo '## 6. ledger rows for the seed script and for L7'
SELECT migration_name, left(checksum, 12) AS sha256_12, applied_at
FROM migration_history
WHERE migration_name IN (
        '2026_05_19_seed_communication_templates.sql',
        '2026_08_14_01_neutral_platform_communication_templates.sql')
ORDER BY migration_name;
SELECT count(*) AS migration_history_rows FROM migration_history;
