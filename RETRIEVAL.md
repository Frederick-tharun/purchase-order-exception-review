# Optional free-text retrieval benchmark

## Small offline evaluation

12 synthetic policy clauses. Ten development examples and a separate 30-example authored evaluation (24 in scope, six out of scope). Neither a production sample nor independent validation.

| Ranking metric (24 in-scope queries) | BM25 | BM25 + Model2Vec |
|---|---:|---:|
| Correct policy first | 18/24 | 20/24 |
| Correct policy in top three | 21/24 | 23/24 |
| Mean reciprocal rank | 0.8130 | 0.8972 |

Both modes abstained on six of six authored out-of-scope examples; this is partly an explicit guard, not a claim about unseen out-of-domain traffic. Hybrid produced 21 recommendations; 18 cited the expected policy. The ranking improvement did **not** improve the number of correct recommendations over BM25 in this sample. Ranking and workflow metrics are different; this prototype provides no guarantee about individual recommendations.

```bash
python evaluate.py --split dev
python evaluate.py
python -m unittest discover -s tests -v
```

Expected results and per-query classifications are in [data/results.json](data/results.json). Latency is illustrative and specific to the machine. Model snapshot used: `bf8b056651a2c21b8d2565580b8569da283cab23`.

## Boundaries and next steps

Rules, data, and reviews are synthetic; use this only as a local demonstrator. A production rollout would need independently labeled cases, calibrated routing, authentication and separation of duties, versioned real policy ingest, approved integrations, and secure audit storage. The project includes AI-assisted scaffolding and test generation; review the code and run the demo before presenting it.
