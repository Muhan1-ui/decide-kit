"""demo/server.py 的回归测试：不联网、不读样例 JD、不依赖 HTTP 客户端。"""
import io
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.request
import zipfile
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from demo import ingest, server, store  # noqa: E402


def _xlsx(sheets):
    """用 zipfile 现造一个最小但结构完整的 xlsx；sheets 是每张表的单元格文本。"""
    def sheet_xml(text):
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row r="1">'
            '<c r="A1" t="inlineStr"><is><t>%s</t></is></c>'
            "</row></sheetData></worksheet>" % text
        )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheets>"
            + "".join(
                '<sheet name="Sheet%d" sheetId="%d" r:id="rId%d"/>' % (i, i, i)
                for i in range(1, len(sheets) + 1)
            )
            + "</sheets></workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(
                '<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>' % (i, i)
                for i in range(1, len(sheets) + 1)
            )
            + "</Relationships>",
        )
        for i, text in enumerate(sheets, 1):
            zf.writestr("xl/worksheets/sheet%d.xml" % i, sheet_xml(text))
    return buf.getvalue()


def _invoice(**overrides):
    out = {
        "invoice_no": "INV-1",
        "issue_date": "2026-01-01",
        "seller": "甲公司",
        "buyer": "乙公司",
        "amount_excl_tax": "1000",
        "tax": "60",
        "total": "1060",
        "items": [{"name": "服务费", "amount": "1060"}],
        "conflict": False,
    }
    out.update(overrides)
    return out


class ResumeTest(unittest.TestCase):
    def test_handle_resume_without_jd_raises(self):
        with self.assertRaises(ValueError) as ctx:
            server.handle_resume("张三的简历", None)
        self.assertIn("JD", str(ctx.exception))


class InvoicePileTest(unittest.TestCase):
    def test_unbalanced_amount_goes_review_even_if_no_conflict(self):
        out = _invoice(amount_excl_tax="1000", tax="60", total="1100", conflict=False)
        self.assertEqual(server._pile("invoice", {"ok": True, "output": out}), "review")

    def test_balanced_amount_goes_auto(self):
        out = _invoice(amount_excl_tax="1000", tax="60", total="1060", conflict=False)
        self.assertEqual(server._pile("invoice", {"ok": True, "output": out}), "auto")

    def test_amounts_with_symbols_and_thousands_separator(self):
        out = _invoice(amount_excl_tax="¥1,000.00", tax="60.00", total="￥1060元")
        self.assertEqual(server._pile("invoice", {"ok": True, "output": out}), "auto")

    def test_unparseable_amount_goes_review_without_raising(self):
        out = _invoice(total="待定")
        self.assertEqual(server._pile("invoice", {"ok": True, "output": out}), "review")


class PersistTest(unittest.TestCase):
    def test_history_write_failure_returns_500(self):
        original = store.DB_PATH
        with tempfile.TemporaryDirectory() as tmp:
            blocker = pathlib.Path(tmp) / "blocker"
            blocker.write_text("not a directory", encoding="utf-8")
            store.DB_PATH = str(blocker / "decidekit.db")
            try:
                with mock.patch.object(
                    server,
                    "handle_ticket",
                    return_value={"ok": True, "output": {}, "raw": "", "latency_ms": 1},
                ):
                    status, body = server._ingest_and_run("ticket", "a.txt", b"hello")
            finally:
                store.DB_PATH = original
        self.assertEqual(status, 500)
        self.assertIs(body["ok"], False)
        self.assertEqual(body["stage"], "persist")


class EndpointTest(unittest.TestCase):
    """真实 uvicorn：慢的 POST /api/invoice 不能挡住并发的 GET /api/health。"""

    def test_slow_invoice_does_not_block_health(self):
        import uvicorn

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp_path = pathlib.Path(tmp.name)

        saved_rate_db = server.RATE_DB
        saved_db = store.DB_PATH
        saved_history = server.HISTORY_FILE
        saved_audit = server.AUDIT_FILE
        saved_auth = server.AUTH_ENABLED
        saved_invoice = server.handle_invoice
        server.RATE_DB = tmp_path / "rate.db"
        store.DB_PATH = str(tmp_path / "decidekit.db")
        server.HISTORY_FILE = tmp_path / "import-history.json"
        server.AUDIT_FILE = tmp_path / "audit.jsonl"
        server.AUTH_ENABLED = False

        def slow_invoice(text):
            time.sleep(2.0)
            return {"ok": True, "output": _invoice(), "raw": "", "latency_ms": 2000}

        server.handle_invoice = slow_invoice

        def restore():
            server.RATE_DB = saved_rate_db
            store.DB_PATH = saved_db
            server.HISTORY_FILE = saved_history
            server.AUDIT_FILE = saved_audit
            server.AUTH_ENABLED = saved_auth
            server.handle_invoice = saved_invoice

        self.addCleanup(restore)

        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()

        config = uvicorn.Config(
            server.app, host="127.0.0.1", port=port, log_level="error"
        )
        srv = uvicorn.Server(config)
        thread = threading.Thread(target=srv.run, daemon=True)
        thread.start()

        def stop():
            srv.should_exit = True
            thread.join(5)

        self.addCleanup(stop)
        deadline = time.monotonic() + 10
        while not srv.started:
            if time.monotonic() > deadline:
                self.fail("uvicorn 未在 10 秒内启动")
            time.sleep(0.02)

        base = f"http://127.0.0.1:{port}"
        result = {}

        def hit_invoice():
            result["a_start"] = time.monotonic()
            req = urllib.request.Request(
                base + "/api/invoice",
                data=json.dumps({"text": "x"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                result["a_status"] = resp.status
                resp.read()
            result["a_end"] = time.monotonic()

        def hit_health():
            time.sleep(0.1)
            t0 = time.monotonic()
            with urllib.request.urlopen(base + "/api/health", timeout=10) as resp:
                result["b_status"] = resp.status
                resp.read()
            result["b_end"] = time.monotonic()
            result["b_elapsed"] = result["b_end"] - t0

        a = threading.Thread(target=hit_invoice)
        b = threading.Thread(target=hit_health)
        a.start()
        b.start()
        a.join(10)
        b.join(10)
        stop()

        self.assertEqual(result.get("a_status"), 200)
        self.assertEqual(result.get("b_status"), 200)
        health_elapsed = result["b_elapsed"]
        slow_elapsed = result["a_end"] - result["a_start"]
        limit = 1.0
        detail = (
            f"health_elapsed={health_elapsed:.3f}s slow_elapsed={slow_elapsed:.3f}s "
            f"abs_limit={limit:.3f}s rel_limit=slow/2={slow_elapsed / 2:.3f}s"
        )
        self.assertLess(health_elapsed, limit, f"health 可能被阻塞（{detail}）")
        self.assertLess(
            health_elapsed,
            slow_elapsed / 2,
            f"health 未显著快于慢请求（{detail}）",
        )
        self.assertLess(result["b_end"], result["a_end"])


class RegradeTest(unittest.TestCase):
    """PATCH /api/history/{role}/{eid} 的直调测试，落盘全部重定向到临时目录。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        out = _invoice()
        data = server._history_empty()
        data["invoice"].append({
            "id": "imp-1",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": server._pile("invoice", {"ok": True, "output": out}),
            "latency_ms": 0,
            "output": out,
            "text": "",
            "created_at": "2026-01-01T00:00:00",
        })
        with server._HISTORY_LOCK:
            server._history_save_unlocked(data)

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        server.AUDIT_FILE = self._audit_file
        self._tmp.cleanup()

    def _saved_item(self, eid="imp-1"):
        return store.get_record("invoice", eid)

    def test_regrade_success_bumps_version_and_recomputes_pile(self):
        status, body = server._regrade("invoice", "imp-1", {"total": "1100"}, "alice")
        self.assertEqual(status, 200)
        item = body["item"]
        self.assertEqual(item["version"], 2)
        self.assertEqual(item["output"]["total"], "1100")
        self.assertEqual(item["output"]["invoice_no"], "INV-1")
        self.assertEqual(item["pile"], "review")   # 改前 auto，改后金额不平
        self.assertEqual(item["updated_by"], "alice")
        self.assertEqual(item["original_output"]["total"], "1060")
        self.assertEqual(self._saved_item()["version"], 2)

    def test_regrade_appends_exactly_one_audit_line(self):
        server._regrade("invoice", "imp-1", {"total": "1100"}, "alice")
        lines = store.list_audit()
        self.assertEqual(len(lines), 1)
        rec = lines[0]
        self.assertEqual(rec["action"], "regrade")
        self.assertEqual(rec["version"], 2)
        self.assertEqual(rec["operator"], "alice")
        self.assertEqual(rec["changed_fields"], ["total"])
        self.assertEqual(rec["before"]["total"], "1060")
        self.assertEqual(rec["after"]["total"], "1100")

    def test_regrade_rejects_field_outside_whitelist(self):
        status, body = server._regrade("invoice", "imp-1", {"output": {}}, None)
        self.assertEqual(status, 400)
        self.assertIs(body["ok"], False)
        saved = self._saved_item()
        self.assertEqual(saved.get("version") or 1, 1)
        self.assertEqual(saved["output"]["total"], "1060")
        self.assertEqual(store.list_audit(), [])

    def test_regrade_missing_record_returns_404(self):
        status, body = server._regrade("invoice", "imp-nope", {"total": "1"}, None)
        self.assertEqual(status, 404)
        self.assertEqual(body["error"], "记录不存在")

    def test_regrade_rolls_back_when_audit_write_fails(self):
        with mock.patch.object(store, "append_audit", side_effect=OSError("boom")):
            status, body = server._regrade("invoice", "imp-1", {"total": "1100"}, "alice")
        self.assertEqual(status, 500)
        self.assertEqual(body["stage"], "audit")
        saved = self._saved_item()
        self.assertEqual(saved["output"]["total"], "1060")
        self.assertEqual(saved.get("version") or 1, 1)
        self.assertEqual(saved["pile"], "auto")


class ConflictsTest(unittest.TestCase):
    """改判 / 导入响应体必须带 _invoice_selfcheck 的冲突明细。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        out = _invoice()
        data = server._history_empty()
        data["invoice"].append({
            "id": "imp-1",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": "green",
            "latency_ms": 0,
            "output": out,
            "text": "",
            "created_at": "2026-01-01T00:00:00",
        })
        with server._HISTORY_LOCK:
            server._history_save_unlocked(data)

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        server.AUDIT_FILE = self._audit_file
        self._tmp.cleanup()

    def test_regrade_unbalanced_returns_conflicts(self):
        status, body = server._regrade("invoice", "imp-1", {"total": "1100"}, "alice")
        self.assertEqual(status, 200)
        self.assertTrue(body["conflicts"])
        self.assertIn("金额不平", body["conflicts"][0])

    def test_regrade_balanced_returns_empty_conflicts(self):
        status, body = server._regrade("invoice", "imp-1", {"seller": "丙公司"}, "alice")
        self.assertEqual(status, 200)
        self.assertEqual(body["conflicts"], [])

    def test_ingest_success_body_has_conflicts_key(self):
        out = _invoice(amount_excl_tax="1000", tax="60", total="1100")
        with mock.patch.object(
            server,
            "handle_invoice",
            return_value={"ok": True, "output": out, "raw": "", "latency_ms": 1},
        ):
            status, body = server._ingest_and_run("invoice", "a.txt", b"hello")
        self.assertEqual(status, 200)
        self.assertIn("conflicts", body)
        self.assertTrue(body["conflicts"])


class ZeroAmountTest(unittest.TestCase):
    def test_zero_total_goes_review(self):
        out = _invoice(amount_excl_tax="0", tax="0", total="0", conflict=False)
        self.assertTrue(server._invoice_selfcheck(out))
        self.assertEqual(server._pile("invoice", {"ok": True, "output": out}), "review")


class PersistConflictsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        self._tmp.cleanup()

    def test_ingested_record_keeps_conflicts_on_disk_and_after_load(self):
        out = _invoice(amount_excl_tax="1000", tax="60", total="1100")
        with mock.patch.object(
            server,
            "handle_invoice",
            return_value={"ok": True, "output": out, "raw": "", "latency_ms": 1},
        ):
            status, body = server._ingest_and_run("invoice", "a.txt", b"hello")
        self.assertEqual(status, 200)
        with server._HISTORY_LOCK:
            data = server._history_load_unlocked()
        rec = next(x for x in data["invoice"] if x["id"] == body["id"])
        self.assertIn("conflicts", rec)
        self.assertTrue(rec["conflicts"])


class RegradeConflictsPersistTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        data = server._history_empty()
        data["invoice"].append({
            "id": "imp-1",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": "auto",
            "latency_ms": 0,
            "output": _invoice(),
            "text": "",
            "created_at": "2026-01-01T00:00:00",
        })
        with server._HISTORY_LOCK:
            server._history_save_unlocked(data)

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        server.AUDIT_FILE = self._audit_file
        self._tmp.cleanup()

    def _saved(self):
        with server._HISTORY_LOCK:
            data = server._history_load_unlocked()
        return next(x for x in data["invoice"] if x["id"] == "imp-1")

    def test_regrade_overwrites_conflicts_and_clears_when_balanced(self):
        server._regrade("invoice", "imp-1", {"total": "1100"}, "alice")
        self.assertTrue(self._saved()["conflicts"])
        server._regrade("invoice", "imp-1", {"total": "1060"}, "alice")
        self.assertEqual(self._saved()["conflicts"], [])


class UploadSizeTest(unittest.TestCase):
    """5 MB 单文件闸门：超限直接 413，不进 ingest、不调模型。"""

    def _fake(self, size, payload):
        return types.SimpleNamespace(
            filename="big.txt", size=size, file=io.BytesIO(payload)
        )

    def test_6mb_file_returns_413_without_calling_model(self):
        fake = self._fake(6 * 1024 * 1024, b"x" * (6 * 1024 * 1024))
        with mock.patch.object(server, "handle_ticket") as handle:
            resp = server.api_run("ticket", fake, None)
        self.assertEqual(resp.status_code, 413)
        body = json.loads(resp.body)
        self.assertEqual(body["stage"], "size")
        self.assertEqual(body["error"], "单文件超过 5 MB 上限，请拆分后再导入")
        handle.assert_not_called()


class ZipBudgetTest(unittest.TestCase):
    def test_zip_bomb_xlsx_rejected(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("xl/worksheets/sheet1.xml", b"\0" * (60 * 1024 * 1024))
        with self.assertRaises(ValueError) as ctx:
            ingest.extract("bomb.xlsx", buf.getvalue())
        self.assertIn("解压后过大", str(ctx.exception))


class MultiSheetTest(unittest.TestCase):
    def test_reads_first_sheet_content_and_reports_all_sheets(self):
        text, kind, meta = ingest.extract(
            "three.xlsx",
            _xlsx(["第一张表内容A", "第二张表内容B", "第三张表内容C"]),
        )
        self.assertEqual(kind, "xlsx")
        self.assertIn("第一张表内容A", text)
        self.assertIn("共 3 张", text)
        self.assertNotIn("第三张表内容C", text)
        self.assertEqual(meta, {"sheets_total": 3, "sheets_read": 1})

    def test_single_sheet_has_no_multi_sheet_hint(self):
        text, kind, meta = ingest.extract("one.xlsx", _xlsx(["唯一一张表的内容"]))
        self.assertEqual(kind, "xlsx")
        self.assertIn("唯一一张表的内容", text)
        self.assertNotRegex(text, r"共\s*\d+\s*张")
        self.assertEqual(meta, {"sheets_total": 1, "sheets_read": 1})


class HistorySelfHealTest(unittest.TestCase):
    """老记录没有 conflicts 字段时，GET 返回前按 output 重算。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        data = server._history_empty()
        data["invoice"].append({
            "id": "imp-old",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": "auto",
            "latency_ms": 0,
            "output": _invoice(amount_excl_tax="1000", tax="60", total="1100"),
            "text": "",
            # 用当前时间：api_history 会先按留存期清理，过旧的夹具会被 purge 掉。
            "created_at": datetime.now().isoformat(timespec="seconds"),
        })
        server.HISTORY_FILE.write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )
        server._migrate_history()

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        self._tmp.cleanup()

    def test_invoice_history_recomputes_conflicts(self):
        self.assertIn("imp-old", [r["id"] for r in store.list_records("invoice")])
        self.assertTrue((self.tmp / "import-history.json.migrated").exists())
        self.assertFalse((self.tmp / "import-history.json").exists())
        body = server.api_history("invoice")
        item = body["items"][0]
        self.assertTrue(item["conflicts"])
        self.assertIn("金额不平", item["conflicts"][0])


class RateLimitTest(unittest.TestCase):
    """跨进程配额：子进程跑满 30 次，父进程第 31 次必须被拒。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._rate_db = server.RATE_DB
        server.RATE_DB = self.tmp / "rate.db"
        self.now = 1_000_000.0   # 固定窗口，避免真实时间跨界

    def tearDown(self):
        server.RATE_DB = self._rate_db
        self._tmp.cleanup()

    def _child_take(self, n):
        """另起一个 python 进程，对同一个 RATE_DB 调用 n 次 _rate_take。"""
        code = (
            "import json; from demo import server;"
            "print(json.dumps([server._rate_take(%r)[0] for _ in range(%d)]))"
            % (self.now, n)
        )
        env = dict(os.environ)
        env["DECIDEKIT_RATE_DB"] = str(server.RATE_DB)
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(pathlib.Path(__file__).resolve().parent.parent),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_30_allowed_then_31st_blocked(self):
        allowed = [server._rate_take(self.now)[0] for _ in range(30)]
        self.assertTrue(all(allowed))
        ok, wait = server._rate_take(self.now)
        self.assertFalse(ok)
        self.assertTrue(1 <= wait <= 60)

    def test_window_rolls_after_61s(self):
        for _ in range(30):
            server._rate_take(self.now)
        self.assertFalse(server._rate_take(self.now)[0])
        self.assertTrue(server._rate_take(self.now + 61)[0])

    def test_cross_process_quota_is_shared(self):
        allowed = self._child_take(30)
        self.assertEqual(len(allowed), 30)
        self.assertTrue(all(allowed), allowed)
        ok, wait = server._rate_take(self.now)
        self.assertFalse(ok)
        self.assertTrue(1 <= wait <= 60)

    def test_text_entry_shares_same_quota(self):
        self.assertTrue(all(self._child_take(30)))
        status, body, headers = server._run_text(
            "ticket", server.TextReq(text="hello"), now=self.now
        )
        self.assertEqual(status, 429)
        self.assertEqual(body["stage"], "rate")
        self.assertEqual(headers["Retry-After"], str(body["retry_after"]))

    def test_ingest_unsupported_extension_returns_400(self):
        status, body = server._ingest_and_run("ticket", "a.exe", b"hello")
        self.assertEqual(status, 400)
        self.assertEqual(body["stage"], "ingest")


class AuthTest(unittest.TestCase):
    """令牌鉴权 + 最小 RBAC：全部直调处理函数，令牌与落盘都重定向到临时目录。"""

    TOKENS = {
        "tok-viewer": {"name": "vera", "role": "viewer"},
        "tok-op": {"name": "alice", "role": "operator"},
        "tok-admin": {"name": "root", "role": "admin"},
    }

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._tokens_file = server.TOKENS_FILE
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        self._auth = server.AUTH_ENABLED
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.TOKENS_FILE = self.tmp / "tokens.json"
        server.TOKENS_FILE.write_text(
            json.dumps(self.TOKENS), encoding="utf-8"
        )
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        server.AUTH_ENABLED = True
        data = server._history_empty()
        data["invoice"].append({
            "id": "imp-1",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": "auto",
            "latency_ms": 0,
            "output": _invoice(),
            "text": "",
            "created_at": "2026-01-01T00:00:00",
        })
        with server._HISTORY_LOCK:
            server._history_save_unlocked(data)

    def tearDown(self):
        store.DB_PATH = self._db
        server.TOKENS_FILE = self._tokens_file
        server.HISTORY_FILE = self._history_file
        server.AUDIT_FILE = self._audit_file
        server.AUTH_ENABLED = self._auth
        self._tmp.cleanup()

    @staticmethod
    def _req(token=None):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return types.SimpleNamespace(headers=headers)

    def _audit_lines(self):
        return store.list_audit()

    def test_missing_token_returns_401_with_www_authenticate(self):
        resp = server.api_history("invoice", self._req())
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.headers.get("WWW-Authenticate"), "Bearer")
        self.assertEqual(json.loads(resp.body)["error"], "缺少或无效的令牌")

    def test_invalid_token_returns_401(self):
        resp = server.api_history("invoice", self._req("not-a-token"))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(server._identify("Bearer bad"), 401)

    def test_viewer_cannot_regrade(self):
        resp = server.api_history_regrade(
            "invoice", "imp-1",
            server.RegradeReq(fields={"total": "1100"}),
            self._req("tok-viewer"),
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(json.loads(resp.body)["error"], "当前身份无权执行该操作")
        self.assertEqual(store.list_audit(), [])

    def test_operator_regrade_uses_token_name_not_body_or_demo(self):
        req = server.RegradeReq(fields={"total": "1100"}, operator="mallory")
        resp = server.api_history_regrade(
            "invoice", "imp-1", req, self._req("tok-op")
        )
        self.assertEqual(resp.status_code, 200)
        lines = self._audit_lines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["operator"], "alice")
        self.assertNotEqual(lines[0]["operator"], "demo-user")
        self.assertNotEqual(lines[0]["operator"], "mallory")

    def test_delete_role_requires_admin(self):
        denied = server.api_history_clear("invoice", self._req("tok-op"))
        self.assertEqual(denied.status_code, 403)
        allowed = server.api_history_clear("invoice", self._req("tok-admin"))
        self.assertTrue(allowed["ok"])
        self.assertEqual(allowed["removed"], 1)

    def test_auth_off_allows_anonymous_and_health_reports_off(self):
        server.AUTH_ENABLED = False
        body = server.api_history("invoice")
        self.assertTrue(body["ok"])
        self.assertEqual(server.health()["auth"], "off")
        self.assertEqual(server._identify(None),
                         {"name": "demo-user", "role": "admin"})


class DataRetentionTest(unittest.TestCase):
    """PII 最小化 + 留存期清理 + 删除留痕；落盘全部重定向到临时目录。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        self._auth = server.AUTH_ENABLED
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        server.AUTH_ENABLED = False

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        server.AUDIT_FILE = self._audit_file
        server.AUTH_ENABLED = self._auth
        self._tmp.cleanup()

    @staticmethod
    def _rec(eid, role, created_at):
        return {
            "id": eid,
            "role": role,
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": "",
            "latency_ms": 0,
            "output": {},
            "conflicts": [],
            "text": "",
            "created_at": created_at,
        }

    def _seed(self, records):
        data = server._history_empty()
        for role, rec in records:
            data[role].append(rec)
        with server._HISTORY_LOCK:
            server._history_save_unlocked(data)

    def _saved(self):
        return server._history_load_unlocked()

    def _audit_labels(self):
        return store.list_audit()

    def test_stored_record_has_no_raw_key(self):
        eid = server._history_append(
            "ticket", {"raw": "模型原始输出（不应落盘）", "output": {}}, "hello"
        )
        rec = next(x for x in self._saved()["ticket"] if x["id"] == eid)
        self.assertNotIn("raw", rec)

    def test_text_truncated_flag_reflects_original_length(self):
        long_id = server._history_append("ticket", {}, "字" * 3000)
        long_rec = next(x for x in self._saved()["ticket"] if x["id"] == long_id)
        self.assertLessEqual(len(long_rec["text"]), 2000)
        self.assertIs(long_rec["text_truncated"], True)

        short_id = server._history_append("ticket", {}, "字" * 1000)
        short_rec = next(x for x in self._saved()["ticket"] if x["id"] == short_id)
        self.assertIs(short_rec["text_truncated"], False)

    def test_purge_expired_removes_only_old_records(self):
        now = server.datetime(2026, 6, 1, 12, 0, 0)
        old = (now - server.timedelta(days=100)).isoformat(timespec="seconds")
        fresh = (now - server.timedelta(days=10)).isoformat(timespec="seconds")
        self._seed([
            ("invoice", self._rec("old", "invoice", old)),
            ("resume", self._rec("fresh", "resume", fresh)),
        ])
        removed = server._purge_expired(now)
        self.assertEqual(removed, 1)
        data = self._saved()
        remaining = [r["id"] for role in server.ROLES for r in data[role]]
        self.assertEqual(remaining, ["fresh"])

    def test_purge_appends_audit_line_with_count(self):
        now = server.datetime(2026, 6, 1, 12, 0, 0)
        old = (now - server.timedelta(days=100)).isoformat(timespec="seconds")
        fresh = (now - server.timedelta(days=10)).isoformat(timespec="seconds")
        self._seed([
            ("invoice", self._rec("old-1", "invoice", old)),
            ("ticket", self._rec("old-2", "ticket", old)),
            ("resume", self._rec("fresh", "resume", fresh)),
        ])
        removed = server._purge_expired(now)
        purges = [x for x in self._audit_labels() if x.get("action") == "purge"]
        self.assertEqual(len(purges), 1)
        self.assertEqual(purges[0]["removed"], removed)
        self.assertEqual(removed, 2)

    def test_delete_one_appends_audit_with_eid(self):
        self._seed([("invoice", self._rec("imp-1", "invoice",
                                         "2026-01-01T00:00:00"))])
        body = server.api_history_delete_one("invoice", "imp-1")
        self.assertTrue(body["ok"])
        lines = self._audit_labels()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["action"], "delete_one")
        self.assertEqual(lines[0]["eid"], "imp-1")
        self.assertEqual(lines[0]["operator"], "demo-user")

    def test_purge_keeps_old_record_regraded_recently(self):
        now = server.datetime(2026, 6, 1, 12, 0, 0)
        old = (now - server.timedelta(days=120)).isoformat(timespec="seconds")
        rec = dict(self._rec("regraded", "invoice", old), updated_at=now.isoformat(timespec="seconds"))
        self._seed([("invoice", rec)])
        removed = server._purge_expired(now)
        self.assertEqual(removed, 0)
        remaining = [r["id"] for role in server.ROLES for r in self._saved()[role]]
        self.assertEqual(remaining, ["regraded"])

    def test_purge_removes_record_when_last_activity_is_old(self):
        now = server.datetime(2026, 6, 1, 12, 0, 0)
        old = (now - server.timedelta(days=120)).isoformat(timespec="seconds")
        rec = dict(self._rec("dead", "invoice", old), updated_at=old)
        self._seed([("invoice", rec)])
        removed = server._purge_expired(now)
        self.assertEqual(removed, 1)
        remaining = [r["id"] for role in server.ROLES for r in self._saved()[role]]
        self.assertEqual(remaining, [])


class NonFiniteAmountTest(unittest.TestCase):
    """缺陷 1：NaN / Infinity 不能被当作可比较金额放行。"""

    def test_nan_and_infinity_go_review_with_conflicts(self):
        for bad in ("NaN", "Infinity", "-Infinity", float("nan"), float("inf")):
            out = _invoice(total=bad)
            self.assertTrue(server._invoice_selfcheck(out), repr(bad))
            self.assertEqual(
                server._pile("invoice", {"ok": True, "output": out}), "review", repr(bad)
            )


class ResumeDecisionVocabularyTest(unittest.TestCase):
    """缺陷 2：后端词表必须覆盖前端「进面 / 待定 / 淘汰」三个按钮。"""

    def test_decisions_match_frontend_buttons(self):
        for decision, want in (
            ("淘汰", "auto"),
            ("不进面", "auto"),
            ("待定", "review"),
            ("随便写", "review"),
        ):
            self.assertEqual(
                server._pile("resume", {"ok": True, "output": {"decision": decision}}),
                want,
                decision,
            )


class TextEntryPileTest(unittest.TestCase):
    """缺陷 3：旧文本入口也要返回 pile 与 conflicts。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._rate_db = server.RATE_DB
        server.RATE_DB = pathlib.Path(self._tmp.name) / "rate.db"

    def tearDown(self):
        server.RATE_DB = self._rate_db
        self._tmp.cleanup()

    def test_text_entry_body_has_pile_and_conflicts(self):
        out = _invoice(total="1100")   # 1000 + 60 ≠ 1100
        with mock.patch.object(
            server,
            "handle_invoice",
            return_value={"ok": True, "output": out, "raw": "", "latency_ms": 1},
        ):
            status, body, _ = server._run_text(
                "invoice", server.TextReq(text="x"), now=1_000_000.0
            )
        self.assertEqual(status, 200)
        self.assertIn("pile", body)
        self.assertIn("conflicts", body)
        self.assertEqual(body["pile"], "review")
        self.assertTrue(body["conflicts"])


class AuthResolveTest(unittest.TestCase):
    """缺陷 4：令牌文件存在且未设环境变量时，认证应自动开启。"""

    def test_tokens_file_enables_auth_without_env(self):
        self.assertEqual(server._resolve_auth(True, ""), (True, "tokens_file"))
        self.assertEqual(server._resolve_auth(True, "off"), (False, "env"))
        self.assertEqual(server._resolve_auth(False, ""), (False, "none"))


class ContentLengthGateTest(unittest.TestCase):
    """缺陷 5：头部已超限就直接 413，不读 body。"""

    def test_oversize_content_length_returns_413_without_reading(self):
        fake_file = types.SimpleNamespace(
            filename="big.txt", size=None, file=mock.Mock()
        )
        fake_file.file.read.side_effect = AssertionError("body should not be read")
        req = types.SimpleNamespace(
            headers={"content-length": str(server.MAX_UPLOAD + 65537)}
        )
        resp = server.api_run("ticket", fake_file, None, req)
        self.assertEqual(resp.status_code, 413)
        fake_file.file.read.assert_not_called()


class HistoryPurgeThrottleTest(unittest.TestCase):
    """缺陷 6：GET /api/history 会触发 purge，但 60 秒内只扫一次。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        self._auth = server.AUTH_ENABLED
        self._last = server._last_purge_at
        store.DB_PATH = str(pathlib.Path(self._tmp.name) / "decidekit.db")
        server.HISTORY_FILE = pathlib.Path(self._tmp.name) / "import-history.json"
        server.AUTH_ENABLED = False
        server._last_purge_at = 0.0

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        server.AUTH_ENABLED = self._auth
        server._last_purge_at = self._last
        self._tmp.cleanup()

    def test_second_consecutive_history_get_skips_purge(self):
        with mock.patch.object(server, "_purge_expired", return_value=0) as purge:
            with mock.patch.object(
                server.time, "monotonic", side_effect=[1000.0, 1000.5, 1060.0]
            ):
                server.api_history("invoice")   # 触发
                server.api_history("invoice")   # 0.5 秒后，跳过
                self.assertEqual(purge.call_count, 1)
                server.api_history("invoice")   # 60 秒后，再触发
                self.assertEqual(purge.call_count, 2)


class ConfirmOnlyRegradeTest(unittest.TestCase):
    """确认无误且没改字段：只写 confirmed_at 与 confirm 审计，version 仍 +1。"""

    def test_confirm_with_empty_fields_marks_record_and_audits(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            history_file, orig_audit = server.HISTORY_FILE, server.AUDIT_FILE
            orig_db = store.DB_PATH
            store.DB_PATH = str(tmp / "decidekit.db")
            server.HISTORY_FILE = tmp / "import-history.json"
            server.AUDIT_FILE = tmp / "audit.jsonl"
            try:
                out = _invoice()
                data = server._history_empty()
                data["invoice"].append({
                    "id": "imp-1", "role": "invoice", "name": "", "kind": "",
                    "chars": 0,
                    "pile": server._pile("invoice", {"ok": True, "output": out}),
                    "latency_ms": 0, "output": out, "text": "",
                    "created_at": "2026-01-01T00:00:00",
                })
                with server._HISTORY_LOCK:
                    server._history_save_unlocked(data)

                status, body = server._regrade(
                    "invoice", "imp-1", {}, "alice", confirm=True
                )

                item = body["item"]
                self.assertEqual(status, 200)
                self.assertEqual(item["version"], 2)
                self.assertTrue(item["confirmed_at"])
                rec = store.list_audit()[0]
                self.assertEqual(rec["action"], "confirm")
                self.assertEqual(rec["changed_fields"], [])
            finally:
                store.DB_PATH = orig_db
                server.HISTORY_FILE = history_file
                server.AUDIT_FILE = orig_audit


class StoreConcurrencyTest(unittest.TestCase):
    """跨进程并发写：3 个真实进程各写 40 条，一条都不能丢。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        store.DB_PATH = str(self.tmp / "decidekit.db")

    def tearDown(self):
        store.DB_PATH = self._db
        self._tmp.cleanup()

    def test_three_processes_write_120_records_without_loss(self):
        env = dict(os.environ)
        env["DECIDEKIT_DB"] = store.DB_PATH
        procs = []
        for p in range(3):
            code = (
                "from demo import store\n"
                "for i in range(40):\n"
                "    store.upsert_record('ticket', {'id': 'p%d-' + str(i), "
                "'role': 'ticket', 'created_at': '2026-01-01T00:00:00'})\n" % p
            )
            procs.append(subprocess.Popen(
                [sys.executable, "-c", code],
                cwd=str(pathlib.Path(__file__).resolve().parent.parent),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ))
        for proc in procs:
            _, err = proc.communicate(timeout=120)
            self.assertEqual(proc.returncode, 0, err)
        rows = store.list_records("ticket")
        self.assertEqual(len(rows), 120)
        want = {"p%d-%d" % (p, i) for p in range(3) for i in range(40)}
        self.assertEqual({r["id"] for r in rows}, want)


class StoreMigrationTest(unittest.TestCase):
    """旧 JSON 迁移幂等：执行两次仍只有源文件里的那几条。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history = server.HISTORY_FILE
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history
        self._tmp.cleanup()

    def test_migration_is_idempotent(self):
        data = {"version": 1, "ticket": [], "resume": [], "invoice": []}
        for role in server.ROLES:
            data[role].append({
                "id": "m-" + role,
                "role": role,
                "created_at": "2026-01-01T00:00:00",
            })
        server.HISTORY_FILE.write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

        server._migrate_history()
        server._migrate_history()

        rows = store.list_records()
        self.assertEqual(len(rows), 3)
        self.assertEqual({r["id"] for r in rows},
                         {"m-ticket", "m-resume", "m-invoice"})
        self.assertTrue(
            server.HISTORY_FILE.with_name("import-history.json.migrated").exists()
        )


class StorePurgeTest(unittest.TestCase):
    """purge_before 走 SQL：只删最后活动时间早于 cutoff 的记录。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        store.DB_PATH = str(self.tmp / "decidekit.db")

    def tearDown(self):
        store.DB_PATH = self._db
        self._tmp.cleanup()

    def test_purge_before_removes_only_expired(self):
        now = datetime.now()
        old = (now - timedelta(days=100)).isoformat(timespec="seconds")
        fresh = now.isoformat(timespec="seconds")
        store.upsert_record("ticket", {"id": "old", "role": "ticket",
                                       "created_at": old})
        store.upsert_record("ticket", {"id": "new", "role": "ticket",
                                       "created_at": fresh})
        cutoff = (now - timedelta(days=90)).isoformat(timespec="seconds")
        self.assertEqual(store.purge_before(cutoff), 1)
        self.assertEqual({r["id"] for r in store.list_records()}, {"new"})


class AuditSingleSourceTest(unittest.TestCase):
    """审计单一来源：只读 API、JSONL 幂等导入、改判不再写 JSONL。"""

    TOKENS = {
        "tok-viewer": {"name": "vera", "role": "viewer"},
        "tok-admin": {"name": "root", "role": "admin"},
    }

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._tokens_file = server.TOKENS_FILE
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        self._auth = server.AUTH_ENABLED
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.TOKENS_FILE = self.tmp / "tokens.json"
        server.TOKENS_FILE.write_text(json.dumps(self.TOKENS), encoding="utf-8")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        server.AUTH_ENABLED = True
        data = server._history_empty()
        data["invoice"].append({
            "id": "imp-1",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": "auto",
            "latency_ms": 0,
            "output": _invoice(),
            "text": "",
            "created_at": "2026-01-01T00:00:00",
        })
        with server._HISTORY_LOCK:
            server._history_save_unlocked(data)

    def tearDown(self):
        store.DB_PATH = self._db
        server.TOKENS_FILE = self._tokens_file
        server.HISTORY_FILE = self._history_file
        server.AUDIT_FILE = self._audit_file
        server.AUTH_ENABLED = self._auth
        self._tmp.cleanup()

    @staticmethod
    def _req(token=None):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return types.SimpleNamespace(headers=headers)

    def test_audit_api_is_admin_only_and_counts_match(self):
        for eid in ("a", "b", "c"):
            store.append_audit({"action": "delete_one", "eid": eid, "operator": "x"})
        denied = server.api_audit(self._req("tok-viewer"), "50")
        self.assertEqual(denied.status_code, 403)
        allowed = server.api_audit(self._req("tok-admin"), "50")
        self.assertTrue(allowed["ok"])
        self.assertEqual(allowed["count"], len(store.list_audit()))
        self.assertEqual(allowed["count"], 3)
        self.assertIsInstance(allowed["items"][0]["detail"], dict)
        self.assertIn("seq", allowed["items"][0])

    def test_audit_count_is_page_size_and_total_is_full_table(self):
        for eid in ("a", "b", "c"):
            store.append_audit({"action": "delete_one", "eid": eid, "operator": "x"})
        body = server.api_audit(self._req("tok-admin"), "2")
        self.assertEqual(body["count"], 2)
        self.assertEqual(body["total"], 3)

    def test_import_audit_jsonl_is_idempotent(self):
        src = self.tmp / "old-audit.jsonl"
        rows = [
            {"ts": "2026-01-01T00:00:00", "action": "regrade", "eid": "a",
             "role": "invoice", "operator": "alice"},
            {"ts": "2026-01-02T00:00:00", "action": "delete_one", "eid": "b",
             "role": "ticket", "operator": "root"},
        ]
        src.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
        )
        self.assertEqual(store.import_audit_jsonl(src), 2)
        self.assertEqual(store.import_audit_jsonl(src), 0)
        self.assertEqual(len(store.list_audit()), 2)

    def test_regrade_writes_only_sqlite_not_jsonl(self):
        self.assertFalse(server.AUDIT_FILE.exists())
        status, _ = server._regrade("invoice", "imp-1", {"total": "1100"}, "alice")
        self.assertEqual(status, 200)
        self.assertEqual(len(store.list_audit()), 1)
        self.assertFalse(server.AUDIT_FILE.exists())


if __name__ == "__main__":
    unittest.main()


class RedactRulesTest(unittest.TestCase):
    """送模前脱敏：长串优先级、金额不碰、角色专属规则。"""

    def setUp(self):
        from demo import redact
        self.redact = redact

    def test_id_phone_email_are_masked(self):
        text, meta = self.redact.redact_for(
            "ticket",
            "身份证 110101199003071234 手机 13812345678 邮箱 a@b.com",
        )
        self.assertIn("[身份证]", text)
        self.assertIn("[手机号]", text)
        self.assertIn("[邮箱]", text)
        self.assertNotIn("110101199003071234", text)
        self.assertNotIn("13812345678", text)
        self.assertNotIn("a@b.com", text)
        self.assertEqual(meta["count"], 3)
        self.assertEqual(set(meta["kinds"]), {"id_card", "phone", "email"})

    def test_account_masked_but_amounts_and_short_numbers_untouched(self):
        text, meta = self.redact.redact_for(
            "invoice",
            "账号 6222021234567890123 金额 ¥1,234.56 税额 1000.00 "
            "合计 1060 单号 1234567890",
        )
        self.assertIn("[账号]", text)
        self.assertNotIn("6222021234567890123", text)
        for keep in ("¥1,234.56", "1000.00", "1060", "1234567890"):
            self.assertIn(keep, text)
        self.assertEqual(meta["count"], 1)
        self.assertEqual(meta["kinds"], ["bank_account"])

    def test_invoice_masks_tax_id_and_keeps_names_and_amounts(self):
        text, meta = self.redact.redact_for(
            "invoice",
            "纳税人识别号 91310000MA1FL1ABC2 销售方 甲公司 购买方 乙公司 "
            "不含税 ¥1,234.56 税额 100.00 合计 ¥1,334.56",
        )
        self.assertIn("[纳税人识别号]", text)
        self.assertNotIn("91310000MA1FL1ABC2", text)
        for keep in ("甲公司", "乙公司", "¥1,234.56", "100.00", "¥1,334.56"):
            self.assertIn(keep, text)
        self.assertEqual(meta["kinds"], ["tax_id"])

    def test_resume_masks_leading_name_but_keeps_years(self):
        text, meta = self.redact.redact_for(
            "resume",
            "张三\n2018 年毕业，3 年经验，技能 Python",
        )
        self.assertTrue(text.startswith("[姓名]"))
        self.assertIn("2018", text)
        self.assertIn("3 年经验", text)
        self.assertEqual(meta["kinds"], ["name"])


class RedactPromptTest(unittest.TestCase):
    """证明发出去的 prompt 已经是打码后的；开关关闭时原样发送。"""

    def test_ticket_prompt_is_already_redacted(self):
        captured = {}

        def fake_chat(prompt):
            captured["prompt"] = prompt
            return '{"category": "咨询", "priority": "低", "confidence": 0.95}'

        with mock.patch.object(server, "ticket_chat", side_effect=fake_chat):
            server.handle_ticket("客户电话 13812345678，请回拨")
        self.assertNotIn("13812345678", captured["prompt"])
        self.assertIn("[手机号]", captured["prompt"])

    def test_switch_off_sends_raw_text(self):
        captured = {}

        def fake_chat(prompt):
            captured["prompt"] = prompt
            return '{"category": "咨询", "priority": "低", "confidence": 0.95}'

        with mock.patch.object(server, "ticket_chat", side_effect=fake_chat), \
                mock.patch.object(server, "REDACT_ENABLED", False):
            result = server.handle_ticket("客户电话 13812345678，请回拨")
        self.assertIn("13812345678", captured["prompt"])
        self.assertNotIn("[手机号]", captured["prompt"])
        self.assertEqual(result["redactions"], {"count": 0, "kinds": []})


class RedactTicketNameTest(unittest.TestCase):
    """工单正文里的客户姓名也要打码，且不能把业务动词误当姓名。"""

    def setUp(self):
        from demo import redact
        self.redact = redact

    def test_customer_name_before_business_verb_is_masked(self):
        text, meta = self.redact.redact_for("ticket", "客户张三来电 13812345678")
        self.assertIn("客户[姓名]来电", text)
        self.assertNotIn("张三", text)
        self.assertIn("[手机号]", text)
        self.assertEqual(meta["count"], 2)
        self.assertEqual(set(meta["kinds"]), {"name", "phone"})

    def test_labeled_name_is_masked(self):
        text, meta = self.redact.redact_for("ticket", "联系人：李四")
        self.assertIn("联系人：[姓名]", text)
        self.assertNotIn("李四", text)
        self.assertEqual(meta["kinds"], ["name"])

    def test_verb_after_customer_is_not_mistaken_for_name(self):
        text, _ = self.redact.redact_for("ticket", "客户反映问题")
        self.assertNotIn("[姓名]", text)
        self.assertEqual(text, "客户反映问题")

    def test_verb_after_customer2_is_not_mistaken_for_name(self):
        text, _ = self.redact.redact_for("ticket", "客户投诉处理慢")
        self.assertNotIn("[姓名]", text)
        self.assertEqual(text, "客户投诉处理慢")

    def test_resume_leading_name_still_masked(self):
        text, meta = self.redact.redact_for("resume", "张三\n学历本科")
        self.assertTrue(text.startswith("[姓名]"))
        self.assertNotIn("张三", text)
        self.assertEqual(meta["kinds"], ["name"])

    def test_ticket_prompt_masks_name_and_phone_end_to_end(self):
        captured = {}

        def fake_chat(prompt):
            captured["prompt"] = prompt
            return '{"category": "咨询", "priority": "低", "confidence": 0.95}'

        with mock.patch.object(server, "ticket_chat", side_effect=fake_chat):
            result = server.handle_ticket("客户张三来电 13812345678")
        self.assertNotIn("张三", captured["prompt"])
        self.assertNotIn("13812345678", captured["prompt"])
        self.assertIn("客户[姓名]来电", captured["prompt"])
        self.assertGreaterEqual(result["redactions"]["count"], 2)


# ---------------- token 用量与成本 ----------------

import invoice_a  # noqa: E402


class _FakeResponse:
    """urlopen 的替身：只需要 read() 与上下文管理。"""

    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class UsageChatTest(unittest.TestCase):
    """chat(with_usage=True) 回传用量；不传时仍是原来的字符串。"""

    def test_with_usage_returns_tuple_and_default_returns_string(self):
        payload = {
            "choices": [{"message": {"content": '{"ok": 1}'}}],
            "usage": {
                "prompt_tokens": 123,
                "completion_tokens": 45,
                "completion_tokens_details": {"reasoning_tokens": 7},
            },
        }
        with mock.patch.object(invoice_a, "_log_llm"), mock.patch.object(
            invoice_a.urllib.request, "urlopen", return_value=_FakeResponse(payload)
        ):
            content, usage = invoice_a.chat("hi", with_usage=True)
            plain = invoice_a.chat("hi")
        self.assertEqual(content, '{"ok": 1}')
        self.assertIsInstance(plain, str)
        self.assertEqual(plain, '{"ok": 1}')
        self.assertEqual(usage["prompt_tokens"], 123)
        self.assertEqual(usage["completion_tokens"], 45)
        self.assertEqual(usage["reasoning_tokens"], 7)
        self.assertEqual(usage["total_tokens"], 168)

    def test_missing_usage_field_is_not_reported_as_zero(self):
        payload = {"choices": [{"message": {"content": "x"}}]}
        with mock.patch.object(invoice_a, "_log_llm"), mock.patch.object(
            invoice_a.urllib.request, "urlopen", return_value=_FakeResponse(payload)
        ):
            _, usage = invoice_a.chat("hi", with_usage=True)
        self.assertEqual(usage, {"usage_missing": True})


class UsageStoreTest(unittest.TestCase):
    """usage 表写入与按天/角色汇总。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._db = store.DB_PATH
        store.DB_PATH = str(pathlib.Path(self._tmp.name) / "decidekit.db")

    def tearDown(self):
        store.DB_PATH = self._db
        self._tmp.cleanup()

    def test_append_then_sum_counts_calls_and_tokens(self):
        store.append_usage(
            "invoice", "m", {"prompt_tokens": 1000, "completion_tokens": 500}, 1200
        )
        store.append_usage(
            "ticket", "m", {"prompt_tokens": 20, "completion_tokens": 30}, 100
        )
        summary = store.sum_usage(7)
        self.assertEqual(summary["calls"], 2)
        self.assertEqual(summary["prompt_tokens"], 1020)
        self.assertEqual(summary["completion_tokens"], 530)
        self.assertEqual(summary["by_role"]["invoice"]["calls"], 1)
        self.assertEqual(summary["by_role"]["ticket"]["prompt_tokens"], 20)
        self.assertEqual(len(summary["by_day"]), 1)
        self.assertEqual(summary["by_day"][0]["calls"], 2)

    def test_cost_formula_uses_pricing_yaml(self):
        store.append_usage(
            "invoice", "m", {"prompt_tokens": 1000, "completion_tokens": 500}, 10
        )
        day = store.sum_usage(7)["by_day"][0]
        # 1000/1e6*0.15 + 500/1e6*0.6 = 0.00045
        self.assertAlmostEqual(day["cost_usd"], 0.00045, places=6)

    def test_usage_missing_calls_are_counted_separately(self):
        store.append_usage("invoice", "m", {"usage_missing": True}, 10)
        summary = store.sum_usage(7)
        self.assertEqual(summary["calls"], 1)
        self.assertEqual(summary["usage_missing_calls"], 1)
        self.assertEqual(summary["prompt_tokens"], 0)
        self.assertEqual(summary["completion_tokens"], 0)


class UsageApiTest(unittest.TestCase):
    """/api/usage：viewer 403，admin 200 且字段齐全。"""

    TOKENS = {
        "tok-viewer": {"name": "vera", "role": "viewer"},
        "tok-admin": {"name": "root", "role": "admin"},
    }

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._tokens_file = server.TOKENS_FILE
        self._auth = server.AUTH_ENABLED
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.TOKENS_FILE = self.tmp / "tokens.json"
        server.TOKENS_FILE.write_text(json.dumps(self.TOKENS), encoding="utf-8")
        server.AUTH_ENABLED = True

    def tearDown(self):
        store.DB_PATH = self._db
        server.TOKENS_FILE = self._tokens_file
        server.AUTH_ENABLED = self._auth
        self._tmp.cleanup()

    @staticmethod
    def _req(token=None):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return types.SimpleNamespace(headers=headers)

    def test_viewer_forbidden_admin_gets_full_summary(self):
        store.append_usage(
            "invoice", "m", {"prompt_tokens": 1000, "completion_tokens": 500}, 10
        )
        denied = server.api_usage(self._req("tok-viewer"), 7)
        self.assertEqual(denied.status_code, 403)
        body = server.api_usage(self._req("tok-admin"), 7)
        self.assertTrue(body["ok"])
        for key in (
            "calls", "prompt_tokens", "completion_tokens", "usage_missing_calls",
            "by_role", "by_day", "pricing", "total_cost_usd",
        ):
            self.assertIn(key, body)
        self.assertEqual(body["calls"], 1)
        self.assertEqual(body["pricing"]["currency"], "USD")
        self.assertAlmostEqual(body["total_cost_usd"], 0.00045, places=6)


class RunUsageTest(unittest.TestCase):
    """_run() 每次模型调用都落一条 usage。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._db = store.DB_PATH
        store.DB_PATH = str(pathlib.Path(self._tmp.name) / "decidekit.db")

    def tearDown(self):
        store.DB_PATH = self._db
        self._tmp.cleanup()

    def test_run_with_usage_chat_records_one_call(self):
        def fake(content, *, with_usage=False):
            usage = {"prompt_tokens": 12, "completion_tokens": 3,
                     "reasoning_tokens": 0, "total_tokens": 15}
            return ('{"a": 1}', usage) if with_usage else '{"a": 1}'

        result = server._run("invoice", "x", fake)
        self.assertTrue(result["ok"])
        self.assertEqual(result["usage"]["prompt_tokens"], 12)
        summary = store.sum_usage(7)
        self.assertEqual(summary["calls"], 1)
        self.assertEqual(summary["prompt_tokens"], 12)

    def test_run_with_legacy_chat_records_usage_missing(self):
        result = server._run("invoice", "x", lambda content: '{"a": 1}')
        self.assertTrue(result["ok"])
        self.assertEqual(result["usage"], {"usage_missing": True})
        summary = store.sum_usage(7)
        self.assertEqual(summary["calls"], 1)
        self.assertEqual(summary["usage_missing_calls"], 1)


from demo import metrics  # noqa: E402


class MetricsTest(unittest.TestCase):
    """metrics.py 与 /metrics 接入的回归测试。"""

    def setUp(self):
        metrics.reset()

    def test_counter_increments(self):
        metrics.inc("c_total", route="/x")
        metrics.inc("c_total", route="/x")
        out = metrics.render()
        self.assertIn("# TYPE c_total counter", out)
        self.assertIn('c_total{route="/x"} 2', out)

    def test_observe_renders_histogram(self):
        metrics.observe("h_seconds", 0.42, route="/x")
        out = metrics.render()
        self.assertIn("# TYPE h_seconds histogram", out)
        self.assertIn('h_seconds_count{route="/x"} 1', out)
        self.assertIn('h_seconds_sum{route="/x"} 0.42', out)
        self.assertIn('h_seconds_bucket{le="0.5",route="/x"} 1', out)

    def test_set_gauge(self):
        metrics.set_gauge("g", 7, role="x")
        out = metrics.render()
        self.assertIn("# TYPE g gauge", out)
        self.assertIn('g{role="x"} 7', out)

    def test_render_is_idempotent(self):
        metrics.inc("c_total", route="/b")
        metrics.inc("c_total", route="/a")
        metrics.set_gauge("g", 1)
        metrics.observe("h_seconds", 0.8, route="/z")
        self.assertEqual(metrics.render(), metrics.render())

    def test_label_values_are_escaped(self):
        metrics.inc("e_total", path='a"b\nc')
        out = metrics.render()
        self.assertIn('path="a\\"b\\nc"', out)
        self.assertNotIn('a"b\nc', out)
        # TYPE 行 + 一条样本：转义后不能有裸换行把格式撑破。
        self.assertEqual(len(out.rstrip("\n").split("\n")), 2)

    def test_run_records_llm_ok_metric(self):
        usage = {"prompt_tokens": 3, "completion_tokens": 2}

        def fake(content, *, with_usage=False):
            return ('{"a": 1}', usage) if with_usage else '{"a": 1}'

        with mock.patch.object(store, "append_usage"):
            result = server._run("ticket", "x", fake)
        self.assertTrue(result["ok"])
        out = metrics.render()
        self.assertIn("decidekit_llm_calls_total", out)
        self.assertIn('result="ok"', out)
        self.assertIn('role="ticket"', out)
        self.assertIn("decidekit_llm_duration_seconds_count", out)

    def test_metrics_endpoint_renders_prometheus_text(self):
        metrics.inc("decidekit_probe_total")
        resp = server.api_metrics()
        self.assertEqual(resp.status_code, 200)
        self.assertIn("# TYPE decidekit_", resp.body.decode("utf-8"))


# ---------------- 熔断：状态机 + _run 接入 ----------------

from demo import breaker  # noqa: E402


class BreakerStateTest(unittest.TestCase):
    """纯状态机；时钟注入，不 sleep。"""

    def setUp(self):
        self.now = [1000.0]
        self.b = breaker.Breaker(clock=lambda: self.now[0])

    def _fail(self, n=5):
        for _ in range(n):
            self.b.record_failure()

    def test_five_failures_open(self):
        self._fail()
        self.assertEqual(self.b.state, "open")

    def test_open_rejects_with_retry_after_in_range(self):
        self._fail()
        allowed, wait = self.b.allow()
        self.assertFalse(allowed)
        self.assertTrue(1 <= wait <= 60, wait)

    def test_cooldown_lets_exactly_one_probe(self):
        self._fail()
        self.now[0] += 61
        self.assertTrue(self.b.allow()[0])
        self.assertFalse(self.b.allow()[0])
        self.assertEqual(self.b.state, "half_open")

    def test_probe_success_closes_and_clears_failures(self):
        self._fail()
        self.now[0] += 61
        self.assertTrue(self.b.allow()[0])
        self.b.record_success()
        snap = self.b.snapshot()
        self.assertEqual(snap["state"], "closed")
        self.assertEqual(snap["failures"], 0)
        self.assertEqual(snap["retry_after"], 0)

    def test_probe_failure_reopens_for_another_cooldown(self):
        self._fail()
        first_until = self.b.snapshot()["open_until"]
        self.now[0] += 61
        self.assertTrue(self.b.allow()[0])
        self.b.record_failure()
        snap = self.b.snapshot()
        self.assertEqual(snap["state"], "open")
        self.assertAlmostEqual(snap["open_until"], self.now[0] + 60, places=3)
        self.assertGreater(snap["open_until"], first_until)


class BreakerServerTest(unittest.TestCase):
    """_run 接入：断开时一次模型都不调；岗位级隔离；503 + Retry-After。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._db = store.DB_PATH
        store.DB_PATH = str(pathlib.Path(self._tmp.name) / "decidekit.db")
        self._saved = server._BREAKERS
        self.now = [1000.0]
        server._BREAKERS = {
            role: breaker.Breaker(clock=lambda: self.now[0])
            for role in ("invoice", "resume", "ticket")
        }

    def tearDown(self):
        server._BREAKERS = self._saved
        store.DB_PATH = self._db
        self._tmp.cleanup()

    @staticmethod
    def _boom(prompt, **kwargs):
        raise RuntimeError("model down")

    def test_open_breaker_skips_model_call(self):
        calls = []

        def counting_boom(prompt, **kwargs):
            calls.append(1)
            raise RuntimeError("model down")

        for _ in range(5):
            server._run("ticket", "x", counting_boom)
        result = server._run("ticket", "x", counting_boom)
        self.assertEqual(len(calls), 5)
        self.assertEqual(result["stage"], "breaker")
        self.assertFalse(result["ok"])
        self.assertTrue(1 <= result["retry_after"] <= 60)
        self.assertIn("熔断", result["error"])

    def test_breaker_returns_503_with_retry_after_header(self):
        for _ in range(5):
            server._run("ticket", "x", self._boom)
        fake = types.SimpleNamespace(
            filename="a.txt", size=5, file=io.BytesIO(b"hello")
        )
        with mock.patch.object(server, "_rate_take", return_value=(True, 0)), \
                mock.patch.object(server, "AUTH_ENABLED", False):
            resp = server.api_run("ticket", fake, None)
        self.assertEqual(resp.status_code, 503)
        body = json.loads(resp.body)
        self.assertEqual(body["stage"], "breaker")
        self.assertEqual(resp.headers.get("Retry-After"), str(body["retry_after"]))

    def test_invoice_open_does_not_affect_resume(self):
        for _ in range(5):
            server._run("invoice", "x", self._boom)
        self.assertEqual(server._BREAKERS["invoice"].state, "open")
        self.assertEqual(server._BREAKERS["resume"].state, "closed")

        def good(prompt, **kwargs):
            return ('{"decision": "进面", "reason": "ok"}', {"usage_missing": True})

        result = server._run("resume", "x", good)
        self.assertTrue(result["ok"])
        self.assertEqual(result["output"]["decision"], "进面")


# ---- PG 后端专项：SQLite 环境下自动跳过 -------------------------------------

PG_DSN = os.environ.get("DECIDEKIT_DB", "")
IS_PG = PG_DSN.startswith("postgres")


@unittest.skipUnless(IS_PG, "需要 DECIDEKIT_DB 指向 PostgreSQL")
class PgBackendTest(unittest.TestCase):
    """PG 后端：真并发、与 SQLite 行为一致、占位符适配不误伤。"""

    ROLE = "pg-suite"

    def setUp(self):
        self._db = store.DB_PATH
        store.DB_PATH = PG_DSN
        store.delete_all(self.ROLE)

    def tearDown(self):
        try:
            store.delete_all(self.ROLE)
        finally:
            store.DB_PATH = self._db

    def test_three_processes_write_120_records_without_loss(self):
        env = dict(os.environ)
        env["DECIDEKIT_DB"] = PG_DSN
        procs = []
        for p in range(3):
            code = (
                "from demo import store\n"
                "assert store._is_pg(), store.DB_PATH.split('://')[0]\n"
                "for i in range(40):\n"
                f"    store.upsert_record({self.ROLE!r}, "
                f"{{'id': 'p{p}-' + str(i), 'role': {self.ROLE!r}, "
                "'created_at': '2026-12-05T00:00:00'})\n"
            )
            procs.append(subprocess.Popen(
                [sys.executable, "-c", code],
                cwd=str(pathlib.Path(__file__).resolve().parent.parent),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ))
        for proc in procs:
            _, err = proc.communicate(timeout=120)
            self.assertEqual(proc.returncode, 0, err)

        # 独立 psycopg 连接直接查库，确认数据真的落在 PG 且没有重复/丢失。
        import psycopg
        with psycopg.connect(PG_DSN) as direct:
            count, distinct = direct.execute(
                "SELECT count(*), count(DISTINCT id) FROM records WHERE role = %s",
                (self.ROLE,),
            ).fetchone()
        print(f"\n[pg-concurrency] count={count} distinct_id={distinct}")
        self.assertEqual(count, 120)
        self.assertEqual(distinct, 120)

        rows = store.list_records(self.ROLE)
        self.assertEqual(len(rows), 120)
        want = {"p%d-%d" % (p, i) for p in range(3) for i in range(40)}
        self.assertEqual({r["id"] for r in rows}, want)

    def test_sqlite_and_pg_agree_on_upsert_purge_list(self):
        role = "pg-consistency"
        now = datetime.now()
        stamp = now.strftime("%Y%m%d%H%M%S%f")
        old = (now - timedelta(days=100)).isoformat(timespec="seconds")
        fresh = now.isoformat(timespec="seconds")
        cutoff = (now - timedelta(days=90)).isoformat(timespec="seconds")

        def run(backend, src):
            saved = store.DB_PATH
            store.DB_PATH = backend
            try:
                store.delete_all(role)
                store.upsert_record(role, {"id": "old", "created_at": old})
                store.upsert_record(role, {"id": "new", "created_at": fresh})
                store.upsert_record(
                    role, {"id": "new", "created_at": fresh, "version": 2}
                )
                removed = store.purge_before(cutoff)
                rows = store.list_records(role)
                got = store.get_record(role, "new")
                before = store.sum_usage(7)
                for tokens in (7, 5):
                    store.append_usage(
                        role, "m", {"prompt_tokens": tokens}, 1, ts=fresh
                    )
                after = store.sum_usage(7)
                delta = (
                    after["calls"] - before["calls"],
                    after["prompt_tokens"] - before["prompt_tokens"],
                )
                imported = (store.import_audit_jsonl(src),
                            store.import_audit_jsonl(src))
                deleted = (store.delete_one(role, "old"),
                           store.delete_one(role, "new"))
                return (
                    removed,
                    [(r["id"], r["version"]) for r in rows],
                    got["version"],
                    delta,
                    imported,
                    deleted,
                )
            finally:
                store.delete_all(role)
                store.DB_PATH = saved

        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            src = tmp / "audit.jsonl"
            src.write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in (
                    {"ts": fresh, "action": "regrade", "eid": "imp-" + stamp + "-a",
                     "role": role, "operator": "alice"},
                    {"ts": fresh, "action": "delete_one", "eid": "imp-" + stamp + "-b",
                     "role": role, "operator": "root"},
                )),
                encoding="utf-8",
            )
            sqlite_result = run(str(tmp / "agree.db"), src)
            pg_result = run(PG_DSN, src)

        self.assertEqual(sqlite_result, pg_result)
        self.assertEqual(pg_result, (1, [("new", 2)], 2, (2, 12), (2, 0), (False, True)))

    def test_sql_adapter_does_not_double_escape_percent_in_json(self):
        # ? 统一换成 %s；SQL/JSON 里的 % 原样保留，不变成 %%。
        self.assertEqual(store._sql("SELECT ? WHERE a = ?"), "SELECT %s WHERE a = %s")
        self.assertEqual(store._sql("SELECT '100%' AS p"), "SELECT '100%' AS p")
        self.assertNotIn("%%", store._sql("SELECT ? AS p"))

        eid = "pct-check"
        store.append_audit({
            "action": "pct_check",
            "eid": eid,
            "role": self.ROLE,
            "operator": "tester",
            "note": "100% 完成",
        })
        row = next(r for r in store.audit_events(None) if r["eid"] == eid)
        self.assertEqual(row["detail"]["note"], "100% 完成")
        self.assertNotIn("%%", row["detail"]["note"])


# ---------------- 并发改判：SQL 原子自增 + 乐观锁 ----------------

class _OptimisticLockCase(unittest.TestCase):
    """隔离 SQLite + 一条 version=1 的 invoice 记录。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        out = _invoice()
        data = server._history_empty()
        data["invoice"].append({
            "id": "imp-1",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": server._pile("invoice", {"ok": True, "output": out}),
            "latency_ms": 0,
            "output": out,
            "text": "",
            "created_at": "2026-01-01T00:00:00",
            "version": 1,
        })
        with server._HISTORY_LOCK:
            server._history_save_unlocked(data)

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        server.AUDIT_FILE = self._audit_file
        self._tmp.cleanup()


class SequentialRegradeTest(unittest.TestCase):
    """顺序改判（当前 suite 的后端）：两次成功后 version=3，payload 是最后一次的值。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        self.eid = "imp-seq-" + datetime.now().strftime("%Y%m%d%H%M%S%f")
        # PG 套件用真 PG；SQLite 套件用临时文件，互不影响。
        store.DB_PATH = PG_DSN if IS_PG else str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        store.upsert_record("invoice", {
            "id": self.eid,
            "role": "invoice",
            "output": _invoice(),
            "pile": "auto",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "version": 1,
        })

    def tearDown(self):
        try:
            store.delete_one("invoice", self.eid)
        finally:
            store.DB_PATH = self._db
            server.HISTORY_FILE = self._history_file
            server.AUDIT_FILE = self._audit_file
            self._tmp.cleanup()

    def test_two_successive_regrades_land_on_version_3(self):
        s1, b1 = server._regrade("invoice", self.eid, {"total": "1100"}, "alice")
        s2, b2 = server._regrade("invoice", self.eid, {"seller": "丙公司"}, "bob")
        self.assertEqual((s1, s2), (200, 200))
        self.assertEqual(b1["item"]["version"], 2)
        self.assertEqual(b2["item"]["version"], 3)
        saved = store.get_record("invoice", self.eid)
        self.assertEqual(saved["version"], 3)
        self.assertEqual(saved["output"]["total"], "1100")
        self.assertEqual(saved["output"]["seller"], "丙公司")


class ConflictNoAuditTest(_OptimisticLockCase):
    """冲突的改判没发生：返回 409，审计条数不增加。"""

    def test_version_conflict_returns_409_and_skips_audit(self):
        stale = store.get_record("invoice", "imp-1")
        self.assertEqual(stale["version"], 1)
        # 模拟别人先改成功：库里推进到 version 2，而本次调用手里还是 version 1。
        store.upsert_record(
            "invoice", {**stale, "version": 2, "expected_version": 1}
        )
        before = len(store.list_audit())

        with mock.patch.object(store, "get_record", return_value=stale):
            status, body = server._regrade(
                "invoice", "imp-1", {"total": "1100"}, "alice"
            )

        self.assertEqual(status, 409)
        self.assertEqual(body["error"], "版本已变，请重新加载后再改")
        self.assertEqual(body["expected"], 1)
        self.assertEqual(body["actual"], 2)
        self.assertEqual(len(store.list_audit()), before)

        saved = store.get_record("invoice", "imp-1")
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["output"]["total"], "1060")


class OptimisticLockSqliteTest(_OptimisticLockCase):
    """SQLite 分支同样生效：单进程两次改判版本正确递增。"""

    def test_two_regrades_increment_version_on_sqlite(self):
        s1, b1 = server._regrade("invoice", "imp-1", {"total": "1100"}, "alice")
        s2, b2 = server._regrade("invoice", "imp-1", {"seller": "丙公司"}, "bob")
        self.assertEqual((s1, s2), (200, 200))
        self.assertEqual(b1["item"]["version"], 2)
        self.assertEqual(b2["item"]["version"], 3)
        saved = store.get_record("invoice", "imp-1")
        self.assertEqual(saved["version"], 3)
        self.assertEqual(saved["output"]["seller"], "丙公司")


@unittest.skipUnless(IS_PG, "需要 DECIDEKIT_DB 指向 PostgreSQL")
class OptimisticLockPgTest(unittest.TestCase):
    """PG 真并发：3 进程拿同一个 expected_version 改判，恰好 1 胜 2 冲突。"""

    def setUp(self):
        self._db = store.DB_PATH
        store.DB_PATH = PG_DSN
        self.eid = "imp-conc-" + datetime.now().strftime("%Y%m%d%H%M%S%f")
        store.upsert_record("invoice", {
            "id": self.eid,
            "role": "invoice",
            "output": _invoice(),
            "pile": "auto",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "version": 1,
        })
        self._tmp = tempfile.TemporaryDirectory()
        self.barrier = pathlib.Path(self._tmp.name) / "barrier"
        self.barrier.mkdir()

    def tearDown(self):
        try:
            store.delete_one("invoice", self.eid)
        finally:
            store.DB_PATH = self._db
            self._tmp.cleanup()

    def test_three_processes_same_expected_version_one_wins(self):
        # 每个进程先读到 version=1，再用屏障卡住，确保三份 expected_version 相同。
        code = (
            "import json, os, time, pathlib\n"
            "from demo import server, store\n"
            "barrier = pathlib.Path(%r)\n"
            "real = store.get_record\n"
            "def slow_get(role, eid, conn=None):\n"
            "    r = real(role, eid, conn)\n"
            "    (barrier / ('ready-' + str(os.getpid()))).write_text('1')\n"
            "    while len(list(barrier.glob('ready-*'))) < 3:\n"
            "        time.sleep(0.01)\n"
            "    return r\n"
            "store.get_record = slow_get\n"
            "status, body = server._regrade('invoice', %r, {'total': '1100'}, 'p')\n"
            "print(json.dumps({'status': status, 'expected': body.get('expected'), "
            "'actual': body.get('actual')}))\n"
        ) % (str(self.barrier), self.eid)
        env = dict(os.environ)
        env["DECIDEKIT_DB"] = PG_DSN
        procs = [
            subprocess.Popen(
                [sys.executable, "-c", code],
                cwd=str(pathlib.Path(__file__).resolve().parent.parent),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(3)
        ]
        results = []
        for proc in procs:
            out, err = proc.communicate(timeout=120)
            self.assertEqual(proc.returncode, 0, err)
            results.append(json.loads(out.strip().splitlines()[-1]))

        statuses = sorted(r["status"] for r in results)
        print(f"\n[optimistic-lock] {results}")
        self.assertEqual(statuses, [200, 409, 409], results)
        for r in results:
            if r["status"] == 409:
                self.assertEqual(r["expected"], 1)
                self.assertEqual(r["actual"], 2)

        saved = store.get_record("invoice", self.eid)
        print(f"[optimistic-lock] final_version={saved['version']}")
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["output"]["total"], "1100")


# ---------------- 版本只由数据库自增：payload 不带 version ----------------

class _VersionAutoIncrementMixin:
    """共用用例：建 version=1，改判 payload 只带 expected_version，版本须自增到 2。"""

    BACKEND = None  # 子类指定；None 表示临时 SQLite

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        store.DB_PATH = self.BACKEND or str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        self.eid = "imp-auto-" + datetime.now().strftime("%Y%m%d%H%M%S%f")
        store.upsert_record("invoice", {
            "id": self.eid,
            "role": "invoice",
            "output": _invoice(),
            "pile": "auto",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "version": 1,
        })

    def tearDown(self):
        try:
            store.delete_one("invoice", self.eid)
        finally:
            store.DB_PATH = self._db
            server.HISTORY_FILE = self._history_file
            server.AUDIT_FILE = self._audit_file
            self._tmp.cleanup()

    def test_version_increments_without_client_supplied_version(self):
        status, body = server._regrade(
            "invoice", self.eid, {"total": "1100"}, "alice"
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["item"]["version"], 2)
        saved = store.get_record("invoice", self.eid)
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["output"]["total"], "1100")


class VersionAutoIncrementSqliteTest(
    _VersionAutoIncrementMixin, unittest.TestCase
):
    """SQLite：版本自增发生在 SQL 里。"""


@unittest.skipUnless(IS_PG, "需要 DECIDEKIT_DB 指向 PostgreSQL")
class VersionAutoIncrementPgTest(_VersionAutoIncrementMixin, unittest.TestCase):
    """PG：同一用例跑在真 PG 上。"""

    BACKEND = PG_DSN


# ---------------- 加密卷启动门禁 ----------------

class VolumeEncryptionGateTest(unittest.TestCase):
    """全部注入假检测函数，不依赖本机真实 BitLocker/LUKS 状态。"""

    def _fake(self, status, calls):
        def check(path):
            calls.append(path)
            return {"status": status, "method": "fake", "detail": f"fake-{status}"}
        return check

    def _run_gate(self, status, required=True, ack=False):
        calls = []
        env = {}
        if required:
            env["DECIDEKIT_REQUIRE_ENCRYPTED_VOLUME"] = "1"
        if ack:
            env["DECIDEKIT_ENCRYPTED_VOLUME_ACK"] = "1"
        outcome = server._volume_gate(self._fake(status, calls), env)
        return outcome, calls

    def _assert_exit_two(self, status):
        calls = []
        buf = io.StringIO()
        with mock.patch.object(sys, "stderr", buf):
            with self.assertRaises(SystemExit) as cm:
                server._volume_gate(
                    self._fake(status, calls),
                    {"DECIDEKIT_REQUIRE_ENCRYPTED_VOLUME": "1"},
                )
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(len(calls), 1)
        return buf.getvalue()

    def test_encrypted_required_starts(self):
        outcome, calls = self._run_gate("encrypted")
        self.assertEqual(len(calls), 1)
        self.assertTrue(outcome["required"])
        self.assertEqual(outcome["status"], "encrypted")
        self.assertFalse(outcome["acked"])

    def test_plain_required_without_ack_refuses(self):
        err = self._assert_exit_two("plain")
        self.assertIn("拒绝启动：数据目录未加密", err)
        self.assertIn("DECIDEKIT_ENCRYPTED_VOLUME_ACK=1", err)

    def test_unknown_required_without_ack_refuses_as_unknown(self):
        err = self._assert_exit_two("unknown")
        self.assertIn("无法确认数据目录是否加密", err)
        self.assertNotIn("未加密", err)
        self.assertIn("DECIDEKIT_ENCRYPTED_VOLUME_ACK=1", err)

    def test_plain_with_ack_starts_and_health_marks_acked(self):
        outcome, calls = self._run_gate("plain", ack=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(outcome["acked"])
        original = server.VOLUME_ENCRYPTION
        self.addCleanup(setattr, server, "VOLUME_ENCRYPTION", original)
        server.VOLUME_ENCRYPTION = outcome
        volume = server.health()["volumeEncryption"]
        self.assertEqual(volume["status"], "plain")
        self.assertTrue(volume["required"])
        self.assertTrue(volume["acked"])

    def test_gate_disabled_does_not_detect(self):
        outcome, calls = self._run_gate("plain", required=False)
        self.assertEqual(calls, [])
        self.assertFalse(outcome["required"])
        self.assertEqual(outcome["status"], "unknown")
        self.assertFalse(outcome["acked"])

    def test_real_check_never_raises_and_is_tri_state(self):
        result = server.volenc.check("demo/data")
        self.assertIn(result["status"], {"encrypted", "plain", "unknown"})
        self.assertEqual(set(result), {"status", "method", "detail"})


class BitLockerDetailTest(unittest.TestCase):
    """真实 PowerShell 拒绝访问输出 → 一句人话，不带堆栈。"""

    RAW = (
        "Get-CimInstance : 拒绝访问 所在位置\n"
        "C:\WINDOWS\system32\WindowsPowerShell\v1.0\Modules\BitLocker\BitLocker.psm1:144 字符: 13\n"
        "+ Get-CimInstance ... CategoryInfo : PermissionDenied ...\n"
        "    + FullyQualifiedErrorId : CimException\n"
    )

    def _run_windows(self):
        proc = types.SimpleNamespace(returncode=1, stdout=b"", stderr=self.RAW.encode("utf-8"))
        with mock.patch.object(server.volenc.os.path, "splitdrive", return_value=("C:", "\data")), \
             mock.patch.object(server.volenc.subprocess, "run", return_value=proc):
            return server.volenc._windows("C:\data")

    def test_permission_denied_gives_admin_hint(self):
        result = self._run_windows()
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(
            result["detail"],
            "需要管理员权限核查 BitLocker（Get-BitLockerVolume 需提权运行）",
        )

    def test_detail_has_no_powershell_noise(self):
        detail = self._run_windows()["detail"]
        self.assertNotIn("CategoryInfo", detail)
        self.assertNotIn(".psm1", detail)
        self.assertNotIn("\n", detail)


class HistoryRedactionTest(unittest.TestCase):
    """P1：落盘正文必须是脱敏后文本，未脱敏原文不进 records、也不躺进库文件。"""

    SAMPLE = (
        "客户 张三 手机 13812345678 身份证 110101199003071234 "
        "邮箱 zhang@example.com 发票号 15230894 金额 6780.00 日期 2026-05-06"
    )

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._db = store.DB_PATH
        self._history_file = server.HISTORY_FILE
        self._audit_file = server.AUDIT_FILE
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        server.AUDIT_FILE = self._audit_file
        self._tmp.cleanup()

    def _run_ticket(self):
        """走真实的 _ingest_and_run 链路，只挡掉模型调用，脱敏不 mock。"""
        with mock.patch.object(
            server,
            "handle_ticket",
            return_value={"ok": True, "output": {}, "raw": "", "latency_ms": 1},
        ):
            return server._ingest_and_run(
                "ticket", "probe.txt", self.SAMPLE.encode("utf-8")
            )

    def test_history_stores_redacted_text_only(self):
        status, body = self._run_ticket()
        self.assertEqual(status, 200)
        stored = store.get_record("ticket", body["id"])["text"]
        for pii in ("13812345678", "110101199003071234", "zhang@example.com"):
            self.assertNotIn(pii, stored)

    def test_history_keeps_business_fields(self):
        status, body = self._run_ticket()
        self.assertEqual(status, 200)
        stored = store.get_record("ticket", body["id"])["text"]
        for field in ("15230894", "6780.00", "2026-05-06"):
            self.assertIn(field, stored)

    def test_db_file_bytes_have_no_pii(self):
        self._run_ticket()
        db = self.tmp / "decidekit.db"
        raw = b"".join(
            p.read_bytes()
            for p in (db, pathlib.Path(str(db) + "-wal"))
            if p.exists()
        )
        self.assertNotIn(b"13812345678", raw)

    def test_chars_keeps_raw_length_and_flag(self):
        raw_text = ingest.extract("probe.txt", self.SAMPLE.encode("utf-8"))[0]
        status, body = self._run_ticket()
        self.assertEqual(status, 200)
        self.assertEqual(body["chars"], len(raw_text))
        self.assertIs(body["text_redacted"], True)
        self.assertNotIn("13812345678", body["text"])

    def test_history_append_redacts_even_when_called_directly(self):
        """存储边界自兜底：即使调用方不脱敏直接传原文，落库也只能是脱敏文本。"""
        raw = (
            "客户张三来电，手机 13812345678，身份证 110101199003071234，"
            "邮箱 zhang@example.com，账号 6222020200112345678"
        )
        new_id = server._history_append("ticket", {"ok": True}, raw)
        self.assertIsNotNone(new_id)
        stored = store.get_record("ticket", new_id)["text"]
        for pii in (
            "13812345678",
            "110101199003071234",
            "zhang@example.com",
            "6222020200112345678",
        ):
            self.assertNotIn(pii, stored)
        self.assertIn("[手机号]", stored)

    def test_history_append_redacts_resume_name_pattern(self):
        raw = "姓名：李四\n手机 13900001111"
        new_id = server._history_append("resume", {"ok": True}, raw)
        self.assertIsNotNone(new_id)
        stored = store.get_record("resume", new_id)["text"]
        self.assertNotIn("13900001111", stored)
        self.assertNotIn("李四", stored)
        self.assertIn("[姓名]", stored)


class RegradeVersionReadbackTest(unittest.TestCase):
    """追加：改判响应的 version 必须等于库里的列值，GET 读到的也必须是同一个值。"""

    setUp = RegradeTest.setUp
    tearDown = RegradeTest.tearDown

    def _db_version(self):
        return store.get_record("invoice", "imp-1")["version"]

    def _listed_version(self):
        row = next(r for r in store.list_records("invoice") if r["id"] == "imp-1")
        return row["version"]

    def _get_version(self):
        # GET /api/history/{role} 的数据源就是 list_records。
        row = next(
            r for r in server._history_load_unlocked()["invoice"]
            if r["id"] == "imp-1"
        )
        return row["version"]

    def test_regrade_response_version_equals_db(self):
        status, body = server._regrade(
            "invoice", "imp-1", {"total": "1100"}, "alice"
        )
        self.assertEqual(status, 200)
        response_version = body["item"]["version"]
        self.assertEqual(response_version, self._get_version())
        self.assertEqual(response_version, self._listed_version())
        self.assertEqual(response_version, self._db_version())

    def test_two_regrades_version_monotonic_by_one(self):
        _, first = server._regrade("invoice", "imp-1", {"total": "1100"}, "alice")
        v1 = first["item"]["version"]
        self.assertEqual(v1, self._db_version())
        self.assertEqual(v1, self._get_version())

        _, second = server._regrade("invoice", "imp-1", {"seller": "丙公司"}, "alice")
        v2 = second["item"]["version"]
        self.assertEqual(v2, v1 + 1)
        self.assertEqual(v2, self._db_version())
        self.assertEqual(v2, self._get_version())
        self.assertEqual(v2, self._listed_version())


class RegradePayloadTest(unittest.TestCase):
    """追加：改判后 payload 里不应再有 version 键，列值为唯一版本来源。"""

    setUp = RegradeTest.setUp
    tearDown = RegradeTest.tearDown

    def test_regrade_payload_has_no_version_key(self):
        import sqlite3

        status, body = server._regrade(
            "invoice", "imp-1", {"total": "1100"}, "alice"
        )
        self.assertEqual(status, 200)
        conn = sqlite3.connect(store.DB_PATH)
        try:
            payload, column_version = conn.execute(
                "SELECT payload, version FROM records WHERE role=? AND id=?",
                ("invoice", "imp-1"),
            ).fetchone()
        finally:
            conn.close()
        self.assertNotIn("version", json.loads(payload))
        self.assertEqual(column_version, body["item"]["version"])


class DocOriginalTest(unittest.TestCase):
    """复核原件：真实落盘 + 直接调用读回 + 删除联动（模型调用除外，不联网）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self._saved = {
            "db": store.DB_PATH,
            "upload": server.UPLOAD_DIR,
            "rate": server.RATE_DB,
            "history": server.HISTORY_FILE,
            "audit": server.AUDIT_FILE,
            "auth": server.AUTH_ENABLED,
        }
        store.DB_PATH = str(self.tmp / "decidekit.db")
        server.UPLOAD_DIR = self.tmp / "uploads"
        server.RATE_DB = self.tmp / "rate.db"
        server.HISTORY_FILE = self.tmp / "import-history.json"
        server.AUDIT_FILE = self.tmp / "audit.jsonl"
        server.AUTH_ENABLED = False

    def tearDown(self):
        store.DB_PATH = self._saved["db"]
        server.UPLOAD_DIR = self._saved["upload"]
        server.RATE_DB = self._saved["rate"]
        server.HISTORY_FILE = self._saved["history"]
        server.AUDIT_FILE = self._saved["audit"]
        server.AUTH_ENABLED = self._saved["auth"]
        self._tmp.cleanup()

    @staticmethod
    def _req():
        return types.SimpleNamespace(headers={})

    def _import(self, name, data):
        with mock.patch.object(
            server,
            "handle_invoice",
            return_value={"ok": True, "output": _invoice(), "raw": "", "latency_ms": 1},
        ):
            status, body = server._ingest_and_run("invoice", name, data)
        self.assertEqual(status, 200, body)
        return body["id"], body, data

    def _files(self, sha):
        return sorted(server.UPLOAD_DIR.glob(sha + ".*"))

    def _get(self, role, eid):
        return server.api_doc(role, eid)

    def test_upload_saves_original_under_sha(self):
        data = "发票号 INV-1，金额 1060 元。".encode("utf-8")
        info = server._save_doc("invoice.txt", data)
        files = self._files(info["doc_sha"])
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].name.startswith(info["doc_sha"]))
        self.assertEqual(files[0].read_bytes(), data)

    def test_upload_dedupes_same_content(self):
        data = "同一份原件，重复导入。".encode("utf-8")
        first = server._save_doc("invoice.txt", data)
        second = server._save_doc("invoice.txt", data)
        self.assertEqual(first["doc_sha"], second["doc_sha"])
        self.assertEqual(len(self._files(first["doc_sha"])), 1)

    def test_doc_endpoint_returns_bytes(self):
        import hashlib

        data = "原件字节应与下载内容完全一致。\n".encode("utf-8") * 10
        eid, body, data = self._import("invoice.md", data)
        resp = self._get("invoice", eid)
        self.assertEqual(resp.status_code, 200)
        content = pathlib.Path(resp.path).read_bytes()
        self.assertEqual(content, data)
        self.assertEqual(
            hashlib.md5(content).hexdigest(), hashlib.md5(data).hexdigest()
        )

    def test_doc_endpoint_404_when_missing(self):
        store.upsert_record("invoice", {
            "id": "imp-missing",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": "",
            "latency_ms": 0,
            "output": {},
            "text": "",
            "doc_sha": "0123456789abcdef",
            "doc_name": "gone.png",
            "doc_mime": "image/png",
            "doc_bytes": 1,
            "created_at": "2026-01-01T00:00:00",
        })
        resp = self._get("invoice", "imp-missing")
        self.assertEqual(resp.status_code, 404)

    def test_doc_view_writes_audit(self):
        eid, _, _ = self._import("invoice.txt", b"read me")
        self.assertEqual(self._get("invoice", eid).status_code, 200)
        views = [
            e for e in store.list_audit() if e.get("action") == "doc_view"
        ]
        self.assertEqual(len(views), 1)
        self.assertEqual(views[0]["eid"], eid)
        self.assertEqual(views[0]["operator"], "demo-user")

    def test_delete_removes_original(self):
        eid, body, _ = self._import("invoice.txt", b"delete me")
        path = self._files(body["doc_sha"])[0]
        self.assertTrue(path.exists())
        resp = server.api_history_delete_one("invoice", eid, self._req())
        self.assertTrue(resp["ok"])
        self.assertFalse(path.exists())
        self.assertIsNone(store.get_record("invoice", eid))


class DocViewTest(unittest.TestCase):
    """追加：抽屉内联预览端点 /api/doc/{role}/{eid}/view。"""

    setUp = DocOriginalTest.setUp
    tearDown = DocOriginalTest.tearDown
    _import = DocOriginalTest._import
    _req = DocOriginalTest._req

    @staticmethod
    def _docx(text):
        """最小 docx：_docx_text 只读 word/document.xml。"""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>%s</w:t></w:r></w:p></w:body></w:document>" % text,
            )
        return buf.getvalue()

    def _view(self, role, eid):
        return server.api_doc_view(role, eid)

    def test_view_md_returns_text_equal_to_bytes(self):
        data = "# 标题\n正文内容。\n".encode("utf-8")
        eid, _, data = self._import("invoice.md", data)
        body = self._view("invoice", eid)
        self.assertEqual(body["kind"], "text")
        self.assertEqual(body["text"], data.decode("utf-8"))
        self.assertFalse(body["truncated"])

    def test_view_docx_returns_real_sentence(self):
        sentence = "发票号 INV-2026，合计 1060 元。"
        eid, _, _ = self._import("invoice.docx", self._docx(sentence))
        body = self._view("invoice", eid)
        self.assertEqual(body["kind"], "text")
        self.assertIn(sentence, body["text"])

    def test_view_xlsx_note_says_format_not_kept(self):
        eid, _, _ = self._import("invoice.xlsx", _xlsx(["单元格内容"]))
        body = self._view("invoice", eid)
        self.assertEqual(body["kind"], "text")
        self.assertIn("格式不保留", body["note"])

    def test_view_truncates_long_text_at_200000(self):
        # 直接落盘建记录：只测 view 的截断，不触发导入链路的脱敏。
        data = ("长" * 210000).encode("utf-8")
        info = server._save_doc("invoice.txt", data)
        store.upsert_record("invoice", {
            "id": "imp-long",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 210000,
            "pile": "",
            "latency_ms": 0,
            "output": {},
            "text": "",
            "created_at": "2026-01-01T00:00:00",
            **info,
        })
        body = self._view("invoice", "imp-long")
        self.assertTrue(body["truncated"])
        self.assertEqual(len(body["text"]), 200000)
        self.assertIn("内容过长，已截断", body["note"])

    def test_view_legacy_record_without_sha_is_none(self):
        store.upsert_record("invoice", {
            "id": "imp-legacy",
            "role": "invoice",
            "name": "",
            "kind": "",
            "chars": 0,
            "pile": "",
            "latency_ms": 0,
            "output": {},
            "text": "",
            "created_at": "2026-01-01T00:00:00",
        })
        body = self._view("invoice", "imp-legacy")
        self.assertEqual(body["kind"], "none")
        self.assertIn("未保存原件", body["note"])


class PdfIngestTest(unittest.TestCase):
    """追加：PDF 抽文本层、扫描件判定、损坏文件与页数上限。"""

    @staticmethod
    def _pdf(stream="BT /F1 12 Tf 72 720 Td (Invoice No 15230894 Total 1060) Tj ET"):
        """手写最小 PDF：不依赖 reportlab，xref 偏移按实际长度算。"""
        body = stream.encode("utf-8")
        objs = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(body)).encode() + b" >>\nstream\n" + body + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
        out = b"%PDF-1.4\n"
        offsets = []
        for i, obj in enumerate(objs, 1):
            offsets.append(len(out))
            out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objs) + 1}\n".encode() + b"0000000000 65535 f \n"
        for off in offsets:
            out += f"{off:010d} 00000 n \n".encode()
        out += (
            f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode()
        return out

    def test_text_pdf_extracts_invoice_number(self):
        text, kind, meta = ingest.extract("a.pdf", self._pdf())
        self.assertEqual(kind, "pdf")
        self.assertIn("15230894", text)
        self.assertIn("Invoice No", text)

    def test_pdf_without_text_layer_is_rejected_as_scan(self):
        with self.assertRaises(ValueError) as ctx:
            ingest.extract("scan.pdf", self._pdf("q Q"))
        self.assertIn("扫描件", str(ctx.exception))

    def test_corrupt_pdf_hides_pypdf_exception_class(self):
        with self.assertRaises(ValueError) as ctx:
            ingest.extract("broken.pdf", b"%PDF-1.4 garbage")
        message = str(ctx.exception)
        self.assertIn("无法打开", message)
        self.assertNotIn("Error", message)

    def test_more_than_200_pages_is_rejected(self):
        fake = types.SimpleNamespace(pages=[object()] * 201)
        with mock.patch.object(ingest, "PdfReader", return_value=fake):
            with self.assertRaises(ValueError) as ctx:
                ingest.extract("big.pdf", b"%PDF-1.4")
        self.assertIn("页数过多", str(ctx.exception))

    def test_meta_has_integer_pages_and_text_pages(self):
        _, _, meta = ingest.extract("a.pdf", self._pdf())
        self.assertIsInstance(meta["pages"], int)
        self.assertIsInstance(meta["text_pages"], int)
        self.assertEqual(meta["pages"], 1)
        self.assertEqual(meta["text_pages"], 1)


class ModuleIdentityAndDefaultsTest(unittest.TestCase):
    """同名模块只能有一份；测试进程的默认库不能是开发库；插入必须补全时间戳。"""

    def test_no_duplicate_store_module(self):
        self.assertIs(server.store, store)
        self.assertIs(server.store, sys.modules[server.store.__name__])
        self.assertEqual(server.store.__name__, "demo.store")

    def test_default_db_path_is_not_repo_db_when_testing(self):
        repo_db = (
            pathlib.Path(store.__file__).resolve().parent / "data" / "decidekit.db"
        ).resolve()
        self.assertNotEqual(pathlib.Path(store.DB_PATH).resolve(), repo_db)

    def test_insert_sets_both_timestamps(self):
        old = store.DB_PATH
        with tempfile.TemporaryDirectory() as tmp:
            store.DB_PATH = str(pathlib.Path(tmp) / "decidekit.db")
            try:
                store.upsert_record("ticket", {"id": "ts-1", "role": "ticket"})
                rec = store.get_record("ticket", "ts-1")
            finally:
                store.DB_PATH = old
        self.assertTrue(rec["created_at"])
        self.assertTrue(rec["updated_at"])
        datetime.fromisoformat(rec["created_at"])
        datetime.fromisoformat(rec["updated_at"])


class VatInvoicePdfFixtureTest(unittest.TestCase):
    """用仓库里的真样例锁住 PDF 文本层抽取：样例被换坏/抽不出中文就会红。"""

    FIXTURE = (
        pathlib.Path(__file__).resolve().parents[1]
        / "samples/invoice/test/demo-vat-invoice.pdf"
    )

    def test_real_invoice_fixture(self):
        self.assertTrue(self.FIXTURE.is_file(), f"样例不存在: {self.FIXTURE}")
        size = self.FIXTURE.stat().st_size
        self.assertGreater(
            size, 20_000, f"样例仅 {size} 字节，字体可能未嵌入，抽出会是空白"
        )

        data = self.FIXTURE.read_bytes()
        text, kind, meta = ingest.extract("demo-vat-invoice.pdf", data)
        self.assertEqual(kind, "pdf")
        self.assertGreater(len(text), 300, f"抽出文本仅 {len(text)} 字符")
        for needle in ("增值税电子普通发票", "发票代码", "价税合计", "人体工学办公椅"):
            self.assertIn(needle, text, f"抽出文本里没有「{needle}」")
        self.assertEqual(meta["pages"], 1, f"pages={meta.get('pages')!r}")
        self.assertEqual(
            meta["text_pages"], 1, f"text_pages={meta.get('text_pages')!r}"
        )
