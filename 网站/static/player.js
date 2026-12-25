/*
 * 播放：示范（浏览器按谱子弹出旋律）和录音（从第几秒播到第几秒）。播放时告诉页面"现在到了哪个音"。
 *   JianpuPlayer.expand(score)               → 按谱子展开反复以后的音序列 [{bi, ni, beats, semi, d}]
 *   new JianpuPlayer.Synth().play(seq, opt)  → opt = {bpm, oneHz, bpb, countIn, voice, onNote(bi, ni), onEnd()}
 *   new JianpuPlayer.Synth().render(seq, opt) → Promise<Blob>：同样的声音一下子算出来，存成 WAV（下载用，10-20）
 *     voice："male" / "female" 用电子人声唱（按唱名换母音），不给就是电钢琴
 *   new JianpuPlayer.Recording(url).play(from, to, onTime(t), onEnd())
 * 不用任何外部文件：示范的声音（电钢琴、电子人声）是用浏览器的声音合成（Web Audio）现场做出来的。
 */
(function () {
  const DEG = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11};
  const PC = {C: 0, "C#": 1, Db: 1, D: 2, Eb: 3, E: 4, F: 5, "F#": 6, Gb: 6, G: 7, Ab: 8, A: 9, Bb: 10, B: 11};

  // 谱上调号的"1"有多高：octave 4 = 中央 C 那一组（女声），3 = 低一组（男声）
  function keyHz(key, octave) { return 261.63 * Math.pow(2, (PC[key] || 0) / 12) * Math.pow(2, octave - 4); }

  // 展开反复（和分析程序的做法一样：遇到"反复结束"跳回"反复开始"再唱一遍）。
  // restIf(小节序号)：不唱的小节平常整个跳过；它说要留的（11-03 其他声部一起放：我不唱、别的声部在唱），留成一个和小节一样长的休止
  function expand(score, restIf) {
    const out = [], bars = score.bars; let i = 0, start = 0, tieFrom = -1; const done = new Set();   // tieFrom：上一小节最后一个音有延音线连过来（10-27）
    while (i < bars.length) {
      const b = bars[i];
      if (b.rs) start = i;
      const skip = (b.end2 && b.re && !done.has(i)) ? b.notes.length - b.end2 : b.notes.length;   // 二房：第一遍不唱结尾几个音
      const ties = new Set(b.ties || []);
      if (b.mute && restIf && restIf(i)) out.push({bi: i, ni: 0, beats: barLen(b, b.notes.length), pass: done.has(i) ? 2 : 1, d: "0", semi: null});
      if (!b.mute) b.notes.slice(0, skip).forEach((n, ni) => {
        const semi = n.d === "0" ? null : DEG[n.d] + (n.acc === "#" ? 1 : n.acc === "b" ? -1 : 0) + 12 * n.oct, last = out[out.length - 1];
        const tied = last && (ni === 0 ? tieFrom === i - 1 && semi !== null && last.semi === semi : ties.has(ni - 1) && last.bi === i);
        if (tied) last.beats += n.beats;
        else out.push({bi: i, ni, beats: n.beats, pass: done.has(i) ? 2 : 1, d: n.d, semi});
      });
      tieFrom = !b.mute && skip === b.notes.length && ties.has(b.notes.length - 1) ? i : -1;   // 反复跳回去时 i - 1 对不上，不连
      if (b.re && !done.has(i)) { for (let k = start; k <= i; k++) done.add(k); i = start; continue; }
      i++;
    }
    return out;
  }

  // ---- 其他声部一起放（11-03，合唱谱的总谱）：别的声部和我的声部一小节一小节对齐（各声部小节一一对应，见 app.part_scores）
  const semiOf = n => n.d === "0" ? null : DEG[n.d] + (n.acc === "#" ? 1 : n.acc === "b" ? -1 : 0) + 12 * n.oct;
  const barLen = (b, upto) => b.notes.slice(0, upto).reduce((a, n) => a + n.beats, 0);
  const sameNotes = (a, b) => a.notes.length === b.notes.length &&
    a.notes.every((n, j) => n.d === b.notes[j].d && n.oct === b.notes[j].oct && (n.acc || "") === (b.notes[j].acc || "") && Math.abs(n.beats - b.notes[j].beats) < 1e-6);

  // 展开反复以后一小节一小节的次序（和 expand 一样的走法）：[{bi, pass, skip（这一遍唱到这小节第几个音为止，二房）}]
  function walk(score) {
    const out = [], bars = score.bars; let i = 0, start = 0; const done = new Set();
    while (i < bars.length) {
      const b = bars[i];
      if (b.rs) start = i;
      out.push({bi: i, pass: done.has(i) ? 2 : 1, skip: (b.end2 && b.re && !done.has(i)) ? b.notes.length - b.end2 : b.notes.length});
      if (b.re && !done.has(i)) { for (let k = start; k <= i; k++) done.add(k); i = start; continue; }
      i++;
    }
    return out;
  }

  // 别的声部要一起放的音：occ = [{bi, at（这一小节从哪儿开始）}]，unit = 一拍多长。返回 [{at, dur, semi}]（按时间排好）。
  // 和我这一小节一样（齐唱）、和前面的声部一样的不重复放；不唱的小节（前奏、补的休止）不放；同一小节里延音线连着的同一个音并成一个
  function partNotes(score, others, occ, unit) {
    const out = [];
    occ.forEach(o => {
      const mine = score.bars[o.bi], seen = mine.mute ? [] : [mine];
      others.forEach(p => {
        const b = p.bars[o.bi];
        if (!b || b.mute || seen.some(x => sameNotes(x, b))) return;
        seen.push(b);
        const ties = new Set(b.ties || []); let x = 0, last = null;
        b.notes.forEach((n, ni) => {
          const semi = semiOf(n);
          if (semi !== null && last && ties.has(ni - 1) && last.semi === semi) last.dur += n.beats * unit;
          else if (semi !== null) out.push(last = {at: o.at + x * unit, dur: n.beats * unit, semi});
          else last = null;
          x += n.beats;
        });
      });
    });
    return out.sort((a, b) => a.at - b.at);
  }

  // 钢琴、电子人声的示范（浏览器现场合成）：别的声部按拍排（at 是从第一个音算起第几拍），和 expand(score, restIf) 排出来的我的声部对齐
  function partsInBeats(score, others, restIf) {
    const occ = []; let pos = 0;
    walk(score).forEach(o => {
      const b = score.bars[o.bi];
      if (b.mute && !(restIf && restIf(o.bi))) return;
      occ.push({bi: o.bi, at: pos}); pos += b.mute ? barLen(b, b.notes.length) : barLen(b, o.skip);
    });
    return partNotes(score, others, occ, 1);
  }

  // AI 示范（服务器做好的 MP3）：别的声部按 MP3 里的秒排。MP3 和示范一样跳过不唱的小节；每小节从第几秒开始，
  // 按 svs.timeline（[小节号, 第几遍, 第几个有音高的音, 秒]）里这一小节第一个有音高的音倒推（它在小节里第几拍 × 每拍几秒）；
  // 这一小节我一个音都没有（全是休止、或者延音线连过来的）就接着上一小节算
  function partsInTime(score, others, tl, spb) {
    const first = {};
    tl.forEach(e => { const k = e[0] + "-" + e[1]; if (e[2] >= 0 && !(k in first)) first[k] = e; });
    const occ = []; let prev = null;
    walk(score).forEach(o => {
      const b = score.bars[o.bi];
      if (b.mute) return;
      const e = first[(o.bi + 1) + "-" + o.pass], len = barLen(b, o.skip);
      let at = null;
      if (e) {
        const ni = b.notes.map((n, i) => [n, i]).filter(x => x[0].d !== "0").map(x => x[1])[e[2]];
        if (ni !== undefined) at = e[3] - barLen(b, ni) * spb;
      }
      if (at === null && prev) at = prev.at + prev.len * spb;
      if (at === null) return;
      occ.push({bi: o.bi, at}); prev = {at, len};
    });
    return partNotes(score, others, occ, spb);
  }

  // 电子人声：锯齿波（像声带）经过三个共振峰滤波器（像口腔），共振峰按唱名换母音：
  // do、sol 唱"哦"，re 唱"诶"，mi、si 唱"咿"，fa、la 唱"啊"（男女声的共振峰数字取自常见的元音测量）
  const VOWEL = {"1": "o", "2": "e", "3": "i", "4": "a", "5": "o", "6": "a", "7": "i"};
  const FORMANT = {
    male:   {a: [730, 1090, 2440], o: [570, 840, 2410], e: [530, 1840, 2480], i: [300, 2200, 2950]},
    female: {a: [850, 1220, 2810], o: [590, 920, 2710], e: [610, 2330, 2990], i: [350, 2700, 3300]},
  };
  const F_GAIN = [1.0, 0.55, 0.28], F_Q = [8, 11, 16];

  // AudioBuffer → WAV 文件（16 位、单声道）
  function wav(buf) {
    const ch = buf.getChannelData(0), n = ch.length, view = new DataView(new ArrayBuffer(44 + n * 2));
    const str = (o, x) => { for (let i = 0; i < x.length; i++) view.setUint8(o + i, x.charCodeAt(i)); };
    str(0, "RIFF"); view.setUint32(4, 36 + n * 2, true); str(8, "WAVE"); str(12, "fmt ");
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, buf.sampleRate, true); view.setUint32(28, buf.sampleRate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    str(36, "data"); view.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) { const v = Math.max(-1, Math.min(1, ch[i])); view.setInt16(44 + i * 2, v < 0 ? v * 0x8000 : v * 0x7fff, true); }
    return new Blob([view], {type: "audio/wav"});
  }

  let sharedCtx = null;
  function audioCtx() {
    if (!sharedCtx) sharedCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (sharedCtx.state === "suspended") sharedCtx.resume();
    return sharedCtx;
  }

  class Synth {
    constructor() { this.nodes = []; this.raf = 0; this.playing = false; }

    tone(ctx, f, t, d, out) {
      // 有点像电钢琴：一个正弦波 + 一个弱一点的三角波，起音快、慢慢衰减
      const g = ctx.createGain();
      g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(0.32, t + 0.012);
      g.gain.exponentialRampToValueAtTime(0.16, t + Math.min(0.35, d * 0.8));
      g.gain.setValueAtTime(0.16, Math.max(t + 0.02, t + d - 0.05));
      g.gain.linearRampToValueAtTime(0.0001, t + d);
      g.connect(out);
      [["sine", 1, 1], ["triangle", 1, 0.35], ["sine", 2, 0.08]].forEach(([type, mul, vol]) => {
        const o = ctx.createOscillator(), og = ctx.createGain();
        o.type = type; o.frequency.value = f * mul; og.gain.value = vol;
        o.connect(og); og.connect(g); o.start(t); o.stop(t + d + 0.05);
        this.nodes.push(o);
      });
    }

    // 一个电子人声的音：起音稍慢、过一会儿才有颤音，结尾轻轻收住
    voiceTone(ctx, f, t, d, bank, voice) {
      const g = ctx.createGain(), o = ctx.createOscillator(), lfo = ctx.createOscillator(), lg = ctx.createGain();
      const atk = Math.min(0.07, d * 0.3), rel = Math.min(0.09, d * 0.3);
      g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(voice === "female" ? 0.2 : 0.24, t + atk);
      g.gain.setValueAtTime(voice === "female" ? 0.2 : 0.24, Math.max(t + atk, t + d - rel));
      g.gain.linearRampToValueAtTime(0.0001, t + d);
      o.type = "sawtooth"; o.frequency.setValueAtTime(f, t);
      lfo.frequency.value = 5.3;                                 // 颤音：每秒 5 次左右，长音才明显
      lg.gain.setValueAtTime(0, t); lg.gain.setValueAtTime(0, t + Math.min(0.25, d * 0.5));
      lg.gain.linearRampToValueAtTime(f * 0.012, t + Math.min(0.6, d));
      lfo.connect(lg); lg.connect(o.frequency);
      o.connect(g); g.connect(bank);
      o.start(t); o.stop(t + d + 0.05); lfo.start(t); lfo.stop(t + d + 0.05);
      this.nodes.push(o, lfo);
    }

    // 共振峰滤波器（一次播放共用一组），每个音开始时换成它的母音
    formantBank(ctx, out, boost) {
      const input = ctx.createGain();
      const lp = ctx.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = 4500; lp.connect(out);
      const fs = F_GAIN.map((gain, k) => {
        const bp = ctx.createBiquadFilter(), bg = ctx.createGain();
        bp.type = "bandpass"; bp.Q.value = F_Q[k]; bg.gain.value = gain * boost;
        input.connect(bp); bp.connect(bg); bg.connect(lp);
        return bp;
      });
      return {input, fs};
    }

    click(ctx, t, accent, out) {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "square"; o.frequency.value = accent ? 1600 : 1100;
      g.gain.setValueAtTime(0.18, t); g.gain.exponentialRampToValueAtTime(0.001, t + 0.06);
      o.connect(g); g.connect(out); o.start(t); o.stop(t + 0.07);
      this.nodes.push(o);
    }

    // 数一小节：2/4、3/4、4/4 一拍一下，第一下重；6/8、9/8、12/8 一个八分音符一下，每三下重一下（12-15）。返回这一小节几秒
    countBar(ctx, out, meter, spb, t) {
      const M = window.JianpuMeter, step = M.compound(meter) ? 0.5 : 1, n = Math.round(M.barBeats(meter) / step);
      for (let k = 0; k < n; k++) this.click(ctx, t + k * step * spb, step === 1 ? k === 0 : k % 3 === 0, out);
      return n * step * spb;
    }

    // 把一串音排到 ctx 上，从 t 秒开始：播放（play）和存成文件（render）共用。返回 {events: 每个音的开始时间, end}
    schedule(ctx, out, seq, opt, t) {
      const spb = 60 / (opt.bpm || 75);
      if (opt.countIn) t += this.countBar(ctx, out, opt.bpb || 4, spb, t);
      if (opt.acc && opt.acc.length) {                       // 其他声部（11-03）：电钢琴、轻一点，和我的声部同一个时钟排好（opt.acc 来自 partsInBeats，按拍）
        const ao = ctx.createGain(); ao.gain.value = opt.accGain || 0.3; ao.connect(out);
        opt.acc.forEach(n => this.tone(ctx, opt.oneHz * Math.pow(2, n.semi / 12), t + n.at * spb, Math.max(0.06, n.dur * spb * 0.94), ao));
      }
      const events = [], voice = FORMANT[opt.voice] ? opt.voice : null;
      const bank = voice ? this.formantBank(ctx, out, voice === "male" ? 6 : 4.2) : null;   // 和钢琴差不多响
      seq.forEach(it => {
        const d = it.beats * spb;
        if (it.semi !== null && voice) {
          const fm = FORMANT[voice][VOWEL[it.d] || "a"];
          bank.fs.forEach((bp, k) => bp.frequency.setTargetAtTime(fm[k], t, 0.02));
          this.voiceTone(ctx, opt.oneHz * Math.pow(2, it.semi / 12), t, Math.max(0.08, d * 0.97), bank.input, voice);
        } else if (it.semi !== null) this.tone(ctx, opt.oneHz * Math.pow(2, it.semi / 12), t, Math.max(0.06, d * 0.94), out);
        events.push({t, bi: it.bi, ni: it.ni});
        t += d;
      });
      return {events, end: t};
    }

    play(seq, opt) {
      this.stop();
      const ctx = audioCtx(), out = ctx.createGain(); out.gain.value = 0.9; out.connect(ctx.destination);
      this.out = out;
      const {events, end} = this.schedule(ctx, out, seq, opt, ctx.currentTime + 0.15);
      this.playing = true;
      let last = -1;
      const tick = () => {
        if (!this.playing) return;
        const now = ctx.currentTime;
        let k = last;
        while (k + 1 < events.length && events[k + 1].t <= now) k++;
        if (k !== last && k >= 0) { last = k; opt.onNote && opt.onNote(events[k].bi, events[k].ni); }
        if (now >= end) { this.stop(); opt.onEnd && opt.onEnd(); return; }
        this.raf = requestAnimationFrame(tick);
      };
      this.raf = requestAnimationFrame(tick);
    }

    // 存成文件：用离线的 Web Audio（OfflineAudioContext）把同样的声音一下子算出来（不用真的放一遍），编成 WAV
    render(seq, opt) {
      const spb = 60 / (opt.bpm || 75), bpb = window.JianpuMeter.barBeats(opt.bpb || 4), sr = 44100;
      const total = seq.reduce((a, it) => a + it.beats, 0) * spb + (opt.countIn ? bpb * spb : 0) + 1.0;
      const OC = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      if (!OC) return Promise.reject(new Error(window.T ? window.T("这个浏览器不支持") : "这个浏览器不支持"));
      const ctx = new OC(1, Math.ceil(total * sr), sr), out = ctx.createGain();
      out.gain.value = 0.9; out.connect(ctx.destination);
      this.schedule(ctx, out, seq, opt, 0.2);
      return ctx.startRendering().then(buf => wav(buf));
    }

    // 只数一小节（AI 示范的 MP3 开始前用）
    clicks(bpb, bpm) {
      this.stop();
      const ctx = audioCtx(), out = ctx.createGain(); out.gain.value = 0.9; out.connect(ctx.destination);
      this.out = out;
      const spb = 60 / (bpm || 75), t = ctx.currentTime + 0.05;
      this.countBar(ctx, out, bpb, spb, t);
    }

    // 暂停 / 继续（10-23）：所有音都是按音频时钟排好的，把时钟停下（suspend）声音和高亮一起停，继续（resume）接着走
    pause() { if (sharedCtx && sharedCtx.state === "running") sharedCtx.suspend(); }
    resume() { if (sharedCtx && sharedCtx.state === "suspended") sharedCtx.resume(); }

    stop() {
      this.playing = false;
      cancelAnimationFrame(this.raf);
      this.nodes.forEach(o => { try { o.stop(); } catch (e) { /* 已经停了 */ } });
      this.nodes = [];
      if (this.out) { try { this.out.disconnect(); } catch (e) { /* 忽略 */ } this.out = null; }
    }
  }

  // 跟着一个会走、会停、会被拖动、会变速的"时钟"放一串音（11-03：AI 示范的 MP3 放的时候，别的声部用电钢琴跟着）。
  // 每一帧告诉它 MP3 放到第几秒（tick），它把接下来 0.3 秒里该响的音排上；往回拖、往前跳得远就把排好的停掉，从新的位置重排。
  // 暂停时 scoreview 会把共用的音频时钟停下（Synth.pause），已经排好的音一起停、继续时一起走
  class Follower {
    constructor(notes, oneHz, gain) { this.notes = notes; this.oneHz = oneHz; this.gain = gain || 0.35; this.s = new Synth(); this.k = 0; this.last = null; this.out = null; }
    tick(t, rate) {
      if (!this.notes.length) return;
      const ctx = audioCtx(), r = rate || 1;
      if (!this.out) { this.out = ctx.createGain(); this.out.gain.value = this.gain; this.out.connect(ctx.destination); }
      if (this.last === null || t < this.last - 0.05 || t > this.last + 1) {
        this.cancel();
        this.k = this.notes.findIndex(n => n.at + n.dur > t + 0.02);
        if (this.k < 0) this.k = this.notes.length;
      }
      this.last = t;
      while (this.k < this.notes.length && this.notes[this.k].at < t + 0.3) {
        const n = this.notes[this.k++], from = Math.max(n.at, t), d = (n.at + n.dur - from) / r;   // 拖到一个音中间：只放剩下的那一截
        if (d > 0.04) this.s.tone(ctx, this.oneHz * Math.pow(2, n.semi / 12), ctx.currentTime + 0.02 + (from - t) / r, Math.max(0.05, d * 0.94), this.out);
      }
      if (this.s.nodes.length > 600) this.s.nodes = this.s.nodes.slice(-300);   // 早放完的音不用再记着
    }
    cancel() { this.s.nodes.forEach(o => { try { o.stop(); } catch (e) { /* 已经停了 */ } }); this.s.nodes = []; }
    stop() { this.cancel(); if (this.out) { try { this.out.disconnect(); } catch (e) { /* 忽略 */ } this.out = null; } this.last = null; }
  }

  class Recording {
    constructor(url) { this.audio = new Audio(url); this.audio.preload = "metadata"; this.raf = 0; this.playing = false; this.rate = 1; }

    // 倍速（变速不变调）。默认倍速（defaultPlaybackRate）也设成一样：11-04 你说单小节示范改成 50 拍/分不起作用、整首起作用——
    // 单小节要先跳到中间再放，有的手机浏览器跳过去、开始放以后把倍速还原成默认的 1（电脑上的 Chrome、Edge 不会）。放的时候每一帧也看一眼，被还原了就再设
    setRate(r) {
      this.rate = r || 1;
      const a = this.audio;
      try { a.defaultPlaybackRate = this.rate; a.playbackRate = this.rate; a.preservesPitch = true; a.webkitPreservesPitch = true; } catch (e) { /* 旧浏览器 */ }
    }

    play(from, to, onTime, onEnd, rate) {
      this.stop();
      const a = this.audio;
      const go = () => {
        try { a.currentTime = Math.max(0, from || 0); } catch (e) { /* 还没载入 */ }
        this.setRate(rate);
        const p = a.play();
        if (p && p.catch) p.catch(() => { this.playing = false; onEnd && onEnd(); });
        this.playing = true;
        const tick = () => {
          if (!this.playing) return;
          if (Math.abs(a.playbackRate - this.rate) > 0.001) try { a.playbackRate = this.rate; } catch (e) { /* 旧浏览器 */ }
          const t = a.currentTime;
          onTime && onTime(t);
          if ((to && t >= to) || a.ended) { this.stop(); onEnd && onEnd(); return; }
          this.raf = requestAnimationFrame(tick);
        };
        this.raf = requestAnimationFrame(tick);
      };
      if (a.readyState >= 1) go(); else { a.addEventListener("loadedmetadata", go, {once: true}); a.load(); }
    }

    stop() { this.playing = false; cancelAnimationFrame(this.raf); try { this.audio.pause(); } catch (e) { /* 忽略 */ } }
    pause() { try { this.audio.pause(); } catch (e) { /* 忽略 */ } }                      // 暂停：停在这里，进度条和高亮也停（10-23）
    resume() { const p = this.audio.play(); if (p && p.catch) p.catch(() => {}); }
    seek(t) { try { this.audio.currentTime = Math.max(0, t); } catch (e) { /* 还没载入 */ } }     // 播放中跳到第几秒（进度条）
    get duration() { const d = this.audio.duration; return isFinite(d) ? d : 0; }
  }

  window.JianpuPlayer = {expand, keyHz, Synth, Recording, PC, partsInBeats, partsInTime, Follower};
})();
