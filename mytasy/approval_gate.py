"""Portable single-use approval ledger. No bot credentials or network calls.

A caller must authenticate the Telegram event before passing its sender, chat and
message identity here. This module never sends a roster request itself.
"""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time

FINAL = frozenset({"applied", "held", "uncertain", "denied", "expired"})


def canonical_digest(plan):
    return sha256(json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class ApprovalGate:
    def __init__(self, file):
        self.file = Path(file)
        self.file.touch(mode=0o600, exist_ok=True)
        if self.file.stat().st_mode & 0o077:
            raise ValueError("Approval ledger must not be readable by others")
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS cards (
                code TEXT PRIMARY KEY, account TEXT NOT NULL, sender TEXT NOT NULL,
                chat TEXT NOT NULL, message TEXT NOT NULL, digest TEXT NOT NULL,
                plan TEXT NOT NULL, expires REAL NOT NULL, status TEXT NOT NULL,
                UNIQUE(account,digest))""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_open_per_account ON cards(account)
                WHERE status IN ('pending','processing','uncertain')""")
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                code TEXT NOT NULL, update_id TEXT NOT NULL, PRIMARY KEY(code,update_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS executions (
                code TEXT PRIMARY KEY, digest TEXT NOT NULL)""")

    def connect(self):
        db = sqlite3.connect(self.file, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def issue(self, *, code, account, sender, chat, message, plan, expires, now=None):
        now = time.time() if now is None else now
        if not all(isinstance(x, str) and x for x in (code,account,sender,chat,message)) or expires <= now:
            raise ValueError("Invalid or expired approval")
        plan_id = canonical_digest(plan)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE cards SET status='expired' WHERE status='pending' AND expires<=?", (now,))
            db.execute("INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?)", (code,account,sender,chat,message,plan_id,
                       json.dumps(plan,sort_keys=True,allow_nan=False),expires,"pending"))
        return plan_id

    def decide(self, *, code, sender, chat, message, update_id, approve, now=None):
        """Return a plan only when a currently pending exact card wins the claim.

        Repeated/old/denied/expired cards return a saved status and no plan.
        `processing` persists across crashes; it cannot be claimed again.
        """
        now = time.time() if now is None else now
        if type(approve) is not bool or not update_id:
            raise ValueError("Strict approval and provider update ID required")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM cards WHERE code=? AND sender=? AND chat=? AND message=?",
                             (code,sender,chat,message)).fetchone()
            if row is None:
                return {"status":"unknown", "execute":False}
            if row["status"] == "pending" and now >= row["expires"]:
                db.execute("UPDATE cards SET status='expired' WHERE code=? AND status='pending'", (code,))
                return {"status":"expired", "execute":False}
            if not db.execute("INSERT OR IGNORE INTO events VALUES (?,?)", (code,update_id)).rowcount:
                return {"status":row["status"], "execute":False}
            if row["status"] != "pending":
                return {"status":row["status"], "execute":False}
            if canonical_digest(json.loads(row["plan"])) != row["digest"]:
                raise ValueError("Stored plan digest mismatch")
            state = "processing" if approve else "denied"
            if db.execute("UPDATE cards SET status=? WHERE code=? AND status='pending'", (state,code)).rowcount != 1:
                return {"status":"already_handled", "execute":False}
            return ({"status":state,"execute":True,"plan":json.loads(row["plan"]),"digest":row["digest"],
                     "expires":row["expires"]} if approve else {"status":state,"execute":False})

    def reserve_execution(self,code,digest,*,now=None):
        """Claim the transport exactly once, even if a caller replays the claim object."""
        now=time.time() if now is None else now
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM cards WHERE code=? AND digest=? AND status='processing' AND expires>?",(code,digest,now)).fetchone():
                return False
            return db.execute("INSERT OR IGNORE INTO executions VALUES (?,?)",(code,digest)).rowcount==1

    def finish(self, code, digest, status):
        if status not in {"applied","held","uncertain"}:
            raise ValueError("Invalid execution outcome")
        with closing(self.connect()) as db, db:
            # Only the original processing claimant may store a terminal result.
            # An uncertain result deliberately blocks a replacement for this account.
            return db.execute("UPDATE cards SET status=? WHERE code=? AND digest=? AND status='processing'",
                              (status,code,digest)).rowcount == 1
