// 小红书搜索探测（puppeteer-core 直连本机 Chrome 的 9222 调试端口）
//
// 为什么不用 DSH 的 cb 桥：它走 `\\.\pipe\dsh-bridge-*` 命名管道，
// 沙箱里打开管道会被 EPERM 拒绝（2026-12-04 实测）。直连 CDP 端口不需要管道。
//
// 用法：
//   node tools/xhs_probe.mjs "被骗"            # 搜关键词，打印前 20 条笔记
//   node tools/xhs_probe.mjs "被骗" --shot      # 顺便截图 tools/xhs_shot.png（看登录墙）
//
import fs from "node:fs";
import puppeteer from "puppeteer-core";

const kw = process.argv[2] || "被骗";
const wantShot = process.argv.includes("--shot");
const url = `https://www.xiaohongshu.com/search_result?keyword=${encodeURIComponent(kw)}&type=51`;

const browser = await puppeteer.connect({
  browserURL: "http://127.0.0.1:9222",
  defaultViewport: null,
});
const page = await browser.newPage();
await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
await new Promise((r) => setTimeout(r, 6000));

// 滚两屏，把懒加载的卡片带出来
for (let i = 0; i < 2; i++) {
  await page.evaluate(() => window.scrollBy(0, 1600));
  await new Promise((r) => setTimeout(r, 1500));
}

const data = await page.evaluate(() => {
  const out = [];
  const cards = document.querySelectorAll("section.note-item, div.note-item");
  for (const c of cards) {
    const a = c.querySelector("a[href*='/explore/'], a[href*='/search_result/']");
    const t = c.querySelector(".title, .note-title, span");
    const author = c.querySelector(".author, .name, .user-name");
    const like = c.querySelector(".like-wrapper .count, .count");
    out.push({
      href: a ? a.getAttribute("href") : "",
      title: (t ? t.textContent : "").trim().slice(0, 60),
      author: (author ? author.textContent : "").trim().slice(0, 20),
      like: (like ? like.textContent : "").trim(),
    });
  }
  return {
    title: document.title,
    url: location.href,
    n_cards: cards.length,
    has_login: /登录|扫码|login/i.test(document.body.innerText.slice(0, 400)),
    cards: out.slice(0, 20),
  };
});

console.log(JSON.stringify(data, null, 2));
if (wantShot) {
  await page.screenshot({ path: "xhs_shot.png" });
  console.log("截图 → tools/xhs_shot.png");
}
fs.writeFileSync("xhs_probe.json", JSON.stringify(data, null, 2), "utf8");
await page.close();
browser.disconnect();
