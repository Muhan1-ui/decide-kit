import os
import tempfile

# 在导入任何 demo 模块之前把默认库指向临时目录，避免漏设路径的测试写到开发库。
os.environ.setdefault(
    "DECIDEKIT_DB",
    os.path.join(tempfile.mkdtemp(prefix="dk-tests-"), "decidekit.db"),
)
os.environ.setdefault("DECIDEKIT_REQUIRE_ENCRYPTED_VOLUME", "0")
