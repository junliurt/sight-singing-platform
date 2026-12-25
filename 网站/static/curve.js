/*
 * 音高曲线（浏览器现场画，ECharts 的 SVG 画法：放大、高分屏都清楚，整首歌一条，不会在 7 秒的接缝处切字）。
 * 页面上要先有 window.CURVE（app.py 从 curve_data.py 拿的数据，格式见 curve_data.py）和 <div id="cv"></div>，并载入 echarts.min.js。
 * 左边唱名固定不动，右边整条曲线左右滑动；播放录音时 scoreview.js 调 CurveView.cursor(t) 让竖线跟着走。
 * 曲线上方一行谱子（10-28）：每个音的简谱数字放在这个音开始唱的地方，颜色和上面的谱子卡片一样，点一下和点条一样。
 * 10-30 起这一行由简谱组件画（jianpu.js 的 JianpuTimeRow，叠在曲线上面），和谱子卡片同一份画法；以前是这里用 ECharts 另画一份。
 * 曲线下面一排小柱子（10-27）：每小节整体唱高（往上）还是唱低（往下）了多少，和全曲的"1"比——条按全曲的"1"画，
 * 颜色却是扣掉附近整体偏移后判的，一整段唱高了光看颜色看不出来。
 * 打印（PDF，10-30：服务器用无界面浏览器打开 ?print=1 的页面存成 PDF）：页面上有 window.PRINT_MODE 时不能左右滑，
 * 按纸宽在小节线处分成几段，一段一段往下排（draw 画一段）。
 */
(function () {
  const C = window.CURVE, host = document.getElementById("cv");
  if (!C || !host || !window.echarts) return;
  const PRINT = !!window.PRINT_MODE;
  // 调突然变了（10-28）：C.slips = [[从第几小节, 到第几小节, 第几遍（0 不分）, 一句话], ...]，小节号和谱子之间多留一条画括线
  const SPANS = C.slips || [], SL = SPANS.length ? 26 : 0;
  const LY = C.lyrics ? 20 : 0;                                 // 谱子下面一行歌词（10-30 你要的）
  const PPS = 95, TOP = 88 + SL + LY, BOT = 12, RIGHT = 70;    // 每秒多少像素、上面留给小节号和一行谱子、右边留给最后一个小节号
  const PLOT_H = 342;                                          // 音高图多高（网页）
  const PR = {pps: 75, semi: 12, sh: 56, sgap: 24, scale: 0.7};   // 打印时：每秒 75 像素（一段约 11 秒）、每个半音 12 像素（一页放得下三段）、小柱子矮一点、谱子行的音小一点
  const AXIS_W = 50, HZ_W = 56;                                // 左边唱名、右边频率两栏多宽（site.css 的 .cv-axis、.cv-hz）
  const ROW = TOP - 18 - LY;                                   // 那一行谱子数字的底边（下面留给下划线、低音点和歌词）
  const ROW_SCALE = 0.8;                                       // 那一行的音比谱子卡片小一点（jianpu.js 的数字宽 14）
  const DEG = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11};
  const T = (s, v) => (window.T ? window.T(s, v) : s), EN = window.LANG === "en";   // 中英文（10-22）
  const OCT = EN ? {"-2": "double-low ", "-1": "low ", "0": "", "1": "high ", "2": "double-high "}
                 : {"-2": "倍低", "-1": "低", "0": "", "1": "高", "2": "倍高"};
  // 谱上的音（数据里是"低5""高1"）：英文页面上写 low 5 / high 1
  const hz = m => 440 * Math.pow(2, (m - 69) / 12);         // MIDI 音高 → 频率
  const noteName = s => !EN ? s : (s || "").replace(/^((?:倍低|倍高|低|高)*)/, p => p.replace(/倍低/g, "double-low ").replace(/倍高/g, "double-high ").replace(/低/g, "low ").replace(/高/g, "high "));
  // 每小节整体偏高 / 偏低：这一小节各个音实际偏差（n[7]）的中位数，从这一小节第一个音画到最后一个音结束（和 curve_data.bar_offsets 一样）
  const offs = [];
  C.bars.forEach(b => {
    const ns = C.notes.filter(n => n[3] === b[0] && n[4] === b[1]), v = ns.map(n => n[7]).filter(x => x !== null).sort((x, y) => x - y);
    if (!v.length) return;
    const k = v.length >> 1, med = v.length % 2 ? v[k] : (v[k - 1] + v[k]) / 2;
    offs.push([Math.min(...ns.map(n => n[0])), Math.max(...ns.map(n => n[1])), Math.round(med * 100) / 100, b[0], b[1]]);
  });
  const SR = 1.5, SH = offs.length ? (PRINT ? PR.sh : 96) : 0, SGAP = offs.length ? (PRINT ? PR.sgap : 34) : 0;   // 小柱子：±1.5 个半音、多高、离上面多远

  // 唱名线（蓝）和半音细线（灰）都按你唱的"1"的高度来画：全音的两条蓝线中间正好夹一条灰线，半音（3–4、7–高1）中间没有
  const sol = [], semis = [];
  if (C.key !== null && C.key !== undefined) {
    for (let o = -3; o <= 3; o++) for (let s = 0; s < 12; s++) {
      const m = C.key + s + 12 * o;
      if (m < C.ylo - 0.01 || m > C.yhi + 0.01) continue;
      const d = Object.keys(DEG).find(k => DEG[k] === s);
      if (d) sol.push({m, label: (OCT[o] !== undefined ? OCT[o] : "") + d}); else semis.push(m);
    }
  } else {                                                      // 没对照谱子（不知道"1"在哪）：标字母音名
    const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
    for (let m = Math.ceil(C.ylo); m <= Math.floor(C.yhi); m++) {
      const nm = NAMES[m % 12];
      if (nm.includes("#")) semis.push(m); else sol.push({m, label: nm + (Math.floor(m / 12) - 1)});
    }
  }

  const hline = (m, color, width, type) => ({yAxis: m, lineStyle: {color, width, type: type || "solid"}, label: {show: false}});
  // 条的颜色和谱子上音的颜色一个标准（jianpu.js）：准绿、偏了一点（0.55 起）黄、偏得多（1.10 起，11-04；原来 1.20）红、没测到空心。
  // 准不准由网站算好（C.grades，summary.note_grade，10-28 你定的：和"唱准"扣分一个标准；太短的音、测量可疑的小节不算，不标）
  (C.grades || []).forEach((g, i) => { if (C.notes[i]) C.notes[i].g = g; });
  const LOOK = {ok: {fill: "rgba(64, 192, 87, 0.45)"}, off: {fill: "#fab005", stroke: "#e8590c", lineWidth: 1},
                bad: {fill: "#e03131", stroke: "#a51111", lineWidth: 1.5}, miss: {fill: "rgba(255,255,255,.6)", stroke: "#adb5bd", lineWidth: 1.5, lineDash: [4, 3]}};
  // 调突然变了的音（n[9]）10-28 起不再一律标黄：扣的是唱稳，上面有括线；按偏差照样判
  const grade = n => n[6] === null ? "miss" : n.g ? (n.g === "off" || n.g === "bad" ? n.g : "ok")
                                    : Math.abs(n[6]) >= 1.1 ? "bad" : Math.abs(n[6]) >= 0.55 ? "off" : "ok";
  const look = n => LOOK[grade(n)];
  const JC = window.JianpuColors || {OK: "#1f2433", OFF: "#f59f00", BAD: "#e03131", MISS: "#adb5bd"};   // 那一行谱子数字的颜色（和谱子卡片一样）
  const INK = {ok: JC.OK, off: JC.OFF, bad: JC.BAD, miss: JC.MISS};
  // 那一行谱子的节奏（10-28）：C.score = {小节号: [[唱名或"0", 高低, 升降, 拍数], ...]}（app.curve_view 从这次的谱子加进来）。
  // 谱上每个音（含休止）在这一小节里从第几拍开始；唱的音用曲线上实际开始的时间做锚点，休止、拖长的拍按锚点插值
  // （只有一个锚点时按全曲每拍几秒）
  const labOf = x => "低".repeat(Math.max(0, -x[1])) + "高".repeat(Math.max(0, x[1])) + x[2] + x[0];
  const rowItems = [];
  if (C.score) {
    const order = C.bars.slice().sort((a, b) => a[2] - b[2]);
    const gaps = order.slice(1).map((b, i) => b[2] - order[i][2]).filter(g => g > 0).sort((x, y) => x - y);
    const spbAll = (gaps.length ? gaps[gaps.length >> 1] : 2) / (window.JianpuMeter ? window.JianpuMeter.barBeats(C.bpb) : C.bpb || 4);
    order.forEach(b => {
      const sn = C.score[b[0]];
      if (!sn) return;
      const cn = C.notes.map((n, i) => [n, i]).filter(e => e[0][3] === b[0] && e[0][4] === b[1]).sort((x, y) => x[0][0] - y[0][0]);
      const its = [], verses = (C.lyrics || {})[b[0]] || [];
      const verse = verses[b[1] - 1] && verses[b[1] - 1].some(c => c) ? verses[b[1] - 1] : (verses[0] || []);   // 第 2 遍有第二段词就用第二段
      let cb = 0, k = 0;
      sn.forEach((x, j) => {
        const it = {x, cb, ni: -1, bar: b[0] + "-" + b[1], word: verse[j] && verse[j] !== "-" && verse[j] !== "－" ? verse[j] : ""};
        if (x[0] !== "0" && k < cn.length && cn[k][0][5] === labOf(x)) { it.ni = cn[k][1]; k++; }
        its.push(it); cb += x[3];
      });
      const an = its.filter(it => it.ni >= 0).map(it => [it.cb, C.notes[it.ni][0]]);
      if (!an.length) an.push([0, b[2]]);
      const L = an.length - 1, spb = L ? Math.max(0.15, (an[L][1] - an[0][1]) / Math.max(0.25, an[L][0] - an[0][0])) : spbAll;
      const at = q => {                                        // 小节里第 q 拍 → 秒
        if (q <= an[0][0]) return an[0][1] - (an[0][0] - q) * spb;
        for (let j = 1; j <= L; j++) if (q <= an[j][0]) return an[j - 1][1] + (q - an[j - 1][0]) / (an[j][0] - an[j - 1][0]) * (an[j][1] - an[j - 1][1]);
        return an[L][1] + (q - an[L][0]) * spb;
      };
      its.forEach(it => rowItems.push(Object.assign(it, {t: it.ni >= 0 ? C.notes[it.ni][0] : at(it.cb), at})));
    });
  }
  const dashes = beats => {                                    // 拖长的拍画几条延长线（和 jianpu.js 的 info 一样：附点的不画）
    const b = Math.round(beats * 1000) / 1000, base = [0.375, 0.75, 1.5].includes(b) ? b * 2 / 3 : b;
    return base >= 2 - 1e-6 ? Math.round(base) - 1 : 0;
  };
  const slipSay = (kind, v) => {                           // kind：1 和前面几小节比，2 和前后几小节比（和 scoreview.js 一样的话）
    const x = {x: Math.abs(v).toFixed(2)};
    return kind === 2 ? T(v > 0 ? "比前后几小节高了 {x} 个半音（这一段调突然变了）" : "比前后几小节低了 {x} 个半音（这一段调突然变了）", x)
                      : T(v > 0 ? "比前面几小节高了 {x} 个半音（调突然升了）" : "比前面几小节低了 {x} 个半音（调突然掉了）", x);
  };
  // 1、2：画虚线框；3：前面唱偏了、这里掉回来（这里是准的），不标（和 curve_data.SLIP 一样）；每一处上面都有括线（spanItems）
  // 和旁边几小节比偏了多少：10-28 起存在 n[10]（"扣掉偏移后" n[6] 不再按旁边的调重判，是和这一段自己比）；以前的没有，就是 n[6]
  const sdev = n => n[10] != null ? n[10] : n[6];
  const slipped = n => (n[9] === 1 || n[9] === 2) && sdev(n) !== null && n[7] !== null;
  // 旁边没变调的地方同一个唱名唱了多少 Hz（前后两小节以内，最近的那个）：和报告里"调突然变了"那一句对得上
  const sameNear = i => {
    const n = C.notes[i]; let best = null;
    C.notes.forEach((o, j) => {
      if (j !== i && !o[9] && o[5] === n[5] && o[4] === n[4] && Math.abs(o[3] - n[3]) <= 2 && o[8] != null && (!best || Math.abs(j - i) < Math.abs(best[0] - i))) best = [j, o];
    });
    return best && best[1];
  };
  // 调突然变了：一处画一条括线，从第一个小节的小节线到最后一个小节的下一条小节线（和 curve_data.slip_times 一样）
  const spanT = s => {
    const at = n => { const e = C.bars.find(b => b[0] === n && (!s[2] || b[1] === s[2])); return e ? e[2] : null; };
    const t1 = at(s[0]); let t2 = at(s[1] + 1);
    if (t1 === null) return null;
    if (t2 === null || t2 <= t1) { const ends = C.notes.filter(n => n[3] === s[1] && (!s[2] || n[4] === s[2])).map(n => n[1]); t2 = ends.length ? Math.max(...ends) : t1 + 2; }
    return [t1, t2];
  };
  const spanItems = SPANS.map((s, i) => { const t = spanT(s); return t ? [t[0], t[1], i] : null; }).filter(Boolean);
  const verdict = n => n[6] === null ? T("没测到") : n.g === "short" ? T("太短（不到 0.15 秒），听不出高低，不算")
    : n.g === "glitch" ? T("这一小节测得不可靠，不算") : grade(n) === "ok" ? T("唱准了 ✓")
    : T(n[6] > 0 ? "唱高了 {x} 个半音" : "唱低了 {x} 个半音", {x: Math.abs(n[6]).toFixed(2)});
  // 偏得多（红色，1.1 个半音以上）时说像唱成了哪个音（和谱子上点音、AI 评语一样，summary._rel_name）：按最近的半音，在音阶上的照唱名说；
  // 不在音阶上的写谱上的符号（11-04 你定的）：唱高了说"升"下面那个音、唱低了说"降"上面那个音，例如 ♯1、♭5、低♭7
  const STEP = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11};
  const relOf = lab => {                                   // "低5""高1""低低5""倍低5""升4" → 相对"1"的半音数
    const d = (lab || "").slice(-1), c = k => (lab.match(new RegExp(k, "g")) || []).length;
    if (STEP[d] === undefined) return null;
    return STEP[d] + 12 * (c("高") - c("低") + c("倍高") - c("倍低")) + (/[升#]/.test(lab) ? 1 : /[降b]/.test(lab) ? -1 : 0);
  };
  const NAME_AT = {0: "1", 2: "2", 4: "3", 5: "4", 7: "5", 9: "6", 11: "7"};
  const likeName = (rel, up) => {
    const lo = Math.floor(rel), hi = Math.ceil(rel), at = x => NAME_AT[((x % 12) + 12) % 12];
    const r = rel - lo < hi - rel ? lo : hi - rel < rel - lo ? hi : at(lo) ? lo : hi;   // 正好在中间：取音阶上的，都在就取低的
    const o = Math.floor(r / 12), k = r - 12 * o;
    const pre = ({"-2": "倍低", "-1": "低", "0": "", "1": "高", "2": "倍高"})[o] ?? (o < 0 ? "低".repeat(-o) : "高".repeat(o));
    return pre + (NAME_AT[k] || (up ? "♯" + NAME_AT[k - 1] : "♭" + NAME_AT[k + 1]));
  };
  const like = n => {
    const r = relOf(n[5]);
    if (grade(n) !== "bad" || r === null) return "";
    return Math.round(r + n[6]) === r ? "" : T("（像唱成了 {x}）", {x: noteName(likeName(r + n[6], n[6] > 0))});
  };
  const tip = p => {                                         // 点条、点小柱子弹出的说明
    if (p.seriesName === "offs") {                           // 小柱子：这一小节整体偏了多少
      const o = offs[p.data[3]], x = {x: Math.abs(o[2]).toFixed(2)};
      return T("第{n}小节", {n: o[3]}) + (o[4] === 2 ? T("（第2遍）") : "") + "<br><b>" +
        (Math.abs(o[2]) < 0.005 ? T("整体不偏") : T(o[2] > 0 ? "整体偏高 {x} 个半音" : "整体偏低 {x} 个半音", x)) + "</b><br>" +
        T("这一小节每个音实际唱的偏差取中间那个，和全曲的“1”比");
    }
    const n = C.notes[p.data[3]];
    // 和谱子上点音的说法一样（scoreview.js）：音准按"扣掉附近（这一小节和前后各一小节）的整体偏移"算（10-26）；整体偏移另外说，不然黑线明明在红条下面却说"唱高了"
    let s = T("第{n}小节", {n: n[3]}) + (n[4] === 2 ? T("（第2遍）") : "") + T("，谱上：") + noteName(n[5]) + "<br><b>" +
      verdict(n) + like(n) + (slipped(n) ? "<br>" + slipSay(n[9], sdev(n)) : "") + "</b>";   // 先说这个音和这一段比准不准，再说整段怎么偏的
    if (slipped(n)) {   // 调突然变了（10-27）：条按全曲的"1"画，这个音可能正好压在条上；要和旁边几小节比，给出点得到的频率
      const o = sameNear(p.data[3]), sung = n[8] != null ? n[8] : hz(n[2] + n[7]);
      if (o) s += "<br>" + T("第{n}小节的 {x} 唱了 {a} Hz，这里唱了 {b} Hz", {n: o[3], x: noteName(o[5]), a: Math.round(o[8]), b: Math.round(sung)});
      s += "<br>" + T(n[9] === 2 ? "照前后的调该唱约 {g} Hz（虚线框），按全曲的“1”是 {a} Hz" : "照前面的调该唱约 {g} Hz（虚线框），按全曲的“1”是 {a} Hz",
                      {g: Math.round(hz(n[2] + n[7] - sdev(n))), a: Math.round(hz(n[2]))});
      return s;
    }
    if (n[9] === 3) s += "<br>" + T("前面几小节的调唱偏了，到这里一下子回来了");   // 这个音是准的；怎么变的看上面的括线
    // 频率（10-26 你要的）：该唱的按你唱的"1"算；实唱的用 curve.json 里存的，以前的没存就按偏差换算。
    // 后面写实唱比应唱高低几个半音（n[7]，和全曲的"1"比），再写这一小节整体偏多少（和下面的小柱子同一个数）
    const sung = n[8] != null ? n[8] : n[7] !== null ? hz(n[2] + n[7]) : null;
    s += "<br>" + (sung !== null ? T("应唱 {a} Hz，实唱 {b} Hz", {a: Math.round(hz(n[2])), b: Math.round(sung)}) : T("应唱 {a} Hz", {a: Math.round(hz(n[2]))}));
    if (sung !== null && n[7] !== null) s += Math.abs(n[7]) < 0.005 ? T("（不高不低）") : T(n[7] > 0 ? "（高 {x} 个半音）" : "（低 {x} 个半音）", {x: Math.abs(n[7]).toFixed(2)});
    const bo = offs.find(o => o[3] === n[3] && o[4] === n[4]);
    if (bo && Math.abs(bo[2]) >= 0.3) s += "<br>" + T(bo[2] > 0 ? "这一小节整体偏高 {x} 个半音（下面的小柱子）" : "这一小节整体偏低 {x} 个半音（下面的小柱子）", {x: Math.abs(bo[2]).toFixed(2)});
    return s;
  };

  // 画 a0–a1 秒这一段（网页上是整首；打印时每段一张）。返回后面播放、点击要用的东西
  function draw(box, a0, a1, opt) {
    const pps = opt.print ? PR.pps : PPS, rs = opt.print ? PR.scale : ROW_SCALE, half = 14 / 2 * rs;
    const plotH = opt.print ? Math.round(Math.min(240, Math.max(140, (C.yhi - C.ylo) * PR.semi))) : PLOT_H;
    const H0 = TOP + plotH + BOT, W = Math.round((a1 - a0) * pps) + RIGHT;
    const semi = plotH / (C.yhi - C.ylo), yPx = m => TOP + (C.yhi - m) * semi;
    const S0 = H0 + SGAP, H = S0 + SH, sPx = v => S0 + (SR - v) / (2 * SR) * SH;
    const inR = t => t >= a0 - 1e-6 && t < a1 - 1e-6, ov = (s, e) => e > a0 && s < a1;
    // 右边的频率刻度（10-27 你要的）：整数 Hz（200 以下每 25、600 以下每 50、再往上每 100），按真实高度摆，越往上越密；两个之间不到 18 像素就跳过
    const hzTicks = [];
    for (let f = 50, last = null; f <= 2000; f += f < 200 ? 25 : f < 600 ? 50 : 100) {
      const m = 69 + 12 * Math.log2(f / 440);
      if (m < C.ylo || m > C.yhi || (last !== null && (m - last) * semi < 18)) continue;
      hzTicks.push([f, m]); last = m;
    }
    box.innerHTML = '<div class="cv-axis"></div><div class="cv-scroll"><div class="cv-inner" style="width:' + W + 'px;height:' + H + 'px">' +
      '<div class="cv-chart" style="width:' + W + 'px;height:' + H + 'px"></div><div class="cv-row"></div><i class="cv-line"></i><i class="cv-hl"></i></div></div><div class="cv-hz"></div>' +
      (SH ? '<div class="cv-st" style="top:' + (S0 - 24) + 'px">' + T("每小节整体偏高（↑）或偏低（↓），和全曲的“1”比") + "</div>" : "");
    const axis = box.querySelector(".cv-axis"), scroll = box.querySelector(".cv-scroll"),
          line = box.querySelector(".cv-line"), hl = box.querySelector(".cv-hl"), hzBox = box.querySelector(".cv-hz");
    line.dataset.tag = T("示范");                               // 放示范时竖线顶上的字（10-30）
    axis.style.height = hzBox.style.height = H + "px";
    hzBox.innerHTML = '<b style="top:' + (TOP - 22) + 'px">Hz</b>' + hzTicks.map(h => '<span style="top:' + yPx(h[1]).toFixed(1) + 'px">' + h[0] + "</span>").join("");
    axis.innerHTML = (C.notes.length ? '<span class="cv-sv" style="top:' + (ROW - 8) + 'px">' + T("谱") + "</span>" : "") +
      sol.map(s => '<span style="top:' + yPx(s.m).toFixed(1) + 'px">' + s.label + "</span>").join("") +
      (SH ? [1, 0, -1].map(v => '<span class="cv-sv" style="top:' + sPx(v).toFixed(1) + 'px">' + (v > 0 ? "+1" : v < 0 ? "−1" : "0") + "</span>").join("") : "");

    const bars = C.bars.filter(b => inR(b[2]));
    const noteData = C.notes.map((n, i) => [n[0], n[1], n[2], i]).filter(e => ov(e[0], e[1]));
    const chart = echarts.init(box.querySelector(".cv-chart"), null, {renderer: "svg", width: W, height: H});
    const g1 = SH ? 1 : 0;                                       // 小柱子那一格（没有音时不画，还用第 0 格）
    chart.setOption({
      animation: false,
      grid: [{left: 0, right: RIGHT, top: TOP, height: plotH}, {left: 0, right: RIGHT, top: S0, height: Math.max(1, SH)}],
      xAxis: [{type: "value", min: a0, max: a1, show: false}, {gridIndex: 1, type: "value", min: a0, max: a1, show: false}],
      yAxis: [{type: "value", min: C.ylo, max: C.yhi, show: false}, {gridIndex: 1, type: "value", min: -SR, max: SR, show: false}],
      tooltip: opt.print ? {show: false} : {trigger: "item", appendToBody: true, extraCssText: "white-space:normal;max-width:280px;line-height:1.55",
                                            backgroundColor: "#fff", borderColor: "#ced4da", textStyle: {color: "#212529", fontSize: 14}, formatter: tip},
      series: [
        {type: "line", data: [], silent: true, z: 1,                       // 背景线：半音、唱名、小节（小节号另外画，在最上面）
         markLine: {silent: true, symbol: "none", animation: false,
           data: semis.map(m => hline(m, "#e9e4d6", 1)).concat(sol.map(s => hline(s.m, "#a5b4fc", 1.5)),
                 bars.map(b => ({xAxis: b[2], lineStyle: {color: "#9a9384", width: 1.5, type: "solid"}, label: {show: false}})))}},
        {type: "custom", z: 2, data: noteData,                             // 谱上该唱的音：圆头条，颜色表示唱得准不准
         encode: {x: [0, 1], y: 2, tooltip: [3]},
         renderItem: (params, api) => {
           const n = C.notes[api.value(3)], s = api.coord([api.value(0), api.value(2)]), e = api.coord([api.value(1), api.value(2)]);
           const h = Math.max(6, semi * 0.5), w = Math.max(4, e[0] - s[0]);
           const bar = {type: "rect", shape: {x: s[0], y: s[1] - h / 2, width: w, height: h, r: h / 2}, style: look(n)};
           if (!slipped(n)) return bar;
           const g = api.coord([api.value(0), n[2] + n[7] - sdev(n)]);   // 调突然变了：照旁边几小节的调该唱到的高度，橙色虚线框
           return {type: "group", children: [bar, {type: "rect", shape: {x: s[0], y: g[1] - h / 2, width: w, height: h, r: h / 2},
                   style: {fill: "rgba(255,255,255,0)", stroke: "#e8590c", lineWidth: 1.5, lineDash: [4, 3]}}]};
         }},
        {type: "line", z: 3, silent: true, symbol: "none", connectNulls: false,    // 你唱的音高：黑线
         data: C.t.map((t, i) => [t, C.m[i] === null ? "-" : C.m[i]]).filter(p => p[0] >= a0 - 0.2 && p[0] <= a1 + 0.2),
         lineStyle: {color: "#1f2328", width: 2.4, cap: "round", join: "round"}},
        {type: "custom", z: 5, silent: true, clip: false, data: bars.map(b => [b[2], b[0], b[1]]),   // 小节号、谱子那一行里的小节线
         renderItem: (params, api) => { const x = api.coord([api.value(0), C.yhi])[0];
           return {type: "group", children: [
             {type: "line", shape: {x1: x, y1: 38 + SL, x2: x, y2: TOP}, style: {stroke: "#9a9384", lineWidth: 1.5}},
             {type: "text", style: {text: T("第{n}小节", {n: api.value(1)}) + (api.value(2) === 2 ? "  " + T("第2遍") : ""), x: x + 4, y: 4,
                                    fill: "#5c564a", font: "600 14px sans-serif", verticalAlign: "top"}}]}; }},
        {type: "custom", z: 6, silent: true, clip: false,                  // 调突然变了：括线 + 一句话（跨两段时，后一段只画括线）
         data: spanItems.filter(s => ov(s[0], s[1])).map(s => [Math.max(s[0], a0), Math.min(s[1], a1), s[2], s[0] >= a0 - 1e-6 ? 1 : 0]),
         renderItem: (params, api) => { const x1 = api.coord([api.value(0), C.yhi])[0] + 4, x2 = api.coord([api.value(1), C.yhi])[0] - 4;
           return {type: "group", children: [
             {type: "polyline", shape: {points: [[x1, 52], [x1, 44], [x2, 44], [x2, 52]]}, style: {stroke: "#e8590c", lineWidth: 1.8, fill: null}},
             {type: "text", style: {text: api.value(3) ? SPANS[api.value(2)][3] : "", x: x1 + 2, y: 24, fill: "#d9480f", font: "600 13px sans-serif", verticalAlign: "top"}}]}; }},
        {type: "line", data: [], silent: true, xAxisIndex: g1, yAxisIndex: g1,   // 小柱子的背景：0 线、±0.5（虚线）、±1，小节线
         markLine: {silent: true, symbol: "none", animation: false, label: {show: false},
           data: SH ? [hline(0, "#9a9384", 1.2)].concat([0.5, -0.5, 1, -1].map(v => hline(v, "#e9e4d6", 1, Math.abs(v) === 0.5 ? "dashed" : "solid")),
                       bars.map(b => ({xAxis: b[2], lineStyle: {color: "#e3dccb", width: 1, type: "solid"}, label: {show: false}}))) : []}},
        {type: "custom", name: "offs", z: 2, xAxisIndex: g1, yAxisIndex: g1, data: offs.map((o, i) => [o[0], o[1], o[2], i]).filter(e => ov(e[0], e[1])),
         encode: {x: [0, 1], y: 2, tooltip: [3]},
         renderItem: (params, api) => {
           const o = offs[api.value(3)], v = Math.max(-SR, Math.min(SR, o[2])), a = api.coord([o[0], 0]), b = api.coord([o[1], v]);
           // 偏高橙色、偏低蓝色，不到 0.3 个半音的很淡（10-28：原来都是灰色，和下面灰色的滚动条分不清）
           const up = o[2] > 0, big = Math.abs(o[2]) >= 0.3;
           const kids = [{type: "rect", shape: {x: a[0], y: Math.min(a[1], b[1]), width: Math.max(3, b[0] - a[0]), height: Math.max(2, Math.abs(b[1] - a[1]))},
                          style: {fill: up ? (big ? "rgba(240, 140, 0, 0.6)" : "rgba(240, 140, 0, 0.25)") : (big ? "rgba(76, 110, 245, 0.55)" : "rgba(76, 110, 245, 0.22)")}}];
           // 数字写在柱子外头；柱子长到边上（超过量程的八成）就写在柱子里面，超出量程的加箭头（10-30：原唱第 25 小节 +3.65，数字压在标题上）
           const edge = Math.abs(o[2]) > SR * 0.8, txt = (up ? "+" : "−") + Math.abs(o[2]).toFixed(2) + (Math.abs(o[2]) > SR ? (up ? "↑" : "↓") : "");
           if (big)
             kids.push({type: "text", style: {text: txt, x: (a[0] + b[0]) / 2, y: edge ? (up ? b[1] + 3 : b[1] - 3) : (up ? b[1] - 2 : b[1] + 2),
                        align: "center", verticalAlign: (up !== edge) ? "bottom" : "top", fill: edge ? (up ? "#8a2c00" : "#1c2f8a") : (up ? "#d9480f" : "#364fc7"),
                        font: "600 12px sans-serif"}});
           return {type: "group", children: kids};
         }},
      ],
    });
    const px = t => chart.convertToPixel({gridIndex: 0}, [t, C.ylo])[0];

    // 那一行谱子：简谱组件（jianpu.js 的 JianpuTimeRow）叠在曲线上面，每个音摆在开始唱的地方；点唱的音和点条一样
    const onPick = opt.onPick || null;
    if (window.Vue && window.JianpuTimeRow && rowItems.length) {
      const groups = [];
      rowItems.filter(it => inR(it.t)).forEach((it, j) => {
        const n = it.ni >= 0 ? C.notes[it.ni] : null;
        const item = {key: j, first: it.bar.startsWith("1-"), n: {d: it.x[0], oct: it.x[1], acc: it.x[2], beats: it.x[3]}, cx: px(it.t) + 3 + half, ni: it.ni, word: it.word,
                      color: n ? INK[grade(n)] : it.x[0] === "0" ? JC.OK : JC.MISS,
                      dashX: Array.from({length: dashes(it.x[3])}, (_, k) => px(it.at(it.cb + k + 1)) + 3 + half)};
        if (!groups.length || groups[groups.length - 1].bar !== it.bar) groups.push({bar: it.bar, items: []});
        groups[groups.length - 1].items.push(item);
      });
      Vue.createApp({render: () => Vue.h(window.JianpuTimeRow, {bars: groups.map(g => g.items), meter: C.bpb || 4, width: W, height: TOP, top: ROW,
                                                                scale: rs, lyricDy: 21, onPick: ni => onPick && onPick(ni)})})
         .mount(box.querySelector(".cv-row"));
    }
    return {chart, scroll, line, hl, W, semi, px, noteData};
  }

  if (PRINT) {
    // 打印：按纸宽在小节线处分段，每段都有自己的唱名、频率、谱子那一行；分段时尽量多放几个小节
    const avail = Math.max(320, host.clientWidth - AXIS_W - HZ_W), segDur = Math.max(4, (avail - RIGHT) / PR.pps);
    const ends = C.bars.map(b => b[2]).filter(t => t > C.a0 + 0.05 && t < C.a1 - 0.05).sort((x, y) => x - y).concat([C.a1]);
    const segs = [];
    for (let s = C.a0; s < C.a1 - 0.05;) {
      let e = null;
      for (const t of ends) { if (t <= s + 0.05) continue; if (t - s <= segDur) e = t; else break; }
      if (e === null) e = Math.min(C.a1, s + segDur);      // 一个小节比纸还宽：硬切
      segs.push([s, e]); s = e;
    }
    host.classList.add("cv-print");
    host.innerHTML = "";
    segs.forEach(([a, b]) => { const d = document.createElement("div"); d.className = "cv cv-seg"; host.appendChild(d); draw(d, a, b, {print: true}); });
    return;
  }

  let v = null;
  // 点那一行谱子里唱的音：弹出和点条一样的说明，谱子卡片上也选中同一个音
  const pickNote = ni => {
    const k = v.noteData.findIndex(e => e[3] === ni);
    if (k >= 0) v.chart.dispatchAction({type: "showTip", seriesIndex: 1, dataIndex: k});
    scorePick(ni);
  };
  // 第几个音按这一小节（这一遍）里的先后数，和谱子一样（10-30，scoreview.js 的 ScorePick）
  const scorePick = ni => {
    if (!window.ScorePick) return;
    const n = C.notes[ni], same = C.notes.filter(x => x[3] === n[3] && x[4] === n[4]).sort((a, b) => a[0] - b[0]);
    window.ScorePick(n[3], same.indexOf(n));
  };
  v = draw(host, C.a0, C.a1, {onPick: pickNote});
  const {chart, scroll, line, hl, W, semi, px} = v;

  // 小节尺（10-30 你说：滚动条和下面的小柱子长得像，容易混）：不用浏览器的滚动条，下面画一条尺子——整首的小节号，
  // 深色方框框出现在看得到的那几小节；拖方框、点小节号都能挪过去。曲线本身照样能用手指 / 触摸板左右滑
  if (scroll.scrollWidth > scroll.clientWidth + 4) {
    const nav = document.createElement("div");
    nav.className = "cv-nav";
    nav.innerHTML = '<div class="cv-nav-h"></div><div class="cv-nav-t"><div class="cv-nav-in"><div class="cv-win"></div></div></div>';
    host.after(nav);
    // 刻度、号码、方框都画在 .cv-nav-in 里（两头各留 10 像素，第一个、最后一个号码不被边框压住）
    const track = nav.querySelector(".cv-nav-in"), win = nav.querySelector(".cv-win"), head = nav.querySelector(".cv-nav-h");
    const marks = C.bars.slice().sort((a, b) => a[2] - b[2]).map(b => [b[0], px(b[2])]);
    const draw2 = () => {                                  // 刻度和小节号：号码之间至少隔 26 像素，挤了就隔几个标一个
      const tw = track.clientWidth, k = [1, 2, 4, 5, 10, 20].find(k => marks.length < 2 || tw * k / marks.length >= 26) || 20;
      track.querySelectorAll("i, span").forEach(x => x.remove());
      track.insertAdjacentHTML("afterbegin", marks.map((m, i) => {
        const x = (m[1] / W * 100).toFixed(2);
        return '<i style="left:' + x + '%"></i>' + (i % k ? "" : '<span style="left:' + x + '%">' + m[0] + "</span>");
      }).join(""));
    };
    const sync = () => {                                   // 方框跟着曲线走；上面一行写看到第几到第几小节
      const sw = scroll.scrollWidth, a = scroll.scrollLeft, b = a + scroll.clientWidth;
      win.style.left = (a / sw * 100) + "%";
      win.style.width = (scroll.clientWidth / sw * 100) + "%";
      const vis = marks.filter(m => m[1] >= a - 2 && m[1] < b - 20);
      const a1 = vis.length && vis[0][0], b1 = vis.length && vis[vis.length - 1][0];
      head.textContent = (vis.length ? (a1 === b1 ? T("现在看的是第 {a} 小节", {a: a1}) : T("现在看的是第 {a}–{b} 小节", {a: a1, b: b1})) + " · " : "")
        + T("拖动方框或点小节号，看整首");
    };
    let grab = null;                                       // 拖方框：按下的地方离方框左边多远
    const goto = x => { scroll.scrollLeft = x / track.clientWidth * scroll.scrollWidth; };
    const outer = nav.querySelector(".cv-nav-t");
    outer.addEventListener("pointerdown", ev => {
      const r = track.getBoundingClientRect(), x = ev.clientX - r.left, wl = win.offsetLeft;
      grab = ev.target === win ? x - wl : win.offsetWidth / 2;   // 点在方框外：方框中间挪到点的地方
      goto(x - grab);
      outer.setPointerCapture(ev.pointerId);
      ev.preventDefault();
    });
    outer.addEventListener("pointermove", ev => { if (grab !== null) goto(ev.clientX - track.getBoundingClientRect().left - grab); });
    outer.addEventListener("pointerup", () => { grab = null; });
    outer.addEventListener("pointercancel", () => { grab = null; });
    scroll.addEventListener("scroll", sync, {passive: true});
    window.addEventListener("resize", () => { draw2(); sync(); });
    draw2();
    sync();
  }

  // 播放时的竖线：走到看不见的地方，就把整条滑过去（竖线停在左边三分之一处）。
  // 只在竖线真的在走、而且 4 秒内没自己拖过时才滑（10-28：暂停时播放器每一帧还报同一个时间，暂停在第 17 小节，
  // 往左拖到第 15 小节竖线出了右边，就被拉回来，前面的小节看不到）
  let lastT = null, userAt = 0, mine = null;
  scroll.addEventListener("scroll", () => {
    if (mine !== null && Math.abs(scroll.scrollLeft - mine) < 2) { mine = null; return; }   // 这里自己滑的，不算
    userAt = Date.now();
  }, {passive: true});
  const noteAt = t => C.notes.find(n => Math.abs(n[0] - t) < 0.05);   // 录音里从第 t 秒开始的那个音
  const keep = (x, moved) => {                                 // 竖线走到看不见的地方就滑过去（4 秒内自己拖过不滑）
    if (moved && Date.now() - userAt > 4000 && (x < scroll.scrollLeft || x > scroll.scrollLeft + scroll.clientWidth - 20)) {
      scroll.scrollLeft = x - scroll.clientWidth / 3;
      mine = scroll.scrollLeft;
    }
  };
  const ring = n => {                                          // 正在唱的那个音的圆头条外面一圈绿边
    if (!n) { hl.style.display = "none"; return; }
    const a = chart.convertToPixel({gridIndex: 0}, [n[0], n[2]]), b = chart.convertToPixel({gridIndex: 0}, [n[1], n[2]]), h = Math.max(6, semi * 0.5) + 10;
    Object.assign(hl.style, {left: (a[0] - 5) + "px", top: (a[1] - h / 2) + "px", width: Math.max(14, b[0] - a[0] + 10) + "px", height: h + "px", display: "block"});
  };
  window.CurveView = {
    cursor(t) {                                                // 放"听我唱"：竖线跟着录音连续走
      const moved = t !== lastT;
      lastT = t;
      line.classList.remove("demo", "faint");
      hl.style.display = "none";
      if (t === null || t < C.a0 || t > C.a1) { line.style.display = "none"; return; }
      const x = px(t);
      line.style.left = x + "px"; line.style.display = "block";
      keep(x, moved);
    },
    // 放示范（10-30 你同意的设计，scoreview.js 调）：tRec = 我唱这个音从第几秒开始，frac = 示范在这个音里走到几成；
    // 我没唱到、没测到（tRec 是 null）就停在那个小节开头、变淡；wait = 示范在前奏 / 间奏里，等在下一个要唱的音前面（也变淡）
    demo(tRec, frac, bar, pass, wait) {
      const n = tRec === null ? null : noteAt(tRec);
      let t = n ? n[0] + frac * (n[1] - n[0]) : tRec;
      if (t === null) {
        const b = C.bars.find(b => b[0] === bar && b[1] === pass) || C.bars.find(b => b[0] === bar);
        t = b ? b[2] : null;
      }
      const moved = t !== lastT;
      lastT = t;
      if (t === null) { line.style.display = "none"; hl.style.display = "none"; return; }
      const x = px(t);
      line.style.left = x + "px"; line.style.display = "block";
      line.classList.add("demo");
      line.classList.toggle("faint", !n || !!wait);
      ring(wait ? null : n);
      keep(x, moved);
    },
    focus(tRec) {                                              // 点谱上的音：曲线滚到我唱这个音的地方，这个音闪一下
      const n = noteAt(tRec);
      if (!n) return;
      scroll.scrollLeft = px(n[0]) - scroll.clientWidth / 3;
      mine = scroll.scrollLeft;
      ring(n);
      hl.classList.remove("flash"); void hl.offsetWidth; hl.classList.add("flash");
      clearTimeout(this.ft);
      this.ft = setTimeout(() => { hl.classList.remove("flash"); if (!line.classList.contains("demo") || line.style.display === "none") hl.style.display = "none"; }, 1800);
    },
  };
  // 点曲线上的圆头条：谱子上选中同一个音（10-30，scoreview.js 的 ScorePick）
  chart.on("click", p => {
    if (p.seriesIndex !== 1 || !p.data) return;
    scorePick(p.data[3]);
  });
})();
