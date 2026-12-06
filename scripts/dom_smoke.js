#!/usr/bin/env node
/* 浏览器链路 DOM 冒烟：用 jsdom 加载真实 Flask 页面并走完整流程。
 *
 * 准备（一次性）：
 *   cd scripts && npm init -y && npm install jsdom@24
 * 先启动服务（如 docker compose up 或 python -m app.server），然后：
 *   node scripts/dom_smoke.js http://127.0.0.1:8000
 *
 * 该脚本会把服务重置为 demo 并走完 试装→返修→应用→重测→交样。
 */
"use strict";
const { JSDOM } = require("jsdom");

const BASE = process.argv[2] || "http://127.0.0.1:8000";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let failures = 0;
function check(cond, msg) {
  console.log(`[${cond ? "PASS" : "FAIL"}] ${msg}`);
  if (!cond) failures++;
}
async function waitFor(fn, timeout = 8000, label = "") {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    try { if (fn()) return true; } catch (_) { /* 轮询期间 DOM 可能临时缺失 */ }
    await sleep(60);
  }
  console.error(`等待超时：${label}`);
  return false;
}

(async () => {
  const pageErrors = [];
  const dom = await JSDOM.fromURL(BASE + "/", {
    runScripts: "dangerously",
    resources: "usable",
    pretendToBeVisual: true,
    beforeParse(window) {
      // 页面脚本里的相对 fetch 交给 Node 的 fetch 打到真实服务器
      window.fetch = (input, init) => {
        const url = new URL(typeof input === "string" ? input : input.url, BASE).href;
        return globalThis.fetch(url, init);
      };
      window.addEventListener("error", (e) => pageErrors.push("error: " + e.message));
      window.addEventListener("unhandledrejection", (e) =>
        pageErrors.push("rejection: " + (e.reason && e.reason.message ? e.reason.message : e.reason)));
    },
  });
  const { window } = dom;
  const doc = window.document;

  const ready = await waitFor(() => doc.querySelectorAll("#resultBody tr").length === 3, 10000, "初始结果表 3 行");
  check(ready, "页面脚本初始化并渲染 3 个档位结果行");
  await sleep(400);

  check(doc.querySelector("#previewSvg").innerHTML.includes("<path"), "SVG 预览已绘制纸面/窗洞 path");
  check(doc.querySelectorAll("#stepper .step").length === 5, "流程条 5 步");
  check(doc.querySelector('[data-bind="window_left"]').value === "50", "参数表单回填窗左缘 50");
  check(doc.querySelectorAll("#cellsBody tr").length === 3, "图格表 3 行");
  check(doc.querySelectorAll("#stopsBody tr").length === 3, "档位表 3 行");
  check(doc.querySelectorAll("#planGrid .plan-card").length === 2, "返修方案卡 2 张");
  check(doc.querySelector("#overallBadge").textContent.includes("未过 1 档"), "总徽标显示 1 档未过");

  const slider = doc.querySelector("#dSlider");
  slider.value = "39";
  slider.dispatchEvent(new window.Event("input", { bubbles: true }));
  check(doc.querySelector("#dValue").textContent === "39", "滑杆拖动后 d 读数为 39");
  check(doc.querySelector("#liveStatus").textContent.includes("图B"), "实时状态报告窗内图B");

  doc.querySelector('[data-chip="s1"]').click();
  await sleep(120);
  check(doc.querySelector("#dValue").textContent === "45", "点击第1档 chip 定位到区间中点 d=45");
  check(doc.querySelector('[data-chip="s1"]').classList.contains("active"), "选中档 chip 高亮");

  doc.querySelector("#saveAnalyzeBtn").click();
  const saved = await waitFor(() => doc.querySelector("#toast").textContent.includes("试装完成"), 8000, "保存并试装");
  check(saved, "浏览器内「保存录入并试装」链路成功");
  check(doc.querySelector("#overallBadge").textContent.includes("未过 1 档"), "重新试装结论不变（demo 仍 1 档未过）");

  const issueBtn = doc.querySelector('[data-action="issue-plan"][data-strategy="shift"]');
  check(!!issueBtn && !issueBtn.disabled, "移图方案按钮可点击");
  issueBtn.click();
  const issued = await waitFor(() => doc.querySelector('#ordersBody [data-action="apply-order"]'), 8000, "返修单出现");
  check(issued, "返修单 RX-001 出现在台账并带「应用返修」按钮");

  doc.querySelector('#ordersBody [data-action="apply-order"]').click();
  const modalOpen = await waitFor(() => !doc.querySelector("#retestModal").hidden, 8000, "重测弹窗");
  check(modalOpen, "应用返修后自动打开重测弹窗");
  check(doc.querySelectorAll("#retestBody input[data-rt-id]").length === 6, "重测弹窗含 3 档 × 2 个范围输入");

  doc.querySelector("#retestSubmitBtn").click();
  const allPass = await waitFor(() => doc.querySelector("#overallBadge").textContent.includes("全部合格"), 8000, "重测后全合格");
  check(allPass, "重测+自动试装后总徽标变为全部合格");

  const ledgerVoid = await waitFor(() => {
    const badges = Array.from(doc.querySelectorAll("#ordersBody .status-badge")).map((e) => e.textContent);
    return badges.length === 1 && badges[0] === "已停用";
  }, 5000, "台账刷新为已停用");
  check(ledgerVoid, "重测后返修单台账刷新为「已停用」");
  check(doc.querySelector("#repairCard").hidden === false, "返修台账卡仍可见（历史可查）");
  check(!doc.querySelector("#submitBtn").disabled, "交样按钮已解锁");
  check(doc.querySelectorAll(".gate-item.ok").length === 3, "交样闸门 3 项全绿");

  doc.querySelector("#submitBtn").click();
  const sheet = await waitFor(
    () => !doc.querySelector("#deliverySheet").hidden && doc.querySelector("#deliverySheet").textContent.includes("JY-001"),
    8000, "交样单");
  check(sheet, "交样单 JY-001 渲染");
  check(doc.querySelector("#printSheetBtn").hidden === false, "打印交样单按钮出现");

  await sleep(300);
  check(pageErrors.length === 0, `页面无脚本错误（${pageErrors.join(" | ") || "无"}）`);

  dom.window.close();
  console.log(failures === 0 ? "\nDOM 冒烟全部通过" : `\nDOM 冒烟有 ${failures} 项失败`);
  process.exit(failures === 0 ? 0 : 1);
})().catch((e) => { console.error("DOM 冒烟脚本异常:", e); process.exit(2); });
