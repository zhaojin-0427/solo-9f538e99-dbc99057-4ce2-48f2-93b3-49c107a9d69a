"""pytest 全局配置：测试期间把默认状态文件重定向到临时目录，
避免导入 app.server（其模块级 app = create_app()）时在仓库 data/ 下写文件。
各 API 测试仍显式传入 tmp_path 下的路径。
"""

import os
import tempfile

os.environ.setdefault(
    "DATA_DIR", os.path.join(tempfile.gettempdir(), "proofbook-pytest-data")
)
