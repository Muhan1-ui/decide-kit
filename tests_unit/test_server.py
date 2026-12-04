"""demo/server.py 的回归测试：不联网、不读样例 JD、不依赖 httpx。"""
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

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "demo"))

import ingest  # noqa: E402
import server  # noqa: E402
import store  # noqa: E402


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
            "created_at": "2026-01-01T00:00:00",
        })
        with server._HISTORY_LOCK:
            server._history_save_unlocked(data)

    def tearDown(self):
        store.DB_PATH = self._db
        server.HISTORY_FILE = self._history_file
        self._tmp.cleanup()

    def test_invoice_history_recomputes_conflicts(self):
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
            "import json, server;"
            "print(json.dumps([server._rate_take(%r)[0] for _ in range(%d)]))"
            % (self.now, n)
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            ["demo", env["PYTHONPATH"]] if env.get("PYTHONPATH") else ["demo"]
        )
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
        env["PYTHONPATH"] = os.pathsep.join(
            ["demo", env["PYTHONPATH"]] if env.get("PYTHONPATH") else ["demo"]
        )
        env["DECIDEKIT_DB"] = store.DB_PATH
        procs = []
        for p in range(3):
            code = (
                "import store\n"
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
