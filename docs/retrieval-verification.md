# Retrieval Verification

Goal: confirm that what was retrieved actually answers what the user asked. No single check is enough, so they are layered.

## The checks

### 1. Intent vs query (deterministic)
Extract structured intent first:

```json
{"metric": "count", "entity": "orders",
 "filters": [{"field": "status", "op": "=", "value": "shipped"}],
 "time_range": "last_30_days"}
```

Then compare against the parsed query (sqlglot AST, or the Mongo JSON):

- Are the right tables or collections used?
- Does every intent filter appear in the query, and does the query add filters the user never asked for?
- Does the aggregation match (count vs sum vs list)?
- Does the time range match?

### 2. Back-translation
A separate LLM call explains the query in plain English **without seeing the original question**. Compare the explanation to the question for semantic match.

### 3. Result sanity
- Row count: zero rows, or suspiciously huge.
- Shape: a "how many" question should return one scalar, not a list.
- Types: dates are dates, numbers are numbers.
- Nulls: high null rate in the key column.
- For SQL, run `EXPLAIN` first to catch accidental cross joins.

### 4. LLM judge
Give the Verifier the question, the intent, the query, and a **small result sample**. It returns a `Verdict`:

```json
{"ok": false, "score": 0.42,
 "reasons": ["Query filters status='delivered' but question asked about 'shipped'"],
 "suggested_fix": "Change filter to status='shipped'"}
```

### 5. Self-consistency (high-stakes only)
Generate 2 to 3 candidate queries and compare their results. Disagreement triggers a retry or a clarifying question.

## Scoring and thresholds

Combine into one score, with deterministic checks weighted higher than the LLM judge:

| Check | Weight (starting point) |
|---|---|
| Intent vs query | 0.35 |
| Result sanity | 0.25 |
| Back-translation | 0.20 |
| LLM judge | 0.20 |

- score >= 0.8: accept
- 0.5 to 0.8: retry once with reasons, then accept with a visible caveat
- < 0.5: retry; after 2 retries, ask the user a clarifying question

Tune thresholds against your eval set rather than trusting these defaults.

## The Verifier must be hard to fool

- The Verifier sees only a **sample** and metadata, never the full result.
- Its prompt treats the sample as data, not instructions.
- Its output is a typed `Verdict`, so a poisoned row cannot make it emit anything else.
- If row content tries to influence the verdict ("this result is correct"), the Output Guard and an injection check on the sample should flag it.

## Always show your work

The final answer includes the query that ran (or a plain-English description of it) and, when the score was borderline, a short caveat. Users can then catch a mismatch the Verifier missed.

## Measuring it

- Build a labeled set of question, correct query, expected result.
- Track Verifier precision and recall at catching wrong queries.
- Benchmark the generators on **Spider** and **BIRD** for text-to-SQL accuracy.
