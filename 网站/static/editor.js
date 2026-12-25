/*
 * 谱子编辑器（Vue 3）：纠正识谱认错的谱子，保存后用改好的谱子重新分析同一段录音。
 * 页面上要先有 window.EDITOR = {jid, score, hasAudio}，并已载入 vue.global.prod.js 和 jianpu.js。
 * 电脑上的快捷键：0–7 改音高，← → 换音，↑ ↓ 高低音，Delete 删除，Ctrl+Z 撤销。
 */
(function () {
  const E = window.EDITOR;
  const T = (s, v) => (window.T ? window.T(s, v) : s);   // 中英文（10-22）
  const KEYS = ["C", "C#", "Db", "D", "Eb", "E", "F", "F#", "Gb", "G", "Ab", "A", "Bb", "B"];
  const DUR = [[0.25, "十六分"], [0.5, "八分"], [0.75, "附点八分"], [1, "四分"], [1.5, "附点四分"], [2, "二分"], [3, "三拍"], [4, "四拍"]];
  const keyLabel = k => "1=" + (k.endsWith("b") ? "♭" + k[0] : k.endsWith("#") ? "♯" + k[0] : k);
  const clone = o => JSON.parse(JSON.stringify(o));

  Vue.createApp({
    components: {JianpuScore: window.JianpuScore},
    data() {
      return {score: clone(E.score), sel: null, history: [], msg: "", saving: false, changed: false,
              KEYS, DUR, hasAudio: E.hasAudio, jid: E.jid, isAdmin: !!E.isAdmin, doubts: E.doubts || [], done: null,   // done：管理员确认以后的结果 {title, cleared, url}   // isAdmin：打开过管理员页的浏览器（10-27：没改就保存 = 管理员确认谱子无误）
              playing: null, demo: false, bpm: Number(E.score.meta.tempo) || 75, demoOct: 4,
              copyN: 4, extraLines: 0,
              fromImage: !!E.fromImage, scoreOnly: !!E.scoreOnly, ins: null, fresh: [], freshLen: 0};   // ins：从原谱插入一行的面板 {pages, chosen, after, busy, err}（10-23）   // copyN：一次复制几个小节；extraLines：多加的几段空歌词（10-23）   // demoOct：试听用女声（4）还是男声（3）的高度；不能叫 octave，会盖掉下面同名的"高一组 / 低一组"方法（10-20 按钮点了没反应）
    },
    computed: {
      bar() { return this.sel ? this.score.bars[this.sel.bi] : null; },
      note() { return this.sel && this.sel.ni >= 0 ? this.bar.notes[this.sel.ni] : null; },
      where() {
        if (!this.sel) return "";
        return T("第 {b} 小节", {b: this.sel.bi + 1}) + (this.note ? T(" 第 {n} 个音", {n: this.sel.ni + 1}) : T("（整小节）"));
      },
      // 歌词有几段：整首里最多的那一小节（再加上自己多加的空段）；一段也没有时也给一段，好让人填
      lyricLines() { return Math.max(1, ...this.score.bars.map(b => (b.lyrics || []).length)) + this.extraLines; },
      // 选中的音在不在连音线里（延音线：连到下一个 / 从上一个连过来；圆滑线：在它的范围里）。
      // 跨小节的（10-27）：ties 里有最后一个音 = 连到下一小节第一个音；slur_out / slur_in = 圆滑线从这里跨出去 / 跨进来停在这里
      inLink() {
        if (!this.note) return false;
        const b = this.bar, i = this.sel.ni, prev = this.score.bars[this.sel.bi - 1];
        return (b.ties || []).some(t => t === i || t === i - 1) || (b.slurs || []).some(([a, e]) => a <= i && i <= e)
          || (b.slur_out != null && i >= b.slur_out) || (b.slur_in != null && i <= b.slur_in)
          || (i === 0 && !!prev && (prev.ties || []).includes(prev.notes.length - 1));
      },
      // 最后一小节的最后一个音后面没有音了，别的音都能连
      canLink() { return !!this.note && (this.sel.ni < this.bar.notes.length - 1 || this.sel.bi < this.score.bars.length - 1); },
      freshBars() { return this.fresh.length && this.score.bars.length === this.freshLen ? this.fresh : []; },
      badBars() {
        const bpb = window.JianpuMeter.barBeats(this.score.meta.beats_per_bar), n = this.score.bars.length;
        return this.score.bars.map((b, i) => [i, Math.round(b.notes.reduce((s, x) => s + x.beats, 0) * 1000) / 1000])
          .filter(([i, t]) => i !== 0 && i !== n - 1 && Math.abs(t - bpb) > 1e-6);
      },
    },
    created() { this.synth = window.JianpuPlayer ? new window.JianpuPlayer.Synth() : null; },
    mounted() { window.addEventListener("keydown", this.onKey); window.addEventListener("beforeunload", this.onLeave); },
    unmounted() { window.removeEventListener("keydown", this.onKey); window.removeEventListener("beforeunload", this.onLeave); },
    methods: {
      T(s, v) { return T(s, v); },                            // 模板里用 {{ T('…') }}
      keyLabel,
      // 听示范：按现在改好的谱子弹出来，从选中的小节开始（改完听一听对不对）
      toggleDemo() {
        if (!this.synth) return;
        if (this.demo) { this.synth.stop(); this.demo = false; this.playing = null; return; }
        const P = window.JianpuPlayer;
        let seq = P.expand(this.score);
        if (this.sel) { const k = seq.findIndex(x => x.bi === this.sel.bi); if (k > 0) seq = seq.slice(k); }
        this.demo = true;
        this.synth.play(seq, {bpm: this.bpm, oneHz: P.keyHz(this.score.meta.key, this.demoOct), bpb: Number(this.score.meta.beats_per_bar) || 4,
                              countIn: true, onNote: (b, n) => { this.playing = {bi: b, ni: n}; },
                              onEnd: () => { this.demo = false; this.playing = null; }});
      },
      save() { this.history.push(clone(this.score)); if (this.history.length > 200) this.history.shift(); this.changed = true; this.msg = ""; },
      undo() {
        if (!this.history.length) return;
        this.score = this.history.pop();
        // 撤销后尽量还停在原来那个音上（那个音没了就选同一小节最后一个）
        if (this.sel) {
          const b = this.score.bars[this.sel.bi];
          this.sel = b ? {bi: this.sel.bi, ni: Math.min(this.sel.ni, b.notes.length - 1)} : null;
        }
      },
      onPick(p) { this.sel = p; this.msg = ""; },
      setDigit(d) { if (!this.note) return; this.save(); this.note.d = d; if (d === "0") { this.note.oct = 0; this.note.acc = ""; } },
      octave(delta) { if (!this.note || this.note.d === "0") return; const o = this.note.oct + delta; if (o < -2 || o > 2) return; this.save(); this.note.oct = o; },
      setAcc(a) { if (!this.note || this.note.d === "0") return; this.save(); this.note.acc = a; },
      setDur(b) { if (!this.note) return; this.save(); this.note.beats = b; },
      insert(after) {
        if (!this.note) return; this.save();
        const n = clone(this.note), at = this.sel.ni + (after ? 1 : 0);
        this.bar.notes.splice(at, 0, n); this.shiftMarks(this.bar, at, 1); this.sel = {bi: this.sel.bi, ni: at};
      },
      delNote() {
        if (!this.note) return;
        if (this.bar.notes.length === 1) { this.msg = T("这一小节只剩这一个音了。要删的话，请删掉整个小节。"); return; }
        this.save();
        const prev = this.score.bars[this.sel.bi - 1];
        if (this.sel.ni === 0 && prev) prev.ties = (prev.ties || []).filter(t => t !== prev.notes.length - 1);   // 上一小节连过来的延音线
        this.bar.notes.splice(this.sel.ni, 1); this.shiftMarks(this.bar, this.sel.ni, -1); this.fixCross();
        this.sel = {bi: this.sel.bi, ni: Math.min(this.sel.ni, this.bar.notes.length - 1)};
      },
      addBar() {
        if (!this.sel) return; this.save();
        const M = window.JianpuMeter, meter = this.score.meta.beats_per_bar, b = this.bar;
        const beats = M.compound(meter) ? Array(M.barBeats(meter) / 1.5).fill(1.5) : [M.barBeats(meter)];   // 9/8：三个附点四分
        b.ties = (b.ties || []).filter(t => t !== b.notes.length - 1);    // 原来连到下一小节的延音线：中间插了新小节，连不上了
        this.score.bars.splice(this.sel.bi + 1, 0, {notes: beats.map(x => ({d: "1", oct: 0, acc: "", beats: x})), rs: false, re: false});
        this.fixCross();
        this.sel = {bi: this.sel.bi + 1, ni: 0};
      },
      delBar() {
        if (!this.sel) return;
        if (this.score.bars.length === 1) { this.msg = T("谱子至少要有一个小节。"); return; }
        if (!confirm(T("确定删掉第 {b} 小节吗？", {b: this.sel.bi + 1}))) return;
        this.save();
        const bi = this.sel.bi, prev = this.score.bars[bi - 1], next = this.score.bars[bi + 1];
        if (prev) { prev.slur_out = null; prev.ties = (prev.ties || []).filter(t => t !== prev.notes.length - 1); }   // 连到被删小节的线
        if (next) next.slur_in = null;
        this.score.bars.splice(bi, 1); this.fixCross(); this.sel = null;
      },
      toggle(k) { if (!this.bar) return; this.save(); this.bar[k] = !this.bar[k]; },
      // 小节线（10-23）：在选中的音前面加一条，这个音起成为新的一小节（识谱漏了小节线、几个小节并成一个时用）；
      // 歌词、延音线、圆滑线跟着分；跨过这条线的延音线、圆滑线变成跨小节的（10-27 以前延音线丢掉、圆滑线切成两段）
      splitBar() {
        if (!this.note || this.sel.ni === 0) { this.msg = T("请先选中要成为新小节第一个音的那个音。"); return; }
        const b = this.bar, i = this.sel.ni, so = b.slur_out ?? null, si = b.slur_in ?? null;
        const cross = (b.slurs || []).find(([a, e]) => a < i && e >= i);   // 小节里跨过新小节线的圆滑线
        this.save();
        const nb = {notes: b.notes.splice(i), rs: false, re: !!b.re, end2: 0,
                    lyrics: (b.lyrics || []).map(l => l.splice(i)).map(l => l.length ? l : []),
                    ties: (b.ties || []).filter(t => t >= i).map(t => t - i),
                    slurs: (b.slurs || []).filter(([a]) => a >= i).map(([a, e]) => [a - i, e - i]),
                    slur_in: null, slur_out: so !== null && so >= i ? so - i : null};
        b.ties = (b.ties || []).filter(t => t < i);              // t = i - 1：跨过新小节线，成了连到下一小节的延音线
        b.slurs = (b.slurs || []).filter(([, e]) => e < i);
        b.slur_out = null;
        if (cross) { b.slur_out = cross[0]; nb.slur_in = cross[1] - i; }
        else if (si !== null && si >= i) { b.slur_in = i - 1; b.slur_out = i - 1; nb.slur_in = si - i; }   // 跨进来的圆滑线停在新小节里
        else if (so !== null && so < i) { b.slur_out = so; nb.slur_in = nb.notes.length - 1; nb.slur_out = nb.notes.length - 1; }   // 跨出去的穿过新小节
        b.re = false;
        if (b.end2) {                                            // 二房（从末尾数几个音）：按音的归属分到两边
          nb.end2 = Math.min(b.end2, nb.notes.length); b.end2 = Math.max(0, b.end2 - nb.notes.length);
        }
        this.score.bars.splice(this.sel.bi + 1, 0, nb);
        this.fixCross();
        this.sel = {bi: this.sel.bi + 1, ni: 0};
      },
      mergeNext() {
        const b = this.bar, n = this.score.bars[this.sel.bi + 1];
        if (!b || !n) return;
        this.save();
        const k = b.notes.length, lines = Math.max((b.lyrics || []).length, (n.lyrics || []).length);
        const pad = (l, m) => { l = (l || []).slice(0, m); while (l.length < m) l.push(""); return l; };
        b.lyrics = Array.from({length: lines}, (_, li) => pad((b.lyrics || [])[li], k).concat(pad((n.lyrics || [])[li], n.notes.length)));
        b.ties = (b.ties || []).concat((n.ties || []).map(t => t + k));   // 连到下一小节的延音线（k - 1）合并后就在小节里
        b.slurs = (b.slurs || []).concat((n.slurs || []).map(([a, e]) => [a + k, e + k]));
        if (b.slur_out != null && n.slur_in != null) b.slurs.push([b.slur_out, n.slur_in + k]);   // 跨这条小节线的圆滑线
        b.slur_out = n.slur_out != null ? n.slur_out + k : null;
        b.end2 = n.end2 ? n.end2 : (b.end2 ? b.end2 + n.notes.length : 0);
        b.re = !!n.re;
        b.notes = b.notes.concat(n.notes);
        this.score.bars.splice(this.sel.bi + 1, 1);
        this.fixCross();
        this.sel = {bi: this.sel.bi, ni: k};
      },
      // 加了（delta = 1）或删了（delta = -1）第 at 个音以后，这一小节的歌词、延音线、圆滑线跟着挪（10-23 以前不挪，后面的字就错位）
      shiftMarks(b, at, delta) {
        const mv = v => v == null ? null : delta > 0 ? (v >= at ? v + 1 : v) : (v === at ? null : v > at ? v - 1 : v);
        if (delta > 0) {
          (b.lyrics || []).forEach(l => l.splice(at, 0, ""));
          b.ties = (b.ties || []).map(t => t >= at ? t + 1 : t);
          b.slurs = (b.slurs || []).map(([a, e]) => [a >= at ? a + 1 : a, e >= at ? e + 1 : e]);
        } else {
          (b.lyrics || []).forEach(l => l.splice(at, 1));
          b.ties = (b.ties || []).filter(t => t !== at && t !== at - 1).map(t => t > at ? t - 1 : t);
          b.slurs = (b.slurs || []).filter(([a, e]) => a !== at && e !== at).map(([a, e]) => [a > at ? a - 1 : a, e > at ? e - 1 : e]).filter(([a, e]) => a < e);
        }
        b.slur_out = mv(b.slur_out); b.slur_in = mv(b.slur_in);   // 跨小节的圆滑线：连着的音删了就去掉（另一头由 fixCross 去掉）
      },
      // 跨小节的连线两头都要在（10-27）：删音、删小节、插小节、复制……以后，只剩一头的去掉
      fixCross() {
        const bars = this.score.bars;
        for (let pass = 0; pass < 2; pass++) bars.forEach((b, i) => {
          const prev = bars[i - 1], next = bars[i + 1];
          if (b.slur_out != null && (b.slur_out >= b.notes.length || !next || next.slur_in == null)) b.slur_out = null;
          if (b.slur_in != null && (b.slur_in >= b.notes.length || !prev || prev.slur_out == null)) b.slur_in = null;
          if (!next && (b.ties || []).includes(b.notes.length - 1)) b.ties = b.ties.filter(t => t !== b.notes.length - 1);
        });
      },
      // 连音线（10-23）：选中的音连到下一个音。一样高 → 延音线（两个音唱成一个长音）；不一样高 → 圆滑线（一个字唱几个音）；
      // 已经有圆滑线连到这个音的，往后延长一个音。10-27 起小节最后一个音连到下一小节的第一个音
      linkNext() {
        if (!this.canLink) return;
        const b = this.bar, i = this.sel.ni, nb = i + 1 < b.notes.length ? null : this.score.bars[this.sel.bi + 1];
        const n = b.notes[i], m = nb ? nb.notes[0] : b.notes[i + 1];
        if (n.d === "0" || m.d === "0") { this.msg = T("休止符不能连。"); return; }
        this.save();
        b.ties = b.ties || []; b.slurs = b.slurs || [];
        const same = n.d === m.d && n.oct === m.oct && (n.acc || "") === (m.acc || "");
        const sl = b.slurs.find(([a, e]) => e === i);
        if (!nb) {
          if (sl) sl[1] = i + 1;
          else if (b.slur_in === i) b.slur_in = i + 1;          // 上一小节跨过来的圆滑线，往后延长
          else if (same) { if (!b.ties.includes(i)) b.ties.push(i); }
          else b.slurs.push([i, i + 1]);
          this.sel = {bi: this.sel.bi, ni: i + 1};             // 接着可以再往后连
        } else {
          if (same && !sl && b.slur_in !== i) { if (!b.ties.includes(i)) b.ties.push(i); }
          else if (b.slur_out == null || nb.slur_in == null) {  // 圆滑线跨到下一小节：小节里连到这个音的那条接着往后
            b.slur_out = sl ? sl[0] : i; nb.slur_in = 0;
            if (sl) b.slurs.splice(b.slurs.indexOf(sl), 1);
          }
          this.sel = {bi: this.sel.bi + 1, ni: 0};
        }
      },
      unlink() {
        if (!this.inLink) return;
        const b = this.bar, i = this.sel.ni, prev = this.score.bars[this.sel.bi - 1], next = this.score.bars[this.sel.bi + 1];
        this.save();
        b.ties = (b.ties || []).filter(t => t !== i && t !== i - 1);
        b.slurs = (b.slurs || []).filter(([a, e]) => !(a <= i && i <= e));
        if (i === 0 && prev) prev.ties = (prev.ties || []).filter(t => t !== prev.notes.length - 1);
        if (b.slur_out != null && i >= b.slur_out) { b.slur_out = null; if (next) next.slur_in = null; }
        if (b.slur_in != null && i <= b.slur_in) { b.slur_in = null; if (prev) prev.slur_out = null; }
      },
      // 歌词（10-23）：选中的音下面第 li 段的字；整小节的字（空格隔开，一个音一个；_ 表示这个音没有字）
      lyric(li) { const l = (this.bar.lyrics || [])[li]; return (l && l[this.sel.ni]) || ""; },
      ensureLine(b, li) {
        b.lyrics = b.lyrics || [];
        while (b.lyrics.length <= li) b.lyrics.push([]);
        while (b.lyrics[li].length < b.notes.length) b.lyrics[li].push("");
      },
      setLyric(li, v) {
        if (!this.note) return;
        this.save(); this.ensureLine(this.bar, li);
        this.bar.lyrics[li][this.sel.ni] = v.trim(); this.trimLines(this.bar);
      },
      // 把整段清空就是删掉这一段（10-23：识谱把下一行的歌词当成了第二段，删掉后不该留下一段空的）
      trimLines(b) { while (b.lyrics && b.lyrics.length && b.lyrics[b.lyrics.length - 1].every(c => !c)) b.lyrics.pop(); },
      barLyric(li) {
        const l = (this.bar.lyrics || [])[li] || [];
        return this.bar.notes.map((_, i) => l[i] || "_").join(" ").replace(/^(_ )*_$/, "");
      },
      setBarLyric(li, v) {
        this.save(); this.ensureLine(this.bar, li);
        const words = v.trim() ? v.trim().split(/\s+/) : [];
        this.bar.lyrics[li] = this.bar.notes.map((_, i) => (words[i] && words[i] !== "_") ? words[i] : "");
        if (words.length > this.bar.notes.length) {              // 字比音多：多出来的并到最后一个音上
          this.bar.lyrics[li][this.bar.notes.length - 1] += words.slice(this.bar.notes.length).join("");
          this.msg = T("字比音多，多出来的并到了最后一个音上。");
        }
        this.trimLines(this.bar);
      },
      // 从原谱插入一行（10-23）：显示原谱、每一行框出来；点一行（或用鼠标拖一个框）→ 服务器只认这一块 → 插在选的位置后面
      async openInsert() {
        this.ins = {pages: null, chosen: null, after: this.sel ? this.sel.bi + 1 : this.score.bars.length, busy: false, err: "", drag: null};
        try {
          const r = await fetch("/job/" + this.jid + "/score_lines");
          if (!r.ok) throw new Error(r.status);
          this.ins.pages = (await r.json()).pages;
        } catch (e) { this.ins.err = T("原谱没有打开，请再试一次。"); }
      },
      chooseLine(pg, i) {
        const L = pg.lines[i], ch = pg.ch || 25;
        const next = pg.lines.slice(i + 1).find(x => x.music);   // 下一行谱：到它上面为止（这一行的歌词、和弦都包括进去）
        const top = Math.max(0, L.top - 0.6 * ch);
        const bottom = Math.min(pg.h, next ? next.top - 0.2 * ch : L.bottom + 4.5 * ch, L.bottom + 4.5 * ch);
        this.ins.chosen = {page: pg.page, top: Math.round(top), bottom: Math.round(Math.max(bottom, L.bottom + 0.5 * ch)), line: i};
        this.ins.err = "";
      },
      // 电脑上按住鼠标拖一个框（手机上点框就行，拖动会和翻页打架）
      dragStart(pg, e) {
        if (e.pointerType !== "mouse" || e.button !== 0) return;
        const y = this.imgY(pg, e); this.ins.drag = {page: pg.page, y0: y, y1: y}; e.preventDefault();
      },
      dragMove(pg, e) { if (this.ins.drag && this.ins.drag.page === pg.page) this.ins.drag.y1 = this.imgY(pg, e); },
      dragEnd(pg) {
        const g = this.ins.drag; this.ins.drag = null;
        if (!g || Math.abs(g.y1 - g.y0) < 15) return;           // 只是点了一下：交给 chooseLine
        this.ins.chosen = {page: g.page, top: Math.round(Math.min(g.y0, g.y1)), bottom: Math.round(Math.max(g.y0, g.y1)), line: -1};
      },
      imgY(pg, e) { const r = e.currentTarget.getBoundingClientRect(); return Math.max(0, Math.min(pg.h, (e.clientY - r.top) / r.height * pg.h)); },
      pct(pg, y) { return (100 * y / pg.h) + "%"; },
      async doInsert() {
        const c = this.ins && this.ins.chosen; if (!c || this.ins.busy) return;
        this.ins.busy = true; this.ins.err = "";
        try {
          const r = await fetch("/job/" + this.jid + "/ocr_region", {method: "POST", headers: {"Content-Type": "application/json"},
                                                                  body: JSON.stringify({page: c.page, top: c.top, bottom: c.bottom})});
          const j = await r.json().catch(() => ({}));
          if (!r.ok || !j.ok) { this.ins.err = j.error || j.detail || T("没有认成，请再试一次。"); this.ins.busy = false; return; }
          this.save();
          const at = Math.max(0, Math.min(this.score.bars.length, Number(this.ins.after)));
          const bars = j.bars.map(b => Object.assign(b, {rs: false, re: false, end2: 0}));
          this.score.bars.splice(at, 0, ...bars); this.fixCross();
          this.fresh = bars.map((_, k) => at + k); this.freshLen = this.score.bars.length;
          this.sel = {bi: at, ni: 0};
          this.msg = T("已从原谱插入 {n} 个小节（从第 {a} 小节起，橙色框里那几个），请对照原谱核对一遍。", {n: bars.length, a: at + 1});
          this.ins = null;
        } catch (e) { this.ins.err = T("网络出了问题，请再试一次。"); this.ins.busy = false; }
      },
      // 复制小节（10-23）：从选中的这一小节起的 copyN 个小节复制一份，放在它们后面（像上一行几乎一样的一行，复制了再改几处）
      copyBars() {
        if (!this.sel) return;
        const n = Math.max(1, Math.min(16, Number(this.copyN) || 1)), from = this.sel.bi;
        const src = this.score.bars.slice(from, from + n);
        this.save();
        const copies = src.map(b => Object.assign(clone(b), {rs: false, re: false, end2: 0}));
        const last = copies[copies.length - 1];                  // 复制出来的这几小节，头尾跨出去的连线不要（10-27）
        copies[0].slur_in = null; last.slur_out = null; last.ties = (last.ties || []).filter(t => t !== last.notes.length - 1);
        this.score.bars.splice(from + src.length, 0, ...copies); this.fixCross();
        this.sel = {bi: from + src.length, ni: 0};
        this.msg = T("已经复制了 {n} 个小节，放在第 {b} 小节起；改一改不一样的音和歌词。", {n: src.length, b: from + src.length + 1});
      },
      ending() {
        if (!this.note || this.sel.ni === 0) { this.msg = T("二房至少要留下小节开头的一个音"); return; }
        this.save();
        const n = this.bar.notes.length - this.sel.ni;
        if (this.bar.end2 === n) { this.bar.end2 = 0; } else { this.bar.end2 = n; this.bar.re = true; }
      },
      move(step) {
        const flat = [];
        this.score.bars.forEach((b, bi) => b.notes.forEach((_, ni) => flat.push({bi, ni})));
        if (!flat.length) return;
        let i = this.sel ? flat.findIndex(p => p.bi === this.sel.bi && p.ni === (this.sel.ni < 0 ? 0 : this.sel.ni)) : -1;
        i = Math.max(0, Math.min(flat.length - 1, i + step));
        this.sel = flat[i];
      },
      onKey(e) {
        if (["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)) return;
        if ((e.ctrlKey || e.metaKey) && e.key === "z") { e.preventDefault(); this.undo(); return; }
        if (/^[0-7]$/.test(e.key)) { this.setDigit(e.key); e.preventDefault(); }
        else if (e.key === "ArrowRight") { this.move(1); e.preventDefault(); }
        else if (e.key === "ArrowLeft") { this.move(-1); e.preventDefault(); }
        else if (e.key === "ArrowUp") { this.octave(1); e.preventDefault(); }
        else if (e.key === "ArrowDown") { this.octave(-1); e.preventDefault(); }
        else if (e.key === "Delete" || e.key === "Backspace") { this.delNote(); e.preventDefault(); }
      },
      onLeave(e) { if (this.changed && !this.saving) { e.preventDefault(); e.returnValue = ""; } },
      metaChanged() { this.changed = true; },
      async submit() {
        if (this.badBars.length && !confirm(T("有 {n} 个小节拍数不对（小节号是红色的）。确定就这样保存吗？", {n: this.badBars.length}))) return;
        this.saving = true; this.msg = T("正在保存……");
        try {
          const r = await fetch("/job/" + this.jid + "/score", {method: "POST", headers: {"Content-Type": "application/json"},
                                                               body: JSON.stringify(this.score)});
          const j = await r.json();
          if (!r.ok || !j.ok) { this.msg = j.error || T("保存没有成功，请再试一次。"); this.saving = false; return; }
          // 10-27：什么都没改就保存不算核对过；管理员没改就保存 = 确认这份谱子无误
          if (j.unchanged) { this.msg = T("谱子没有改动，所以没有保存。只看不改不算核对过；发现错了改好再保存，没错就点“取消”回到结果页。"); this.saving = false; return; }
          if (j.confirmed !== undefined) {                      // 管理员确认（10-27）：告诉接下来会怎样、能去哪
            this.done = {title: j.title, confirmed: j.confirmed, cleared: j.cleared || 0, url: j.url};
            if (j.cleared) this.doubts = [];
            this.saving = false; return;
          }
          location.href = j.url;
        } catch (err) { this.msg = T("网络出了问题，没有保存成功，请再试一次。"); this.saving = false; }
      },
    },
    template: `
<div>
  <div v-if="doubts.length" class="warnbox ed-doubt">
    <b>{{ T('这几个音可能写错了') }}</b>{{ T('：不同的人在这里都唱成了同一个别的音，多半是谱子写错了。请对照原谱看一下，点一下跳到那个音。') }}
    <div><button v-for="x in doubts" :key="x.bi + '-' + x.ni" type="button" class="ed-btn" @click="sel = {bi: x.bi, ni: x.ni}">
      {{ T('第 {b} 小节第 {k} 个音：谱上 {a}，{n} 个人里有 {m} 个唱成 {c}', {b: x.bar, k: x.ni + 1, a: x.label, n: x.of, m: x.n, c: x.like}) }}</button></div>
  </div>
  <div class="ed-meta">
    <label>{{ T('曲名') }} <input type="text" v-model="score.meta.title" maxlength="40" @input="metaChanged"></label>
    <label>{{ T('调号') }} <select v-model="score.meta.key" @change="metaChanged"><option v-for="k in KEYS" :value="k">{{ keyLabel(k) }}</option></select></label>
    <label>{{ T('拍号') }} <select v-model.number="score.meta.beats_per_bar" @change="metaChanged">
      <option :value="2">2/4</option><option :value="3">3/4</option><option :value="4">4/4</option><option :value="6">6/8</option><option :value="9">9/8</option><option :value="12">12/8</option></select></label>
    <label>{{ T('速度') }} <input type="number" v-model.number="score.meta.tempo" min="0" max="300" style="width:5em" @input="metaChanged"></label>
  </div>
  <div class="pl-bar">
    <button :class="['pl-btn', {on: demo}]" @click="toggleDemo">{{ demo ? T('■ 停止') : T('▶ 听示范') }}</button>
    <label>{{ T('速度') }} <select v-model.number="bpm"><option v-for="b in [...new Set([50,60,70,80,90,100,110,120,bpm])].sort((x, y) => x - y)" :value="b">{{ b }}</option></select></label>
    <label><select v-model.number="demoOct"><option :value="4">{{ T('女声') }}</option><option :value="3">{{ T('男声（低一组）') }}</option></select></label>
    <span class="pl-tip">{{ sel ? T('按改好的谱子弹，从第 {b} 小节开始；听一听和原谱对不对。', {b: sel.bi + 1}) : T('按改好的谱子弹，从头开始；听一听和原谱对不对。') }}</span>
  </div>
  <div class="ed-score"><jianpu-score :score="score" mode="edit" :selected="sel" :playing="playing" :fresh="freshBars" @pick="onPick"></jianpu-score></div>
  <div v-if="badBars.length" class="ed-warn">{{ T('拍数不对的小节（小节号是红色的）：') }}{{ badBars.map(b => T('第 {b} 小节 {n} 拍', {b: b[0] + 1, n: b[1]})).join(T('，')) }}</div>
  <div class="ed-panel" v-if="sel">
    <div class="ed-where">{{ where }}</div>
    <template v-if="note">
      <div class="ed-row"><span class="ed-lab">{{ T('音高') }}</span>
        <button v-for="d in ['0','1','2','3','4','5','6','7']" :class="['ed-btn', {on: note.d === d}]" @click="setDigit(d)">{{ d }}</button></div>
      <div class="ed-row"><span class="ed-lab">{{ T('高低音') }}</span>
        <button class="ed-btn" :disabled="note.d === '0' || note.oct <= -2" @click="octave(-1)">{{ T('低一组 ↓') }}</button>
        <span class="ed-oct">{{ note.oct === 0 ? T('中音') : note.oct > 0 ? T('高音') + (note.oct > 1 ? '×2' : '') : T('低音') + (note.oct < -1 ? '×2' : '') }}</span>
        <button class="ed-btn" :disabled="note.d === '0' || note.oct >= 2" @click="octave(1)">{{ T('高一组 ↑') }}</button>
        <button :class="['ed-btn', {on: note.acc === '#'}]" :disabled="note.d === '0'" @click="setAcc('#')">{{ T('♯ 升') }}</button>
        <button :class="['ed-btn', {on: note.acc === 'b'}]" :disabled="note.d === '0'" @click="setAcc('b')">{{ T('♭ 降') }}</button>
        <button :class="['ed-btn', {on: !note.acc}]" :disabled="note.d === '0'" @click="setAcc('')">{{ T('还原') }}</button></div>
      <div class="ed-row"><span class="ed-lab">{{ T('时值') }}</span>
        <button v-for="x in DUR" :class="['ed-btn', {on: Math.abs(note.beats - x[0]) < 1e-6}]" @click="setDur(x[0])">{{ T(x[1]) }}</button></div>
      <div class="ed-row"><span class="ed-lab">{{ T('音') }}</span>
        <button class="ed-btn" @click="insert(false)">{{ T('在前面加一个音') }}</button>
        <button class="ed-btn" @click="insert(true)">{{ T('在后面加一个音') }}</button>
        <button class="ed-btn danger" @click="delNote">{{ T('删掉这个音') }}</button></div>
      <div class="ed-row"><span class="ed-lab">{{ T('连音线') }}</span>
        <button class="ed-btn" :disabled="!canLink" @click="linkNext" :title="T('一样高的两个音：延音线（唱成一个长音）；不一样高：圆滑线（一个字唱几个音）。连好后选中下一个音，可以接着往后连')">{{ T('连到下一个音') }}</button>
        <button class="ed-btn" :disabled="!inLink" @click="unlink">{{ T('去掉连音线') }}</button></div>
      <div class="ed-row"><span class="ed-lab">{{ T('歌词') }}</span>
        <label v-for="li in lyricLines" class="ed-lyr">{{ lyricLines > 1 ? T('第 {k} 段', {k: li}) : '' }}
          <input type="text" :value="lyric(li - 1)" maxlength="12" @change="setLyric(li - 1, $event.target.value)"></label></div>
    </template>
    <div class="ed-row"><span class="ed-lab">{{ T('小节') }}</span>
      <button class="ed-btn" :disabled="!note || sel.ni === 0" @click="splitBar" :title="T('识谱漏了小节线、几个小节并成了一个时用：选中新小节的第一个音，点这里')">{{ T('在这个音前面加小节线') }}</button>
      <button class="ed-btn" :disabled="sel.bi >= score.bars.length - 1" @click="mergeNext">{{ T('和下一小节合并') }}</button>
      <button class="ed-btn" @click="addBar">{{ T('在后面加一小节') }}</button>
      <button class="ed-btn danger" @click="delBar">{{ T('删掉这一小节') }}</button>
      <button :class="['ed-btn', {on: bar.rs}]" @click="toggle('rs')">{{ T('反复开始 ‖:') }}</button>
      <button :class="['ed-btn', {on: bar.re}]" @click="toggle('re')">{{ T('反复结束 :‖') }}</button>
      <button :class="['ed-btn', {on: bar.mute}]" @click="toggle('mute')" :title="T('前奏、间奏、尾奏：谱上有但不唱，分析和示范都跳过')">{{ T('不唱（前奏 / 间奏）') }}</button>
      <button v-if="note" :class="['ed-btn', {on: bar.end2 && bar.end2 === bar.notes.length - sel.ni}]" @click="ending()" :title="T('分节歌的二房：从选中的这个音起到小节末尾，只在最后一遍唱（第一遍唱到前一个音就回头）')">{{ T('从这个音起只在最后一遍唱') }}</button></div>
    <div class="ed-row"><span class="ed-lab">{{ T('这一小节的歌词') }}</span>
      <label v-for="li in lyricLines" class="ed-lyr ed-lyr-bar">{{ lyricLines > 1 ? T('第 {k} 段', {k: li}) : '' }}
        <input type="text" :value="barLyric(li - 1)" :placeholder="T('一个音一个字，空格隔开；没有字的音写 _')" @change="setBarLyric(li - 1, $event.target.value)"></label>
      <button class="ed-btn" @click="extraLines++">{{ T('再加一段歌词') }}</button></div>
    <div class="ed-row"><span class="ed-lab">{{ T('复制') }}</span>
      {{ T('把从这一小节起的') }} <input type="number" v-model.number="copyN" min="1" max="16" style="width:4em"> {{ T('个小节复制一份，放在后面') }}
      <button class="ed-btn" @click="copyBars">{{ T('复制') }}</button></div>
    <div class="ed-row" v-if="fromImage"><span class="ed-lab">{{ T('原谱') }}</span>
      <button class="ed-btn" @click="openInsert">{{ T('从原谱插入一行') }}</button>
      <span class="hint" style="display:inline">{{ T('识谱漏了一行时用：在原谱上点那一行，电脑只认这一行，插进来。') }}</span></div>
  </div>
  <div class="ed-panel ed-empty" v-else>{{ T('点谱子上的一个音（或小节号）开始修改。电脑上可以用键盘：0–7 改音高，← → 换音，↑ ↓ 高低音，Delete 删除，Ctrl+Z 撤销。') }}
    <div v-if="fromImage" style="margin-top:8px"><button class="ed-btn" @click="openInsert">{{ T('从原谱插入一行') }}</button></div></div>
  <div class="ed-ins card" v-if="ins">
    <div class="ed-ins-head"><b>{{ T('从原谱插入一行') }}</b><button class="ed-btn" @click="ins = null">{{ T('关掉') }}</button></div>
    <div class="hint">{{ T('在原谱上点漏掉的那一行（框是电脑找到的每一行，深色的是谱子行）；框得不对，电脑上可以按住鼠标在图上拖一个框。') }}</div>
    <div v-if="!ins.pages && !ins.err" class="hint">{{ T('正在打开原谱……') }}</div>
    <div v-for="pg in ins.pages || []" class="ed-ins-page" @pointerdown="dragStart(pg, $event)" @pointermove="dragMove(pg, $event)" @pointerup="dragEnd(pg)">
      <img :src="pg.url" draggable="false">
      <div v-for="(L, i) in pg.lines" :class="['ed-ins-line', {music: L.music, on: ins.chosen && ins.chosen.page === pg.page && ins.chosen.line === i}]"
           :style="{top: pct(pg, L.top - 3), height: pct(pg, L.bottom - L.top + 6)}" @click="chooseLine(pg, i)"></div>
      <div v-if="ins.chosen && ins.chosen.page === pg.page" class="ed-ins-box" :style="{top: pct(pg, ins.chosen.top), height: pct(pg, ins.chosen.bottom - ins.chosen.top)}"></div>
      <div v-if="ins.drag && ins.drag.page === pg.page" class="ed-ins-box drag" :style="{top: pct(pg, Math.min(ins.drag.y0, ins.drag.y1)), height: pct(pg, Math.abs(ins.drag.y1 - ins.drag.y0))}"></div>
    </div>
    <div class="ed-row" style="margin-top:10px">
      <label>{{ T('插在') }} <select v-model.number="ins.after"><option :value="0">{{ T('最前面') }}</option>
        <option v-for="k in score.bars.length" :value="k">{{ T('第 {b} 小节后面', {b: k}) }}</option></select></label>
      <button class="btn" :disabled="!ins.chosen || ins.busy" @click="doInsert">{{ ins.busy ? T('正在认这一块，大约半分钟……') : T('认这一行并插入') }}</button></div>
    <div class="ed-msg" v-if="ins.err">{{ ins.err }}</div>
  </div>
  <div class="ed-msg" v-if="msg">{{ msg }}</div>
  <div v-if="done" class="ed-done">
    <b>{{ done.confirmed ? T('已确认：谱子库里的《{t}》以后以这一份为准。', {t: done.title}) : T('这份谱子不在谱子库里，不用确认。') }}</b>
    <template v-if="done.confirmed">
      <div>{{ T('接下来不用再做什么：') }}</div>
      <ul><li>{{ T('已经交过的结果不受影响（每次结果用的是它自己那一份谱子）；') }}</li>
        <li>{{ T('以后有人上传这首歌的谱子图片，会直接用这一份；别人改了这首歌的谱子，也压不过这一份，除非管理员再确认一次；') }}</li>
        <li v-if="done.cleared">{{ T('这首歌“谱子可能写错”的提示（{n} 处）算看过了、没写错，不再列出。', {n: done.cleared}) }}</li></ul>
    </template>
    <div class="ed-done-links"><a class="btn small" :href="done.url">{{ T('回到结果页') }}</a> <a class="btn small gray" href="/admin">{{ T('回管理员页') }}</a></div>
  </div>
  <div class="ed-actions">
    <button class="ed-btn" :disabled="!history.length" @click="undo">{{ T('↶ 撤销') }}</button>
    <span style="flex:1"></span>
    <a class="btn gray" :href="'/job/' + jid">{{ T('取消') }}</a>
    <button class="btn" :disabled="saving || (done && !changed)" @click="submit">{{ done && !changed ? T('已确认') : isAdmin && !changed ? T('确认谱子无误（管理员）') : hasAudio ? T('保存并重新分析') : T('保存') }}</button>
  </div>
  <div class="hint" v-if="!hasAudio && scoreOnly">{{ T('保存后，AI 示范会按改好的谱子（连歌词）重做；谱子也会存进谱库。') }}</div>
  <div class="hint" v-else-if="!hasAudio">{{ T('这次的录音已经删除（以前的结果分析完就删录音），所以保存后不会重新分析；改好的谱子（连歌词）会存进谱库。') }}</div>
</div>`,
  }).mount("#editor");
})();
