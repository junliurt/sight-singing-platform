/*
 * 简谱组件（Vue 3）：用 SVG 画简谱，结果页和谱子编辑器共用。
 *   <jianpu-score :score="score" :marks="marks" mode="view|edit" :selected="{bi, ni}" :playing="{bi, ni}" @pick="...">
 * score  = {meta: {title, key, beats_per_bar, tempo}, bars: [{notes: [{d, oct, acc, beats}], rs, re}]}
 * marks  = {"小节号-第几个有音高的音": [{pass_, exp, hz, dev, idev}]}（查看模式：按唱得准不准上色）
 * 画法：一拍里的短音下划线连起来（八分一条、十六分两条；6/8、9/8、12/8 是三个八分音符一组，12-15），高音点在上、低音点在下，附点、延长线、反复记号照写；
 *       按容器宽度自动换行，每行两端对齐。
 */
(function () {
  const FONT = 21, DIGIT_W = 14, GAP_IN = 3, GAP_GROUP = 11, BAR_PAD = 10, LINE_H = 101, TOP = 55;
  // 谱上的中文字（10-19 放大约 1.5 倍）：歌词字号、每行歌词的行距、长/短批注字号；小节号 11 → 14
  const LYR_FONT = 18, LYR_STEP = 24, RT_FONT = 15;
  const SPAN_H = 26;   // 调突然变了的括线（10-28）：有括线的那一行上面多留这么高
  // 合唱谱的总谱（11-03）：左边写声部名的窄条宽、别的声部每一行多高、数字底边在这一行里的高度、别的声部的颜色（灰）
  const GUTTER = 46, OTHER_H = 64, OTHER_TOP = 38, OTHER = "#9aa1ad", OTHER_MUTE = "#c8ccd4";
  const OK = "#1f2433", OFF = "#f59f00", BAD = "#e03131", MISS = "#adb5bd", SEL = "#4c6ef5", UNI = "#91a7ff";   // UNI：和伴奏同音，测不出

  function info(beats) {
    const b = Math.round(beats * 1000) / 1000;
    const dotted = [0.375, 0.75, 1.5].includes(b);
    const base = dotted ? b * 2 / 3 : b;
    return {dotted, lines: base < 0.5 - 1e-6 ? 2 : base < 1 - 1e-6 ? 1 : 0, dashes: base >= 2 - 1e-6 ? Math.round(base) - 1 : 0};
  }

  // 拍号的写法（beats_per_bar）：6、9、12 是 6/8、9/8、12/8（八分音符为一拍），别的是 n/4。和 analyze_singing.bar_beats 一样（12-15）
  const compound = m => [6, 9, 12].includes(Number(m));
  const barBeats = m => compound(m) ? Number(m) / 2 : Number(m) || 4;   // 每小节几拍（四分音符 = 1 拍）

  // 一拍里的短音放一组；一拍或更长的音单独一组。6/8、9/8、12/8：三个八分音符（1.5 拍）一组；
  // pickup：第一小节，不满一小节的（弱起）从后往前对齐，才知道从哪儿断开
  function groups(notes, meter, pickup) {
    const unit = compound(meter) ? 1.5 : 1, out = []; let cur = [], t = 0;
    if (unit !== 1 && pickup) t = Math.max(0, barBeats(meter) - notes.reduce((s, n) => s + n.beats, 0));
    notes.forEach((n, ni) => {
      if (n.beats >= 1 - 1e-6) { if (cur.length) { out.push(cur); cur = []; } out.push([ni]); }
      else cur.push(ni);
      t += n.beats;
      if (cur.length && Math.abs(t / unit - Math.round(t / unit)) < 1e-6) { out.push(cur); cur = []; }
    });
    if (cur.length) out.push(cur);
    return out;
  }

  // 这个音下面最长的那句歌词有多宽（一个音配好几个字时，比如拖腔、或者识谱把几个字归到了一个音下面）
  const LYR_CH = LYR_FONT + 1;
  function lyricW(bar, ni) {
    let m = 0;
    (bar.lyrics || []).forEach(l => { const t = l && l[ni]; if (t && t !== "-") m = Math.max(m, [...t].length); });
    return m * LYR_CH;
  }

  // 一个小节里每个元素的相对位置
  function layoutBar(bar, meter, pickup) {
    const items = []; let x = BAR_PAD + (bar.rs ? 12 : 0);
    const cut = bar.end2 ? bar.notes.length - bar.end2 : -1;
    groups(bar.notes, meter, pickup).forEach((g, gi) => {
      if (gi) x += GAP_GROUP;
      g.forEach((ni, k) => {
        const n = bar.notes[ni], f = info(n.beats);
        if (ni === cut) { x += 6; items.push({type: "rep", ni, x, w: 14}); x += 20; }   // 二房：小节中间的 :‖
        if (k) x += GAP_IN;
        const accW = n.acc ? 8 : 0, w = accW + DIGIT_W + (f.dotted ? 7 : 0);
        // 歌词比音宽：音的两边各让出一半，免得和旁边的字叠在一起（10-19："我对祢忠贞专"挤成一团）
        const lw = lyricW(bar, ni), pad = lw > w + 4 ? (lw - w) / 2 + 3 : 0;
        x += pad;
        items.push({type: "note", ni, x, w, accW, f});
        x += w + pad;
        for (let i = 0; i < f.dashes; i++) { x += GAP_GROUP; items.push({type: "dash", ni, x, w: DIGIT_W}); x += DIGIT_W; }
      });
    });
    return {items, width: x + BAR_PAD + (bar.re ? 12 : 0)};
  }

  // 总谱里同一小节各声部的宽度取最宽的，窄的声部把音的位置按比例拉开，上下才对得齐（11-03）
  function stretched(lay, width) {
    if (!lay || lay.width >= width - 0.5) return lay;
    const s = width / lay.width;
    return {width, items: lay.items.map(it => Object.assign({}, it, {x: it.x * s}))};
  }

  // 两个声部在这几个小节里是不是一模一样（一样的就合成一行，像原谱的"S.A."）
  function sameBars(A, B) {
    return A.every((a, i) => {
      const b = B[i];
      return a && b && a.notes.length === b.notes.length && a.notes.every((n, j) => {
        const m = b.notes[j];
        return n.d === m.d && n.oct === m.oct && (n.acc || "") === (m.acc || "") && Math.abs(n.beats - m.beats) < 1e-6;
      });
    });
  }
  const restBar = b => !b || (b.mute && b.notes.every(n => n.d === "0"));   // 这个声部不唱、补的休止小节

  // 一个音的样子（10-30 抽出来）：升降号、数字、长短标记、①②、高低音点、附点。谱子卡片（JianpuScore）和曲线上方那一行（JianpuTimeRow）
  // 都用它，两处画出来一样（以前曲线那一行由 curve.js 另画一份）。坐标以数字的中心、底边为原点；k = 这一小节横向拉伸了多少（两端对齐），
  // scale = 整个音放大缩小（曲线那一行音挨得近，缩到 0.8）
  const JpNote = {
    name: "JpNote",
    props: {n: Object, f: Object, cx: Number, top: Number, color: String, bold: Boolean, rt: {type: String, default: ""},
            pm: {type: String, default: ""}, sp: {type: String, default: ""}, k: {type: Number, default: 1}, scale: {type: Number, default: 1}},
    template: `
<g :transform="'translate(' + cx + ',' + top + ')' + (scale !== 1 ? ' scale(' + scale + ')' : '')" style="pointer-events:none">
  <text v-if="n.acc" :x="-((n.acc ? 8 : 0) * k + ${DIGIT_W / 2})" y="-6" font-size="13" :fill="color">{{ n.acc === '#' ? '♯' : '♭' }}</text>
  <text x="0" y="0" font-size="${FONT}" text-anchor="middle" :fill="color" :font-weight="bold ? 700 : 500">{{ n.d }}</text>
  <text v-if="rt" x="0" :y="-27 - Math.max(0, n.oct - 1) * 5" font-size="${RT_FONT}" font-weight="700" text-anchor="middle" fill="#d9480f">{{ rt }}</text>
  <text v-if="pm" x="${DIGIT_W / 2 + 1}" y="-13" font-size="12" font-weight="700" :fill="color">{{ pm }}</text>
  <text v-if="sp" x="${DIGIT_W / 2 + 1}" y="2" font-size="14" font-weight="700" fill="#7048e8">{{ sp }}</text>
  <circle v-for="i in Math.max(0, n.oct)" :key="'h' + i" cx="0" :cy="-19 - (i - 1) * 5" r="2" :fill="color"/>
  <circle v-for="i in Math.max(0, -n.oct)" :key="'l' + i" cx="0" :cy="8 + f.lines * 4 + (i - 1) * 5" r="2" :fill="color"/>
  <circle v-if="f.dotted" :cx="${DIGIT_W + 4} * k - ${DIGIT_W / 2}" cy="-6" r="2" :fill="color"/>
</g>`,
  };

  const JianpuScore = {
    name: "JianpuScore",
    components: {JpNote},
    props: {score: Object, marks: {type: Object, default: () => ({})}, mode: {type: String, default: "view"},
            selected: {type: Object, default: null}, highlightBar: {type: Number, default: -1}, highlightFrac: {type: Number, default: -1},
            playing: {type: Object, default: null}, fresh: {type: Array, default: () => []},   // fresh：编辑器里刚从原谱插进来的小节（橙色底，请人核对，10-23）
            spans: {type: Array, default: () => []},    // 调突然变了（10-28）：[[从第几小节, 到第几小节, 第几遍, 一句话], ...]，这几个小节上方画一条橙色括线
            // 合唱谱的总谱（11-03）：parts = 别的声部 [{part, label, order, bars}]（和 score.bars 一一对应）；partLabel / partOrder = 自己的声部名、在总谱里的上下次序
            parts: {type: Array, default: () => []}, partLabel: {type: String, default: ""}, partOrder: {type: Number, default: 0}},
    emits: ["pick"],
    data() { return {width: 700}; },
    mounted() {
      const fit = () => { this.width = Math.max(280, this.$el.clientWidth || 700); };
      fit();
      this._ro = new ResizeObserver(fit); this._ro.observe(this.$el);
    },
    unmounted() { this._ro && this._ro.disconnect(); },
    computed: {
      multi() { return this.parts.length > 0; },
      gut() { return this.multi ? GUTTER : 0; },
      lines() {
        const avail = this.width - this.gut;
        const bars = this.score.bars.map((b, bi) => {
          const meter = this.score.meta.beats_per_bar, me = layoutBar(b, meter, !bi);
          if (!this.multi) return Object.assign({bi}, me);
          const others = this.parts.map(p => p.bars[bi] ? layoutBar(p.bars[bi], meter, !bi) : null);
          const width = Math.max(me.width, ...others.filter(Boolean).map(o => o.width));
          return Object.assign({bi, others: others.map(o => stretched(o, width))}, stretched(me, width));
        });
        const rows = []; let cur = [], w = 0;
        bars.forEach(b => {
          if (cur.length && w + b.width > avail) { rows.push(cur); cur = []; w = 0; }
          cur.push(b); w += b.width;
        });
        if (cur.length) rows.push(cur);
        return rows.map((row, ri) => {
          const total = row.reduce((s, b) => s + b.width, 0);
          const last = ri === rows.length - 1;
          const k = last ? Math.min(1.25, avail / total) : avail / total;   // 两端对齐（最后一行不硬拉满）
          let x = 0;
          return row.map(b => { const o = Object.assign({x, k}, b); x += b.width * k; return o; });
        });
      },
      // 总谱每一行上下排哪几个声部（11-03）：自己的一定排；别的声部这一行全是"不唱"的休止就不排（原谱也不印），
      // 和自己或别的声部这一行一模一样的合成一行（名字连起来）；按女高、女低、男高、男低（第一、第二、第三声部）从上到下。
      // 每项 {mine, pi（第几个别的声部）, label, y（这一行在 SVG 里的上边）, h}
      stacks() {
        return this.lines.map(row => {
          const mineBars = row.map(b => this.score.bars[b.bi]);
          const list = [{mine: true, order: this.partOrder, names: [[this.partOrder, this.partLabel]]}];
          if (this.multi) this.parts.forEach((p, pi) => {
            const bars = row.map(b => p.bars[b.bi]);
            if (bars.every(restBar)) return;
            const same = list.find(s => sameBars(bars, s.mine ? mineBars : row.map(b => this.parts[s.pi].bars[b.bi])));
            if (same) same.names.push([p.order, p.label]);
            else list.push({mine: false, pi, order: p.order, names: [[p.order, p.label]]});
          });
          list.sort((a, b) => a.order - b.order);
          let y = this.rowTop(row);
          list.forEach(s => {
            const ns = s.names.sort((a, b) => a[0] - b[0]).map(n => n[1]);
            s.label = ns.every(n => n.endsWith(".")) ? ns.join("") : ns.join("·");   // S. + A. → S.A.（和原谱一样）；Ⅰ + Ⅱ → Ⅰ·Ⅱ
            s.y = y; s.h = s.mine ? this.rowH(row) : OTHER_H; y += s.h;
          });
          return list;
        });
      },
      bpb() { return barBeats(this.score.meta.beats_per_bar); },
    },
    methods: {
      T(s, v) { return s && window.T ? window.T(s, v) : s; },   // 中英文（10-22，见 app.py 的 page()）
      pitchedIndex(bar, ni) { let k = 0; for (let i = 0; i < ni; i++) if (bar.notes[i].d !== "0") k++; return k; },
      mark(bi, ni) {
        const bar = this.score.bars[bi], n = bar.notes[ni];
        if (n.d === "0") return null;
        return this.marks[(bi + 1) + "-" + this.pitchedIndex(bar, ni)] || null;
      },
      // 节奏：这个音唱长了、唱短了（结果页 app.py 在 marks 里写了 rt = long / short / ok）
      rhythmMark(bi, ni) {
        if (this.mode !== "view") return "";
        const m = this.mark(bi, ni);
        if (!m) return "";
        const L = m.some(x => x.rt === "long"), S = m.some(x => x.rt === "short");
        return this.T(L && S ? "长短" : L ? "长" : S ? "短" : "");
      },
      color(bi, ni) {
        if (this.selected && this.selected.bi === bi && this.selected.ni === ni) return SEL;
        if (this.score.bars[bi].mute) return MISS;                 // 不唱的小节（前奏等）：灰色
        if (this.mode !== "view" || !Object.keys(this.marks).length) return OK;
        const m = this.mark(bi, ni);
        if (!m) return this.score.bars[bi].notes[ni].d === "0" ? OK : MISS;
        const vals = m.map(x => x.idev).filter(v => v !== null && v !== undefined);
        if (!vals.length) return m.some(x => x.uni) ? UNI : MISS;
        // 准不准由网站算好（x.g，summary.note_grade，10-28 你定的：和"唱准"扣分一个标准——偏 0.55 以上黄、1.10 以上红（11-04，原来 1.20）；
        // 太短的音、测量可疑的小节不算，不标）。调突然变了的那几小节不再一律标黄：扣的是唱稳，谱子上方有括线
        const gs = m.map(x => x.g).filter(g => g);
        if (gs.length) return gs.includes("bad") ? BAD : gs.includes("off") ? OFF : OK;
        const worst = Math.max(...vals.map(Math.abs));
        return worst >= 1.1 ? BAD : worst >= 0.55 ? OFF : OK;
      },
      // 唱了几遍的音，只有某几遍唱偏了：数字右上角写是第几遍（①②…）。谱上的颜色看最差的一遍；曲线上那行谱子按时间、是那一遍自己的颜色，
      // 10-30 你看原唱第 6 小节的 6：谱上黄（第 2 遍偏了）、曲线上第 1 遍是黑的，说两处不一致
      passMark(bi, ni) {
        if (this.mode !== "view") return "";
        const m = this.mark(bi, ni);
        if (!m || m.length < 2) return "";
        const off = m.filter(x => x.g === "off" || x.g === "bad").map(x => x.pass_);
        if (!off.length || off.length === m.filter(x => x.g).length) return "";
        return off.map(p => "①②③④"[p - 1] || p).join("");
      },
      // 唱稳扣了"同一个音有时高有时低"（11-04，summary.spread_marks）：扣分的那个音唱得最高、最低的两次，数字右下角紫色 ↑ ↓
      spreadMark(bi, ni) {
        if (this.mode !== "view") return "";
        const m = this.mark(bi, ni);
        if (!m) return "";
        const hi = m.some(x => x.sp === "hi"), lo = m.some(x => x.sp === "lo");
        return hi && lo ? "↕" : hi ? "↑" : lo ? "↓" : "";
      },
      barOff(bi) {
        // 这一段整体偏移（跑调）：偏差 - 扣掉附近整体偏移后（10-26 起附近 = 这一小节和前后各一小节）
        const bar = this.score.bars[bi]; let worst = 0;
        bar.notes.forEach((n, ni) => (this.mark(bi, ni) || []).forEach(m => {
          if (m.dev !== null && m.idev !== null) worst = Math.max(worst, Math.abs(m.dev - m.idev));
        }));
        return worst;
      },
      beatsOf(bar) { return Math.round(bar.notes.reduce((s, n) => s + n.beats, 0) * 1000) / 1000; },
      beatsBad(bi) {
        if (this.mode !== "edit") return false;
        const last = this.score.bars.length - 1;
        return bi !== 0 && bi !== last && Math.abs(this.beatsOf(this.score.bars[bi]) - this.bpb) > 1e-6;
      },
      // 下划线：一组里第 k 条线，连起来的音
      underlines(bar, line, pickup) {
        const segs = [];
        groups(bar.notes, this.score.meta.beats_per_bar, pickup).forEach(g => {
          for (let k = 1; k <= 2; k++) {
            let run = null;
            g.forEach(ni => {
              const it = line.items.find(i => i.type === "note" && i.ni === ni);
              if (it.f.lines >= k) { if (!run) run = {x1: it.x + it.accW, x2: it.x + it.accW + DIGIT_W}; else run.x2 = it.x + it.accW + DIGIT_W; }
              else if (run) { segs.push({k, ...run}); run = null; }
            });
            if (run) segs.push({k, ...run});
          }
        });
        return segs;
      },
      // 每一行多高：按这一行里最多几行歌词算（10-19 起逐行算，没歌词的行不再空出一大块）
      rowH(row) { return LINE_H + LYR_STEP * Math.max(0, ...row.map(b => (this.score.bars[b.bi].lyrics || []).length)); },
      // 调突然变了的括线（10-28）：这一行里要画的几段 [{x1, x2, label}]；一处跨了两行，每行各画一段，字只写在第一段上。
      // 有括线的行上面多留 SPAN_H，整行往下挪
      spanSegs(row) {
        const out = [];
        this.spans.forEach((s, i) => {
          const bs = row.filter(b => b.bi + 1 >= s[0] && b.bi + 1 <= s[1]);
          if (!bs.length) return;
          const last = bs[bs.length - 1];
          out.push({key: i, x1: bs[0].x + 3, x2: last.x + last.width * last.k - 3, label: bs[0].bi + 1 === s[0] ? s[3] : ""});
        });
        return out;
      },
      rowTop(row) { return this.spanSegs(row).length ? SPAN_H : 0; },
      // 总谱一行（几个声部上下排）多高；自己那行的上边（11-03）
      sysH(ri, row) { if (!this.multi) return this.rowH(row) + this.rowTop(row); const s = this.stacks[ri]; return s[s.length - 1].y + s[s.length - 1].h; },
      myY(ri, row) { return this.multi ? this.stacks[ri].find(s => s.mine).y : this.rowTop(row); },
      pick(bi, ni) { this.$emit("pick", {bi, ni}); },
      // 圆滑线：从起点音到终点音上方画一条弧（谱上有的"一口气唱"的记号）
      slurPaths(bar, line) {
        const n = bar.notes.length, bars = this.score.bars, prev = bars[line.bi - 1], next = bars[line.bi + 1];
        const xIn = (it, i) => { const s = it.items.find(o => o.type === "note" && o.ni === i); return s ? (s.x + s.accW) * it.k + DIGIT_W / 2 : null; };
        const xOf = i => xIn(line, i);
        const yOf = (p, q) => TOP - 20 - Math.max(0, p.oct, q.oct) * 5;
        const arc = (key, x1, x2, y) => ({a: key, d: "M" + x1 + "," + y + " Q" + ((x1 + x2) / 2) + "," + (y - Math.min(14, 6 + (x2 - x1) / 10)) + " " + x2 + "," + y});
        const pairs = (bar.slurs || []).concat((bar.ties || []).filter(i => i + 1 < n).map(i => [i, i + 1]));   // 延音线也画弧
        const out = pairs.map(([a, e]) => {
          const x1 = xOf(a), x2 = xOf(e);
          return x1 === null || x2 === null ? null : arc(a + "-" + e, x1, x2, yOf(bar.notes[a], bar.notes[e]));
        }).filter(Boolean);
        // 跨小节的（10-27）：上一小节在同一行 → 在后一小节里画一整条对称的弧，从上一小节的音起（画在后面，不会被上一小节的底色盖住）；
        // 换了行 → 两边各画半条，在行尾、行首接上
        const row = this.lines.find(r => r.some(o => o.bi === line.bi)) || [];
        const pit = row.find(o => o.bi === line.bi - 1), sameNext = row.some(o => o.bi === line.bi + 1);
        const W = line.width * line.k, LIFT = 10;
        const outs = [], ins = [];
        if (next && bar.slur_out != null && next.slur_in != null) outs.push([bar.slur_out, next.slur_in]);
        if (next && (bar.ties || []).includes(n - 1)) outs.push([n - 1, 0]);
        if (prev && bar.slur_in != null && prev.slur_out != null) ins.push([prev.slur_out, bar.slur_in]);
        if (prev && (prev.ties || []).includes(prev.notes.length - 1)) ins.push([prev.notes.length - 1, 0]);
        if (!sameNext) outs.forEach(([a, e]) => {
          const x1 = xOf(a), y = yOf(bar.notes[a], next.notes[e]);
          if (x1 !== null) out.push({a: "o" + a + "-" + e, d: "M" + x1 + "," + y + " Q" + ((x1 + W) / 2) + "," + (y - LIFT) + " " + W + "," + (y - LIFT)});
        });
        ins.forEach(([a, e]) => {
          const x2 = xOf(e), y = yOf(prev.notes[a], bar.notes[e]);
          if (x2 === null) return;
          const xa = pit ? xIn(pit, a) : null;
          if (xa !== null) out.push(arc("i" + a + "-" + e, pit.x - line.x + xa, x2, y));
          else out.push({a: "i" + a + "-" + e, d: "M0," + (y - LIFT) + " Q" + (x2 / 2) + "," + (y - LIFT) + " " + x2 + "," + y});
        });
        return out;
      },
    },
    template: `
<div class="jp-score">
  <svg v-for="(row, ri) in lines" :key="ri" :width="width" :height="sysH(ri, row)" :viewBox="'0 0 ' + width + ' ' + sysH(ri, row)"
       style="display:block;overflow:visible" font-family="'Segoe UI','Helvetica Neue',Arial,sans-serif">
    <g v-for="sg in spanSegs(row)" :key="'sp' + sg.key" :transform="'translate(' + gut + ',0)'">
      <polyline :points="sg.x1 + ',${SPAN_H - 3} ' + sg.x1 + ',${SPAN_H - 9} ' + sg.x2 + ',${SPAN_H - 9} ' + sg.x2 + ',${SPAN_H - 3}'"
                fill="none" stroke="#e8590c" stroke-width="1.8"/>
      <text v-if="sg.label" :x="sg.x1 + 2" y="${SPAN_H - 13}" font-size="13.5" font-weight="600" fill="#d9480f">{{ sg.label }}</text>
    </g>
    <template v-if="multi">
      <!-- 总谱（11-03）：别的声部灰色、不带歌词，不能点；左边写声部名，自己的声部名蓝色加粗；几行之间左边一条竖线连起来 -->
      <line v-if="stacks[ri].length > 1" x1="${GUTTER - 4}" x2="${GUTTER - 4}" :y1="stacks[ri][0].y + 8" :y2="sysH(ri, row) - 8" stroke="#c5cbd6" stroke-width="2"/>
      <text v-for="st in stacks[ri]" :key="'lb' + (st.mine ? 'm' : st.pi)" x="2" :y="st.y + (st.mine ? ${TOP} : ${OTHER_TOP}) - 4" font-size="12.5"
            :font-weight="st.mine ? 700 : 400" :fill="st.mine ? '#3b5bdb' : '#8a90a0'">{{ st.label }}</text>
      <g v-for="st in stacks[ri].filter(s => !s.mine)" :key="'st' + st.pi" :transform="'translate(${GUTTER},' + st.y + ')'" style="pointer-events:none">
        <g v-for="b in row" :key="b.bi" :transform="'translate(' + b.x + ',0)'">
          <text v-if="stacks[ri][0] === st" x="3" y="12" font-size="14" fill="#8a90a0">{{ b.bi + 1 }}</text>
          <template v-for="it in (b.others[st.pi] || {items: []}).items" :key="it.type + it.ni + '-' + it.x">
            <jp-note v-if="it.type === 'note'" :n="parts[st.pi].bars[b.bi].notes[it.ni]" :f="it.f" :cx="(it.x + it.accW) * b.k + ${DIGIT_W / 2}" :top="${OTHER_TOP}"
                     :k="b.k" :color="parts[st.pi].bars[b.bi].mute ? '${OTHER_MUTE}' : '${OTHER}'"/>
            <line v-else-if="it.type === 'dash'" :x1="it.x * b.k + 2" :x2="(it.x + it.w) * b.k - 2" y1="${OTHER_TOP - 7}" y2="${OTHER_TOP - 7}" stroke="${OTHER}" stroke-width="2"/>
          </template>
          <line v-for="u in (b.others[st.pi] ? underlines(parts[st.pi].bars[b.bi], b.others[st.pi], !b.bi) : [])" :key="'u' + u.k + '-' + u.x1"
                :x1="u.x1 * b.k - 1" :x2="u.x2 * b.k + 1" :y1="${OTHER_TOP + 4} + (u.k - 1) * 4" :y2="${OTHER_TOP + 4} + (u.k - 1) * 4" stroke="${OTHER}" stroke-width="1.4"/>
          <line :x1="b.width * b.k - 0.5" :x2="b.width * b.k - 0.5" y1="${OTHER_TOP - 22}" y2="${OTHER_TOP + 8}" stroke="${OTHER}" stroke-width="1.2"/>
        </g>
      </g>
    </template>
    <g v-for="b in row" :key="b.bi" :transform="'translate(' + (gut + b.x) + ',' + myY(ri, row) + ')'">
      <rect v-if="highlightBar === b.bi" x="1" y="4" :width="b.width * b.k - 2" :height="rowH(row) - 8" rx="6" :fill="score.bars[b.bi].mute ? '#eef0f3' : '#edf2ff'"/>
      <rect v-else-if="fresh.includes(b.bi)" x="1" y="4" :width="b.width * b.k - 2" :height="rowH(row) - 8" rx="6" fill="#fff4e6" stroke="#f59f00" stroke-width="1.5"/>
      <rect v-else-if="mode === 'view' && barOff(b.bi) > 0.7" x="1" y="4" :width="b.width * b.k - 2" :height="rowH(row) - 8" rx="6" fill="#f3f0ff"/>
      <text :x="3" y="14" font-size="14" :fill="beatsBad(b.bi) ? '${BAD}' : '#8a90a0'" style="cursor:pointer" @click="pick(b.bi, -1)"><tspan
        v-if="!multi || stacks[ri][0].mine">{{ b.bi + 1 }}</tspan><tspan v-if="score.bars[b.bi].mute" :dx="!multi || stacks[ri][0].mine ? 4 : 0" fill="#8a90a0">{{ T(score.bars[b.bi].skip ? '这次没唱' : '不唱') }}</tspan><tspan v-if="beatsBad(b.bi)" dx="4">{{ T('({n}拍)', {n: beatsOf(score.bars[b.bi])}) }}</tspan></text><!-- 11-03：SVG 里开头的空格会被吞掉，英文成了"1not sung"，改用 dx 空开；总谱里自己不在最上面一行时，小节号写在最上面一行 -->
      <template v-for="it in b.items" :key="it.type + it.ni + '-' + it.x">
        <template v-if="it.type === 'note'">
          <rect v-if="playing && playing.bi === b.bi && playing.ni === it.ni" :x="it.x * b.k - 4" y="${TOP - 25}" :width="it.w * b.k + 8" height="44" rx="7" fill="#d0ebff"/>
          <rect v-else-if="mode === 'edit' && selected && selected.bi === b.bi && selected.ni === it.ni" :x="it.x * b.k - 5" y="${TOP - 29}" :width="it.w * b.k + 10" height="50" rx="7"
                fill="#fff3bf" stroke="#f59f00" stroke-width="1.5"/>
          <rect :x="it.x * b.k - 3" y="${TOP - 22}" :width="it.w + 6" height="44" fill="transparent" style="cursor:pointer" @click="pick(b.bi, it.ni)"/>
          <jp-note :n="score.bars[b.bi].notes[it.ni]" :f="it.f" :cx="(it.x + it.accW) * b.k + ${DIGIT_W / 2}" :top="${TOP}" :k="b.k"
                   :color="color(b.bi, it.ni)" :bold="(selected && selected.bi === b.bi && selected.ni === it.ni) || color(b.bi, it.ni) === '${BAD}'"
                   :rt="rhythmMark(b.bi, it.ni)" :pm="passMark(b.bi, it.ni)" :sp="spreadMark(b.bi, it.ni)"/>
        </template>
        <g v-else-if="it.type === 'rep'">
          <circle :cx="it.x * b.k + 2" cy="${TOP - 12}" r="1.8" fill="${OK}"/><circle :cx="it.x * b.k + 2" cy="${TOP - 2}" r="1.8" fill="${OK}"/>
          <line :x1="it.x * b.k + 6" :x2="it.x * b.k + 6" y1="${TOP - 22}" y2="${TOP + 8}" stroke="${OK}" stroke-width="1"/>
          <line :x1="it.x * b.k + 10" :x2="it.x * b.k + 10" y1="${TOP - 22}" y2="${TOP + 8}" stroke="${OK}" stroke-width="3"/>
          <text :x="it.x * b.k + 14" y="${TOP - 26}" font-size="12" fill="#8a90a0">{{ T('最后一遍') }}</text>
        </g>
        <line v-else :x1="it.x * b.k + 2" :x2="(it.x + it.w) * b.k - 2" y1="${TOP - 7}" y2="${TOP - 7}" stroke="${OK}" stroke-width="2"/>
      </template>
      <path v-for="sl in slurPaths(score.bars[b.bi], b)" :key="'s' + sl.a" :d="sl.d" fill="none" stroke="${OK}" stroke-width="1.3"/>
      <template v-for="(lyr, li) in (score.bars[b.bi].lyrics || [])" :key="'ly' + li">
        <text v-for="it in b.items.filter(x => x.type === 'note' && lyr[x.ni] && lyr[x.ni] !== '-')" :key="'w' + li + '-' + it.ni"
              :x="(it.x + it.accW) * b.k + ${DIGIT_W / 2}" :y="${LINE_H - 6} + ${LYR_STEP} * li" font-size="${LYR_FONT}" text-anchor="middle"
              :fill="score.bars[b.bi].mute ? '#adb5bd' : '#4b5263'" style="pointer-events:none">{{ lyr[it.ni] }}</text>
      </template>
      <line v-for="u in underlines(score.bars[b.bi], b, !b.bi)" :key="'u' + u.k + '-' + u.x1"
            :x1="u.x1 * b.k - 1" :x2="u.x2 * b.k + 1" :y1="${TOP + 4} + (u.k - 1) * 4" :y2="${TOP + 4} + (u.k - 1) * 4" stroke="${OK}" stroke-width="1.4"/>
      <g v-if="score.bars[b.bi].rs">
        <line x1="3" x2="3" y1="${TOP - 22}" y2="${TOP + 8}" stroke="${OK}" stroke-width="3"/>
        <line x1="7" x2="7" y1="${TOP - 22}" y2="${TOP + 8}" stroke="${OK}" stroke-width="1"/>
        <circle cx="11" cy="${TOP - 12}" r="1.8" fill="${OK}"/><circle cx="11" cy="${TOP - 2}" r="1.8" fill="${OK}"/>
      </g>
      <g v-if="score.bars[b.bi].re && !score.bars[b.bi].end2">
        <circle :cx="b.width * b.k - 11" cy="${TOP - 12}" r="1.8" fill="${OK}"/><circle :cx="b.width * b.k - 11" cy="${TOP - 2}" r="1.8" fill="${OK}"/>
        <line :x1="b.width * b.k - 7" :x2="b.width * b.k - 7" y1="${TOP - 22}" y2="${TOP + 8}" stroke="${OK}" stroke-width="1"/>
        <line :x1="b.width * b.k - 3" :x2="b.width * b.k - 3" y1="${TOP - 22}" y2="${TOP + 8}" stroke="${OK}" stroke-width="3"/>
      </g>
      <line v-else :x1="b.width * b.k - 0.5" :x2="b.width * b.k - 0.5" y1="${TOP - 22}" y2="${TOP + 8}" stroke="${OK}" stroke-width="1.2"/>
      <line v-if="highlightBar === b.bi && highlightFrac >= 0" :x1="4 + highlightFrac * (b.width * b.k - 8)" :x2="4 + highlightFrac * (b.width * b.k - 8)"
            y1="6" :y2="rowH(row) - 6" stroke="#868e96" stroke-width="2.5" stroke-linecap="round"/>
    </g>
  </svg>
</div>`,
  };

  // 曲线上方那一行谱子（10-30，以前是 curve.js 用 ECharts 另画的一份）：每个音摆在录音里开始唱的地方（curve.js 算好 cx），
  // 音的样子、一拍里的短音连起来的下划线、延长线都和谱子卡片一样（JpNote）；歌词左对齐写在数字下面（按时间摆，居中会压到小节线）。
  // bars = [[{key, n: {d, oct, acc, beats}, cx, color, word, dashX: [延长线的中心...], ni: 曲线里第几个音（-1：休止、对不上的音）}, ...], ...]
  const JianpuTimeRow = {
    name: "JianpuTimeRow",
    components: {JpNote},
    props: {bars: Array, meter: {type: Number, default: 4}, width: Number, height: Number, top: Number, scale: {type: Number, default: 0.8}, lyricDy: {type: Number, default: 21}},
    emits: ["pick"],
    methods: {
      info,
      // 下划线：和谱子卡片一样，一拍里的短音连成一条（八分一条、十六分两条），从这一组第一个数字画到最后一个
      underlines(bar) {
        const half = DIGIT_W / 2 * this.scale, out = [];
        groups(bar.map(it => it.n), this.meter, bar.length > 0 && bar[0].first).forEach(g => {
          for (let k = 1; k <= 2; k++) {
            let run = null;
            g.forEach(i => {
              const it = bar[i];
              if (info(it.n.beats).lines >= k) { if (!run) run = {x1: it.cx - half - 1, x2: it.cx + half + 1}; else run.x2 = it.cx + half + 1; }
              else if (run) { out.push({k, ...run}); run = null; }
            });
            if (run) out.push({k, ...run});
          }
        });
        return out;
      },
    },
    template: `
<svg class="jp-trow" :width="width" :height="height" style="position:absolute;left:0;top:0;overflow:visible;pointer-events:none"
     font-family="'Segoe UI','Helvetica Neue',Arial,sans-serif">
  <g v-for="(bar, bi) in bars" :key="bi">
    <line v-for="u in underlines(bar)" :key="'u' + u.k + '-' + u.x1" :x1="u.x1" :x2="u.x2" :y1="top + (4 + (u.k - 1) * 4) * scale" :y2="top + (4 + (u.k - 1) * 4) * scale"
          stroke="${OK}" :stroke-width="1.4 * scale"/>
    <g v-for="it in bar" :key="it.key">
      <line v-for="(x, j) in it.dashX" :key="'d' + j" :x1="x - ${DIGIT_W / 2} * scale + 2" :x2="x + ${DIGIT_W / 2} * scale - 2"
            :y1="top - 7 * scale" :y2="top - 7 * scale" stroke="${OK}" :stroke-width="2 * scale"/>
      <jp-note :n="it.n" :f="info(it.n.beats)" :cx="it.cx" :top="top" :color="it.color" :bold="it.color === '${BAD}'" :scale="scale"/>
      <text v-if="it.word" :x="it.cx - ${DIGIT_W / 2} * scale - 1" :y="top + lyricDy" font-size="14" fill="#495057" dominant-baseline="hanging">{{ it.word }}</text>
      <rect v-if="it.ni >= 0" :x="it.cx - 11" :y="top - 22" width="22" height="30" fill="transparent" style="pointer-events:all;cursor:pointer"
            @click="$emit('pick', it.ni)"/>
    </g>
  </g>
</svg>`,
  };

  window.JianpuMeter = {compound, barBeats};
  window.JianpuScore = JianpuScore;
  window.JianpuTimeRow = JianpuTimeRow;
  window.JianpuColors = {OK, OFF, BAD, MISS, SEL, UNI};
})();
