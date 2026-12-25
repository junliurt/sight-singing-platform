/* 设备特征（"设备指纹"）：不用登录、不用填名字，把同一台设备上的记录连起来。
 *
 * 读的都是浏览器本来就公开的信息：屏幕大小、显卡型号、CPU 核数、时区、语言、装了哪些字体、画布渲染的细微差异。
 * 读到以后：
 *   1. 填进页面上所有 <input name="fp">（上传表单里有），每次上传都带上；
 *   2. 每个浏览器每天 POST 一次到 /fp，让服务器知道"这个浏览器在这台设备上"。
 * 服务器只用"换浏览器也不变"的那几样（屏幕、显卡、核数、字体、时区……）算设备编号；
 * iPhone 同型号几乎一模一样，认不准，服务器不拿它合并（见 app.py 的 device_of）。
 * 任何一步出错都不影响页面。
 */
(function () {
  "use strict";

  function fnv(s) {                                   // 32 位 FNV-1a：把一长串字变成 8 位十六进制（只用来比较是不是一样）
    var x = 0x811c9dc5;
    for (var i = 0; i < s.length; i++) { x ^= s.charCodeAt(i); x = Math.imul(x, 0x01000193) >>> 0; }
    return ("0000000" + x.toString(16)).slice(-8);
  }

  function webgl() {                                  // 显卡：Chrome / Edge / 安卓微信里通常能读到具体型号
    try {
      var c = document.createElement("canvas");
      var g = c.getContext("webgl") || c.getContext("experimental-webgl");
      if (!g) return {};
      var e = g.getExtension("WEBGL_debug_renderer_info");
      return {
        vendor: String(e ? g.getParameter(e.UNMASKED_VENDOR_WEBGL) : g.getParameter(g.VENDOR)),
        renderer: String(e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : g.getParameter(g.RENDERER))
      };
    } catch (err) { return {}; }
  }

  function canvasHash() {                             // 同一段字和图形，不同设备 / 浏览器画出来的像素有细微差别
    try {
      var c = document.createElement("canvas");
      c.width = 240; c.height = 60;
      var x = c.getContext("2d");
      x.textBaseline = "top";
      x.font = "16px Arial";
      x.fillStyle = "#f60"; x.fillRect(100, 1, 62, 20);
      x.fillStyle = "#069"; x.fillText("视唱 sight-singing 1234 ♪", 2, 15);
      x.fillStyle = "rgba(102,204,0,0.7)"; x.fillText("视唱 sight-singing 1234 ♪", 4, 17);
      return fnv(c.toDataURL());
    } catch (err) { return ""; }
  }

  var FONTS = ["Microsoft YaHei", "SimSun", "SimHei", "KaiTi", "FangSong", "DengXian", "NSimSun", "Microsoft JhengHei",
               "STXingkai", "STCaiyun", "STKaiti", "STSong", "FZShuTi", "FZYaoti", "LiSu", "YouYuan",
               "PingFang SC", "Hiragino Sans GB", "Heiti SC", "Songti SC", "Kaiti SC",
               "Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei", "HarmonyOS Sans SC", "MiSans", "OPPOSans",
               "Arial", "Calibri", "Cambria", "Segoe UI", "Consolas", "Courier New", "Georgia", "Times New Roman",
               "Verdana", "Tahoma", "Impact", "Comic Sans MS", "Helvetica Neue", "Roboto", "Wingdings"];

  function fonts() {                                  // 量文字宽度：装了某个字体，用它写出来的宽度和备用字体不一样
    try {
      var base = ["monospace", "sans-serif", "serif"], w = {}, have = [];
      var s = document.createElement("span");
      s.style.cssText = "position:absolute;left:-9999px;top:0;font-size:72px;visibility:hidden;white-space:nowrap";
      s.textContent = "mmmmmmmmmlli视唱简谱";
      document.body.appendChild(s);
      base.forEach(function (b) { s.style.fontFamily = b; w[b] = s.offsetWidth + "x" + s.offsetHeight; });
      FONTS.forEach(function (f) {
        for (var i = 0; i < base.length; i++) {
          s.style.fontFamily = '"' + f + '",' + base[i];
          if (s.offsetWidth + "x" + s.offsetHeight !== w[base[i]]) { have.push(f); break; }
        }
      });
      document.body.removeChild(s);
      return have;
    } catch (err) { return []; }
  }

  function collect() {
    var tz = "";
    try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (err) {}
    return {
      ua: navigator.userAgent,
      sw: screen.width, sh: screen.height, cd: screen.colorDepth, dpr: window.devicePixelRatio || 1,
      tz: tz, tzo: new Date().getTimezoneOffset(),
      lang: navigator.language || "", langs: (navigator.languages || []).join(","),
      hc: navigator.hardwareConcurrency || 0, mem: navigator.deviceMemory || 0,
      plat: navigator.platform || "", touch: navigator.maxTouchPoints || 0,
      gl: webgl(), canvas: canvasHash(), fonts: fonts()
    };
  }

  function run() {
    var info, s;
    try { info = collect(); s = JSON.stringify(info); } catch (err) { return; }
    document.querySelectorAll('input[name="fp"]').forEach(function (i) { i.value = s; });
    var mark = fnv(s) + new Date().toDateString();
    try { if (localStorage.getItem("fp_sent") === mark) return; } catch (err) {}
    fetch("/fp", { method: "POST", headers: { "Content-Type": "application/json" }, body: s, credentials: "same-origin" })
      .then(function () { try { localStorage.setItem("fp_sent", mark); } catch (err) {} })
      .catch(function () {});
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run); else run();
})();
