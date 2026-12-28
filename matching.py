"""Deterministic local three-way match. Raw uploaded files are not retained."""
import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from pathlib import Path

SAMPLE = Path(__file__).parent / "data" / "sample"
MAX_FILE = 256_000
MAX_ROWS = 1000
BASE = ("po_id", "po_line", "supplier_id", "sku", "uom")
FIELDS = {
    "purchase_orders": BASE + ("ordered_qty", "unit_price", "currency"),
    "goods_receipts": ("receipt_id",) + BASE + ("received_qty",),
    "invoices": ("invoice_id", "invoice_line") + BASE + ("invoiced_qty", "unit_price", "currency"),
}
NUMBER = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,6})?")
NEXT_STEP = {
    "UNKNOWN_PO_LINE": "Verify the referenced purchase order line.",
    "MISSING_RECEIPT": "Request the goods receipt before further processing.",
    "RECEIPT_SHORTFALL": "Reconcile the billed and received quantities.",
    "OVER_ORDER_QTY": "Verify the billed quantity against approved order terms.",
    "CURRENCY_MISMATCH": "Reconcile the invoice currency with the buyer.",
    "PRICE_VARIANCE": "Check the invoice and purchase order unit prices.",
    "RECORD_MISMATCH": "Verify supplier, item and unit of measure before comparing quantities.",
}
POLICY_FIELDS = ("id", "title", "owner", "clause", "action")


def parse_upload(content_type, data):
    if len(content_type) > 400 or any(c in content_type for c in "\n\r"):
        raise ValueError("Invalid upload header.")
    m = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: "+content_type.encode("ascii")+b"\r\nMIME-Version: 1.0\r\n\r\n"+data
    )
    if m.get_content_type() != "multipart/form-data" or not m.is_multipart() or m.defects:
        raise ValueError("Upload the three CSV files as multipart form data.")
    files = {}
    for p in m.iter_parts():
        name = p.get_param("name", header="content-disposition")
        filename = p.get_filename()
        if p.defects or p.is_multipart() or p.get_content_disposition() != "form-data" or name not in {*FIELDS, "policies"} or name in files:
            raise ValueError("Unexpected or duplicate upload field.")
        ending = ".json" if name == "policies" else ".csv"
        if not filename or not filename.lower().endswith(ending):
            raise ValueError(f"{name}: select a {ending} file.")
        body = p.get_payload(decode=True)
        if not body or len(body) > MAX_FILE:
            raise ValueError(f"{name}: file must be 1–256,000 bytes.")
        files[name] = body
    if not FIELDS.keys() <= files.keys():
        raise ValueError("Select purchase orders, goods receipts, and invoices.")
    return files


def batch_digest(files):
    """Fingerprint exact uploaded bytes (including an optional policy file)."""
    digest = hashlib.sha256(b"purchase-order-import-v1\0")
    for name in sorted(files):
        content = files[name]
        digest.update(name.encode("ascii") + b"\0")
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def csv_rows(kind, content):
    columns = FIELDS[kind]
    try:
        stream = io.StringIO(content.decode("utf-8-sig"), newline="")
        read = csv.DictReader(stream, strict=True)
        header = read.fieldnames
        if not header or len(header) != len(columns) or set(header) != set(columns):
            raise ValueError(f"{kind}: expected header: {','.join(columns)}")
        rows = []
        for raw in read:
            if len(rows) >= MAX_ROWS:
                raise ValueError(f"{kind}: limit is {MAX_ROWS} rows.")
            loc = f"{kind}, line {read.line_num}"
            if None in raw or any(v is None or not v.strip() or len(v) > 100 or any(ord(c)<32 for c in v) for v in raw.values()):
                raise ValueError(f"{loc}: incomplete or invalid field.")
            row = {k:v.strip() for k,v in raw.items()}
            for k in ("ordered_qty","received_qty","invoiced_qty","unit_price"):
                if k in row:
                    if not NUMBER.fullmatch(row[k]):
                        raise ValueError(f"{loc}: {k} must be a nonnegative decimal.")
                    row[k] = Decimal(row[k])
            if "currency" in row and not re.fullmatch(r"[A-Z]{3}",row["currency"]):
                raise ValueError(f"{loc}: currency must be a 3-letter uppercase code.")
            rows.append(row)
        if not rows and kind != "goods_receipts":
            raise ValueError(f"{kind}: at least one row is required.")
        return rows
    except (UnicodeError, csv.Error) as e:
        raise ValueError(f"{kind}: invalid UTF-8 CSV.") from e


def policy_overrides(data):
    if data is None:
        return {}
    try:
        rows = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError) as e:
        raise ValueError("Policies: upload a UTF-8 JSON object keyed by exception flag.") from e
    if not isinstance(rows, dict) or not rows or rows.keys() - NEXT_STEP.keys():
        raise ValueError("Policies: use only known exception flags as keys.")
    for name,row in rows.items():
        if not isinstance(row, dict) or row.keys() != set(POLICY_FIELDS) or any(
            not isinstance(v,str) or not v.strip() or len(v)>600 or any(ord(c)<32 for c in v) for v in row.values()
        ):
            raise ValueError(f"Policies: {name} requires nonempty id, title, owner, clause and action text.")
    return rows


def match(files):
    pos, receipts, invoices = (csv_rows(kind,files[kind]) for kind in FIELDS)
    overrides = policy_overrides(files.get("policies"))
    default = {p["flag"]:p for p in json.loads((SAMPLE.parent / "structured_policies.json").read_text())}
    def key(r): return r["po_id"], r["po_line"]
    def signature(r): return r["supplier_id"], r["sku"], r["uom"]
    def unique(rows, get, name):
        items = {}
        for r in rows:
            k = get(r)
            if k in items:
                raise ValueError(f"{name}: duplicate identifier {k}.")
            items[k] = r
        return items
    po_index = unique(pos,key,"purchase_orders")
    unique(receipts,lambda r:r["receipt_id"],"goods_receipts")
    unique(invoices,lambda r:(r["invoice_id"],r["invoice_line"]),"invoices")
    unique(invoices,key,"invoices (repeat billing of a PO line is not supported)")
    receipt_index = defaultdict(list)
    for r in receipts:
        receipt_index[key(r)].append(r)
    results = []
    for inv in invoices:
        k = key(inv)
        po = po_index.get(k)
        received = receipt_index.get(k, [])
        qty = inv["invoiced_qty"]
        compatible = bool(po) and signature(inv)==signature(po) and all(signature(r)==signature(po) for r in received)
        received_total = sum((r["received_qty"] for r in received),Decimal(0)) if compatible else None
        flags = []
        if not po:
            flags.append(("UNKNOWN_PO_LINE","No purchase order row exists for this order and line."))
        elif not compatible:
            flags.append(("RECORD_MISMATCH","The invoice, order or receipt disagrees on supplier, item or unit of measure."))
        else:
            if not received:
                flags.append(("MISSING_RECEIPT","No goods receipt exists for this order line."))
            elif qty > received_total:
                flags.append(("RECEIPT_SHORTFALL",f"Billed {qty}; received {received_total}; shortfall {qty-received_total}."))
            if qty > po["ordered_qty"]:
                flags.append(("OVER_ORDER_QTY",f"Billed {qty}; ordered {po['ordered_qty']}; excess {qty-po['ordered_qty']}."))
            if inv["currency"] != po["currency"]:
                flags.append(("CURRENCY_MISMATCH",f"Invoice is in {inv['currency']}; order is in {po['currency']}. Prices were not compared."))
            elif inv["unit_price"] != po["unit_price"]:
                delta = inv["unit_price"] - po["unit_price"]
                flags.append(("PRICE_VARIANCE",f"Invoice {inv['unit_price']} vs order {po['unit_price']} {inv['currency']} per unit (difference {delta:+f})."))
        evidence = []
        for code,_ in flags:
            resource = overrides.get(code) or {**default[code], "action":NEXT_STEP[code]}
            evidence.append({**resource,"flag":code,"version":"local policy upload" if code in overrides else "synthetic-policy-v1"})
        details = {"invoice_id":inv["invoice_id"],"invoice_line":inv["invoice_line"],
                   "po_id":inv["po_id"],"po_line":inv["po_line"],"billed_qty":str(qty),
                   "received_qty":str(received_total) if received_total is not None else None,
                   "ordered_qty":str(po["ordered_qty"]) if po else None,
                   "receipt_count":len(received),"invoice_unit_price":str(inv["unit_price"]),
                   "invoice_currency":inv["currency"],"po_unit_price":str(po["unit_price"]) if po else None,
                   "po_currency":po["currency"] if po else None}
        result = {**details,"match_status":"REVIEW" if flags else "MATCH",
                  "flags":[{"code":code,"detail":detail} for code,detail in flags],
                  "evidence":evidence,"status":"pending" if flags else "matched"}
        if flags:
            result.update(reason="Human review required. No payment or record change is initiated.",
                          action="See the suggested follow-up paired with each policy citation.",min_approvals=1)
        else:
            result.update(reason="No exception under the demo rules. This is not a payment approval.",
                          action="No exception review queued.")
        results.append(result)
    return results
