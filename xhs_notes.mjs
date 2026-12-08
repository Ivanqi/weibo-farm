// 小红书笔记抓取 v2（真实指针点 .note-item 容器 → 详情浮层 → 抽正文与图）
//
// 2026-12-04 定位到的根因（第一性原理）：
//   卡片的 `<a href="/explore/…">` 是**零尺寸覆盖层**（getBoundingClientRect 全 0），
//   我们点它 → 命中页面空白 → 前端不触发 SPA 路由；而直接 goto /explore/<id>
//   因为没有 SPA 上下文（缺 xsec_token），被风控重定向到 /404/sec_…?error_code=300031。
//   真正可点的是 `section.note-item` 容器；点它之后前端自己发 /api/sns/web/v1/feed（200）。
// 结论：不是 IP、不是 cookie、不是指纹 —— 是「点错了元素」。
import fs from "node:fs";
import puppeteer from "puppeteer-core";

const args = process.argv.slice(2);
const kws = [];
let per = 8;
let outPath = "xhs_notes.jsonl";
for (let i = 0; i < args.length; i++) {
  if (args[i] === "--kw") kws.push(args[++i]);
  else if (args[i] === "--per") per = parseInt(args[++i], 10);
  else if (args[i] === "--out") outPath = args[++i];
}
if (!kws.length) kws.push("被骗");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const browser = await puppeteer.connect({
  browserURL: "http://127.0.0.1:9222",
  defaultViewport: null,
});
const page = await browser.newPage();
await page.setViewport({ width: 1400, height: 900 });
const rows = [];

async function humanClick(cx, cy) {
  await page.mouse.move(cx - 220 - Math.random() * 120, cy - 140 - Math.random() * 80);
  const steps = 9 + Math.floor(Math.random() * 5);
  const sx = cx - 220, sy = cy - 140;
  for (let i = 1; i <= steps; i++) {
    const k = i / steps;
    await page.mouse.move(
      sx + (cx - sx) * k + (Math.random() - 0.5) * 6,
      sy + (cy - sy) * k + (Math.random() - 0.5) * 6
    );
    await sleep(16 + Math.random() * 40);
  }
  await sleep(150 + Math.random() * 400);
  await page.mouse.click(cx, cy);
}

for (const kw of kws) {
  await page.goto(
    `https://www.xiaohongshu.com/search_result?keyword=${encodeURIComponent(kw)}&type=51`,
    { waitUntil: "domcontentloaded" }
  );
  await sleep(4500 + Math.random() * 1500);

  for (let n = 0; n < per; n++) {
    // 关掉可能残留的详情浮层
    await page.keyboard.press("Escape").catch(() => {});
    await sleep(400);

    const box = await page.evaluate((idx) => {
      const cards = [...document.querySelectorAll("section.note-item, div.note-item")];
      const c = cards[idx + 1] || cards[idx];      // +1：跳过置顶的那张
      if (!c) return null;
      c.scrollIntoView({ block: "center" });
      const r = c.getBoundingClientRect();
      if (r.width < 40) return null;
      return { cx: r.x + r.width / 2, cy: r.y + r.height * 0.45 };
    }, n);
    if (!box) {
      console.log(`  [${kw}] 第 ${n + 1} 张取不到坐标，跳过`);
      continue;
    }
    await humanClick(box.cx, box.cy);
    await sleep(3500 + Math.random() * 2000);

    const d = await page.evaluate(() => {
      const t = (s) => (s ? s.textContent.trim() : "");
      const imgs = [...document.querySelectorAll(".swiper-slide img, .note-slider img, #noteContainer img")]
        .map((i) => i.getAttribute("src") || "")
        .filter((s) => s.includes("xhscdn"));
      return {
        url: location.href,
        note_id: (location.pathname.split("/").pop() || ""),
        title: t(document.querySelector("#detail-title")),
        desc: t(document.querySelector("#detail-desc")),
        author: t(document.querySelector(".username")),
        when: t(document.querySelector(".bottom-container .date, .date")),
        imgs: [...new Set(imgs)],
      };
    });
    if (!d.title && !d.desc) {
      console.log(`  [${kw}] ${n + 1} 没打开`);
      continue;
    }
    rows.push({ kw, ...d });
    fs.appendFileSync(outPath, JSON.stringify({ kw, ...d }) + "\n", "utf8");
    console.log(`  [${kw}] ${rows.length}. ${d.title.slice(0, 20)} · 正文 ${d.desc.length} 字 · 图 ${d.imgs.length}`);
    await page.keyboard.press("Escape").catch(() => {});
    await sleep(700 + Math.random() * 900);
  }
}

fs.writeFileSync(outPath, rows.map((r) => JSON.stringify(r)).join("\n") + "\n", "utf8");
console.log(`\n写入 ${outPath}（${rows.length} 条）`);
await page.close();
browser.disconnect();
