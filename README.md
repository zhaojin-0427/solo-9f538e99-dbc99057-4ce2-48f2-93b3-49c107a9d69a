# 立体书拉条打样台（Flask 打样页）

给立体书的水平拉条做纸面开窗打样校核：录入已开窗左右边、可扩范围、拉条长度、
图格位置与每档实测位移范围，用滑杆拖看窗内效果；按“整段位移露全指定图格、
别的图格不得露出、图格留在条内”的整数毫米几何口径自动试装；不过时给出
**边界内扩窗**或**保留原窗整体移图重印**两类返修尺寸并生成返修单；
重测后旧返修单自动停用，只有最新实测对应当前样版且全档合格才能交样，
并可打印交样单。

## 快速开始（Docker Compose）

```bash
docker compose up --build
# 浏览器打开 http://localhost:8000
```

- 容器内 gunicorn（单进程多线程）提供服务，健康检查 `/healthz`。
- 工作台状态持久化在命名卷 `proof-data` 的 `/data/project.json`；
  `docker compose down` 不删卷，`docker compose down -v` 清空数据。
- 首次启动自动载入「演示案例」（首检 2/3 档合格，第 1 档有 1mm 邻格串窗，
  移图 δ=+1mm 可修）。页面右上角「示例」可切换：演示案例 / 合格基线 / 无解案例。

> 本仓库交付环境中没有 Docker 守护进程，因此 Compose 未在该机实际 `up`；
> 已用等价的 gunicorn 启动命令（`app.server:app`）实测通过，详见 `DELIVERY.md`。

## 本地运行（不用 Docker）

需要 Python 3.11+（开发自测用 3.11）：

```bash
python3 -m pip install -r requirements.txt
python3 -m app.server          # 默认 0.0.0.0:8000，可用 PORT 改端口
# 或：gunicorn -w 1 --threads 8 -b 0.0.0.0:8000 app.server:app
```

状态文件默认写到仓库 `data/project.json`，可用环境变量 `DATA_DIR` 改目录。

## 操作流程

1. **录入**：纸面与拉条（窗左右缘 `WL/WR`、左右可扩量、条长 `L`、装配基准 `anchor`）、
   图格（名称、条上左缘 `x`、宽 `w`）、档位（名称、实测位移上下限 `d_lo/d_hi`、应露图格）。
   所有尺寸都是整数毫米，越界/倒挂/图格超出条长会在保存时逐条报错。
2. **保存录入并试装**：后端对每档做整段位移校核，结果表给出目标扫掠区间、
   左右余量（负值即裁切毫米数）、串窗图格、重叠量与发生重叠的整数位移。
3. **拖滑杆**：滑杆行程覆盖所有档位实测范围的并集；SVG 按真实坐标绘制
   纸面窗洞（正常模式为挖洞效果，「透视全条」可看整条）、随 `d` 移动的拉条与图格、
   可扩边界、选中档的目标/邻格扫掠包络；下方实时报告当前 `d` 窗内所见。
   点档位胶囊可把滑杆定位到该档中点；「▶ 扫动」自动往复。
4. **返修**：试装不过时，方案卡给出两类可执行尺寸并经同一引擎逐档试算：
   - 方案 A 扩窗：新 `[WL',WR']`、各边扩大量、允许边界；扩窗只能修“目标被裁切”，
     不能消除邻格串窗（窗只会变大），不可行会说明原因。
   - 方案 B 移图重印：在“图格留在条内 + 各档目标露全 + 全部邻格排除”约束下
     求所有可行整数 δ 段，取绝对值最小者（如 demo 的 δ=+1mm，可行段 [1,2]），
     并给出每张图格的新条上坐标与条端余量。
   - 两案都无解时，红色「无解档位」框列出未过档位与原因，**实测数据原样保留**。
5. **返修单**：对可行方案点「生成返修单」得到 `RX-001…`；核对后点「应用返修」，
   尺寸写入当前样版（`design_seq+1`），其他待应用单自动转“已被替代”，并弹出重测框。
6. **重测**：录入各档最新实测范围提交；系统自动重新试装，**所有旧返修单立即置为「已停用」**，
   重测记录留台账。
7. **交样**：三道闸门（试装结果与当前指纹一致、全档合格、实测对应当前样版版本）
   全绿后「交样」生成 `JY-001…` 交样单，可「打印交样单」（打印样式只输出交样单）。
   此后任何保存/重测/返修都会使交样单失效。

## 几何口径（与代码/前端一致）

统一纸面 X 坐标（mm，整数）。位移 `d` 向右为正；图格在条上坐标为 `[x, x+w]`；
`anchor` 是 `d=0` 时条左端的纸面坐标。图格 c 在位移 `d` 时位于

```
[anchor + c.x + d, anchor + c.x + c.w + d]
```

- 档位 `[d_lo,d_hi]` 内目标图格必须处处露全 ⇔ 窗覆盖其扫掠并集
  `[anchor+x+d_lo, anchor+x+w+d_hi]`；
- 其他图格在整段内不得露出 ⇔ 其扫掠并集与窗无正长度重叠
  （端点相贴判合格，结果给“贴边”提示）；
- 图格固定在条上，任何移图后都必须满足 `0 ≤ x'` 且 `x'+w ≤ L`。

前端 `app/static/geo.js` 是同一公式的纯函数实现，并有 Node 一致性测试。

## API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 打样页 |
| GET | `/healthz` | 健康检查 |
| GET | `/api/state` | 完整状态 + 交样闸门 |
| GET | `/api/presets` | 示例列表 |
| POST | `/api/reset` | `{"preset":"demo|pass|impossible"}` 重置工作台 |
| POST | `/api/project` | 保存整份录入（服务端校验，400 返回中文错误列表） |
| POST | `/api/analyze` | 重新试装，结果含逐档判定与返修方案 |
| GET | `/api/preview?d=39` | 指定位移的实时画面数据 |
| POST | `/api/repair/issue` | `{"strategy":"expand|shift"}` 下发返修单（不可行 409） |
| POST | `/api/repair/apply` | `{"order_id":"RX-001"}` 应用返修尺寸 |
| POST | `/api/retest` | `{"ranges":[{"id","d_lo","d_hi"}]}` 重测、停用旧单、自动试装 |
| POST | `/api/submit` | 闸门通过后生成交样单（否则 409 + 闸门明细） |

## 目录结构

```
app/
  engine.py            # 整数毫米几何引擎：校验/逐档判定/扩窗与移图求解/指纹
  presets.py           # demo / pass / impossible 三套示例
  store.py             # JSON 原子持久化 + 线程锁 + 首启种子
  server.py            # Flask 路由与状态机、交样闸门、gunicorn 入口 app.server:app
  templates/index.html
  static/styles.css
  static/geo.js        # 前端几何纯函数（与 engine.py 同公式）
  static/app.js        # 页面交互、SVG 预览、滑杆、流程动作
tests/                 # pytest：引擎用例 + Flask API 全流程；geo.test.js：Node 几何一致性
scripts/
  selftest.sh          # 一键跑 pytest + node 测试
  smoke_http.py        # 对运行中的服务做 19 步 HTTP 端到端冒烟
  dom_smoke.js         # jsdom 加载真实页面走 26 项浏览器链路检查（需 cd scripts && npm i jsdom）
Dockerfile / docker-compose.yml / requirements.txt / .dockerignore / .gitignore
DELIVERY.md            # 交付报告：做成了什么、测过什么、待补什么
```

## 自测

```bash
bash scripts/selftest.sh /tmp/venv/bin/python   # 或任意装有 Flask+pytest 的 python
# 另开服务后：
python3 scripts/smoke_http.py http://127.0.0.1:8000
cd scripts && npm install jsdom@24 && node dom_smoke.js http://127.0.0.1:8000
```

本次交付的实测结果见 `DELIVERY.md`。
