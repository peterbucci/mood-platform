# Questionnaire releases

The [pilot questionnaire](v1.md) is custom and research-informed. It has no established
psychological or clinical validity. Pleasantness, emotional activation, subjective energy
and perceived stress each have a separate 1–7 scale. There is no total score.

## Release record

**[v1](v1.md) · Effective 2026-12-14 · Current.** The first release measures four momentary
ratings separately for the feasibility pilot. Its definition has SHA-256
`7cbd884dc0e9f1185f62a181817c6b86ad1391141a65aa77b700a87f1234c98b`.

The app and API share the [registry](../../apps/backend/app/questionnaires/registry.json).
Look up the entry's `questionnaire_version` in `versions` to recover the wording, hints,
ordered anchors, required ratings and optional fields. The first anchor corresponds to 1.
The effective date records the release. Only the version shown to the person identifies
the instrument, even if the device uploads a draft after the next release.

For v1, prompts require all four answers or a separate skip. Personal and retrospective
entries can contain just one rating or optional detail. Select any number of distinct
emotion words and up to one option for each context (activity, company and place).
The registry lists each allowed choice. Notes are optional and allow 2,000 characters.
Keep missing ratings null and deliberate responses of 4 intact. Legacy categories remain unscored.

## Preserve a response

Use `current` only when starting a new form. Retain the version, answers, event ID and
times on retries. Corrections use the entry's original rules. Archived revisions inherit
that version through the parent entry. The [diary API](../../apps/backend/diary.md)
checks each definition against the digest pinned in PostgreSQL. The
[native queue](../../docs/frontend/README.md#offline-check-ins) preserves saved submissions
across restarts, including the original version, timestamps and unanswered ratings.

The [private rating export](../../apps/backend/diary.md#export-selected-ratings) includes
the definition and digest for each version represented. Keep versions separate unless
`pooling_rules` contains the exact set of versions and a reviewed reason for combining
them. Pairwise agreements do not establish compatibility for a larger set. No cross-version
pooling is approved. Study eligibility and reproducible datasets are separate work in
[#137](https://github.com/peterbucci/mood-platform/issues/137).

## Release a change

1. For changes to wording, hints, anchors, optional choices or completion rules, append
   a new version with a unique ID, effective date and reason. Preserve all prior definitions
   and add a dated instrument document here. Changes outside the four 1–7 rating contract
   also need new storage, validation and UI support.
2. Pin the new definition's SHA-256 in a new Alembic migration. Use the
   [registry model](../../apps/backend/app/questionnaires/__init__.py) to hash the single
   validated definition as compact UTF-8 JSON with sorted object keys and preserved array order.
3. Test old and new forms together, including delayed submissions, edits, exports and
   rejection of unapproved combinations. Repeat [feasibility](../protocols/measurement-pilot.md)
   after material changes. Deploy the migration and API support before distributing a
   client that selects the new version as `current`.
