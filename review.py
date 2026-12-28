"""Retrieval and review state machine; no live procurement actions."""
import json
import math
import os
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
VERSION = "synthetic-policy-v1"
MODEL = os.getenv("PO_REVIEW_MODEL", "minishlab/potion-base-8M")
STOP = set("the a an as at by in is was be or when must for of on to and has had if i can how do please this that our my we is it".split())
OUTSIDE = re.compile(r"\b(vacation|overtime|payroll|payslip|holidays?|laptop|password|flight|flights|salary|machine-learning)\b", re.I)


def fixtures(name):
    return json.loads((ROOT / "data" / f"{name}.json").read_text())


def terms(text):
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP]


class Retriever:
    def __init__(self, mode="hybrid"):
        if mode not in {"hybrid", "keyword"}:
            raise ValueError("Unknown retrieval mode")
        self.mode = mode
        self.docs = fixtures("policies")
        self.texts = [f'{d["title"]}. {d["clause"]}' for d in self.docs]
        self.counts = [Counter(terms(t)) for t in self.texts]
        self.lengths = [sum(c.values()) for c in self.counts]
        self.avg_length = sum(self.lengths) / len(self.lengths)
        df = Counter(word for c in self.counts for word in c)
        self.idf = {w: math.log(1 + (len(self.docs) - n + .5)/(n + .5)) for w, n in df.items()}
        if mode == "hybrid":
            import numpy as np
            from model2vec import StaticModel
            self.np = np
            self.encoder = StaticModel.from_pretrained(MODEL)
            self.vectors = self.unit(self.encoder.encode(self.texts))

    def unit(self, vectors):
        return vectors / self.np.maximum(self.np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-8)

    def keyword(self, query):
        words = set(terms(query))
        k, b = 1.2, .75
        return [sum(self.idf[w] * freq * (k + 1)/(freq + k * (1-b+b*n/self.avg_length))
                    for w in words if (freq := c.get(w, 0))) for c, n in zip(self.counts, self.lengths)]

    def rank(self, query):
        bm25 = self.keyword(query)
        scale = max(bm25) or 1
        cosine = [0.] * len(bm25)
        if self.mode == "hybrid" and terms(query):
            cosine = (self.vectors @ self.unit(self.encoder.encode([query]))[0]).tolist()
        items = []
        for i, d in enumerate(self.docs):
            strength = float(cosine[i])
            score = bm25[i] if self.mode == "keyword" else .70 * strength + .30 * bm25[i]/scale
            items.append({"id": d["id"], "title": d["title"], "owner": d["owner"],
                          "clause": d["clause"], "action": d["action"], "sensitivity": d["sensitivity"],
                          "score": score, "cosine": strength, "bm25": bm25[i], "version": VERSION})
        return sorted(items, key=lambda x: (-x["score"], x["id"]))

    def recommend(self, query):
        if not isinstance(query, str) or not query.strip() or len(query) > 400:
            raise ValueError("Enter 1–400 characters about one purchase-order exception.")
        # Domain rules are explicit, not treated as an estimate of model confidence.
        if OUTSIDE.search(query):
            return {"status": "abstained", "reason": "Out-of-scope request detected.", "evidence": [],
                    "action": "No recommendation. Ask a procurement reviewer to classify the request."}
        ranked = self.rank(query)
        first, second = ranked[:2]
        weak = (first["bm25"] < 2.0) if self.mode == "keyword" else (first["cosine"] < .33 or first["score"]-second["score"] < .035)
        if weak:
            return {"status": "abstained", "reason": "Evidence was weak or the two leading policies were too close.",
                    "evidence": [], "action": "No recommendation. Add the relevant document type, discrepancy or supplier context."}
        restricted = first["sensitivity"] == "restricted"
        return {"status": "pending", "reason": "Dual review required by synthetic policy." if restricted else "Human review required.",
                "evidence": [first], "action": first["action"], "min_approvals": 2 if restricted else 1}


class Cases:
    def __init__(self, path):
        self.path = path
        with self.connect() as con:
            con.executescript("""
              CREATE TABLE IF NOT EXISTS cases
              (id INTEGER PRIMARY KEY, query TEXT NOT NULL, recommendation TEXT NOT NULL, status TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS events
              (id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id), actor TEXT NOT NULL,
               decision TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS match_imports
              (batch_key TEXT NOT NULL, position INTEGER NOT NULL,
               case_id INTEGER NOT NULL UNIQUE REFERENCES cases(id),
               PRIMARY KEY(batch_key, position));
            """)

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=5)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        try:
            with con:
                yield con
        finally:
            con.close()

    def create(self, query, result):
        with self.connect() as con:
            case_id = con.execute("INSERT INTO cases(query,recommendation,status) VALUES (?,?,?)",
                                  (query, json.dumps(result), result["status"])).lastrowid
        return self.get(case_id)

    def create_batch(self, results):
        rows, _ = self.import_batch(results)
        return rows

    def import_batch(self, results, batch_key=None):
        """Create a batch atomically, or return the existing cases on exact replay.

        Older cases without a stored batch key are left unchanged.
        """
        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            if batch_key is not None:
                existing = con.execute("""
                    SELECT c.id, c.status, c.recommendation
                    FROM match_imports m JOIN cases c ON c.id = m.case_id
                    WHERE m.batch_key=? ORDER BY m.position
                    """, (batch_key,)).fetchall()
                if existing:
                    return [{"id": row["id"], "status": row["status"],
                             "recommendation": json.loads(row["recommendation"])}
                            for row in existing], True
            ids = []
            for position, r in enumerate(results):
                label = f"{r['invoice_id']} / line {r['invoice_line']} → {r['po_id']} / line {r['po_line']}"
                case_id = con.execute(
                    "INSERT INTO cases(query,recommendation,status) VALUES (?,?,?)",
                    (label, json.dumps(r), r["status"])).lastrowid
                ids.append(case_id)
                if batch_key is not None:
                    con.execute("INSERT INTO match_imports(batch_key,position,case_id) VALUES (?,?,?)",
                                (batch_key, position, case_id))
            return [{"id": id_, "status": r["status"], "recommendation": r}
                    for id_, r in zip(ids, results)], False

    def get(self, case_id):
        with self.connect() as con:
            row = con.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
            if row is None:
                raise KeyError("Case not found.")
            events = [dict(x) for x in con.execute(
                "SELECT actor,decision,note,created_at FROM events WHERE case_id=? ORDER BY id", (case_id,))]
            return {**dict(row), "recommendation": json.loads(row["recommendation"]), "events": events}

    def recent(self):
        with self.connect() as con:
            return [dict(row) for row in con.execute(
                "SELECT id,query,status FROM cases ORDER BY id DESC LIMIT 15")]

    def review(self, case_id, actor, decision, note):
        if not isinstance(actor, str) or actor not in {"buyer", "controller"} or not isinstance(decision, str) or decision not in {"approve", "reject"}:
            raise ValueError("Choose a reviewer role and decision.")
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= 280:
            raise ValueError("A review note of 1–280 characters is required.")
        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
            if row is None:
                raise KeyError("Case not found.")
            if row["status"] != "pending":
                raise ValueError("This case is not awaiting review.")
            approvals = {x[0] for x in con.execute("""
                SELECT actor FROM events WHERE case_id=? AND decision='approve'""", (case_id,))}
            if actor in approvals:
                raise ValueError("This role has already approved.")
            con.execute("INSERT INTO events(case_id,actor,decision,note,created_at) VALUES (?,?,?,?,?)",
                        (case_id, actor, decision, note.strip(), datetime.now(timezone.utc).isoformat()))
            need = json.loads(row["recommendation"])["min_approvals"]
            status = "rejected" if decision == "reject" else ("approved" if len(approvals) + 1 >= need else "pending")
            con.execute("UPDATE cases SET status=? WHERE id=?", (status, case_id))
        return self.get(case_id)
