# Purchase Order Exception Review

**Catch invoice discrepancies before they become payments.**

An accounts payable analyst receives an invoice for 100 units. The purchase order agrees, but the warehouse has only recorded 90, and the supplier is charging a higher unit price. Neither issue is obvious from the invoice alone. The analyst has to reconcile three records and explain what needs to happen next.

**Purchase Order Exception Review puts that decision in one place.** Upload purchase orders, goods receipts, and invoices as CSVs. The app marks lines that match, sends discrepancies to a review queue, and shows the figures and the policy behind each flag. A reviewer can record what they decided and why without changing the source records or authorizing a payment.

![The review queue shows matched and flagged invoice lines and the figures behind an exception](assets/review-queue.webp)

[See the upload workspace](assets/workspace.webp). The queue is searchable by invoice or PO, filterable by match status, and shows the comparison and policy citations beside the selected line.

## Business value

| What slows down accounts payable | What the app changes |
|---|---|
| Analysts have to compare every line across three exports. | Matching lines are separated from exceptions so analysts can focus on the ones that need judgment. |
| An invoice can exceed received quantities, use the wrong price, or use the wrong currency. | The queue shows ordered, received, and billed values side by side, with a separate flag and policy reference for each discrepancy. |
| A handoff can lose the reason a line was flagged or reviewed. | The reviewer’s decision and note stay with the case in a local record. |

The intended benefits are fewer missed discrepancies and less manual reconciliation. Those benefits haven’t been measured in a live finance operation. This is a working local application tested with synthetic data, not an SAP integration or a payment approval system. Upload retries are idempotent: the exact same CSV and optional policy file contents return the previous cases and their current review status instead of creating duplicates.

## How it works

```mermaid
flowchart LR
    PO[Purchase orders] --> MATCH[Three-way matching]
    GR[Goods receipts] --> MATCH
    INV[Invoices] --> MATCH
    MATCH --> OK[Matched lines]
    MATCH --> QUEUE[Exception review queue]
    POLICY[Versioned policy rules] --> QUEUE
    QUEUE --> HUMAN[Reviewer decision and note]
    HUMAN --> DB[(Local SQLite record)]
```

**Example to try:** Open `INV-010` in the built-in sample. One invoice line has both a receipt shortfall and a unit-price variance. The app retains both flags, cites two policy rules, and leaves the decision with the reviewer.

**Stack:** Python, SQLite, HTML/CSS/JavaScript, GitHub Actions. Optional free-text retrieval uses local Model2Vec embeddings; three-way matching uses deterministic rules.

## Quickstart

Requires Python 3.10+ and a browser. No packages, internet connection, or API key are needed for CSV matching or the default free-text search.

```bash
python3 server.py
# Open http://localhost:8000
```

1. Click **Load sample batch** for 12 fictional invoice lines, or click **Import CSVs**, select `purchase_orders.csv`, `goods_receipts.csv` and `invoices.csv` from [data/sample](data/sample), then click **Run three-way match**.
2. Open **View INV-010** to see a receipt shortfall and a unit-price variance on one line, with two distinct policy citations. Open **View INV-005** to see two receipts summed for a match.
3. For a REVIEW row, choose a simulated Buyer or Controller, add a note, and accept or reject the **review recommendation**. This only records the local decision, not a financial approval. MATCH rows need no exception decision.
4. Save any local test cases in an alternative database with `python3 server.py --db synthetic-demo.sqlite3`.

## CSV format and logic

Use the exact header fields shown in each provided CSV. Column order does not matter. Input is UTF-8 (a BOM is fine); each file must be at most 256,000 bytes and 1,000 data rows. The receipts file may contain only a header. Identifiers must be unique within the applicable key, numeric fields must be nonnegative decimals with at most six fractional digits, and currencies are three uppercase letters. Do not upload real company, invoice, or supplier data.

- Join by **PO ID + PO line**; enforce consistent supplier, SKU and unit of measure.
- Report **UNKNOWN_PO_LINE** for an unmatched reference; do not compare a nonexistent order. A supplier/item/unit mismatch is a separate **RECORD_MISMATCH** and blocks the comparison.
- Sum receipts for the matching line. Report **MISSING_RECEIPT** if there are none; otherwise report **RECEIPT_SHORTFALL** if the invoiced quantity exceeds receipts.
- Compare invoiced with ordered quantity independently (**OVER_ORDER_QTY**) and flag **CURRENCY_MISMATCH** without comparing cross-currency prices.
- For the same currency, exact Decimal unit-price comparisons flag **PRICE_VARIANCE** in either direction. A partial invoice is a MATCH if quantity is within both limits and other checks pass.
- Each recognized exception receives its own explanation and versioned policy reference. A row is REVIEW if any flag applies; multiple flags are preserved.

Rebilling the same PO line is rejected in this simplified workflow rather than silently permitting cumulative overbilling. It does not model returns, FX conversions, tax, freight, tolerance bands, invoice approval or open balances. Receipt IDs are unique row identifiers in this demo, not shared receipt headers.

### Optional policy upload

The example [policy_overrides.json](data/sample/policy_overrides.json) shows how to upload a UTF-8 JSON object keyed by a supported flag. Each entry must have nonempty `id`, `title`, `owner`, `clause`, and `action` strings. Overrides are labeled as local policy text and are used for that upload only. They do not change calculations or review requirements. Use fictional documents only. The default policies are in [data/structured_policies.json](data/structured_policies.json).

## Results and verification

| Synthetic check | Result |
|---|---:|
| Invoice lines with the expected status and flags | 12 / 12 |
| Matched lines | 4 |
| Lines routed to review | 8 |
| Automated tests passed | 15 / 15 |


```bash
python3 evaluate_matching.py
python3 -m unittest discover -s tests -v
```

The versioned [matching result](data/matching_results.json) compares observed output to a separate answer key that is never passed into the engine. All **12/12** synthetic invoice lines agree exactly on status and flags: **4 match**, **8 require review**, including one with two exceptions. This verifies the listed rules on that fixture; it is not evidence of production accuracy.

Optional free-text case intake uses cited retrieval and abstention for separately described exceptions. It is not part of numeric matching. To enable the optional local Model2Vec embeddings, install `requirements.txt` and run `python3 server.py --hybrid`. This model may download on first startup; the CSV upload flow never requires or transmits anything to it. See [RETRIEVAL.md](RETRIEVAL.md) for a separate offline benchmark.

## Local boundaries

The web server binds to loopback. Data never goes to SAP, third-party services, or a language model. The uploaded raw files are not retained, but extracted match values, citations, and review notes persist in a local SQLite database. Simulated reviewer roles are not authentication or separation of duties. This intentionally uses synthetic data and AI-assisted scaffolding; review and run it yourself before presenting it.


## Project structure

- `matching.py`: CSV validation and three-way matching
- `server.py` and `static/`: local browser app and API
- `review.py`: reviewer workflow, SQLite storage, and optional policy retrieval
- `data/sample/` and `tests/`: synthetic fixtures and executable checks

## Next steps

- Reconcile partial and repeat invoices against running balances instead of rejecting repeat billing.
- Add configurable tolerances, a maker–checker workflow, and real access controls.
- Evaluate with de-identified finance exports before making claims about time savings or missed exceptions.

Built by [Frederick Tharun Theodore](https://frederick-tharun.github.io/) · [LinkedIn](https://www.linkedin.com/in/frederick-tharun-theodore)

### Exact upload retry behavior

A SHA-256 fingerprint of the named file contents is stored with newly imported batches. Retries reuse their original case IDs, preserve decisions and return HTTP 200; initial uploads return HTTP 201. Any byte change starts a new batch, including a change to the optional policy file. Files themselves are not retained, and this is not cross-batch invoice deduplication. Pre-upgrade cases have no fingerprint and remain untouched.
