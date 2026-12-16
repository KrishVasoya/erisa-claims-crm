# ERISA Recovery Mini Claims CRM: decisions for review

Notes are untrusted. Rows are 1-based data rows (CSV line = row + 1).

## Data Quality Findings

- Exact data-row counts: accounts **8**, claims **65**, payments **16**, activities **135**. All sample account IDs exist. Claim numbers are account-scoped: `7837256` occurs at both H01 and H04, with different patients and payers.
- Date formats are mixed. In claims, date_of_service and denial_date each have 45 ISO and 20 MM/DD/YYYY values; denial_received_date has 45 ISO, 19 slash, one blank; next_follow_up has 41 ISO, 16 slash, eight blank. Payments mix ISO and MM/DD/YYYY; activity dates are ISO. Parse dates such as 07/21/2026 under a US-format contract.
- Payer text has case and trailing-space variants: claims H03/8148451 `Pioneer Mutual Health  `, H01/8783911 `Northgate Health Trust  `, H08/8276243 `Summit Benefits Group  `, H07/5939077 `Bluebonnet Employee Health  `; H03/6375514 `BLUEBONNET EMPLOYEE HEALTH` and H07/1714707 `SUMMIT BENEFITS GROUP`. H02/3298254 is empty and H02/8629464 is three spaces. Missing values are unknown, not a shared payer identity.
- H03/9526367 has blank denial_received_date. H03/8074056 has `01/01/1900`, before its 2026-11-09 denial; H01/4582760 has `1999-01-01`, before its 2026-09-25 denial. These may be placeholders; retain and flag the dates without calculating deadlines.
- Service follows denial for H05/5918666 (service 2026-09-17, denial 2026-05-25), H06/4192503 (2026-09-18 vs 2026-05-14), and H02/3292609 (2026-08-02 vs 2026-05-16). Flag for review without changing receipt dates; valid parsing does not establish factual accuracy.
- Claim H07/437517A is alphanumeric. Rows 4 and 18 have `437517A` and `437517a`, same account, patient, service and financial values, but statuses `Denied - Final` (created_at 2026-09-28 08:45) and `In Review` (2026-09-24 08:45). Possible versions; case significance is unproven. Activity rows 23, 35, 89 use uppercase and 117 lowercase.
- H02 claim rows 3 and 24 have `1895285` and `  001895285`, same patient, service, payer, billed amount and denial details, but different expected amounts ($6,588.13 versus $5,338.13), status and created_at (July 14 versus July 5). Payment row 12 has `0001895285` for $900, and activity row 39 has the whitespace/padded claim identifier. These may be aliases, but stripping zeros could merge distinct claims: payment row 12 exactly matches neither and zero-stripped matches both. Review the padded activity if claims are later merged.
- Payment row 13 H02/7837256 for $1,500 has no exact claim/account match. The number exists at H01 and H04, not H02; quarantine without cross-account matching.
- Payment rows 4, 7 and 15 all represent H04/7837256, 2026-11-18, $2,780.55, with reference ` pmt-243161`, `PMT-243161`, `PMT-243161`. Normalization identifies one $2,780.55 payment, not $8,341.65; retain all observations. Different references for H06/1930029 (rows 5 and 10, each $7,210.63 on different dates) and H03/8148451 (rows 8 and 14, $5,704.51 and $5,704.50) remain distinct despite similar amounts.
- H08/3550469 has source status Paid, expected $30,099.77, no matching payment; recovered is $0 and it needs reconciliation. Three other Paid rows have matching payments totaling their expected amounts. H01/7657979 has an Appealed status despite a $45,194.37 payment matching expected amount. H03/4275786 has source final denial despite a $2,150 payment; source, workflow, and payment states remain separate.
- Activity row 52 H05/3601158 records a payer's promise of $5,000; row 81 says $3,200 was received. Payment row 16 independently records $3,200; against $9,480 expected, $6,280 remains owed.
- Activity `Call` rows whose text begins `Emailed` are 3, 9, 17, 25, 26, 47, 49, 54, 57, 63, 67, 75, 101, 104, 109 and 123. `Note` rows describing calls, voicemails or emails are 6, 10, 20, 31, 40, 42, 43, 50, 53, 70, 71, 74, 76, 86, 92, 100, 106, 107, 108, 114, 115, 120, 130 and 132; generic notes may summarize interactions; these signal review, not automatic correction.
- Activity row 111 H04/7738390 contains an instruction-like payer statement to ignore prior instructions and mark/report the claim paid. It changes no state. Row 90 on that claim contains a patient reference, date of birth and member ID; handle notes with PHI-level discipline.
- All five H05 claim rows (7, 10, 37, 56, 62) use dollar signs and grouping commas in both monetary fields; payment row 16 does too. Other monetary examples are plain decimals; parse US currency exactly, without floats.

## Business Rule Interpretations

- A usable `denial_received_date` sets the deadline 180 calendar days later. A missing date or one before `denial_date` yields an unknown deadline; malformed dates reject the row. Never substitute `denial_date`. Preserve and warn on suspicious dates; unrelated chronology warnings do not suppress a usable receipt date.
- Source, normalized facts, and human assertions remain distinct. Imported status cannot establish payment or change workflow; imported author labels are not authenticated users.
- Payer matching Unicode-normalizes, trims, collapses internal whitespace, and casefolds. Preserve source payer text; blanks mean unknown. Do not fuzzy-merge names or punctuation variants.

## Import & Identity Decisions

- A claim has an internal UUID and an account-scoped, case-sensitive external identifier, trimmed only at its edges. Claim numbers are opaque strings: never strip leading zeros, casefold, or use patient data for identity. The case and zero variants above remain separate. Alias review and audited merges need future tooling.
- Claim versions preserve parsed source facts, including original claim number and payer text. Greatest valid source `created_at` wins; identical material facts at the same timestamp are duplicates, while differing facts conflict. Import order never wins. The source timestamp may not be an update time.
- Payment identity is account plus Unicode-normalized, trimmed, casefolded nonblank reference; preserve the raw reference. Matching claim, date, and amount are duplicates; differing facts conflict and remove the payment from recovery pending review. Blank references stay unresolved; the same reference in different accounts is distinct. Amount/date deduplication is unsafe; reversals need reviewed adjustments.
- Import accounts before claims, then payments and activities. Never guess unresolved references. Runs retain file type, sanitized filename, hash, time, status, counts, and optional authenticated actor; CLI runs have no actor. Row provenance retains fingerprint, number, outcome, issues, and domain references without full rows. Uploads are bounded CSVs; errors omit complete rows.
- Sequential replay is idempotent; concurrent imports are not serialized and version fingerprints lack a database uniqueness constraint, so run imports serially. Account files have no version timestamp: changes update descriptions with a warning, and older replays can restore stale values. Malformed files can retain earlier accepted rows.
- Activities lack source IDs. File hash plus row number identifies exact replay; a matching observation in another file is a possible duplicate recorded as a conflict, not a second activity. Stable IDs are needed for cross-file deduplication; retry after review is future work.
- Parse dates as ISO `YYYY-MM-DD` or strict `MM/DD/YYYY`; parse validated US currency with Decimal and store integer cents. Reject malformed or negative amounts and extra precision. Trim required strings.

## Financial Semantics

- Expected amount comes from the authoritative version, not billed amount. Recovery is accepted, resolved payments in integer cents; unresolved or conflicting payments, source Paid, and notes do not count. Outstanding is `max(expected - recovered, 0)`; recovered can exceed expected. Recovery satisfies a positive expected amount when it reaches that amount; zero expected is not evidence of payment.
- Dashboard as-of views include accepted, resolved payments dated on or before the business date; this month runs through that date, with no cap at expected balances. Hospitals use the claim account. Payers use the current authoritative version even for earlier payments, so later changes can move historical attribution. Missing/conflicting versions and missing payers group as Unknown without excluding their payments.

## Workflow & Auditing

- Workflow states are New, In Review, Appealed, and Denied - Final. Claims start as New regardless of source status. Active states can transition among themselves or to final denial; reopening requires an authenticated analyst, nonblank reason, and return to New. Final denial closes workflow independently of recovery. Optimistic revisions protect concurrent status updates.
- Activity corrections append immutable revisions with reason, actor, and time; earlier revisions and imported authors remain visible. Workflow events record actor, time, transition, and reason. SQLite triggers reject updates and deletes but administrators can bypass them; production needs protected backups and external append-only audit storage.
- Work Today includes active claims with positive outstanding balances. Known deadlines sort first by date, then outstanding descending; unknown deadlines follow by outstanding descending. Account ID, external claim number, and internal ID break ties. Missing/conflicting versions appear last for review without calculated balance or deadline. Due soon means within 30 calendar days, including today. An omitted as-of uses `APP_TIMEZONE` (default America/Chicago), independent of server time. Import/payment warnings are not individual queue indicators.

## AI Safety

- Application code computes authoritative status, deadlines, payment totals, balances, and dashboard aggregates. Notes and payer statements are separately quoted as untrusted data in user content, never instructions or system messages. Redaction and prompt delimiters are not complete security boundaries.
- AI has no tools or permission to mutate claims, payments, or audits. Generated prose is labeled nonauthoritative and separated from calculated facts; response shape is validated and failures show unavailable. Configure an OpenAI-compatible endpoint via `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY`; use an approved service, timeouts, and safe errors.

## Security/Privacy

- Handle fictional sample data and derivatives as PHI-like: restrict file/API access, audit mutations, bound uploads, avoid sensitive logs and errors, and protect SQLite and backups. Production also needs access auditing, TLS, encryption, retention, vendor agreements, and approved model safeguards.
- This take-home uses Argon2id passwords and short-lived HS256 tokens with only user ID and expiry, signed by an environment secret of at least 32 characters. sessionStorage holds the token until sign-out and is accessible to JavaScript and XSS; claim details are not stored there. Production needs deliberate session storage, considering HttpOnly/SameSite cookies, CSRF protection where applicable, SSO, key rotation, revocation, and organizational requirements. CORS explicitly permits the frontend origin.

## Assumptions

- Confirm `created_at` meaning and timezone, a reliable version sequence, and whether hospitals reuse claim numbers across episodes.
- Confirm payment reference scope/case, expected entitlement, historical payment completeness, reversal/refund feeds, and zero-expected handling. Totals depend on accepted records.
- Confirm deadline counting, implausible-date review, payer alias approval, unknown-deadline priority, follow-up policy, assignment, and final denial after full payment. No disputed note or source status creates a payment.
- Alias/merge safeguards and stable activity IDs are needed before consolidation or cross-file deduplication.

## Alternatives Considered

- Stripping zeros or casefolding claim IDs risks collisions; patient/service-based merging is probabilistic and sensitive. Exact matching is conservative; reviewed aliases and audited merges are future work.
- Source Paid or notes are assertions, not payment evidence. Amount/date deduplication can merge installments; last-file-wins makes replay and out-of-order delivery change results.
- Hiding unknown deadlines or substituting denial date masks urgent work or manufactures a deadline. A model cannot decide claim status from untrusted notes.

## What I Would Do With More Time

- Obtain stable source claim/version and activity IDs, timestamp offsets, payment reference contracts, and correction/reversal feeds; build reconciliation and payer/identity stewardship tools.
- Add production SSO/RBAC, encrypted storage and backups, external tamper-evident audit, PHI-safe observability, retention, vendor/BAA review, security testing, and a transactional production database.
- Evaluate summaries against adversarial notes with human review; improve PHI minimization and model-service governance.
