/*
 * 结果页上的谱子：可交互的简谱（上色、点音看测量数据）+ 播放我唱的录音 / 播放示范，播放时音会跟着亮，
 * 音高曲线图上也有一条竖线跟着走。
 * 示范有四种声音（按这个顺序）：克隆本人的声音（AI）、AI 歌手（男 Liam / Keiro，女 绮萱）——这两种是服务器做好的 MP3；
 * 电子人声、钢琴——浏览器现场合成。
 * 页面上要先有 window.SCORE_VIEW = {score, marks, timeline, audio, sungOne, jid, svs}，并载入 vue、jianpu.js、player.js。
 *   timeline：[[小节号, 第几遍, 小节里第几个有音高的音, 开始时间(秒)], ...]（按时间排好）
 *   svs：{status: none|pending|done|failed, voices: [{id: clone|fixed, label, credit, url}], timeline, bpm}
 */
(function () {
  const D = window.SCORE_VIEW, P = window.JianpuPlayer;
  // 中英文（10-22）：页面头上的 window.T（app.py 的 page() 放的），中文原句当钥匙，英文页面上换成英文
  const T = (s, v) => (window.T ? window.T(s, v) : s), EN = window.LANG === "en";

  function name(n) {
    const acc = n.acc === "#" ? "♯" : n.acc === "b" ? "♭" : "";   // 升降号写谱上的符号，中英文一样（11-04 你定的；原来中文写"升""降"）
    if (EN) return (n.oct < 0 ? (n.oct < -1 ? "double-low " : "low ") : n.oct > 0 ? (n.oct > 1 ? "double-high " : "high ") : "") + acc + n.d;
    return (n.oct < 0 ? (n.oct < -1 ? "倍低" : "低") : n.oct > 0 ? (n.oct > 1 ? "倍高" : "高") : "") + acc + n.d;
  }
  const beatName = b => T(({0.25: "四分之一拍", 0.5: "半拍", 0.75: "四分之三拍", 1: "一拍", 1.5: "一拍半", 2: "两拍", 3: "三拍", 4: "四拍"})[Math.round(b * 4) / 4] || "") ||
    T("约 {n} 拍", {n: b.toFixed(1)});
  // 说白话：大约一个钢琴键以内说"一点"，一个键以上说"不少"（具体数字在附录里）
  const how = v => (v > 0 ? "高" : "低") + (Math.abs(v) < 1.1 ? "了一点" : "了不少");   // 1.10 起是红色（"了不少"；11-04，原来 1.20）
  // 偏得多（红色，1.1 个半音以上）时说像唱成了哪个音（和 AI 评语一样，summary._rel_name）：按最近的半音，在音阶上的照唱名说；
  // 不在音阶上的写谱上的符号（11-04 你定的）：唱高了说"升"下面那个音、唱低了说"降"上面那个音，例如 ♯1、♭5、低♭7。
  // 不到 1.1 不说：3 和 4、7 和高 1 只差半个音，"1"低 0.8 离"低 7"更近，说"唱成了低 7"就太重了
  const STEP = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11};
  const NAME_AT = {0: "1", 2: "2", 4: "3", 5: "4", 7: "5", 9: "6", 11: "7"};
  function likeName(rel, up) {
    const lo = Math.floor(rel), hi = Math.ceil(rel), at = x => NAME_AT[((x % 12) + 12) % 12];
    const r = rel - lo < hi - rel ? lo : hi - rel < rel - lo ? hi : at(lo) ? lo : hi;   // 正好在中间：取音阶上的，都在就取低的
    const oct = Math.floor(r / 12), k = r - 12 * oct;
    if (NAME_AT[k]) return name({d: NAME_AT[k], oct, acc: ""});
    return up ? name({d: NAME_AT[k - 1], oct, acc: "#"}) : name({d: NAME_AT[k + 1], oct, acc: "b"});
  }
  const noPrefix = s => (s || "").replace(/^(普通 AI 声音|AI voice) · /, "");      // 声音名字去掉"普通 AI 声音 · "

  // 曲线图上的竖线：曲线图横着接成一整条（app.py 的 curve_strip），每一段只显示 a–b 秒，竖线按时间在这一段里的比例放；
  // 走到看不见的地方，就把整条滑过去（竖线停在左边三分之一处）；暂停时（时间不动）不滑，不然拖不走（10-28，和 curve.js 一样）
  let lastCurveT = null;
  function curveCursor(t) {
    if (window.CurveView) window.CurveView.cursor(t);         // 新的曲线图（浏览器现场画，static/curve.js）
    const moved = t !== lastCurveT;
    lastCurveT = t;
    document.querySelectorAll(".ct").forEach(w => {
      const a = +w.dataset.a, b = +w.dataset.b, line = w.querySelector(".ct-line");
      if (t !== null && t >= a && t < b) {
        line.style.left = ((t - a) / (b - a) * 100) + "%";
        line.style.display = "block";
        const box = w.closest(".ct-scroll"), axis = box && box.querySelector(".ct-axis");
        if (box && moved) {
          const x = w.offsetLeft + (t - a) / (b - a) * w.offsetWidth, left = box.scrollLeft + (axis ? axis.offsetWidth : 0);
          if (x < left || x > box.scrollLeft + box.clientWidth - 20) box.scrollLeft = x - box.clientWidth / 3;
        }
      } else line.style.display = "none";
    });
  }
  const sortTl = tl => (tl || []).slice().sort((x, y) => x[3] - y[3]);
  // "1"的高度比谱上（调号第 4 组）高几个半音：high 0、low −12、u3 +3、d14 −14
  const oneShift = o => o === "low" ? -12 : /^u\d+$/.test(o || "") ? +o.slice(1) : /^d\d+$/.test(o || "") ? -o.slice(1) : 0;
  const KEYNAME = ["C", "♭D", "D", "♭E", "E", "F", "♯F", "G", "♭A", "A", "♭B", "B"];   // 简谱调号的常用写法
  const shiftName = n => n === 0 ? "high" : n === -12 ? "low" : n > 0 ? "u" + n : "d" + (-n);
  const midiName = m => { const r = Math.round(m); return KEYNAME[((r % 12) + 12) % 12] + (Math.floor(r / 12) - 1); };   // 70 → ♭B4
  const rankOf = v => v.rank !== undefined ? v.rank : (v.id === "clone" ? 0 : v.id === "fixed" ? 1 : 9);
  // 谱子这一块统一用"我"（10-21）：旧结果的声音名字、署名是生成示范时存下的"克隆你自己的…""用你的录音…"，显示时换掉
  const meVoice = v => Object.assign({}, v, {label: (v.label || "").replace("克隆你自己的", "克隆我自己的"), credit: (v.credit || "").replace("用你的录音", "用我的录音")});
  const sortVoices = vs => (vs || []).map(meVoice).sort((a, b) => rankOf(a) - rankOf(b));

  const vm = Vue.createApp({
    components: {JianpuScore: window.JianpuScore},
    data() {
      const tempo = Number(D.score.meta.tempo) || 0, sung = Number(D.sungBpm) || 0;   // 谱上标的速度、这次唱的速度
      const svs = D.svs || {status: "none", voices: []};
      svs.voices = sortVoices(svs.voices);
      return {score: D.score, parts: D.parts || [], partLabel: D.partLabel || "", partOrder: D.partOrder || 0, marks: D.marks, spans: D.slips || [], sel: null, playing: null, hlBar: -1, hlFrac: -1, mode: null, what: "", recRate: 1, recT: 0, recDur: 0, sing: D.kind === "lyrics" ? "lyr" : "sol",
              bpm: sung || tempo || 75, tempo, sung, one: D.sungOne ? "mine" : (D.pitch ? D.pitch.rec.female : "high"), countIn: true,   // 默认：推荐的高度（10-24，pitch_fit）
              hasAudio: !!D.audio, dlOrig: D.dlOrig || "", dlScore: D.dlScore || "", sungOne: D.sungOne, svs, timbre: "voice:female", scoreOnly: !!D.scoreOnly, dlBusy: false, dlMsg: "", dlName: "",
              varAsked: {}, varErr: {}, paused: false, varSince: {}, nowTick: Date.now() / 1000,          // 已经请服务器做的（10-23；10-27 起记下请的时间）、服务器不肯做的
              withParts: false,                                       // 合唱谱：其他声部一起放（11-03，默认不放）
              meta: D.meta || "", title: D.title || "", legendHtml: D.legendHtml || "", hintHtml: D.hintHtml || ""};
    },
    created() {
      this.synth = new P.Synth();
      setInterval(() => { if (this.aiVarState === "pending") this.nowTick = Date.now() / 1000; }, 1000);   // 进度条每秒走一格
      this.rec = D.audio ? new P.Recording(D.audio) : null;
      this.ai = {};                                           // AI 示范的播放器，按声音 id
      // 每小节里"第几个有音高的音"→ 小节里第几个音
      this.pitched = this.score.bars.map(b => b.notes.map((n, ni) => [n, ni]).filter(x => x[0].d !== "0").map(x => x[1]));
      this.tl = sortTl(D.timeline);
      this.svsTl = sortTl(this.svs.timeline);
      // 我唱的每个音在录音里从第几秒开始："小节-第几遍-第几个有音高的音" → 秒（放示范时曲线上的竖线、点谱上的音时曲线滚过去，10-30）
      this.recAt = {};
      this.tl.forEach(e => { if (e[2] >= 0) this.recAt[e[0] + "-" + e[1] + "-" + e[2]] = e[3]; });
      this.pickDefault();
      // 还没请（"none"）也接着问一会儿（10-27）：分析标成完成以后，后台要先整理录音、过几秒才请 AI 示范，这几秒里打开页面就一直没有 AI 声音
      if (this.svs.status === "pending" || this.svs.status === "working" || (this.svs.status === "none" && !D.scoreOnly)) this.poll();
    },
    computed: {
      // 速度选项：整十的几档，加上谱上的、这次唱的、当前选的（不在选项里的话下拉框会显示空白）
      bpms() { const s = new Set([50, 60, 70, 80, 90, 100, 110, 120, this.bpm]); if (this.tempo) s.add(this.tempo); if (this.sung) s.add(this.sung); return [...s].sort((a, b) => a - b); },
      // 示范速度旁边的说明：我唱速度 / 谱上；"我的录音速度"不是原速时，联动出来的那个写"我唱速度的 1.25 倍"（10-21）
      bpmNote() {
        const r = this.recRate, linked = this.hasAudio && this.sung && r !== 1 ? Math.round(this.sung * r) : null;
        return b => [b === this.sung ? T(this.scoreOnly ? "原声速度" : "我唱速度") : "", b === linked ? T("我唱速度的 {r} 倍", {r}) : "", b === this.tempo ? T("谱上") : ""].filter(x => x).join(T("，"));
      },
      key() { return this.score.meta.key || "C"; },
      keyLabel() { const k = this.key; return "1=" + (k.endsWith("b") ? "♭" + k[0] : k.endsWith("#") ? "♯" + k[0] : k); },
      // 男声还是女声：看唱的人的"1"离谱上调号的哪一组近（女声一般比男声高一个八度）；没测到就按"1"的高度选项
      gender() {
        if (D.pitch) {                                  // 10-24：看旋律的中间落在哪——高过中央 C 一点的是女声的音区，低的是男声
          const m = this.oneMidi(this.one);
          if (m != null) return m + D.pitch.med >= 60.5 ? "female" : "male";
        }
        const hz = this.one === "mine" && this.sungOne ? this.sungOne : /^[ud]\d+$/.test(this.one) ? this.oneHz : null;   // 选了"其他高度"：看那个"1"离哪一组近
        if (!hz) return this.one === "low" ? "male" : "female";
        const lo = P.keyHz(this.key, 3), hi = P.keyHz(this.key, 4);
        return Math.abs(Math.log(hz / lo)) < Math.abs(Math.log(hz / hi)) ? "male" : "female";
      },
      oneHz() {
        if (this.one === "mine" && this.sungOne) return this.sungOne;
        return P.keyHz(this.key, 4) * Math.pow(2, oneShift(this.one) / 12);
      },
      // "1"的高度下拉框（10-24）：合适的放最上面（女声、男声两组都列，现在选的声音那组在前），★ 是推荐的；
      // 然后是谱上的调，其余从高到低。每个高度只出现一次；一共 30 项（有录音再加"我唱的"）
      oneGroups() {
        const all = [5, 4, 3, 2, 1, 0].concat(Array.from({length: 24}, (_, i) => -(i + 1))).map(shiftName);
        const used = new Set(), groups = [];
        const add = (label, items, rec) => {
          items = items.filter(o => !used.has(o)); items.forEach(o => used.add(o));
          if (items.length) groups.push({label, items: items.map(o => ({value: o, rec: o === rec}))});
        };
        if (this.sungOne) add(T("我唱的高度"), ["mine"]);
        const pf = D.pitch;
        if (pf) {
          // 女声、男声合适的两组都列（10-24 负责人要的）：现在选的声音那一组排前面
          const own = this.aiVoice && this.aiVoice.id !== "clone" ? (this.aiVoice.male ? "male" : "female") : this.isVoice ? this.voiceGender : "female";
          const kinds = own === "male" ? ["male", "female"] : ["female", "male"];
          kinds.forEach(k => add(k === "male" ? T("合适的高度（男声）") : T("合适的高度（女声）"), pf.fits[k], pf.rec[k]));
        }
        add(T("谱上的调"), ["high", "low"]);
        add(T("其他高度"), all);
        return groups;
      },
      isAI() { return this.timbre.startsWith("ai:"); },
      // 电子人声（浏览器当场合成，不用预制）：女、男两个都列出来（10-24）；以前只有一个，男女按旋律自动定
      isVoice() { return this.timbre.startsWith("voice"); },
      voiceGender() { return this.timbre === "voice:male" ? "male" : "female"; },
      mainVoices() { return (this.svs.voices || []).filter(v => rankOf(v) <= 1); },     // 克隆本人的、主 AI 歌手
      moreVoices() { return (this.svs.voices || []).filter(v => rankOf(v) > 1); },      // 更多 AI 歌手（试听用）
      aiVoice() { return this.isAI ? (this.svs.voices || []).find(v => "ai:" + v.id === this.timbre) || null : null; },
      // 示范说明（10-21）：跟着下拉框变，一行——现在听到的是什么、署名（有的声音按许可必须署名）、下载是什么格式
      demoTip() {
        const v = this.aiVoice;
        if (v) {
          const who = v.id === "clone" ? T("克隆我自己的声音") : noPrefix(v.label);
          const what = this.aiLyr ? T("唱词") : T("唱谱（哆来咪）");
          const pitch = T("“1”的高度：{x}", {x: this.oneLabel(this.one)});
          return who + T("，") + what + T("，") + pitch + T("。") + v.credit + T("。下载是 MP3，按谱上的速度。");
        }
        if (this.isAI) return null;
        const tail = T("浏览器现场合成。下载是 WAV，按现在选的速度和“1”的高度。");
        return (this.isVoice ? T("电子人声（{g}），只唱音高、不唱字。", {g: T(this.voiceGender === "male" ? "男" : "女")}) : T("钢琴。")) + tail;
      },
      hasLyrDemo() { return (this.svs.voices || []).some(v => v.lyr_url); },          // 有唱歌词的示范吗
      // 选的这个 AI 声音没有唱词版时，"示范唱"不藏起来（藏起来像页面少了东西），变灰、写明为什么（10-21）
      scoreHasLyrics() { return (this.score.bars || []).some(b => (b.lyrics || []).some(l => (l || []).some(t => t && t !== "-" && t !== "_"))); },
      noLyrWhy() {
        if (!this.scoreHasLyrics) return T("这份谱子没有歌词");
        if (this.hasLyrDemo && this.svs.status === "done") return T("这个声音只会唱谱");
        return T("唱歌词的示范还没做好");
      },
      // 这个 AI 声音唱不唱歌词：选了"唱词"，而且有唱词版，或者能现做（can_lyr：中文声音包、谱子有歌词）
      aiLyr() { const v = this.aiVoice; return !!(v && this.sing === "lyr" && (v.lyr_url || v.can_lyr)); },
      aiUrl() {
        const v = this.aiVoice; if (!v) return null;
        const lyr = this.aiLyr;
        if (!this.aiOne && (!lyr || v.lyr_url)) return v.lazy ? null : (lyr ? v.lyr_url : v.url);      // 原来就做好的（lazy：还没做）
        return (v.vars || {})[(this.aiOne || this.aiDefaultOne) + (lyr ? "_lyr" : "")] || null;   // 现做的；还没做好：null（不能放、不能下载，显示"正在做"）
      },
      // AI 声音的"“1”的高度"（10-23）：三种选法和电子人声一样；选的不是这个声音原来的高度，就请服务器按新高度重做一份（约一分钟），做好的留着
      // 示范现在用什么放（10-23）：放的时候这个变了（换声音、唱谱 / 唱词、"1"的高度、新高度做好了），马上换，不用停下重放
      liveKey() { return this.isAI ? "ai|" + (this.aiUrl || "") : "syn|" + this.timbre + "|" + this.oneHz; },
      aiDefaultOne() { return (this.aiVoice && this.aiVoice.one) || (this.sungOne ? "mine" : "high"); },
      // "1"的高度是整首歌的一个设置（10-23 你定的规则）：钢琴、电子人声、所有 AI 声音共用，换声音不改高度，改高度大家一起变。
      // aiOne：选的高度不是这个 AI 声音原来做的那份时，要现做的高度；原来那份就是这个高度时是 null
      aiOne() {
        if (!this.aiVoice || this.one === this.aiDefaultOne) return null;
        const a = this.oneMidi(this.one), b = this.oneMidi(this.aiDefaultOne);
        return a != null && b != null && Math.round(a) === Math.round(b) ? null : this.one;   // 同一个音高（mine 和它四舍五入后的名字）：用做好的那份
      },
      // 唱的人这首歌的音区像女声还是男声（和示范后台 pitch_fit.singer_kind 一样）：克隆声音算这一种
      singerKind() {
        const pf = D.pitch, m = this.oneMidi("mine");
        return pf && m != null ? (Math.round(m) + pf.med >= 60.5 ? "female" : "male") : "female";
      },
      // 现在的高度对这个 AI 声音不合适（旋律超出它舒服的音区）：提醒一句，给一个"改用推荐"的按钮（不悄悄换，10-24）
      fitHint() {
        const pf = D.pitch, v = this.aiVoice || (this.isVoice ? {male: this.voiceGender === "male", label: T("电子人声（{g}）", {g: T(this.voiceGender === "male" ? "男" : "女")})} : null);
        if (!v || v.id === "clone" || !pf || this.one === "mine") return null;
        const k = v.male ? "male" : "female", [lo, hi] = pf.ranges[k], m = this.oneMidi(this.one);
        const rec = pf.rec[k];
        if (m == null || rec === this.one) return null;
        const top = m + pf.hi, bottom = m + pf.lo, name = this.aiVoice ? noPrefix(v.label).replace(/\s*[（(].*$/, "") : v.label;   // "Keiro（男，偏高）" → "Keiro"；电子人声保留"（男）"
        const text = top > hi ? T("对 {v} 偏高（最高到 {n}）。", {v: name, n: midiName(top)})
                   : bottom < lo ? T("对 {v} 偏低（最低到 {n}）。", {v: name, n: midiName(bottom)}) : "";
        return text ? {text, rec, recLabel: this.oneLabel(rec)} : null;
      },
      aiVarKey() {                                      // 要现做的那一份的名字（和服务器上 svs_var_ 的一样）；不用现做是 ""
        const v = this.aiVoice;
        if (v && v.lazy && !this.aiOne && !this.aiLyr) return v.id + "_base";        // 一开始没做的声音，按原来的高度做
        if (!v || (!this.aiOne && !(this.aiLyr && !v.lyr_url))) return "";
        return v.id + "_" + (this.aiOne || this.aiDefaultOne) + (this.aiLyr ? "_lyr" : "");
      },
      aiVarState() {                                    // null / "pending" 正在做 / "failed" 没做成
        const k = this.aiVarKey; if (!k || this.aiUrl) return null;
        if ((this.svs.var_pending || []).includes(k)) return "pending";
        if ((this.svs.var_failed || []).includes(k) || this.varErr[k]) return "failed";
        return this.varAsked[k] ? "pending" : null;
      },
      sentSep() { return EN ? " " : ""; },               // 两句话之间：英文空一格，中文不空
      // 进度条（10-23）：服务器估的一共要多久、已经等了多久；还没收到估计时先按 0
      varProgress() {
        const k = this.aiVarKey, e = (this.svs.var_eta || {})[k];
        if (this.aiVarState !== "pending" || !e) return null;
        const since = this.varSince[k] || (this.nowTick - e.elapsed), spent = Math.max(0, this.nowTick - since);
        return {pct: Math.min(95, Math.round(100 * spent / Math.max(1, e.est))), left: Math.max(0, Math.round(e.est - spent))};
      },
      info() {
        if (!this.sel || this.sel.ni < 0) return null;
        const bar = this.score.bars[this.sel.bi], n = bar.notes[this.sel.ni];
        const head = T("第 {b} 小节 第 {n} 个音：谱上是 {note}", {b: this.sel.bi + 1, n: this.sel.ni + 1, note: n.d === "0" ? T("休止符") : name(n)});
        if (n.d === "0" || this.scoreOnly) return {head, rows: []};       // 只有谱子（没有录音）：没有测量数据
        let k = 0; for (let i = 0; i < this.sel.ni; i++) if (bar.notes[i].d !== "0") k++;
        const ms = this.marks[(this.sel.bi + 1) + "-" + k] || [];
        let rows = ms.map(m => {
          const p = ms.length > 1 ? T("第 {p} 遍：", {p: m.pass_}) : "";
          if (m.uni) return p + T("钢琴和我唱的是同一个音，分不出哪份是我的，没法单独评判");
          if (m.hz === null) return p + T("没测到（可能唱得太轻、被杂音盖住，或者漏唱了）");
          // 调突然变了（10-27，notes.csv）：偏差是和旁边几小节比的，说清楚和谁比（和曲线 curve.js 一样的话）
          // 10-28 起"和旁边几小节比"另存（m.sdev），m.idev 是和这一段自己比（准不准按它）；以前的没有 sdev，m.idev 就是
          const sv = m.sdev !== null && m.sdev !== undefined ? m.sdev : m.idev;
          const x = {x: m.idev === null ? "" : Math.abs(m.idev).toFixed(2)}, xs = {x: sv === null ? "" : Math.abs(sv).toFixed(2)};
          const slip = !m.slip || m.slip === "回原调" || sv === null ? "" : m.slip === "比前后"
            ? T(sv > 0 ? "比前后几小节高了 {x} 个半音（这一段调突然变了）" : "比前后几小节低了 {x} 个半音（这一段调突然变了）", xs)
            : T(sv > 0 ? "比前面几小节高了 {x} 个半音（调突然升了）" : "比前面几小节低了 {x} 个半音（调突然掉了）", xs);
          // 准不准由网站算好（m.g，summary.note_grade，10-28：和谱子颜色、"唱准"扣分一个标准）；偏了写出几个半音（两位小数）
          const off = m.g ? m.g === "off" || m.g === "bad" : m.idev !== null && Math.abs(m.idev) >= 0.55;
          const bad = m.g ? m.g === "bad" : m.idev !== null && Math.abs(m.idev) >= 1.1;
          let t = p + (m.g === "short" ? T("太短（不到 0.15 秒），听不出高低，不算") : m.g === "glitch" ? T("这一小节测得不可靠，不算")
                       : !off ? T("唱准了 ✓") : T("比该唱的" + how(m.idev)) + T("（{x} 个半音）", x)) + (slip ? T("；") + slip : "");
          if (bad && STEP[n.d] !== undefined) {
            const like = likeName(STEP[n.d] + 12 * n.oct + (n.acc === "#" ? 1 : n.acc === "b" ? -1 : 0) + m.idev, m.idev > 0);
            if (like !== name(n)) t += T("（像唱成了 {x}）", {x: like});
          }
          if (m.slip === "回原调") t += T("；前面几小节的调唱偏了，到这里一下子回来了");
          else if (!slip && m.dev !== null && m.idev !== null && Math.abs(m.dev - m.idev) > 0.7)
            t += T("；另外这一段整体唱{how}（心里的“1”跑了）", {how: T(how(m.dev - m.idev))});
          if (m.sp) t += T(m.sp === "hi" ? "；唱稳扣分：比你平常唱这个音高了 {x} 个半音" : "；唱稳扣分：比你平常唱这个音低了 {x} 个半音", {x: (m.spd || 0).toFixed(2)});   // 谱上紫色 ↑↓（11-04）
          if (m.rt) t += m.rt === "ok" ? T("；节奏：长短也准 ✓")                       // 节奏（谱上几拍、实际约几拍，已扣掉整体快慢）
            : T("；节奏：{lw}，谱上{exp}，唱了约 {act} 拍", {lw: T(m.rt === "long" ? "唱长了" : "唱短了"), exp: beatName(m.eb), act: m.rb.toFixed(1)});
          return t;
        });
        if (!ms.length) rows = [T("这个音没有分析到（可能不在唱的那几小节里）")];
        return {head, rows};
      },
      selPasses() { return this.sel ? this.passesOf(this.sel.bi) : []; },
      // "其他声部一起放"现在放不了的原因（11-03）：AI 示范的 MP3 要靠 svs.timeline 和速度对齐，旧的示范没有就不放（不放比放得对不齐好）
      partsOffWhy() { return this.isAI && !((this.svs.timeline || []).length && this.svs.bpm) ? T("这个示范对不齐") : ""; },
    },
    watch: {
      liveKey(n, o) { if (n !== o && (this.mode === "demo" || this.mode === "ai")) this.liveSwitch(); },
      // 放着的时候勾上 / 去掉"其他声部一起放"（11-03）：钢琴、电子人声从正在唱的那一小节重排（不再数一小节）；AI 示范直接加上 / 停掉跟着放的钢琴
      withParts() {
        if (this.mode === "ai") { this.makeFollower(); return; }
        if (this.mode !== "demo") return;
        const bi = this.playing ? this.playing.bi : null, ci = this.countIn;
        this.stop(); this.countIn = false; this.playDemo(bi, false); this.countIn = ci;
      },
      timbre(n, o) { this.dlMsg = ""; this.reoctave(n, o); this.$nextTick(() => this.requestVar()); }, sing() { this.dlMsg = ""; this.requestVar(); },
      one() {
        this.dlMsg = "";
        if (this._reoct) this._reoct = false;            // 换声音带着换的八度：不停下来，由 liveKey 接着放
        else if (this.mode === "ai") this.stop();
        this.$nextTick(() => this.requestVar());
      }, bpm() { this.dlMsg = ""; this.liveTempo(); },
      // "我的录音速度"和示范的"速度"联动（10-21）：录音放慢到几倍，示范的每分钟拍数也乘几倍，两边一样快，方便对照；
      // 记住没取整的"原速时的拍数"，来回切换不会越取整越偏（59 → 0.5 倍 30 → 原速 还是 59）；中间自己改过"速度"，就从新的算起
      recRate(n, o) {
        if (!this._bpmBase || Math.round(this._bpmBase * o) !== this.bpm) this._bpmBase = this.bpm / o;
        this.bpm = Math.max(20, Math.round(this._bpmBase * n));
        // 正在放我的录音：马上按新的倍速放（音高不变），不用停下重来（10-21）
        if (this.mode === "rec" && this.rec && this.rec.playing) this.rec.setRate(n);
      },
    },
    methods: {
      // 示范放到一半改速度（10-21）：AI 示范（MP3）直接改播放倍速；电子人声、钢琴是开头就把每个音排好的，没法中途变速，
      // 从正在唱的那一小节按新速度接着放（不再数一小节）
      liveTempo() {
        if (this.mode === "ai" && this.aiCur && this.aiCur.playing) {
          const base = this.svs.bpm || this.bpm;
          this.aiCur.setRate(Math.max(0.25, Math.min(4, this.bpm / base)));
        } else if (this.mode === "demo") {
          const bi = this.playing ? this.playing.bi : null, ci = this.countIn;
          this.stop(); this.countIn = false; this.playDemo(bi, false); this.countIn = ci;
          return;
        } else return;
        this.what = this.what.replace(/\d+ (拍\/分|BPM)/, T("{n} 拍/分", {n: this.bpm}));
      },
      // 放示范时换了声音（10-23 你说换了不起作用、要停下重放）：
      //   AI 声音之间（含唱谱 / 唱词、换了"1"的高度）：所有 AI 示范按同一份时间做的，接着同一秒放；暂停着就还暂停着，继续时用新的
      //   AI 和电子人声 / 钢琴之间、电子人声和钢琴之间：从正在唱的那一小节、用新的声音接着放（不再数一小节）
      //   换到的高度还在做：先停下，浅蓝框里写着"正在做"
      liveSwitch() {
        const url = this.aiUrl;
        if (this.mode === "ai" && this.isAI && url && !this.aiTimer && this.aiCur) {
          const old = this.aiCur, t = old.audio.currentTime || 0, to = this.aiTo;
          old.stop();
          if (!this.ai[url]) this.ai[url] = new P.Recording(url);
          const rec = this.ai[url]; this.aiCur = rec;
          const base = this.svs.bpm || this.bpm, rate = Math.max(0.25, Math.min(4, this.bpm / base));
          const go = () => rec.play(t, to, x => this.aiTime(rec, x), () => this.stop(), rate);
          this.what = T("正在播放 AI 示范：{v}", {v: this.aiVoice.label}) + T("，") + T("{n} 拍/分", {n: this.bpm});
          this.makeFollower();                             // 换了声音，"1"的高度可能也换了：跟着放的其他声部按新的高度重排
          if (this.paused) this.aiWait = go; else go();
          return;
        }
        const bi = this.playing ? this.playing.bi : (this.hlBar >= 0 ? this.hlBar : null), ci = this.countIn;
        this.stop();
        if (this.isAI && !url) { this.requestVar(); return; }
        this.countIn = false; this.playDemo(bi, false); this.countIn = ci;
      },
      // 默认用 AI 示范：有克隆的就用克隆的，否则用 AI 歌手，都没有用电子人声
      pickDefault() {
        if (this.mode) return;
        const ids = (this.svs.voices || []).map(v => v.id);
        this.timbre = ids.includes("clone") ? "ai:clone" : ids.includes("fixed") ? "ai:fixed" : "voice:" + this.gender;
      },
      applySvs(s) {                                      // 服务器说的示范情况换上；记下每一份现做的是什么时候开始等的（用本机时间，免得两边时钟不一样）
        s.voices = sortVoices(s.voices);
        const now = Date.now() / 1000, since = Object.assign({}, this.varSince);
        Object.entries(s.var_eta || {}).forEach(([k, e]) => { if (!since[k]) since[k] = now - e.elapsed; });
        this.varSince = since;
        this.svs = s; this.svsTl = sortTl(s.timeline);
        // 请过的这一份，服务器那边既没在做、没做好、也没失败（10-27：重新分析时后台把排着的请求作废了，网页还一直写"正在排队"）：
        // 过 15 秒再请一次，最多再请 3 次
        const k = this.aiVarKey, t = this.varAsked[k];
        if (k && t && !this.aiUrl && !(s.var_pending || []).includes(k) && !(s.var_failed || []).includes(k) && now - t > 15) {
          this._reask = this._reask || {};
          if ((this._reask[k] = (this._reask[k] || 0) + 1) <= 3) {
            const a = Object.assign({}, this.varAsked); delete a[k]; this.varAsked = a;
            this.$nextTick(() => this.requestVar());
          } else this.varErr = Object.assign({}, this.varErr, {[k]: true});
        }
      },
      poll() {
        if (this._polling) return;
        this._polling = true;
        let n = 0;
        const tick = () => {
          fetch("/job/" + D.jid + "/svs").then(r => r.json()).then(s => {
            const had = (this.svs.voices || []).length;
            this.applySvs(s);
            if (s.voices.length !== had && !this.mode) this.pickDefault();
            if ((s.status === "pending" || s.status === "working" || (s.status === "none" && n < 30) || (s.var_pending || []).length || this.aiVarState === "pending") && ++n < 400) setTimeout(tick, (s.var_pending || []).length ? 2000 : 5000);   // 有现做的：2 秒问一次，做好了马上换上
            else this._polling = false;
          }).catch(() => { if (++n < 120) setTimeout(tick, 10000); else this._polling = false; });
        };
        setTimeout(tick, 4000);
      },
      // "1"的高度的名字（钢琴、电子人声、AI 声音共用；10-23 改成写绝对音高：1=♭B4（466 Hz），免得"女声 / 男声"看不出差一个八度）
      oneMidi(o) {
        if (o === "mine") return this.sungOne ? 69 + 12 * Math.log2(this.sungOne / 440) : null;
        return 60 + (P.PC[this.key] || 0) + oneShift(o || "high");
      },
      // "1"的高度的名字（10-24）：1=♭B3（233 Hz）· 旋律 C4–D5——Hz 是"1"本身，旋律最低到最高最直观（唱不唱得上去一看就知道）
      oneLabel(o) {
        const m = this.oneMidi(o);
        if (m == null) return T(this.scoreOnly ? "原声的“1”" : "我唱的“1”");
        const hz = Math.round(440 * Math.pow(2, (m - 69) / 12)), pf = D.pitch;
        const head = o === "mine" ? T(this.scoreOnly ? "原声的“1”（{hz} Hz，约 {note}）" : "我唱的“1”（{hz} Hz，约 {note}）", {hz, note: midiName(m)}) : T("1={note}（{hz} Hz）", {note: midiName(m), hz});
        return pf ? head + T(" · 旋律 {lo}–{hi}", {lo: midiName(m + pf.lo), hi: midiName(m + pf.hi)}) : head;
      },
      // 这个声音（下拉框里的值）唱女声还是男声的音区：克隆按唱的人；电子人声按选的男 / 女；钢琴跟女声
      kindOf(t) {
        t = t || "";
        if (t === "ai:clone") return this.singerKind;
        if (t.startsWith("ai:")) { const v = (this.svs.voices || []).find(x => "ai:" + x.id === t); return v && v.male ? "male" : "female"; }
        return t === "voice:male" ? "male" : "female";
      },
      // 同一个调（比谱上高 s 个半音，模 12），这种声音唱哪个八度最合适（和 pitch_fit.octave_for 一样）
      octaveFor(kind, s) {
        const pf = D.pitch; if (!pf) return s;
        const [lo, hi] = pf.ranges[kind], c = (lo + hi) / 2;
        let best = null;
        for (let t = s - 36; t <= s + 36; t += 12) {
          if (t < -24 || t > 5) continue;
          const over = Math.max(0, lo - (pf.base + t + pf.lo)) + Math.max(0, (pf.base + t + pf.hi) - hi), dist = Math.abs(pf.base + t + pf.med - c);
          if (!best || over < best[0] || (over === best[0] && dist < best[1])) best = [over, dist, t];
        }
        return best ? best[2] : s;
      },
      // 换声音（10-24 负责人定：调共用、八度跟声音走）：女声 ↔ 男声时，调不变、换到那种声音合适的八度；
      // 回到和唱的人同一种的声音（或克隆）时，调和"我唱的"一样就回到"我唱的'1'"。同一种声音之间换，高度不动
      reoctave(n, o) {
        const pf = D.pitch; if (!pf || !o) return;
        const kn = this.kindOf(n), ko = this.kindOf(o);
        const sm = this.sungOne ? Math.round(this.oneMidi("mine") - pf.base) : null;
        const s = this.one === "mine" ? sm : oneShift(this.one);
        if (s == null) return;
        let next;
        if (sm != null && (n === "ai:clone" || kn === this.singerKind) && ((s - sm) % 12 + 12) % 12 === 0) next = "mine";
        else if (kn === ko && this.one !== "mine") return;
        else if (this.one === "mine" && kn === this.singerKind) return;
        else next = shiftName(this.octaveFor(kn, s));
        if (next !== this.one) { this._reoct = true; this.one = next; }
      },
      oneShort(o) { const m = this.oneMidi(o); return m == null ? T(this.scoreOnly ? "原声的“1”" : "我唱的“1”") : "1=" + midiName(m); },   // 文件名里用
      // 下拉框里一项的文字：★ 推荐；AI 声音上做好了的 ▶、没做过的"约半分钟"
      oneOption(it) {
        let t = (it.rec ? "★ " : "") + this.oneLabel(it.value) + (it.rec ? T("（推荐）") : "");
        const v = this.aiVoice;
        if (v && v.can_one) {
          const lyr = this.aiLyr, def = it.value === this.aiDefaultOne;
          const made = (def && !v.lazy && (lyr ? v.lyr_url : v.url)) || (v.vars || {})[it.value + (lyr ? "_lyr" : "")];
          t += made ? "  ▶" : T("  约半分钟");
        }
        return t;
      },
      requestVar() {                                    // 换了高度、这份还没有：请服务器做（同一份只请一次），然后轮询
        const v = this.aiVoice;
        const k = this.aiVarKey;
        if (!v || !k || this.aiUrl || !v.can_one) return;
        if (!this.varAsked[k]) {
          this.varAsked = Object.assign({}, this.varAsked, {[k]: Date.now() / 1000});
          fetch("/job/" + D.jid + "/svs_one", {method: "POST", headers: {"Content-Type": "application/json"},
                body: JSON.stringify({voice: v.id, one: this.one, lyr: this.aiLyr})})
            .then(r => { if (!r.ok && r.status !== 409) this.varErr = Object.assign({}, this.varErr, {[k]: true}); return fetch("/job/" + D.jid + "/svs"); })   // 服务器说做不了：显示"没能做出来"，不一直写"正在排队"
            .then(r => r.json()).then(st => this.applySvs(st)).catch(() => {});   // 请求放好了马上问一次，进度条就有了时间
        }
        this.poll();
      },
      pick(p) {
        this.sel = (this.sel && this.sel.bi === p.bi && this.sel.ni === p.ni) ? null : p;
        const i = this.sel ? (this.pitched[p.bi] || []).indexOf(p.ni) : -1;   // 点谱上的音：曲线滚到我唱这个音的地方、这个音闪一下（10-30）
        if (i >= 0 && window.CurveView && !this.mode) { const r = this.recOf(p.bi + 1, 1, i); if (r !== null) window.CurveView.focus(r); }
      },
      recOf(bar, pass, i) {                                  // 我唱这个音从第几秒开始；这一遍没唱就找第一遍、再找别的遍；都没有是 null
        for (const p of [pass, 1, 2, 3]) { const r = this.recAt[bar + "-" + p + "-" + i]; if (r !== undefined) return r; }
        return null;
      },
      // 放示范时曲线上的竖线（10-30 你同意的设计）：示范唱到哪个音，竖线就跳到我唱这个音的地方，在这个音里按示范的进度往前滑；
      // 前奏、间奏（示范有、我不唱）等在下一个要唱的音前面；我没唱到、没测到的音停在那个小节开头、变淡（curve.js 的 CurveView.demo）
      demoCursor(tl, k, t) {
        if (!window.CurveView || k < 0) return;
        let j = k;
        while (j < tl.length && tl[j][2] < 0) j++;
        const e = tl[j];
        if (!e) return;
        const nx = tl[j + 1], frac = j === k && nx && nx[3] > e[3] ? Math.max(0, Math.min(1, (t - e[3]) / (nx[3] - e[3]))) : 0;
        window.CurveView.demo(this.recOf(e[0], e[1], e[2]), frac, e[0], e[1], j !== k);
      },
      demoNote(bi, ni) {                                     // 电子人声、钢琴（浏览器现场合成）：只知道唱到哪个音，竖线跳到我唱这个音的开头
        const i = (this.pitched[bi] || []).indexOf(ni);
        if (window.CurveView && i >= 0) window.CurveView.demo(this.recOf(bi + 1, 1, i), 0, bi + 1, 1, false);
      },
      passesOf(bi, tl) { return [...new Set((tl || this.tl).filter(e => e[0] === bi + 1).map(e => e[1]))].sort(); },
      barRange(bi, pass, tl) {
        tl = tl || this.tl;
        const idx = tl.map((e, i) => [e, i]).filter(x => x[0][0] === bi + 1 && x[0][1] === pass).map(x => x[1]);
        if (!idx.length) return null;
        const last = idx[idx.length - 1];
        return {from: tl[idx[0]][3], to: last + 1 < tl.length ? tl[last + 1][3] : null};
      },
      stop() {
        this.synth.stop(); this.synth.resume(); this.rec && this.rec.stop(); Object.values(this.ai).forEach(r => r.stop()); this.dropFollower();
        clearTimeout(this.aiTimer); this.aiTimer = null; this.aiWait = null;
        this.mode = null; this.paused = false; this.playing = null; this.hlBar = -1; this.hlFrac = -1; this.what = ""; this.recT = 0; this.recDur = 0; curveCursor(null);
      },
      // 暂停 / 继续（10-23 你要的：所有的播放都能暂停）：录音和 AI 示范是 MP3，直接停在这里；电子人声、钢琴把音频时钟停下；
      // AI 示范前面"先数一小节"还没数完就暂停：继续时直接放 MP3
      togglePause() {
        if (!this.mode) return;
        const p = this.curPlayer();
        if (!this.paused) {
          if (this.aiTimer) { clearTimeout(this.aiTimer); this.aiTimer = null; }
          else if (p) p.pause();
          this.synth.pause();
          this.paused = true;
        } else {
          this.synth.resume();
          if (this.aiWait) { const go = this.aiWait; this.aiWait = null; go(); }
          else if (p) p.resume();
          this.paused = false;
        }
      },
      follow(t, tl, curve) {
        let lo = 0, hi = tl.length - 1, k = -1;
        while (lo <= hi) { const m = (lo + hi) >> 1; if (tl[m][3] <= t) { k = m; lo = m + 1; } else hi = m - 1; }
        if (k >= 0) {
          const e = tl[k];
          if (e[2] < 0) {                                       // 不唱的小节（前奏等）：灰底，一根灰竖线跟着伴奏走（10-27）
            const nx = tl[k + 1];
            this.playing = null; this.hlBar = e[0] - 1;
            this.hlFrac = nx && nx[3] > e[3] ? Math.max(0, Math.min(1, (t - e[3]) / (nx[3] - e[3]))) : 0;
          }
          else { this.hlBar = -1; this.hlFrac = -1; const ni = (this.pitched[e[0] - 1] || [])[e[2]]; if (ni !== undefined) this.playing = {bi: e[0] - 1, ni}; }
        }
        if (curve) curveCursor(t);
        else this.demoCursor(tl, k, t);                      // 放 AI 示范：曲线上的竖线按音走（10-30）
      },
      onRecTime(t) { this.recT = t; this.recDur = this.rec ? this.rec.duration : 0; this.follow(t, this.tl, true); },
      // 进度条：拖到哪就从哪播（录音和 AI 示范都行）；长的歌直接跳到想听的地方
      curPlayer() { return this.mode === "rec" ? this.rec : this.mode === "ai" ? this.aiCur : null; },
      seekTo(t) {
        const p = this.curPlayer();
        if (p && p.playing) { p.seek(t); this.recT = t; return; }
        if (this.mode === "ai" || (!this.mode && this.isAI && this.svs.status === "done")) { this.stop(); this.playAIFrom(t); return; }
        if (this.rec) { this.stop(); this.mode = "rec"; this.what = T(this.scoreOnly ? "正在播放：原声" : "正在播放：我唱的录音"); this.rec.play(t, null, x => this.onRecTime(x), () => this.stop(), this.recRate); }
      },
      skip(d) { const p = this.curPlayer(); if (p) this.seekTo(Math.max(0, (p.audio.currentTime || 0) + d)); },
      playAIFrom(t) {
        const v = this.aiVoice; if (!v) return;
        const url = this.aiUrl;
        if (!url) { this.requestVar(); return; }
        this.aiTo = null;
        if (!this.ai[url]) this.ai[url] = new P.Recording(url);
        const rec = this.ai[url]; this.aiCur = rec;                  // 正在放的 AI 播放器（−10 秒 / +10 秒要用；this.ai 按地址存，不按声音编号）
        const base = this.svs.bpm || this.bpm, rate = Math.max(0.25, Math.min(4, this.bpm / base));
        this.mode = "ai"; this.what = T("正在播放 AI 示范：{v}", {v: v.label});
        this.makeFollower();
        rec.play(t, null, x => this.aiTime(rec, x), () => this.stop(), rate);
      },
      fmt(t) { t = Math.max(0, Math.round(t || 0)); return Math.floor(t / 60) + ":" + String(t % 60).padStart(2, "0"); },
      // AI 示范放到第几秒（每一帧）：进度条、谱上的音、曲线上的竖线，还有跟着放的其他声部（11-03）
      aiTime(rec, t) {
        this.recT = t; this.recDur = rec.duration; this.follow(t, this.svsTl, false);
        if (this.follower) this.follower.tick(t, rec.audio.playbackRate || 1);
      },
      // 其他声部跟着 AI 示范的 MP3 放（11-03，JianpuPlayer.Follower）：按 MP3 里每小节的秒排好；高度和这个 AI 声音唱的"1"一样
      makeFollower() {
        this.dropFollower();
        if (!this.withParts || !this.parts.length || !this.isAI || this.partsOffWhy) return;
        const m = this.oneMidi(this.aiOne || this.aiDefaultOne);
        if (m == null) return;
        this.follower = new P.Follower(P.partsInTime(this.score, this.parts, this.svsTl, 60 / this.svs.bpm), 440 * Math.pow(2, (m - 69) / 12), 0.35);
      },
      dropFollower() { if (this.follower) { this.follower.stop(); this.follower = null; } },
      playRec(bi, pass, onlyBar) {
        if (this.mode) { const same = this.mode === "rec"; this.stop(); if (same && !onlyBar) return; }
        if (!this.rec) return;
        let from = 0, to = null;
        if (bi !== null && bi !== undefined) {
          const r = this.barRange(bi, pass || 1);
          if (!r) { this.what = T("这一小节没有分析到，没法播放"); return; }
          from = Math.max(0, r.from - 0.15); to = onlyBar ? r.to : null;
        }
        this.mode = "rec";
        this.what = onlyBar ? T(this.scoreOnly ? "正在播放：原声第 {b} 小节" : "正在播放：我唱的第 {b} 小节", {b: bi + 1}) + (this.passesOf(bi).length > 1 ? T("（第 {p} 遍）", {p: pass}) : "") : T(this.scoreOnly ? "正在播放：原声" : "正在播放：我唱的录音");
        this.rec.play(from, to, t => this.onRecTime(t), () => this.stop(), this.recRate);
      },
      playDemo(bi, onlyBar) {
        if (this.isAI) { this.playAI(bi, onlyBar); return; }
        if (this.mode) { const same = this.mode === "demo"; this.stop(); if (same && !onlyBar) return; }
        // 其他声部一起放（11-03）：我不唱、别的声部在唱的小节也占时间（听得到别人唱），别的声部用电钢琴、轻一点，和我的声部同一个时钟
        const withP = this.withParts && this.parts.length > 0;
        const restIf = withP ? i => this.parts.some(p => p.bars[i] && !p.bars[i].mute) : null;
        let seq = P.expand(this.score, restIf), acc = withP ? P.partsInBeats(this.score, this.parts, restIf) : null, skipped = 0, upto = null;
        if (bi !== null && bi !== undefined) {
          const first = seq.findIndex(x => x.bi === bi);
          skipped = seq.slice(0, Math.max(0, first)).reduce((a, x) => a + x.beats, 0);
          seq = seq.slice(first);
          if (onlyBar) { const end = seq.findIndex(x => x.bi !== bi); seq = end > 0 ? seq.slice(0, end) : seq; upto = seq.reduce((a, x) => a + x.beats, 0); }
        }
        if (acc) acc = acc.filter(n => n.at >= skipped - 1e-6 && (upto === null || n.at < skipped + upto - 1e-6)).map(n => ({at: n.at - skipped, dur: n.dur, semi: n.semi}));
        this.mode = "demo";
        this.what = T("正在播放示范") + (onlyBar ? T("：第 {b} 小节", {b: bi + 1}) : bi !== null && bi !== undefined ? T("（从第 {b} 小节开始）", {b: bi + 1}) : "") +
          T("，") + T("{n} 拍/分", {n: this.bpm});
        this.synth.play(seq, {bpm: this.bpm, oneHz: this.oneHz, bpb: Number(this.score.meta.beats_per_bar) || 4,
                              voice: this.isVoice ? this.voiceGender : null, acc, accGain: 0.3,
                              countIn: this.countIn && !onlyBar, onNote: (b, n) => { this.playing = {bi: b, ni: n}; this.demoNote(b, n); }, onEnd: () => this.stop()});
      },
      // AI 示范：服务器做好的 MP3，按谱上速度唱；换速度用播放器变速（不变调）。每个音什么时候开始由 svs.timeline 给
      playAI(bi, onlyBar, pass) {
        if (this.mode) { const same = this.mode === "ai"; this.stop(); if (same && !onlyBar) return; }
        const v = this.aiVoice; if (!v) return;
        const url = this.aiUrl;
        if (!url) { this.requestVar(); this.what = T("这个高度的示范还在做，好了就能听"); return; }
        if (!this.ai[url]) this.ai[url] = new P.Recording(url);
        const rec = this.ai[url]; this.aiCur = rec;                  // 正在放的 AI 播放器（−10 秒 / +10 秒要用；this.ai 按地址存，不按声音编号）
        const base = this.svs.bpm || this.bpm, rate = Math.max(0.25, Math.min(4, this.bpm / base));
        let from = 0, to = null;
        if (bi !== null && bi !== undefined) {
          const r = this.barRange(bi, pass || 1, this.svsTl) || this.barRange(bi, 1, this.svsTl);   // 整首唱了几遍（10-27）：示范只唱一遍，第几遍都放这一遍
          if (!r) { this.what = T("这一小节没有示范"); return; }
          from = Math.max(0, r.from - 0.1); to = onlyBar ? r.to : null;
        }
        this.mode = "ai"; this.aiTo = to;
        try { fetch("/job/" + D.jid + "/svs_pick", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({voice: v.id})}); } catch (e) { /* 记不上也没关系 */ }
        this.what = T("正在播放 AI 示范：{v}", {v: v.label}) + (onlyBar ? T("，第 {b} 小节", {b: bi + 1}) : bi !== null && bi !== undefined ? T("（从第 {b} 小节开始）", {b: bi + 1}) : "") +
          T("，") + T("{n} 拍/分", {n: this.bpm});
        const start = () => rec.play(from, to, t => this.aiTime(rec, t), () => this.stop(), rate);
        this.paused = false;
        this.makeFollower();
        if (this.countIn && !onlyBar) {                       // 先数一小节（用电子的"嗒"声），再放 MP3
          const bpb = Number(this.score.meta.beats_per_bar) || 4, ms = window.JianpuMeter.barBeats(bpb) * 60000 / this.bpm;
          this.synth.clicks(bpb, this.bpm);
          this.aiWait = () => { if (this.mode === "ai") start(); };   // 数的时候暂停了，继续时用它
          this.aiTimer = setTimeout(() => { this.aiTimer = null; this.aiWait = null; if (this.mode === "ai") start(); }, ms);
        } else start();
      },
      // 下载（10-20）：AI 声音下载服务器上的 MP3（按谱上的速度，选了唱词就是唱词版）；电子人声、钢琴在浏览器里按现在的速度、"1"的高度算出来，存成 WAV
      download() {
        if (/MicroMessenger/i.test(navigator.userAgent)) { this.dlMsg = T("微信里不能下载文件：点右上角 … 选“在浏览器打开”，再点“下载示范音频”。"); return; }
        const save = (url, name) => { const a = document.createElement("a"); a.href = url; a.download = name || ""; document.body.appendChild(a); a.click(); a.remove(); };
        const title = (this.score.meta.title || T("示范")).replace(/[\\/:*?"<>|\s]+/g, "_");
        // 存下来以后，旁边说"下载的是什么"（浏览器自己会提示下载完成，不用再说"已下载"）；换了声音、示范唱、速度就清掉（见 watch）
        // 拿到的是空的：电脑上装了 IDM 这类下载工具，它接管了下载、给浏览器一个空回应（204）——这时不存空文件，提示去它的窗口里下载
        const keep = (blob, name, what) => {
          if (!blob || !blob.size) { this.dlMsg = T("下载被电脑上的下载工具（比如 IDM）接管了：请在它弹出的窗口里点“开始下载”。"); return; }
          const u = URL.createObjectURL(blob); save(u, name); setTimeout(() => URL.revokeObjectURL(u), 60000);
          this.dlMsg = T("下载的是：{w}", {w: what}); this.dlName = name;
        };
        if (this.isAI) {                                       // 先整个取下来再存：直接点链接时有的浏览器不认服务器给的文件名（存成 fixed.txt）
          if (!this.aiUrl) return;
          const lyr = this.aiLyr;
          const name = (title + "_" + this.aiVoice.label + (lyr ? T("_唱词") : T("_唱谱")) + (this.aiOne ? "_" + this.oneShort(this.aiOne) : "")).replace(/[\\/:*?"<>|\s·()（）,，]+/g, "_").replace(/_+/g, "_") + ".mp3";
          const what = (this.aiVoice.id === "clone" ? T("克隆我自己的声音") : noPrefix(this.aiVoice.label)) + T("，") + (lyr ? T("唱词") : T("唱谱（哆来咪）")) +
            (this.aiOne ? T("，") + this.oneLabel(this.aiOne) : "") + T("，MP3，") + T("{n} 拍/分（谱上的速度）", {n: Math.round(this.svs.bpm || this.bpm)});
          this.dlBusy = true; this.dlMsg = "";
          fetch(this.aiUrl).then(r => { if (!r.ok) throw new Error(T("服务器回了 {n}", {n: r.status})); return r.blob(); })   // 不带 ?dl=1（附件下载）：文件名页面自己给，也少惊动下载工具
            .then(blob => keep(blob, name, what))
            .catch(e => { this.dlMsg = T("没能下载：") + (e && e.message || e); })
            .finally(() => { this.dlBusy = false; });
          return;
        }
        const g = T(this.voiceGender === "male" ? "男" : "女");
        const name = (title + "_" + (this.isVoice ? T("电子人声") + "_" + g : T("钢琴")) + "_" + this.bpm + T("拍每分")).replace(/\s+/g, "_") + ".wav";
        const what = (this.isVoice ? T("电子人声（{g}）", {g}) : T("钢琴")) + T("，WAV，") + T("{n} 拍/分", {n: this.bpm});
        this.dlBusy = true; this.dlMsg = "";
        new P.Synth().render(P.expand(this.score), {bpm: this.bpm, oneHz: this.oneHz, bpb: Number(this.score.meta.beats_per_bar) || 4,
                                                    voice: this.isVoice ? this.voiceGender : null})
          .then(blob => keep(blob, name, what))
          .catch(e => { this.dlMsg = T("没能生成音频：") + (e && e.message || e); })
          .finally(() => { this.dlBusy = false; });
      },
      T(s, v) { return T(s, v); },                            // 模板里用 {{ T('…') }}
      startBar() { return this.sel ? this.sel.bi : null; },
      playBar(bi, pass) {
        if (this.isAI) this.playAI(bi, true, pass); else this.playDemo(bi, true);
      },
    },
    template: `
<div>
  <!-- 两块（10-21）：上面"我的录音"（听我唱、我的录音速度、放录音时的进度），下面"示范"（听示范、声音、示范速度……），中间虚线 -->
  <div class="pl-block" v-if="hasAudio || scoreOnly">
    <div class="pl-title">{{ T(scoreOnly ? '原声录音' : '我的录音') }}</div>
    <div class="pl-bar">
      <button v-if="hasAudio" :class="['pl-btn', {on: mode === 'rec'}]" @click="playRec(startBar(), 1, false)">{{ mode === 'rec' ? T('■ 停止') : T(scoreOnly ? '▶ 听原声' : '▶ 听我唱') }}</button>
      <button v-if="!hasAudio" class="pl-btn" disabled>{{ T('▶ 听原声') }}</button><span v-if="!hasAudio" class="pl-none">{{ T('还没有原声录音') }}</span>
      <button v-if="mode === 'rec'" class="pl-btn pl-pause" @click="togglePause">{{ paused ? T('▶ 继续') : T('❚❚ 暂停') }}</button>
      <label v-if="hasAudio" :title="T('我的录音放快或放慢（音高不变），放的时候也能改；示范的速度会按同样比例跟着变，方便两边一起放慢对照')">{{ T('倍速') }} <select v-model.number="recRate">
        <option :value="0.5">{{ T('{r} 倍', {r: 0.5}) }}</option><option :value="0.75">{{ T('{r} 倍', {r: 0.75}) }}</option><option :value="1">{{ T('原速') }}</option><option :value="1.25">{{ T('{r} 倍', {r: 1.25}) }}</option><option :value="1.5">{{ T('{r} 倍', {r: 1.5}) }}</option><option :value="2">{{ T('{r} 倍', {r: 2}) }}</option></select></label>
    </div>
    <div class="pl-now" v-if="what && mode === 'rec'">{{ what }}{{ paused ? T('（已暂停）') : '' }}</div>
    <div class="pl-seek" v-if="mode === 'rec' && recDur">
      <button class="pl-btn small" @click="skip(-10)" :title="T('后退 10 秒')">{{ T('−10 秒') }}</button>
      <input type="range" min="0" :max="recDur" step="0.1" :value="recT" @input="seekTo(+$event.target.value)">
      <button class="pl-btn small" @click="skip(10)" :title="T('前进 10 秒')">{{ T('+10 秒') }}</button>
      <span class="pl-time">{{ fmt(recT) }} / {{ fmt(recDur) }}</span>
    </div>
    <div class="sv-dlrow" v-if="scoreOnly">
      <a v-if="dlOrig" class="pl-btn pl-dl" :href="dlOrig"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.5 17H6.8A4.3 4.3 0 0 1 6.4 8.4 5.6 5.6 0 0 1 17.3 7.6 4.7 4.7 0 0 1 17.6 17h-1.1"/><path d="M12 11.5v9"/><path d="M8.8 17.5l3.2 3.2 3.2-3.2"/></svg>{{ T('下载原声') }}</a>
      <span v-if="!dlOrig" class="pl-btn pl-dl pl-off"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.5 17H6.8A4.3 4.3 0 0 1 6.4 8.4 5.6 5.6 0 0 1 17.3 7.6 4.7 4.7 0 0 1 17.6 17h-1.1"/><path d="M12 11.5v9"/><path d="M8.8 17.5l3.2 3.2 3.2-3.2"/></svg>{{ T('下载原声') }}</span>
      <a v-if="dlScore" class="pl-btn pl-dl" :href="dlScore"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.5 17H6.8A4.3 4.3 0 0 1 6.4 8.4 5.6 5.6 0 0 1 17.3 7.6 4.7 4.7 0 0 1 17.6 17h-1.1"/><path d="M12 11.5v9"/><path d="M8.8 17.5l3.2 3.2 3.2-3.2"/></svg>{{ T('下载歌谱') }}</a>
    </div>
  </div>
  <div class="pl-block" :class="{'pl-block2': hasAudio || scoreOnly}">
    <div class="pl-title">{{ T('示范') }}</div>
    <div class="pl-bar">
      <button :class="['pl-btn', {on: mode === 'demo' || mode === 'ai'}]" @click="playDemo(startBar(), false)">{{ (mode === 'demo' || mode === 'ai') ? T('■ 停止') : T('▶ 听示范') }}</button>
      <button v-if="mode === 'demo' || mode === 'ai'" class="pl-btn pl-pause" @click="togglePause">{{ paused ? T('▶ 继续') : T('❚❚ 暂停') }}</button>
      <label class="pl-voice" :title="T('示范用什么声音唱')"><select v-model="timbre">
        <option v-for="v in mainVoices" :value="'ai:' + v.id">{{ v.label }}</option>
        <option value="voice:female">{{ T('电子人声（{g}）', {g: T('女')}) }}</option><option value="voice:male">{{ T('电子人声（{g}）', {g: T('男')}) }}</option><option value="piano">{{ T('钢琴') }}</option>
        <optgroup v-if="moreVoices.length" :label="T('更多普通 AI 声音（试听，挑一个喜欢的）')">
          <option v-for="v in moreVoices" :value="'ai:' + v.id">{{ v.label }}</option></optgroup></select></label>
      <label :title="T('AI 示范、电子人声、钢琴的速度（拍/分）')">{{ T('速度') }} <select v-model.number="bpm"><option v-for="b in bpms" :value="b">{{ T('{n} 拍/分', {n: b}) }}{{ bpmNote(b) ? T('（{x}）', {x: bpmNote(b)}) : '' }}</option></select></label>
      <label v-if="isAI && aiVoice && (aiVoice.lyr_url || aiVoice.can_lyr)" :title="T('AI 示范唱词（唱歌词），还是唱谱（唱哆来咪）')">{{ T('唱谱 / 唱词') }} <select v-model="sing">
        <option value="lyr">{{ T('唱词') }}</option><option value="sol">{{ T('唱谱（哆来咪）') }}</option></select></label>
      <label v-else-if="isAI && aiVoice" :title="noLyrWhy">{{ T('唱谱 / 唱词') }} <select disabled><option>{{ T('唱谱（{why}）', {why: noLyrWhy}) }}</option></select></label>
      <label :title="T('整首歌的“1”有多高：钢琴、电子人声、所有 AI 声音共用，换声音不改高度。AI 声音没按这个高度做过的，电脑现做一份（大约一分钟），做好的会留着')">{{ T('“1”的高度') }} <select v-model="one" :disabled="isAI && aiVoice && !aiVoice.can_one">
        <optgroup v-for="g in oneGroups" :label="g.label"><option v-for="it in g.items" :value="it.value">{{ oneOption(it) }}</option></optgroup></select></label>
      <label class="pl-chk"><input type="checkbox" v-model="countIn" :title="T('放示范之前，先用“嗒”声数一小节的拍子')"> {{ T('先数一小节') }}</label>
      <!-- 合唱谱（11-03）：其他声部用电钢琴、轻一点跟着放，我的声部大声；下载的还是只有我的声部 -->
      <label v-if="parts.length" class="pl-chk" :title="partsOffWhy"><input type="checkbox" v-model="withParts" :disabled="!!partsOffWhy"> {{ T('其他声部一起放') }}</label>
    </div>
    <div class="pl-now" v-if="what && mode !== 'rec'">{{ what }}{{ paused ? T('（已暂停）') : '' }}</div>
    <div class="pl-seek" v-if="mode === 'ai' && recDur">
      <button class="pl-btn small" @click="skip(-10)" :title="T('后退 10 秒')">{{ T('−10 秒') }}</button>
      <input type="range" min="0" :max="recDur" step="0.1" :value="recT" @input="seekTo(+$event.target.value)">
      <button class="pl-btn small" @click="skip(10)" :title="T('前进 10 秒')">{{ T('+10 秒') }}</button>
      <span class="pl-time">{{ fmt(recT) }} / {{ fmt(recDur) }}</span>
    </div>
    <div class="sv-demotips">
      <div class="sv-fit" v-if="fitHint">⚠ {{ fitHint.text }} <button class="pl-btn small" @click="one = fitHint.rec">{{ T('改用推荐：{x}', {x: fitHint.recLabel}) }}</button></div>
      <div class="sv-tip1" v-if="aiVarState === 'pending'">{{ (aiOne ? T('正在按新的“1”的高度做这个声音的示范。') : aiLyr ? T('正在做这个声音唱歌词的示范。') : T('这个声音的示范第一次用，正在做。'))
        + sentSep + (varProgress ? (varProgress.left > 0 ? T('大约还要 {n} 秒，好了会自动换上。', {n: varProgress.left}) : T('马上就好……')) : T('正在排队……')) }}<div class="sv-prog"><i :style="{width: (varProgress ? varProgress.pct : 2) + '%'}"></i></div></div>
      <div class="sv-tip1" v-else-if="aiVarState === 'failed'">{{ T('没能做出来，请换一个高度或声音。') }}</div>
      <div class="sv-tip1" v-else-if="svs.status === 'pending' || svs.status === 'working'">{{ T(scoreOnly ? 'AI 示范（普通 AI 声音）正在生成，大约一两分钟，好了会自动出现在“声音”里。' : 'AI 示范（克隆我自己的 AI 声音、普通 AI 声音）正在生成，大约一两分钟，好了会自动出现在“声音”里。') }}{{ svs.status === 'working' ? T('更多普通 AI 声音还在陆续生成。') : '' }}</div>
      <div class="sv-tip1" v-else-if="demoTip">{{ demoTip }}</div>
    </div>
    <div class="sv-dlrow">
      <button class="pl-btn pl-dl" :disabled="dlBusy || (isAI && !aiUrl)" @click="download" :title="T('把现在选的这个声音存下来：AI 声音是 MP3，电子人声、钢琴是 WAV')">
        <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7.5 17H6.8A4.3 4.3 0 0 1 6.4 8.4 5.6 5.6 0 0 1 17.3 7.6 4.7 4.7 0 0 1 17.6 17h-1.1"/><path d="M12 11.5v9"/><path d="M8.8 17.5l3.2 3.2 3.2-3.2"/></svg>{{ dlBusy ? (isAI ? T('正在下载…') : T('正在生成…')) : T('下载示范音频') }}</button>
      <span class="sv-dlmsg" v-if="dlMsg" :title="dlName">{{ dlMsg }}</span>
    </div>
  </div>
  <div class="pl-tip" v-if="sel || !(hasAudio || scoreOnly)">{{ sel ? T('已选第 {b} 小节：这两个大按钮会从第 {b} 小节开始放。', {b: sel.bi + 1}) : '' }}{{ (hasAudio || scoreOnly) ? '' : T('（这次的录音没有保留，只能听示范）') }}</div>
  <div class="sv-title" v-if="title">{{ title }}</div>
  <div class="sv-meta" v-if="meta">{{ meta }}</div>
  <jianpu-score :score="score" :marks="marks" mode="view" :selected="sel" :playing="playing" :highlight-bar="hlBar" :highlight-frac="hlFrac" :spans="spans"
                :parts="parts" :part-label="partLabel" :part-order="partOrder" @pick="pick"></jianpu-score>
  <div class="sv-info" v-if="info">
    <b>{{ info.head }}</b><div v-for="r in info.rows">{{ r }}</div>
    <div class="sv-play">
      <template v-if="hasAudio">
        <button v-for="p in (selPasses.length ? selPasses : [1])" class="pl-btn small" @click="playRec(sel.bi, p, true)">
          {{ T('▶ 听我唱这一小节') }}{{ selPasses.length > 1 ? T('（第 {p} 遍）', {p}) : '' }}</button>
      </template>
      <button class="pl-btn small" @click="playBar(sel.bi, 1)">{{ T('▶ 听示范这一小节') }}</button>
    </div>
  </div>
  <div v-html="legendHtml"></div>
  <div v-html="hintHtml"></div>
  <div class="sv-howto" v-if="!sel && scoreOnly" v-html="T('<b>👆 点谱上的任何一个音</b>，可以<b>单独听这一小节</b>的示范；两个大按钮也会从那一小节开始放。')"></div>
  <div class="sv-howto" v-else-if="!sel" v-html="T('<b>👆 点谱上的任何一个音</b>，可以：① 看这个音唱得准不准　② <b>单独听这一小节</b>（我唱的 / 示范）')"></div>

</div>`,
  }).mount("#score-view");
  // 点曲线上的圆头条：谱子上选中同一个音、下面的说明框滚到看得见（10-30，curve.js 调它）
  window.ScorePick = (bar, i) => {
    const ni = (vm.pitched[bar - 1] || [])[i];
    if (ni === undefined) return;
    vm.sel = {bi: bar - 1, ni};
    vm.$nextTick(() => { const el = document.querySelector("#score-view .sv-info"); if (el) el.scrollIntoView({block: "nearest", behavior: "smooth"}); });
  };
})();
