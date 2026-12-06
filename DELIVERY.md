# 交付报告：立体书拉条 Flask 打样页

日期：2026-12-06　分支：main（工作区新增文件，未提交 commit）

## 一、做成了什么

一个可运行的 Flask 打样台，覆盖需求的每一条：

1. **Flask 打样页 + Docker Compose**
   - `app/server.py` 提供页面与 JSON API；`Dockerfile`（python:3.11-slim + gunicorn）
     与 `docker-compose.yml`（`8000:8000`、命名卷 `proof-data:/data`、healthcheck、
     `restart: unless-stopped`）。
   - 状态落盘 `data/project.json`（容器内 `/data/project.json`，原子替换写 + 线程锁），
     首启自动播种「演示案例」。
2. **纸面开窗 + 水平拉条 + 滑杆拖看**
   - SVG 按真实毫米坐标渲染：纸面用 `evenodd` 路径挖出窗洞（拉条/图格只在窗内可见），
     拉条随滑杆 `d` 整体水平移动；滑杆行程为全部档位实测范围并集，支持逐档定位胶囊、
     往复扫动播放、透视全条、选中档扫掠包络开关；实时文字报告当前 `d` 窗内完整/串入的图格与毫米数。
3. **完整录入项（整数毫米）**
   - 已开窗左右边 `window_left/right`、向左/向右可扩范围 `expand_left/right`、
     拉条长度 `strip_length`、装配基准 `anchor`（d=0 时条左端的纸面坐标，默认 0）；
   - 图格表（名称、条上左缘 x、宽 w，可增删）；档位表（名称、实测位移下限/上限、
     应露图格下拉，可增删）。服务端严格整数校验，错误中文逐条返回并在表单展示。
4. **逐档整段校核口径**
   - 目标图格在整段 `[d_lo,d_hi]` 内处处露全：窗覆盖其扫掠并集，给左右余量（负值=裁切量）；
   - 其余图格整段不得露出：扫掠并集与窗正长度重叠即判失败，给出重叠毫米数、
     发生重叠的整数位移区间、串窗图格；端点相贴判合格并给“贴边”提示；
   - 图格必须留在条内（`0≤x` 且 `x+w≤L`），录入与移图后都校验。
5. **试装不过 → 返修尺寸（两类，均可执行、可试算）**
   - **方案 A 边界内扩窗**：在 `[WL-E_L, WL] × [WR, WR+E_R]` 域内求改动最小的新窗边，
     明确给出左右扩大量与边界；并证明/提示扩窗只能修裁切、不能消串窗。
   - **方案 B 保留原窗整体移图重印**：单变量 δ，联立“条内容纳区间 + 各档目标露全上下界 +
     每个邻格排除约束的禁止整数区间”，合并禁止段后求全部可行 δ 段，取 |δ| 最小者，
     输出 δ 方向/毫米数、新图格坐标、移后条端余量；推荐尺寸再经同一引擎逐档复核。
   - **无解**：两案均不可行时红色框标出未过档位与阻塞原因，实测数据不被覆盖
     （内置 `impossible` 示例可一键演示）。
6. **返修单生命周期 + 重测停用 + 交样闸门**
   - 可行方案才可 `POST /api/repair/issue` 生成 `RX-xxx`（尺寸由服务端重算，不信客户端）；
     `POST /api/repair/apply` 把尺寸写入样版、`design_seq+1`、同批其他待应用单转“已被替代”。
   - `POST /api/retest` 录入各档新实测后：`measure_seq+1`、实测对齐当前 `design_seq`、
     **所有旧返修单置 `void`（已停用）**、自动重新试装、清空旧交样单。
   - 交样三道闸门：试装指纹与当前数据一致、全档合格、实测版本对齐当前样版；
     通过后 `POST /api/submit` 生成 `JY-xxx` 交样单（含尺寸、逐档扫掠/余量/串窗、
     返修历史），页面可打印（专用打印样式）。任何后续改动使交样单失效。
7. **三套内置示例**：`demo`（首检 2/3，s1 图B 串窗 1mm；δ=+1 修复，可行段 [1,2]）、
   `pass`（三档全过基线）、`impossible`（扩界 0、图格铺满条、实测差 1mm，两案无解）。

## 二、测过什么（均在本环境实际执行）

| 测试 | 命令 | 结果 |
| --- | --- | --- |
| Python 引擎 + Flask API | `/tmp/venv/bin/python -m pytest tests/`（venv 内 Flask 3.1.3 / pytest） | **31 passed**（`tests/test_engine.py` 21 项、`tests/test_api.py` 10 项） |
| 前端几何公式一致性 | `node --test tests/geo.test.js`（Node v22） | **5 passed** |
| 交付自测脚本 | `bash scripts/selftest.sh /tmp/venv/bin/python` | 全部通过 |
| 真实 HTTP 端到端 | 启动 Flask 后 `python3 scripts/smoke_http.py` | **19/19 PASS**：健康检查、demo 首检定位、δ=+1 方案、扩窗不可行、开单/应用/闸门关闭、重测停用旧单、3/3 合格、交样 JY-001、无解分支 409 |
| 真实页面 DOM 链路 | jsdom 加载 `http://127.0.0.1:8000/` 执行真实 `geo.js/app.js`，`node scripts/dom_smoke.js` | **26/26 PASS，页面 0 脚本错误**：初始化渲染、SVG 窗洞、表单回填、滑杆 d=39 实时报图B、chip 定位 d=45、浏览器内保存试装、下发/应用返修、重测弹窗、重测后台账“已停用”、闸门 3 绿、交样单渲染、打印按钮 |
| 容器启动命令等价验证 | `gunicorn -w 1 --threads 8 -b 127.0.0.1:8011 app.server:app`（与 Dockerfile CMD 相同） | `/healthz` 200，`/api/state` 正确播种 demo 2/3，页面与静态资源 200 |
| 静态语法 | `node --check app/static/app.js`；`python -m py_compile` 全部 py 文件 | 通过 |
| Compose 配置 | PyYAML 解析 `docker-compose.yml` | 结构/端口/卷/环境正确 |

测试过程中发现并修复的真实问题：
- 无解汇总里混入 `set` 导致状态 JSON 落盘 500 → 改为有序列表；
- `overlap_d` 元组/列表口径统一；
- **DOM 冒烟发现**：重测合格后前端因“无需返修”提前隐藏整张返修卡，台账未随最新状态重绘
  （服务器状态本就正确）→ 重构 `renderRepairs`，方案区按未过档显隐、台账始终刷新；
- 补 `scrollIntoView` 防御封装与重测卡 id；测试期 DATA_DIR 重定向，避免污染仓库。

## 三、怎么自己复验

```bash
# 容器演示（在有 Docker 的机器上）
docker compose up --build        # 打开 http://localhost:8000
# 或本地
pip install -r requirements.txt pytest
python -m app.server
bash scripts/selftest.sh "$(command -v python3)"
python scripts/smoke_http.py
cd scripts && npm install jsdom@24 && node dom_smoke.js
```

推荐人工走一遍 demo：打开即见第 1 档红行与两张方案卡 → 拖滑杆到 d=39 可见图B 串入 1mm
→ 点方案 B「生成返修单」→「应用返修」→ 弹窗直接提交重测 → 三档全绿、旧单“已停用”
→「交样」→「打印交样单」。再切「无解案例」看红色无解框与被保留的实测。

## 四、还有什么待补 / 已知限制（如实说明）

1. **本机没有 Docker 守护进程与 docker CLI**（无 `docker`/`podman`/socket，且无 sudo），
   因此 `docker compose up --build` 未在该环境真正执行；Dockerfile 未做镜像构建验证。
   已用相同的 gunicorn WSGI 命令、Flask 开发服务器、test_client 与 jsdom 覆盖运行链路；
   在装有 Docker 的机器上应可直接 `docker compose up --build`，若构建遇网络问题需配置 pip 镜像。
2. 未做**真实纸张/拉条的物理试装**与像素级浏览器截图比对；SVG 为坐标级示意，
   未建模窗洞垂直高度、纸张厚度、摩擦、拉条旷量之外的机械公差（位移范围已用实测区间表达）。
3. 当前为**单项目单工作台**、JSON 文件存储、无登录鉴权，适合打样室单机/内网演示；
   多项目、多用户、历史版本对比、导出 PDF/切割图（DXF/SVG 下载）尚未做。
4. 返修求解覆盖题目指定的两条路径（扩窗 / 整体移图）；“扩窗+移图”组合解、
   多窗、图格非矩形等扩展未实现（引擎结构上可扩展）。
5. `scripts/node_modules`（jsdom）与各类缓存为本地测试依赖，已被 `.gitignore` 忽略；
   仓库未做 git commit（按约定未主动提交），所有交付文件均在工作区。
