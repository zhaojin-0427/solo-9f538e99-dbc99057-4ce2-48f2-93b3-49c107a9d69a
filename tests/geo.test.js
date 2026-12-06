const test = require("node:test");
const assert = require("node:assert/strict");
const G = require("../app/static/geo.js");

// 与 Python 侧演示案例同一组数据（见 app/presets.py）
const cells = {
  cA: { id: "cA", x: 20, w: 50 },
  cB: { id: "cB", x: 90, w: 50 },
  cC: { id: "cC", x: 160, w: 50 },
};
const WIN = [50, 130];

test("cellAt 与引擎公式一致：demo 第1档 d=39", () => {
  assert.deepEqual(G.cellAt(cells.cA, 0, 39), [59, 109]);
  assert.deepEqual(G.cellAt(cells.cB, 0, 39), [129, 179]);
});

test("sweptSpan 给出整段位移扫掠并集", () => {
  // s1: d in [39,51]，目标 A
  assert.deepEqual(G.sweptSpan(cells.cA, 0, 39, 51), [59, 121]);
  // 邻格 B 的扫掠 [129,191] 与窗 [50,130] 重叠 1mm
  const [sL, sR] = G.sweptSpan(cells.cB, 0, 39, 51);
  assert.equal(G.overlapWidth(sL, sR, WIN[0], WIN[1]), 1);
  assert.equal(G.intersects(sL, sR, WIN[0], WIN[1]), true);
});

test("贴边不算露出：B 在 d=39..51 移图 δ=1 后扫掠左端点恰为窗右缘", () => {
  const shifted = { ...cells.cB, x: cells.cB.x + 1 };
  const [sL, sR] = G.sweptSpan(shifted, 0, 39, 51);
  assert.deepEqual([sL, sR], [130, 192]);
  assert.equal(G.intersects(sL, sR, WIN[0], WIN[1]), false);
  assert.equal(G.overlapWidth(sL, sR, WIN[0], WIN[1]), 0);
});

test("目标露全判定：δ=1 后三档目标扫掠均在窗内", () => {
  const delta = 1;
  const cases = [
    ["cA", 39, 51],
    ["cB", -28, -22],
    ["cC", -98, -92],
  ];
  for (const [id, lo, hi] of cases) {
    const c = { ...cells[id], x: cells[id].x + delta };
    const [a, b] = G.sweptSpan(c, 0, lo, hi);
    assert.equal(G.fullyInside(a, b, WIN[0], WIN[1]), true, `${id} sweep [${a},${b}]`);
  }
});

test("num 容忍整数字符串并截断浮点", () => {
  assert.equal(G.num("42"), 42);
  assert.equal(G.num(" 7 "), 7);
  assert.equal(G.num(3.9), 3);
  assert.equal(G.num("abc", 0), 0);
});
