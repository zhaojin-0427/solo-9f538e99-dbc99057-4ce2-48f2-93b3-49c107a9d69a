/* 拉条几何纯函数（浏览器与 Node 共用）。
 * 必须与 app/engine.py 的公式保持一致，全部整数毫米：
 *   图格 c 在位移 d 时的纸面区间：[anchor + c.x + d, anchor + c.x + c.w + d]
 *   档 [d0,d1] 的扫掠并集：    [anchor + c.x + d0, anchor + c.x + c.w + d1]
 */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.ProofGeo = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function num(v, fallback = 0) {
    if (typeof v === "number" && Number.isFinite(v)) return Math.trunc(v);
    const n = Number(v);
    return Number.isFinite(n) ? Math.trunc(n) : fallback;
  }

  /** 位移恰为 d 时图格的纸面区间 [左缘, 右缘]。 */
  function cellAt(cell, anchor, d) {
    const x = num(cell.x);
    const w = Math.max(1, num(cell.w, 1));
    return [num(anchor) + x + num(d), num(anchor) + x + w + num(d)];
  }

  /** 图格在位移区间 [dLo, dHi] 上的扫掠并集。 */
  function sweptSpan(cell, anchor, dLo, dHi) {
    const x = num(cell.x);
    const w = Math.max(1, num(cell.w, 1));
    return [num(anchor) + x + num(dLo), num(anchor) + x + w + num(dHi)];
  }

  /** 两闭区间的正长度重叠宽度（无重叠返回 0）。 */
  function overlapWidth(a, b, wl, wr) {
    return Math.max(0, Math.min(b, wr) - Math.max(a, wl));
  }

  /** 是否存在正长度重叠（端点相贴不算）。 */
  function intersects(a, b, wl, wr) {
    return b > wl && a < wr;
  }

  /** 区间 [a,b] 是否完全落在窗 [wl,wr] 内（允许贴边）。 */
  function fullyInside(a, b, wl, wr) {
    return wl <= a && b <= wr;
  }

  return { num, cellAt, sweptSpan, overlapWidth, intersects, fullyInside };
});
