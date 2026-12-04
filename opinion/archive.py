"""Durable ingestion checkpoints and offline search over facility-specific judgments."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, fields
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
import unicodedata

from .classify import Decision
from .facilities import list_facilities
from .source import KST, Post
from .summary import CHANNELS, SENTIMENTS, STATUSES, canonical_url

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "data" / "opinion.sqlite3"
LABELS = (*STATUSES, "pending")

# These are the two analyzer ID families produced by the rule and trained classifiers.
# Unidentified legacy decisions stay readable until their stored text is reanalyzed.
_CLASSIC_MODEL = "(COALESCE(model_id,'') GLOB 'local/rules-v[0-9]*' OR COALESCE(model_id,'') GLOB 'local/tfidf-*')"
_NEEDS_ANALYSIS = f"(decision IS NULL OR status='failed' OR NOT {_CLASSIC_MODEL})"

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS aliases (
    source TEXT NOT NULL, identity TEXT NOT NULL, document_key TEXT NOT NULL,
    PRIMARY KEY (source, identity)
);
CREATE TABLE IF NOT EXISTS inbox (
    source TEXT NOT NULL, facility_id TEXT NOT NULL, document_key TEXT NOT NULL,
    channel TEXT NOT NULL, source_id TEXT NOT NULL, url TEXT NOT NULL,
    title TEXT NOT NULL, snippet TEXT NOT NULL, source_date TEXT,
    date_kind TEXT NOT NULL, observed_at TEXT NOT NULL,
    PRIMARY KEY (source, facility_id, document_key)
);
CREATE INDEX IF NOT EXISTS inbox_by_observation ON inbox(source,facility_id,observed_at,document_key);
CREATE TABLE IF NOT EXISTS records (
    source TEXT NOT NULL, facility_id TEXT NOT NULL, document_key TEXT NOT NULL,
    facility_name TEXT NOT NULL, channel TEXT NOT NULL, source_id TEXT NOT NULL, url TEXT NOT NULL,
    title TEXT NOT NULL, snippet TEXT NOT NULL, title_search TEXT NOT NULL, snippet_search TEXT NOT NULL,
    source_date TEXT, date_kind TEXT NOT NULL, observed_at TEXT NOT NULL,
    content_sig TEXT NOT NULL, scope_sig TEXT, model_id TEXT, prompt_version TEXT,
    status TEXT NOT NULL DEFAULT 'pending', decision TEXT,
    PRIMARY KEY (source, facility_id, document_key)
);
CREATE INDEX IF NOT EXISTS records_by_channel ON records(source,channel,status);
CREATE INDEX IF NOT EXISTS records_by_date ON records(source,source_date);
CREATE INDEX IF NOT EXISTS records_by_observation ON records(source,observed_at);
-- Covering indexes for dashboard counts, with and without a facility filter, and the
-- evidence list order so a page reads 50 rows instead of sorting the whole archive.
CREATE INDEX IF NOT EXISTS records_summary ON records(source,channel,status,document_key,source_date,model_id);
CREATE INDEX IF NOT EXISTS records_facility_summary
    ON records(source,facility_id,channel,status,document_key,source_date,model_id);
CREATE INDEX IF NOT EXISTS records_latest ON records(source,COALESCE(source_date,SUBSTR(observed_at,1,10)) DESC,
    observed_at DESC,facility_id,document_key);
CREATE INDEX IF NOT EXISTS records_classic_queue ON records(source,facility_id,(status='failed'),observed_at,document_key)
    WHERE {_NEEDS_ANALYSIS};
CREATE TABLE IF NOT EXISTS collection_states (
    source TEXT NOT NULL, facility_id TEXT NOT NULL, channel TEXT NOT NULL,
    observed_at TEXT NOT NULL, state TEXT NOT NULL,
    PRIMARY KEY (source, facility_id, channel)
);
CREATE TABLE IF NOT EXISTS collection_success (source TEXT PRIMARY KEY, observed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
    status TEXT NOT NULL, stats TEXT NOT NULL DEFAULT '{{}}', error TEXT
);
CREATE INDEX IF NOT EXISTS runs_by_source ON runs(source,id);
-- Judgments corrected by a reviewer. Kept apart from records so re-judging never overwrites them;
-- the dashboard reads COALESCE(corrections.status, records.status).
CREATE TABLE IF NOT EXISTS corrections (
    source TEXT NOT NULL, facility_id TEXT NOT NULL, document_key TEXT NOT NULL,
    status TEXT NOT NULL, previous_status TEXT, note TEXT, corrected_at TEXT NOT NULL,
    PRIMARY KEY (source, facility_id, document_key)
);
"""
_POST_FIELDS = ("channel", "source_id", "url", "title", "snippet", "source_date", "date_kind", "observed_at")


def _now():
    return datetime.now(KST).isoformat(timespec="seconds")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _search_key(value):
    return unicodedata.normalize("NFC", value).casefold()


def _digest(*values):
    return hashlib.sha256(_json(values).encode("utf-8")).hexdigest()


def _scope(facility):
    return _digest(facility.name, facility.aliases, facility.scope)


def _status(decision):
    if decision.error:
        return "failed"
    if decision.relevance == "irrelevant":
        return "irrelevant"
    return decision.sentiment or "held"


def _identity(conn, source, post, *, create=False, merges=None):
    url = canonical_url(post.url)
    identities = []
    if url:
        identities.append("url:" + url)
    if post.source_id:
        identities.append("id:" + _json([post.channel, post.source_id]))
    if not identities:
        raise ValueError("문서 URL 또는 출처 문서 ID가 필요합니다.")
    # The original news URL can be added or changed by the API on successive observations.
    keys, missing = [], []
    for identity in identities:
        row = conn.execute("SELECT document_key FROM aliases WHERE source=? AND identity=?",
                           (source, identity)).fetchone()
        if row is None:
            missing.append(identity)
        elif row[0] not in keys:
            keys.append(row[0])
    document_key = keys[0] if keys else url or identities[0]
    if create:
        for previous in keys[1:]:
            _merge_document(conn, source, document_key, previous)
            if merges is not None:
                merges.append((previous, document_key))
        conn.executemany("INSERT OR IGNORE INTO aliases VALUES (?,?,?)",
                         [(source, identity, document_key) for identity in missing])
    return document_key


def _merge_document(conn, source, keep, previous):
    # A gateway ID can be paired with a newly discovered original URL. Unite the two
    # earlier clusters. Prefer a completed judgment to an unfinished snapshot.
    old = conn.execute(f"SELECT rowid, facility_id, observed_at, decision, status, {_CLASSIC_MODEL} AS classic FROM records WHERE source=? AND document_key=?",
                       (source, previous)).fetchall()
    for record in old:
        current = conn.execute(f"SELECT rowid, observed_at, decision, status, {_CLASSIC_MODEL} AS classic FROM records WHERE source=? AND facility_id=? AND document_key=?",
                               (source, record["facility_id"], keep)).fetchone()
        if current:
            def rank(row):
                completed = bool(row["decision"]) and row["status"] != "failed"
                return (completed and row["classic"], completed, row["observed_at"], bool(row["decision"]))
            if rank(record) <= rank(current):
                conn.execute("DELETE FROM records WHERE rowid=?", (record["rowid"],))
                continue
            conn.execute("DELETE FROM records WHERE rowid=?", (current["rowid"],))
        conn.execute("UPDATE records SET document_key=? WHERE rowid=?", (keep, record["rowid"]))
    conn.execute("UPDATE OR IGNORE inbox SET document_key=? WHERE source=? AND document_key=?",
                 (keep, source, previous))
    conn.execute("DELETE FROM inbox WHERE source=? AND document_key=?", (source, previous))
    conn.execute(f"""DELETE FROM inbox WHERE source=? AND document_key=? AND EXISTS (
                    SELECT 1 FROM records WHERE records.source=inbox.source AND records.facility_id=inbox.facility_id
                    AND records.document_key=inbox.document_key AND NOT {_NEEDS_ANALYSIS})""",
                 (source, keep))
    conn.execute("UPDATE aliases SET document_key=? WHERE source=? AND document_key=?", (keep, source, previous))


def _stage(conn, source, facility, post, key, scope_sig):
    """Preserve the previous judgment only when it still describes this input."""
    signature = _digest(post.title, post.snippet, post.channel)
    args = (source, facility.id, key, facility.name, post.channel, post.source_id, post.url,
            post.title, post.snippet, _search_key(post.title), _search_key(post.snippet),
            post.source_date, post.date_kind, post.observed_at, signature, scope_sig)
    conn.execute("""
        INSERT INTO records(source,facility_id,document_key,facility_name,channel,source_id,url,
            title,snippet,title_search,snippet_search,source_date,date_kind,observed_at,content_sig,scope_sig)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(source,facility_id,document_key) DO UPDATE SET
            facility_name=excluded.facility_name, channel=excluded.channel, source_id=excluded.source_id,
            url=excluded.url, title=excluded.title, snippet=excluded.snippet,
            title_search=excluded.title_search, snippet_search=excluded.snippet_search,
            source_date=excluded.source_date, date_kind=excluded.date_kind, observed_at=excluded.observed_at,
            content_sig=excluded.content_sig, scope_sig=excluded.scope_sig,
            decision=CASE WHEN content_sig=excluded.content_sig AND scope_sig=excluded.scope_sig THEN decision END,
            status=CASE WHEN content_sig=excluded.content_sig AND scope_sig=excluded.scope_sig THEN status ELSE 'pending' END
        WHERE excluded.observed_at>=records.observed_at
        """, args)


class Archive:
    def __init__(self, path=DEFAULT_PATH):
        self.path = Path(path)

    def init(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._write() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            conn.execute("PRAGMA optimize")

    @contextmanager
    def _write(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @contextmanager
    def _read(self):
        # Before the first crawl a search can return its normal empty shape, without creating a DB.
        conn = None
        if self.path.is_file():
            uri = self.path.resolve().as_uri()
            for mode in ("ro", "rw"):
                try:
                    conn = sqlite3.connect(f"{uri}?mode={mode}", uri=True, timeout=30)
                    conn.execute("PRAGMA query_only=ON")
                    has_records = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='records'").fetchone()
                    if not has_records:
                        conn.close()
                        conn = None
                    break
                except sqlite3.Error as exc:
                    if conn is not None:
                        conn.close()
                        conn = None
                    # Apple's SQLite may need a writable handle to create the -shm
                    # and -wal files for a copied WAL database. Keep queries read-only.
                    if mode != "ro" or str(exc) not in ("unable to open database file", "attempt to write a readonly database"):
                        raise
        if conn is None:
            conn = sqlite3.connect(":memory:")
            conn.executescript(_SCHEMA)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN")
            yield conn
        finally:
            conn.close()

    def correct(self, source, facility_id, document_key, status, note=None):
        """Store a reviewer's status for one judged post; status None removes the correction.
        Returns the stored row, or None when the post is not in the archive."""
        self.init()
        with self._write() as conn:
            found = conn.execute("SELECT status FROM records WHERE source=? AND facility_id=? AND document_key=?",
                                 (source, facility_id, document_key)).fetchone()
            if not found:
                return None
            if status is None:
                conn.execute("DELETE FROM corrections WHERE source=? AND facility_id=? AND document_key=?",
                             (source, facility_id, document_key))
                return {"status": found["status"], "reviewed": False}
            conn.execute("""INSERT INTO corrections(source, facility_id, document_key, status, previous_status, note, corrected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, facility_id, document_key) DO UPDATE SET
                    status=excluded.status, note=excluded.note, corrected_at=excluded.corrected_at""",
                         (source, facility_id, document_key, status, found["status"], note, _now()))
            return {"status": status, "reviewed": True}

    def prune(self, source, keep_days, today=None):
        """Delete posts older than `keep_days` (by publication date, or the day first seen when the
        post has none). Posts a reviewer corrected are kept, so their labels stay in the gold data.
        Returns the number of deleted judgments and unjudged posts."""
        today = today or datetime.now(KST).date()
        cutoff = (today - timedelta(days=keep_days)).isoformat()
        age = "COALESCE(source_date, SUBSTR(observed_at, 1, 10)) < ?"
        self.init()
        with self._write() as conn:
            records = conn.execute(f"""DELETE FROM records WHERE source=? AND {age} AND NOT EXISTS (
                SELECT 1 FROM corrections c WHERE c.source=records.source AND c.facility_id=records.facility_id
                  AND c.document_key=records.document_key)""", (source, cutoff)).rowcount
            inbox = conn.execute(f"DELETE FROM inbox WHERE source=? AND {age}", (source, cutoff)).rowcount
            # Identity aliases of documents that no longer exist anywhere.
            conn.execute("""DELETE FROM aliases WHERE source=? AND document_key NOT IN (
                SELECT document_key FROM records WHERE source=? UNION SELECT document_key FROM inbox WHERE source=?)""",
                         (source, source, source))
        return {"cutoff": cutoff, "records": records, "inbox": inbox}

    def start_run(self, source, observed_at=None, *, stats=None):
        at = observed_at or _now()
        with self._write() as conn:
            conn.execute("UPDATE runs SET status='interrupted', finished_at=?, error=? WHERE source=? AND status='running'",
                         (at, "이전 수집이 완료되기 전에 종료되었습니다.", source))
            return conn.execute("INSERT INTO runs(source,started_at,status,stats) VALUES(?,?,'running',?)",
                                (source, at, _json(stats or {}))).lastrowid

    def finish_run(self, run_id, status, stats=None, error=None, observed_at=None):
        if status not in ("completed", "partial", "failed", "interrupted"):
            raise ValueError("올바르지 않은 수집 실행 상태입니다.")
        with self._write() as conn:
            conn.execute("UPDATE runs SET finished_at=?, status=?, stats=?, error=? WHERE id=? AND status='running'",
                         (observed_at or _now(), status, _json(stats or {}), error, run_id))

    def save_batch_state(self, source, facility, channel_state, observed_at):
        with self._write() as conn:
            conn.execute("""
                INSERT INTO collection_states VALUES(?,?,?,?,?)
                ON CONFLICT(source,facility_id,channel) DO UPDATE SET observed_at=excluded.observed_at,state=excluded.state
                WHERE excluded.observed_at>=collection_states.observed_at""",
                (source, facility.id, channel_state.channel, observed_at, _json(asdict(channel_state))))
            if channel_state.status == "ok":
                conn.execute("""INSERT INTO collection_success VALUES(?,?) ON CONFLICT(source)
                    DO UPDATE SET observed_at=MAX(observed_at,excluded.observed_at)""", (source, observed_at))

    def stage_posts(self, source, facility, posts, *, duplicate_posts=()):
        scope_sig = _scope(facility)
        with self._write() as conn:
            seen = set()
            for post in posts:
                key = _identity(conn, source, post, create=True)
                if key not in seen:
                    _stage(conn, source, facility, post, key, scope_sig)
                    seen.add(key)
            for post in duplicate_posts:
                _identity(conn, source, post, create=True)

    def stage_new_posts(self, source, facility, posts, *, publish_pending=False, observed=None, completed=None):
        """Checkpoint first sightings and preserve the first snapshot for analysis.

        Pass the same observed/completed sets throughout a facility's run to count unique
        identities and those that were already judged on first sight. Collection-only runs
        can publish the raw, pending documents for offline search.
        """
        if completed is not None and observed is None:
            raise ValueError("완료 건수를 집계하려면 관측한 문서 집합도 필요합니다.")
        posts = list(posts)
        if not posts:
            return []
        added, merges = [], []
        page = {}
        fields = ",".join(_POST_FIELDS)
        scope_sig = _scope(facility) if publish_pending else None
        with self._write() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # First reconcile the whole page: a later result can join two earlier URL/ID aliases.
            for post in posts:
                _identity(conn, source, post, create=True, merges=merges)
            for post in posts:
                key = _identity(conn, source, post)
                if key in page:
                    continue
                ident = (source, facility.id, key)
                lookup = "WHERE source=? AND facility_id=? AND document_key=?"
                record = conn.execute(f"SELECT NOT {_NEEDS_ANALYSIS} FROM records {lookup}",
                                      ident).fetchone()
                page[key] = bool(record and record[0])
                if record:
                    if not publish_pending and not page[key]:
                        # Adopt a pending or older non-classical record only when this pipeline
                        # discovers it. Keep the same snapshot a later decision will reference.
                        conn.execute(f"""INSERT OR IGNORE INTO inbox(source,facility_id,document_key,{fields})
                            SELECT source,facility_id,document_key,{fields} FROM records {lookup}""", ident)
                    continue
                if publish_pending:
                    queued = conn.execute(f"SELECT {fields} FROM inbox {lookup}", ident).fetchone()
                    _stage(conn, source, facility, Post(**dict(queued)) if queued else post, key, scope_sig)
                    if queued:
                        continue
                else:
                    values = tuple(getattr(post, name) for name in _POST_FIELDS)
                    inserted = conn.execute(f"""INSERT INTO inbox(source,facility_id,document_key,{fields})
                                            VALUES(?,?,?, ?,?,?,?,?,?,?,?)
                                            ON CONFLICT(source,facility_id,document_key) DO NOTHING""", (*ident, *values))
                    if not inserted.rowcount:
                        continue
                added.append(post)
        if observed is not None:
            # Apply metrics only after the page transaction commits.
            for previous, key in merges:
                for tracked in (observed, completed):
                    if tracked is not None and previous in tracked:
                        tracked.remove(previous)
                        tracked.add(key)
            if completed is not None:
                completed.update(key for key, was_done in page.items() if was_done and key not in observed)
            observed.update(page)
        return added

    def known_count(self, source, facility, posts):
        """How many of these posts this facility has already stored (by URL or source ID)."""
        if not posts or not self.path.is_file():
            return 0
        found = 0
        with self._read() as conn:
            for post in posts:
                identities = []
                if url := canonical_url(post.url):
                    identities.append("url:" + url)
                if post.source_id:
                    identities.append("id:" + _json([post.channel, post.source_id]))
                for identity in identities:
                    row = conn.execute("""SELECT 1 FROM aliases AS a JOIN records AS r
                        ON r.source=a.source AND r.document_key=a.document_key AND r.facility_id=?
                        WHERE a.source=? AND a.identity=? LIMIT 1""", (facility.id, source, identity)).fetchone()
                    if row:
                        found += 1
                        break
        return found

    def pending_new_posts(self, source, facility, channels, limit, *, include_legacy=True):
        """Read unfinished work. Explicit archive analysis can also select unenrolled legacy rows."""
        return self.pending_page(source, facility, channels, limit, include_legacy=include_legacy)[0]

    def pending_page(self, source, facility, channels, limit, *, include_legacy=True, after=None):
        """Read a bounded page and a stable cursor even as earlier rows are classified."""
        selected = tuple(channels)
        if not selected or limit == 0:
            return [], None
        slots = ",".join("?" for _ in selected)
        fields = ",".join(_POST_FIELDS)
        saved_fields = ",".join("r." + field for field in _POST_FIELDS)
        record_source = "records AS r"
        if not include_legacy:
            # Drive the lookup from the enrolled keys so a small incremental run does not
            # traverse every unfinished article in an older, potentially large collection.
            record_source = """inbox AS i CROSS JOIN records AS r
                               ON i.source=r.source AND i.facility_id=r.facility_id AND i.document_key=r.document_key"""
        cap = -1 if limit is None else min(limit, 2**63 - 1)
        cursor_args = after or ()
        queued_after = "AND (0, i.observed_at, i.document_key) > (?, ?, ?)" if after else ""
        unfinished_after = "AND ((r.status='failed'), r.observed_at, r.document_key) > (?, ?, ?)" if after else ""
        args = (source, facility.id, *selected, *cursor_args, cap)
        with self._read() as conn:
            # Limit each indexed input before combining it. A one-post resume should not
            # materialize thousands of archived titles and snippets.
            rows = conn.execute(f"""
                WITH queued AS (
                    SELECT {fields},document_key,0 AS retry FROM inbox AS i
                    WHERE source=? AND facility_id=? AND channel IN ({slots}) AND NOT EXISTS (
                        SELECT 1 FROM records AS r WHERE i.source=r.source AND i.facility_id=r.facility_id
                        AND i.document_key=r.document_key) {queued_after}
                    ORDER BY observed_at,document_key LIMIT ?
                ), unfinished AS (
                    SELECT {saved_fields},r.document_key,(r.status='failed') AS retry FROM {record_source}
                    WHERE r.source=? AND r.facility_id=? AND r.channel IN ({slots})
                    AND {_NEEDS_ANALYSIS} {unfinished_after}
                    ORDER BY retry,r.observed_at,r.document_key LIMIT ?
                )
                SELECT * FROM queued UNION ALL SELECT * FROM unfinished
                ORDER BY retry,observed_at,document_key LIMIT ?
                """, (*args, *args, cap)).fetchall()
            posts = [Post(**{name: row[name] for name in _POST_FIELDS}) for row in rows]
            last = rows[-1] if rows else None
            cursor = (last["retry"], last["observed_at"], last["document_key"]) if last else None
            return posts, cursor

    def pending_posts(self, source, facility, model_id, prompt_version, channels=None, *, limit=None):
        selected = tuple(CHANNELS if channels is None else channels)
        if not selected:
            return []
        slots = ",".join("?" for _ in selected)
        with self._read() as conn:
            rows = conn.execute(f"""
                SELECT {','.join(_POST_FIELDS)} FROM records WHERE source=? AND facility_id=? AND channel IN ({slots})
                AND (decision IS NULL OR status='failed' OR model_id IS NOT ? OR prompt_version IS NOT ? OR scope_sig IS NOT ?)
                ORDER BY (status='failed'),observed_at,document_key LIMIT ?
                """, (source, facility.id, *selected, model_id, prompt_version, _scope(facility),
                      -1 if limit is None else limit))
            return [Post(**dict(r)) for r in rows]

    def cached_decision(self, source, facility, post, model_id, prompt_version):
        with self._read() as conn:
            key = _identity(conn, source, post)
            row = conn.execute("""
                SELECT decision FROM records WHERE source=? AND facility_id=? AND document_key=?
                AND decision IS NOT NULL AND status!='failed' AND model_id=? AND prompt_version=?
                AND scope_sig=? AND content_sig=?""",
                (source, facility.id, key, model_id, prompt_version, _scope(facility),
                 _digest(post.title, post.snippet, post.channel))).fetchone()
        if not row:
            return None
        value = json.loads(row[0])
        return Decision(**{field.name: value[field.name] for field in fields(Decision) if field.name in value})

    def save_decision(self, source, facility, post, decision):
        self.save_decisions(source, facility, [(post, decision)])

    def save_decisions(self, source, facility, results):
        """Atomically publish a bounded batch of decisions with their original snapshots."""
        scope_sig = _scope(facility)
        with self._write() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for post, decision in results:
                key = _identity(conn, source, post, create=True)
                identity = (source, facility.id, key)
                signature = _digest(post.title, post.snippet, post.channel)
                observed = conn.execute("""
                    SELECT observed_at,content_sig FROM records
                    WHERE source=? AND facility_id=? AND document_key=?""", identity).fetchone()
                if (observed and post.observed_at <= observed["observed_at"]
                        and observed["content_sig"] != signature):
                    continue  # A newer raw snapshot won the race with this judgment.
                _stage(conn, source, facility, post, key, scope_sig)
                conn.execute("""
                    UPDATE records SET decision=?,status=?,model_id=?,prompt_version=?,scope_sig=?
                    WHERE source=? AND facility_id=? AND document_key=? AND content_sig=?
                    """, (_json(asdict(decision)), _status(decision), decision.model_id,
                          decision.prompt_version, scope_sig, *identity, signature))
                if not decision.error:
                    conn.execute("DELETE FROM inbox WHERE source=? AND facility_id=? AND document_key=?", identity)

    @staticmethod
    def _metadata(conn, source):
        states = conn.execute("SELECT observed_at,state FROM collection_states WHERE source=?", (source,)).fetchall()
        state_times = {s["observed_at"] for s in states}
        last_attempt = max(state_times, default=None)
        run = collection_run = None
        for row in conn.execute("SELECT * FROM runs WHERE source=? ORDER BY id DESC", (source,)):
            record = dict(row)
            stats = record["stats"] = json.loads(record["stats"])
            if run is None:
                run = record
            # Flagged runs are unambiguous. Older archives only have observed channel
            # states and counters; those prove collection took place for a legacy run.
            was_collection = stats.get("collect_requested")
            if was_collection is None:
                was_collection = bool(stats.get("fetched") or stats.get("channel_failures")
                                      or record["started_at"] in state_times)
            if was_collection:
                collection_run = record
                break
        latest = conn.execute("SELECT MAX(observed_at) FROM records WHERE source=?", (source,)).fetchone()[0]
        success_table = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='collection_success'").fetchone()
        good = None
        if success_table:
            row = conn.execute("SELECT observed_at FROM collection_success WHERE source=?", (source,)).fetchone()
            good = row[0] if row else None
        if good is None:
            # Compatibility with existing DBs. Search never runs migrations.
            good = max((s["observed_at"] for s in states if json.loads(s["state"])["status"] == "ok"), default=None)
        return {"archive_ready": bool(latest or good), "last_run": run, "last_collection_run": collection_run,
                "last_data_at": latest, "last_collected_at": last_attempt, "last_successful_collection_at": good}

    def metadata(self, source):
        with self._read() as conn:
            return self._metadata(conn, source)

    def query(self, source, facility_id=None, keyword="", channels=CHANNELS,
              status=None, page=1, page_size=50):
        """Filter archived articles; status and pagination apply only to the evidence list."""
        if source not in ("demo", "naver"):
            raise ValueError("지원하지 않는 자료 출처입니다.")
        selected = tuple(dict.fromkeys(channels))
        if not selected or any(c not in CHANNELS for c in selected):
            raise ValueError("조회할 채널을 선택하세요.")
        if status and status not in LABELS:
            raise ValueError("지원하지 않는 판정입니다.")
        if type(page) is not int or page < 1 or type(page_size) is not int or not 1 <= page_size <= 1000:
            raise ValueError("페이지 또는 페이지 크기가 범위를 벗어났습니다.")
        text = _search_key(keyword.strip())
        where = "source=? AND channel IN (" + ",".join("?" for _ in selected) + ")"
        parameters = [source, *selected]
        if facility_id:
            where += " AND facility_id=?"
            parameters.append(facility_id)
        if text:
            where += " AND (instr(title_search,?)>0 OR instr(snippet_search,?)>0)"
            parameters.extend((text, text))

        with self._read() as conn:
            meta = self._metadata(conn, source)
            searched_at = _now()
            at = meta["last_data_at"] or meta["last_collected_at"] or searched_at
            end = datetime.fromisoformat(at).date()
            days = [(end - timedelta(days=n)).isoformat() for n in reversed(range(14))]
            counts = dict.fromkeys(LABELS, 0)
            by_channel = {ch: counts.copy() for ch in selected}
            for item in conn.execute(f"SELECT channel,status,COUNT(*) AS n FROM records WHERE {where} GROUP BY channel,status", parameters):
                counts[item["status"]] += item["n"]
                by_channel[item["channel"]][item["status"]] = item["n"]
            documents, undated = conn.execute(f"SELECT COUNT(DISTINCT document_key), COUNT(*)-COUNT(source_date) FROM records WHERE {where}",
                                               parameters).fetchone()
            dated = conn.execute(f"""
                SELECT source_date,channel,status,COUNT(*) AS n FROM records WHERE {where}
                AND source_date BETWEEN ? AND ? AND status IN ('positive','negative')
                GROUP BY source_date,channel,status""", [*parameters, days[0], days[-1]])
            daily = {(r[0],r[1],r[2]):r[3] for r in dated}
            included = sum(counts.values())
            total_rows = counts[status] if status else included
            pages = (total_rows + page_size - 1) // page_size
            page = min(page, max(1, pages))
            row_where = where + (" AND status=?" if status else "")
            row_parameters = [*parameters, *([status] if status else []), page_size, (page-1)*page_size]
            data = conn.execute(f"""SELECT * FROM records WHERE {row_where}
                ORDER BY COALESCE(source_date,SUBSTR(observed_at,1,10)) DESC,observed_at DESC,facility_id,document_key
                LIMIT ? OFFSET ?""", row_parameters)
            rows = [self._result_row(r) for r in data]
            models = [r[0] for r in conn.execute(f"SELECT DISTINCT model_id FROM records WHERE {where} AND status!='pending' AND model_id IS NOT NULL ORDER BY model_id", parameters)]
            states = self._channel_states(conn, source, facility_id, selected, by_channel)

        completed = sum(counts[k] for k in SENTIMENTS)
        counts.update(unique=included, fetched=included, duplicates=0, completed=completed)
        pos, neg = counts["positive"], counts["negative"]
        direction = "none" if not pos+neg else "tie" if pos == neg else "positive" if pos > neg else "negative"
        fac = next((f for f in list_facilities() if f.id == facility_id), None)
        return {**meta, "facility":{"id":facility_id or "", "name": fac.name if fac else facility_id or "전체 시설·사업"},
                "source":source, "observed_at":at, "searched_at":searched_at, "channels":states,
                "counts":counts, "by_channel":by_channel, "trend":[
                    {"date":day,"channel":ch,"positive":daily.get((day,ch,"positive"),0),
                     "negative":daily.get((day,ch,"negative"),0)} for day in days for ch in selected if ch != "cafe"],
                "undated":undated, "rows":rows, "model":", ".join(models), "positive_pct":100*pos/completed if completed else None,
                "directional_positive_pct":100*pos/(pos+neg) if pos+neg else None, "direction":direction,
                "documents":documents, "total_rows":total_rows, "page":page, "page_size":page_size, "pages":pages}

    @staticmethod
    def _result_row(r):
        verdict = json.loads(r["decision"]) if r["decision"] else {}
        result = {k:r[k] for k in (*_POST_FIELDS,"document_key","facility_id","facility_name","status")}
        for k in ("relevance","aspect","exclusion_reason","model_id","prompt_version","latency_s"):
            result[k] = verdict.get(k)
        result["evidence"] = verdict.get("evidence", [])
        result["reason"] = verdict.get("error") or verdict.get("reason") or "분석 대기"
        return result

    @staticmethod
    def _channel_states(conn, source, facility_id, selected, by_channel):
        sql = "SELECT channel,state FROM collection_states WHERE source=?"
        params = [source]
        if facility_id:
            sql += " AND facility_id=?"
            params.append(facility_id)
        raw = {ch:[] for ch in selected}
        for row in conn.execute(sql, params):
            if row["channel"] in raw:
                raw[row["channel"]].append(json.loads(row["state"]))
        result = []
        for ch, entries in raw.items():
            errors = list(dict.fromkeys(s["error"] for s in entries if s.get("error")))
            result.append({"channel":ch, "status":"failed" if any(s["status"] == "failed" for s in entries) else "ok",
                           "error":" / ".join(errors) or None, "returned":sum(s["returned"] for s in entries),
                           "stored":sum(by_channel[ch].values()), "total":entries[0].get("total") if len(entries)==1 else None,
                           "query_totals":entries[0].get("query_totals", {}) if len(entries)==1 else {}})
        return result
