import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from evaluate_matching import evaluate
from matching import FIELDS, SAMPLE, batch_digest, match
from review import Cases, Retriever
from server import create_server


class Matching(unittest.TestCase):
    def setUp(self):
        self.files = {name:(SAMPLE / f"{name}.csv").read_bytes() for name in FIELDS}

    def test_exact_fixtures(self):
        r=evaluate()
        self.assertEqual((r["invoice_lines"],r["matches"],r["for_review"],r["exact_answer_key_agreement"]),(12,4,8,12))
        self.assertFalse(r["missing_answer_key_rows"])

    def test_split_receipts_and_compound_conditions(self):
        rows={r["invoice_id"]:r for r in match(self.files)}
        self.assertEqual((rows["INV-005"]["receipt_count"],rows["INV-005"]["received_qty"]),(2,"90"))
        self.assertEqual([x["id"] for x in rows["INV-010"]["evidence"]],["CSV-03","CSV-06"])
        self.assertEqual([x["code"] for x in rows["INV-007"]["flags"]],["CURRENCY_MISMATCH"])

    def test_invalid_decimal_and_header(self):
        self.files["invoices"]=self.files["invoices"].replace(b"10.00,EUR",b"NaN,EUR",1)
        with self.assertRaisesRegex(ValueError,"nonnegative decimal"):
            match(self.files)
        self.files["purchase_orders"]=b"broken\na,b"
        with self.assertRaisesRegex(ValueError,"expected header"):
            match(self.files)

    def test_repeated_invoice_line_is_rejected(self):
        self.files["invoices"] += self.files["invoices"].splitlines()[1]+b"\n"
        with self.assertRaisesRegex(ValueError,"duplicate identifier"):
            match(self.files)

    def test_different_supplier_not_compared(self):
        self.files["invoices"]=self.files["invoices"].replace(b"SYN-01",b"SYN-02",1)
        r=match(self.files)[0]
        self.assertEqual([x["code"] for x in r["flags"]],["RECORD_MISMATCH"])
        self.assertIsNone(r["received_qty"])

    def test_policy_override_changes_only_evidence(self):
        payload={"PRICE_VARIANCE":{"id":"CUSTOM-1","title":"<Policy>","owner":"Test","clause":"Local text","action":"Review it."}}
        self.files["policies"]=json.dumps(payload).encode()
        r=match(self.files)[2]
        self.assertEqual(r["flags"][0]["code"],"PRICE_VARIANCE")
        self.assertEqual(r["evidence"][0]["id"],"CUSTOM-1")
        self.assertEqual(r["evidence"][0]["clause"],"Local text")

    def test_empty_receipt_file_table(self):
        self.files["goods_receipts"]=(", ".join(FIELDS["goods_receipts"]).replace(", ",",")+"\n").encode()
        r=match(self.files)[0]
        self.assertEqual(r["receipt_count"],0)
        self.assertEqual([x["code"] for x in r["flags"]],["MISSING_RECEIPT"])

    def test_batch_digest_ignores_field_order_not_content(self):
        same = dict(reversed(list(self.files.items())))
        self.assertEqual(batch_digest(self.files), batch_digest(same))
        same["invoices"] += b"\n"
        self.assertNotEqual(batch_digest(self.files), batch_digest(same))
        self.assertNotEqual(batch_digest(self.files), batch_digest({**self.files, "policies": b"{}"}))

    def test_concurrent_imports_reuse_one_batch(self):
        with tempfile.TemporaryDirectory() as d:
            cases = Cases(Path(d) / "db.sqlite3")
            rows = match(self.files)
            key = batch_digest(self.files)
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: cases.import_batch(rows, key), range(2)))
            self.assertEqual(sorted(replayed for _, replayed in results), [False, True])
            self.assertEqual([r["id"] for r in results[0][0]], [r["id"] for r in results[1][0]])
            self.assertEqual(len(cases.recent()), 12)

    def test_browser_equivalent_multipart_and_review(self):
        with tempfile.TemporaryDirectory() as d:
            cases=Cases(Path(d)/"db.sqlite3")
            srv=create_server("127.0.0.1",0,Retriever("keyword"),cases)
            worker=threading.Thread(target=srv.serve_forever)
            worker.start()
            base=f"http://127.0.0.1:{srv.server_port}"
            try:
                self.assertIn(b"Run three-way match",urlopen(base).read())
                self.assertEqual(urlopen(base+"/samples/invoices.csv").read(),self.files["invoices"])
                b="testBoundaryCsv"
                parts=[]
                for name, content in self.files.items():
                    parts.extend([f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.csv"\r\nContent-Type: text/csv\r\n\r\n'.encode(),content,b"\r\n"])
                parts.append(f"--{b}--\r\n".encode())
                headers={"Content-Type":f"multipart/form-data; boundary={b}","Origin":base}
                data=b"".join(parts)
                req=Request(base+"/api/matches",data,headers)
                with urlopen(req) as f:
                    self.assertEqual(f.status,201)
                    rows=json.load(f)["rows"]
                self.assertEqual(len(rows),12)
                approved_match, review_case=rows[0],rows[9]
                self.assertEqual(approved_match["status"],"matched")
                self.assertEqual(review_case["status"],"pending")
                payload=json.dumps({"actor":"buyer","decision":"approve","note":"Reviewed sample."}).encode()
                hdr={"Content-Type":"application/json","Origin":base}
                with urlopen(Request(base+f'/api/cases/{review_case["id"]}/review',payload,hdr)) as f:
                    self.assertEqual(json.load(f)["status"],"approved")
                self.assertEqual(cases.get(review_case["id"])["events"][0]["note"],"Reviewed sample.")
                # A double-click or network retry must not reset the prior decision.
                with urlopen(Request(base+"/api/matches",data,headers)) as f:
                    self.assertEqual(f.status,200)
                    replay=json.load(f)
                self.assertTrue(replay["replayed"])
                self.assertEqual([r["id"] for r in replay["rows"]],[r["id"] for r in rows])
                self.assertEqual(replay["rows"][9]["status"],"approved")
                self.assertEqual(len(cases.get(review_case["id"])["events"]),1)
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(base+f'/api/cases/{approved_match["id"]}/review',payload,hdr))
                self.assertEqual(err.exception.code,400)
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(base+"/api/matches",data,{**headers,"Origin":"http://example.test"}))
                self.assertEqual(err.exception.code,403)
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(base+"/api/matches",f"--{b}--\r\n".encode(),headers))
                self.assertEqual(err.exception.code,400)
                self.assertEqual(len(cases.recent()),12)
            finally:
                srv.shutdown()
                srv.server_close()
                worker.join()


if __name__=="__main__":
    unittest.main()
