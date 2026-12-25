# Vue 教程：它是什么，视唱网站里怎么用的

> 写给会 Python、看得懂 HTML 的人。不要求 JavaScript 很熟——看得懂 `function`、`{}`、`[]`、`=>` 就够。
> 例子全部取自本网站的真实代码（`网站/static/` 下的文件），对着代码读最有效。

## 一、Vue 是什么，为什么要用它

网页本来是静态的：服务器发一段 HTML，浏览器画出来，完事。可是结果页上有一堆东西要**联动**：

- 点谱子上的一个音 → 那个音变蓝，下面出现"第 3 小节第 2 个音：唱准了 ✓"，还出现"听示范这一小节"的按钮；
- 播放时 → 唱到哪个音，哪个音就亮，曲线图上的竖线跟着走，一秒钟变好几次；
- AI 示范在后台做好了 → "声音"下拉框里自动多出"克隆你的声音"；
- 编辑器里按一下数字键 → 谱上那个音立刻变，还能撤销。

用最原始的 JavaScript 做这些，得自己找到页面上的元素、改它的颜色、记住上一个是谁、把上一个改回去……代码越写越乱，一不小心就有漏网之鱼（比如停止播放后某个音还亮着）。

Vue 的核心想法只有一句话：**你只管数据，页面自动跟着数据变。**

```
数据（JavaScript 对象） ──模板──▶ 页面
     ▲                               │
     └──── 用户操作：改数据 ◀─────────┘
```

你把"现在选中的是哪个音"存成一个变量 `sel`，模板里写"颜色 = 选中的就蓝色，否则黑色"。之后只要 `sel` 一变，Vue 自己去改页面，你不用管怎么改。这就叫**响应式（reactive）**。

> 为什么网站一开始没用 Vue、后来才用，什么情况下该用、什么情况下不用：见 [第 2 讲第七节](02-前端HTML-CSS-JS.md)。

### 拿一个真事看懂：编辑器里的"高一组"按钮（2026-10-20）

修改谱子页（`/job/<编号>/edit`）里，选中一个音，下面有"低一组 ↓ / 低音 / 高一组 ↑"。谱子上每个音在程序里就是一小块数据：

```js
{d: "3", oct: -1, beats: 4}      // 唱名 3，低一组（oct = -1，谱上 3 下面画一个点），四拍
```

**不用 Vue**，点"高一组"以后你得自己写：找到谱上这个 3 下面的那个点，删掉；找到"低音"两个字，改成"中音"；记下这一步给"撤销"用；如果这个音是选中的蓝色，还得保持蓝色……漏一处，页面就和数据对不上。

**用 Vue**，只写一次"`oct` 是几的时候这个音长什么样"（模板里：`oct < 0` 就在下面画点，旁边写"低音"），按钮只做一件事：

```js
octave(delta) { ...; this.note.oct = o; }      // editor.js：把数据里的 oct 改了，就完了
```

点和字怎么变，Vue 自己重新算、自己改页面。这就是上面说的"你只管数据"。

**那天的 bug 也正好说明 Vue 的一个规矩。** 有人把谱子第 2 小节的低音 3 点"高一组"、再"保存并重新分析"，谱子没变。查下来：editor.js 里另有一个 `data` 也叫 `octave`（试听用女声还是男声的高度，`octave: 4`）。Vue 把一个组件的 `data`、`methods`、`computed` 都挂在同一个 `this` 上，**名字不能重复**；重名时 data 盖掉了方法，按钮 `@click="octave(1)"` 调到的是数字 4，什么也没发生，浏览器也不报错。把 data 改名 `demoOct` 就好了。所以给 data、方法起名时要留心，尤其是后来加东西的时候。

### Vue 能干什么、不能干什么、什么时候用

| | 能干 / 适合 | 不能干 / 不需要 |
|---|---|---|
| 做什么 | 让浏览器里的页面**跟着数据变**：点一下、几处一起变，不刷新页面 | 服务器上的事：存文件、分析录音、识谱、认人、管理员密码——这些是 Python（`app.py`）干的。Vue 只在用户的浏览器里跑 |
| 本网站的例子 | 结果页的简谱（按唱准没唱准上色、点哪个音显示哪个音、播放时光标跟着走）；谱子编辑器（选音、改音高时值、撤销）；播放面板（选声音、速度、唱谱 / 唱词） | 首页、上传、结果页的文字总评、"我的历史"、管理员页：基本是"看"，服务器拼好 HTML 发过来最简单，一行 Vue 都没有 |
| 专门的活儿 | 把各个零件放在页面的什么地方、什么时候显示 | 画音高曲线（ECharts 画）、放声音（浏览器自带的音频功能）、算音准（服务器算）——Vue 不会这些，只负责调用它们 |
| 速度、搜索 | — | 不会让网页变快；页面要靠 JavaScript 才出来，搜索引擎、很老的浏览器可能看不到内容 |

**判断用不用：** 一个页面主要是"看"（读文字、看表格、点链接去别的页）→ 不用 Vue；主要是"在页面里点来点去、改来改去、马上看到结果" → 用 Vue。一个页面里只有一两个小互动（比如上传时显示文件名、点三角展开），几行普通 JavaScript 就够，也不用 Vue。

**用它的代价：** 要学它的规矩（比如上面的重名）；出了错要会打开浏览器的开发者工具（F12）看 Console；页面要等 JavaScript 加载完才出来。本网站不用任何打包工具，直接放一个 `vue.global.prod.js` 文件（见下表），门槛已经很低。

### Vue 有两种用法，本网站用的是简单的那种

| | 工程化用法（课程里常见） | 直接引入（本网站） |
|---|---|---|
| 安装 | npm 装一堆包，Vite 打包 | 一个文件 `vue.global.prod.js`，`<script src>` 引进来 |
| 写法 | `.vue` 单文件组件，`<script setup>` | 普通 `.js` 文件，模板写成字符串 |
| 页面跳转 | vue-router 在浏览器里切换"页面" | 没有：每个页面还是后端（FastAPI）发的 HTML |
| 改完怎么看 | `npm run dev` | 保存、刷新 |

网站的页面骨架（标题、卡片、按钮、总体评语）都是 `app.py` 用 Python 拼的 HTML；**Vue 只接管两块需要联动的区域**：结果页上的谱子 + 播放器，和修改谱子页的编辑器。其他页面（首页、上传、进度）一行 Vue 都没有。

## 二、十行的最小例子

```html
<div id="app">
  <button @click="n++">点了 {{ n }} 次</button>
  <p v-if="n > 3">别点了</p>
</div>
<script src="/static/vue.global.prod.js"></script>
<script>
  Vue.createApp({
    data() { return {n: 0}; }
  }).mount("#app");
</script>
```

- `Vue.createApp({...})` 建一个应用，`.mount("#app")` 让它接管 `id="app"` 的那个 `<div>`。
- `data()` 返回的对象就是这个应用的**状态**。这里只有一个 `n`。
- `{{ n }}` 把变量显示出来；`@click="n++"` 点击时执行一句代码；`v-if` 条件显示。
- 点按钮 → `n` 变 → 文字和"别点了"那行自动更新。你没写任何"找到 p 标签把它显示出来"的代码。

把这十行记牢，网站里的 Vue 代码都是它的放大版。

## 三、Vue 的七个零件（网站用到的全在这）

### 1. `data()`：状态——想让页面跟着变的东西都放这里

```js
// static/scoreview.js
data() {
  return {score: D.score, marks: D.marks, sel: null, playing: null, mode: null, what: "",
          bpm: tempo || 75, tempo, one: D.sungOne ? "mine" : "high", countIn: true,
          hasAudio: !!D.audio, sungOne: D.sungOne, svs, timbre: "voice"};
},
```

`sel` 选中的音、`playing` 正在唱的音、`mode` 在放什么（录音 / 电子示范 / AI）、`timbre` 选了哪种声音、`svs` AI 示范的状态……在 `methods` 里用 `this.sel`，在模板里直接写 `sel`。

### 2. 模板和指令

模板就是 HTML，多了几种"指令"（都以 `v-` 开头，两个最常用的有缩写 `:` 和 `@`）：

| 写法 | 意思 | 网站里的例子 |
|---|---|---|
| `{{ 表达式 }}` | 显示值 | `{{ what }}` 正在播放什么 |
| `v-if` / `v-else-if` / `v-else` | 条件显示 | `<div class="pl-now" v-if="what">`；没有就显示提示 |
| `v-for="x in 列表"` | 重复 | `<option v-for="v in mainVoices" :value="'ai:' + v.id">{{ v.label }}</option>` |
| `:属性="表达式"`（`v-bind`） | 属性由数据决定 | `:class="['pl-btn', {on: mode === 'rec'}]"`：mode 是 rec 时多一个 `on` 类 |
| `@事件="代码"`（`v-on`） | 响应事件 | `@click="playRec(startBar(), 1, false)"` |
| `v-model="变量"` | 表单双向绑定 | `<select v-model="timbre">`：选了就改 `timbre`；`timbre` 改了选框也跟着换 |

`v-model.number="bpm"` 里的 `.number` 是把选项值转成数字（表单里的值默认都是字符串）。

### 3. `computed`：由状态算出来的值

写成函数，用起来像变量；Vue 会记住结果，只在它依赖的数据变了时才重算。

```js
// static/scoreview.js
computed: {
  isAI() { return this.timbre.startsWith("ai:"); },
  mainVoices() { return (this.svs.voices || []).filter(v => rankOf(v) <= 1); },
  gender() { /* 按你唱的"1"离哪个八度近，判断男声女声 */ },
  info() { /* 选中的音的说明：谱上是什么、唱得怎么样 */ },
},
```

模板里 `<label v-if="!isAI">`——选了 AI 声音就把"1 的高度"那个选项藏起来，因为 AI 示范已经按你的"1"唱好了。你从来不用写"当 timbre 变化时去隐藏那个 label"，只要说清楚 `isAI` 是什么。

### 4. `methods`：动作

```js
// static/scoreview.js
methods: {
  pick(p) { this.sel = (this.sel && this.sel.bi === p.bi && this.sel.ni === p.ni) ? null : p; },   // 点同一个音就取消选中
  stop() { /* 停掉所有播放器，mode / playing / what 清空 */ },
  playRec(bi, pass, onlyBar) { /* 放我唱的录音 */ },
  playDemo(bi, onlyBar) { /* 浏览器合成的示范 */ },
  playAI(bi, onlyBar, pass) { /* 服务器做好的 AI 示范 MP3 */ },
}
```

方法改状态，状态改页面。`playAI` 里最关键的其实是 `this.mode = "ai"` 和 `this.what = "正在播放 AI 示范：…"` 这两句——按钮从"▶ 听示范"变成"■ 停止"、提示行出现，都是它们的后果。

### 5. 生命周期：`created` / `mounted` / `unmounted`

Vue 在应用建立、放到页面上、从页面拿掉这几个时刻会调用你写的函数：

- `created()`（scoreview.js）：建合成器 `this.synth`、准备录音播放器、把时间线排好序；**AI 示范还在做的话，就开始轮询** `this.poll()`。
- `mounted()`（editor.js）：给 `window` 绑键盘事件（0–7 改音高、Ctrl+Z 撤销）和"离开前提醒保存"；`unmounted()` 解绑。
- `mounted()`（jianpu.js）：量一下容器多宽（`ResizeObserver`），决定谱子一行放几小节；窗口变窄自动重排。

### 6. 组件：`JianpuScore`（简谱）是怎么复用的

`static/jianpu.js` 定义了一个**组件**——一段可以反复使用的"自定义标签" `<jianpu-score>`。结果页和编辑器都用它：一个是看（view 模式，按唱得准不准上色），一个是改（edit 模式）。

组件和使用它的页面之间只有两条通道：

```
父（scoreview.js）  ──props 往下传──▶  子（jianpu.js）
                    ◀── emit 往上报 ──
```

```html
<!-- scoreview.js 的模板：往下传 score / marks / selected / playing，接住 pick 事件 -->
<jianpu-score :score="score" :marks="marks" mode="view" :selected="sel" :playing="playing" @pick="pick"></jianpu-score>
```

```js
// jianpu.js：声明收什么、报什么
props: {score: Object, marks: {...}, mode: {...}, selected: {...}, highlightBar: {...}, playing: {...}},
emits: ["pick"],
methods: { pick(bi, ni) { this.$emit("pick", {bi, ni}); } },
```

点谱子上一个音 → 组件 `$emit("pick", {bi, ni})` → 父的 `pick(p)` 改 `this.sel` → `sel` 又经 `:selected` 传回组件 → 组件的 `color()` 发现这个音是选中的，画成蓝色。**组件自己不记"谁被选中"**，它只画父给它的东西，所以两个页面可以各自决定"选中"意味着什么。

组件用 SVG 画谱子：`lines` 这个 computed 把小节排成行（按容器宽度换行、两端对齐），模板里 `v-for` 一行行、一小节一小节、一个音一个音地画出数字、高低音点、下划线、附点、延长线、反复记号。

### 7. 响应式的几个细节

- **直接改嵌套的对象也行**：编辑器里 `this.note.d = d`、`this.bar.notes.splice(at, 0, n)`，Vue 3 都追踪得到，谱子立刻重画。
- **故意不放进 `data()` 的东西**：`created()` 里的 `this.synth`、`this.rec`、`this.ai`、`this.tl` 直接挂在 `this` 上，不在 `data()` 里。它们是播放器对象和大数组，页面不需要因为它们变而重画，让 Vue 追踪只会白费性能。规则：**页面要显示的放 data，纯后台用的挂 this**。
- **撤销怎么做的**：编辑器每次改之前 `save()` 把整份谱子复制一份存进 `history`，撤销就是 `this.score = this.history.pop()`——换掉整个 `score`，整张谱子自动重画。响应式让"状态快照"这种做法很省事。
- **编辑器复制了一份谱子**：`score: clone(E.score)`，所以"取消"直接回结果页就行，原谱没动。

## 四、网站里的两个应用、一个组件、一个帮手

| 文件 | 是什么 | 挂在哪 | 数据从哪来 | 和后端怎么说话 |
|---|---|---|---|---|
| `static/scoreview.js` | 结果页：谱子 + 播放器 | `<div id="score-view">` | `window.SCORE_VIEW` | 轮询 `GET /job/{jid}/svs`；`POST /job/{jid}/svs_pick`；播放 `/job/{jid}/audio`、`/job/{jid}/demo/{id}` |
| `static/editor.js` | 修改谱子页 | `<div id="editor">` | `window.EDITOR` | `POST /job/{jid}/score`，成功后跳到返回的 `url` |
| `static/jianpu.js` | 组件 `JianpuScore` | 被上面两个用 | props | 不说话 |
| `static/player.js` | **不是 Vue**：Web Audio 合成器 `Synth`、录音播放器 `Recording` | 被两个应用当普通对象用（`this.synth`） | — | `Recording(url)` 直接取音频文件 |
| `static/vue.global.prod.js` | Vue 3 本体 | — | — | — |

**中英文（2026-10-23）**：模板里的文字写成 `{{ T('▶ 听示范') }}`、属性写成 `:title="T('…')"`。`T` 是页面头上的 `window.T`（`app.py` 的 `page()` 放的，英文页面上带着对照表）；Vue 的模板只能用组件自己的东西，所以 `scoreview.js`、`editor.js`、`jianpu.js` 的 `methods` 里各有一个 `T(s, v) { return window.T(s, v); }`。带数字的写占位：`T('{n} 拍/分', {n: b})`。中文页面上 `T` 原样返回中文，所以中文版一点没变。

## 五、前后端怎么接上：打开一次结果页的完整过程

```
浏览器                                        node3 上的 app.py（FastAPI）
  │  GET /job/abc123                            │
  │ ──────────────────────────────────────▶    │ job_page() → score_card()：
  │                                             │   读 score / marks / svs_status.json …
  │                                             │   view = {score, marks, timeline, audio, sungOne, jid, svs, curve}
  │  ◀──── HTML，里面带着 ─────────────────────  │   <script>window.SCORE_VIEW = {…json…}</script>
  │        <script src="/static/scoreview.js?v=…">
  │
  │  执行 scoreview.js：D = window.SCORE_VIEW → createApp → mount
  │  created()：AI 示范还没好？→ 每 5 秒一次
  │  GET /job/abc123/svs  ────────────────────▶ │ job_svs() → svs_info(jid)
  │  ◀── {status, voices: [{id, label, url…}]}  │
  │  this.svs = s → 下拉框自动多出新声音
  │
  │  点"听示范"：new Recording("/job/abc123/demo/clone")
  │  GET /job/abc123/demo/clone ──────────────▶ │ job_demo() → FileResponse(mp3)
  │  POST /job/abc123/svs_pick {voice} ───────▶ │ 记到 svs_picks.jsonl
  │  播放中 follow(t) → this.playing = {bi, ni} → 那个音亮
```

三个细节：

1. **数据怎么塞进页面**：`app.py` 的 `js_data(view)` 就是 `json.dumps`，外加把 `</` 换成 `<\/`，免得谱名里万一有 `</script>` 把脚本截断。前端一句 `const D = window.SCORE_VIEW` 接住。这是最主要、也最简单的一条通道——页面打开时需要的东西全在这。
2. **页面打开后再要数据，用 `fetch`**：`fetch("/job/" + D.jid + "/svs").then(r => r.json()).then(s => { this.svs = s; })`。后端的函数返回 Python 字典，FastAPI 自动变成 JSON。整个网站只有 3 处 `fetch`（上面表里那些）加进度页里的 1 处。
3. **文件名后面的 `?v=1728900000`** 是 `static_url()` 加的文件修改时间：改了 JS 以后浏览器一定重新下载，不会用旧缓存。

编辑器保存是另一个方向——前端把整份谱子 POST 给后端：

```js
// static/editor.js
const r = await fetch("/job/" + this.jid + "/score", {method: "POST", headers: {"Content-Type": "application/json"},
                                                     body: JSON.stringify(this.score)});
const j = await r.json();
if (!r.ok || !j.ok) { this.msg = j.error || "保存没有成功，请再试一次。"; return; }
location.href = j.url;     // 后端返回 {ok: true, url: "/job/abc123"}
```

```python
# app.py
@app.post("/job/{jid}/score")
async def job_save_score(jid, request):
    data, err = score_edit.clean(await request.json())     # 检查、整理
    if err:
        return JSONResponse({"ok": False, "error": err}, status_code=400)
    ... 写 score.txt、给谱库投票、删旧结果、重新排队分析 ...
    return {"ok": True, "url": f"/job/{jid}"}
```

### 几份数据长什么样

- 谱子 `score`：`{meta: {title, key, beats_per_bar, tempo}, bars: [{notes: [{d: "5", oct: 0, acc: "", beats: 1}], rs: false, re: false}]}`（`d` 简谱数字，`oct` 高低八度，`acc` 升降号，`rs` / `re` 反复开始 / 结束）。
- 测量结果 `marks`：`{"3-1": [{pass_: 1, exp, hz, dev, idev}]}`，键是"小节号-小节里第几个有音高的音"，值是每一遍的测量（`dev` 对"1"的偏差、`idev` 对前后音的偏差，单位半音）。
- 时间线 `timeline`：`[[小节号, 第几遍, 第几个有音高的音, 开始秒数], …]`，播放时用二分查找定位"现在到哪个音"。
- AI 示范 `svs`：`{status: none|pending|working|done|failed, voices: [{id, label, credit, rank, url}], timeline, bpm, gender}`。

## 六、和常见的 Vue 工程化项目对照

常见的 Vue 项目是工程化写法，概念一样，长相不同：

| 工程化项目里 | 本网站里 | 说明 |
|---|---|---|
| `const items = ref([])`、`reactive({})` | `data() { return {…} }` | 都是响应式状态。工程化项目常用**组合式 API**（`<script setup>`），网站用**选项式 API**（一个对象里分 data / computed / methods）。官方文档每页右上角可以切换这两种写法 |
| `items.value = res.data` | `this.svs = s` | 拿到后端数据赋给状态，页面自动更新——一模一样的套路 |
| `onMounted(async () => {…})` | `created() {…}` / `mounted() {…}` | 生命周期 |
| `.vue` 文件里的 `<template>` | `template: \`…\`` 字符串 | 网站不打包，所以模板只能写成字符串 |
| `import {getList} from '@/api'`（axios 封装） | `fetch("/job/…")` | 调后端。网站接口少，浏览器自带的 `fetch` 够用 |
| `createRouter` / `router.beforeEach` 路由守卫 | 没有 | 单页应用在浏览器里切换页面、判断登录；网站每个页面都是 FastAPI 发的，也没有登录 |
| `el-aside` 等 Element Plus 组件 | 自己写的 CSS + SVG | 网站的"组件库"只有一个 `JianpuScore` |
| `store`（Pinia） | 没有 | 状态只在各自的应用里 |
| `npm run dev`、Vite | 没有 | 改完刷新 |
| 开发者工具 Network 里看接口返回什么 | 一样：看 `/job/…/svs` 返回什么 | 查前后端交互的办法是通用的 |

所以常见教程里学到的 `ref` / `v-for` / `@click` / `onMounted` / "fetch 再赋值"，在网站代码里都认得出来；路由、登录、Element Plus、打包那几章，网站用不上。

## 七、怎么改、怎么调试

- **改前端**：改 `static/*.js`，按《部署说明》复制到 node3 的 `/opt/singing/app/网站/static/`，刷新页面就生效（`?v=` 保证不用旧缓存），**不用重启服务**。改 `app.py` 才要重启 `singing-web`（没有任务在跑的时候）。
- **看报错**：浏览器 F12 → Console。模板写错（比如引用了不存在的变量）会在这里报。
- **看数据**：F12 → Console 里输入 `SCORE_VIEW` 回车，就是后端传进来的整个对象；Network 标签页能看到 `/svs` 每 5 秒一次的请求和返回。
- **想用 Vue Devtools**（浏览器插件，能实时看 data / computed）：正式版 `vue.global.prod.js` 关掉了它。本机调试时可以临时把 `app.py` 里的文件名换成开发版 `vue.global.js`（同一个版本从 cdnjs / unpkg 下载），它还会给出详细的警告；上线再换回来。

### 三个小练习

1. 在播放器那一行后面加一句"当前速度：每分钟 {{ bpm }} 拍"。（提示：只改 `scoreview.js` 的模板，一行。）
2. 让"更多 AI 歌手"的 `optgroup` 显示个数："更多 AI 歌手（3 个）"。（提示：`:label="…"` 里用 `moreVoices.length`。）
3. 给编辑器加快捷键 `s`：切换当前小节的"反复开始"。（提示：`onKey` 里加一个 `else if`，调已有的 `toggle('rs')`。）

## 七点五、一个完整的实例：连音线是怎么画出来的

你问过"有没有现成的音乐 Vue 包"。**没有适合简谱的。** 现成的乐谱库——VexFlow、abcjs、OpenSheetMusicDisplay——画的都是五线谱；简谱（数字谱）没有可用的开源组件，所以 `jianpu.js` 是自己用 SVG 一笔一笔画的：数字是 `<text>`，高低音点是 `<circle>`，下划线是 `<line>`，连音线是 `<path>`。Vue 在这里的作用只有一个：**把"谱子数据"变成"一堆 SVG 元素"，数据变了自动重画**。下面从头到尾走一遍，把一条弧线画出来要经过的每一步。

### 第 1 步：数据从哪来——谱子文件

连音线的信息**不在 jianpu.js 里**，它只是一支笔。信息在谱子文件（`score.txt`）里：

```
2:1 3:1 1:0.5 7_:0.5~ 7_:0.5( 6_:0.5)
```

`~` 是延音线（连到下一个相同的音），`(` `)` 是圆滑线（从这个音到那个音一口气唱）。这一行是识谱程序量出弧线后写进去的，手写也可以。

### 第 2 步：后端把文件变成 JSON

网页不读文件，读的是 `app.py` 写进页面的 `window.SCORE_VIEW`。`网站/jianpu.py` 的 `parse()` 把上面那行变成：

```js
{notes: [{d:"2",oct:0,acc:"",beats:1}, {d:"3",...}, {d:"1",...}, {d:"7",oct:-1,...}, {d:"7",oct:-1,...}, {d:"6",oct:-1,...}],
 ties: [3],          // 第 3 个音（从 0 数）和下一个音连着
 slurs: [[4, 5]]}    // 从第 4 个音到第 5 个音有一条圆滑线
```

记住这个形状：**弧线 = 一对音的序号**。画图要的就是"从哪个音到哪个音"。

### 第 3 步：布局——算出每个音在哪

这一步和 Vue 无关，是普通 JavaScript（`layoutBar` 函数）：按每个音的时值、有没有升降号、是不是附点，从左到右累加 x 坐标，得到

```js
items = [{type:"note", ni:0, x:10, w:14, accW:0}, {type:"note", ni:1, x:38, ...}, ...]
```

`ni` 是音的序号，`x` 是它在小节里的横坐标，`w` 是宽度。整行再按容器宽度把各小节拉伸对齐（每小节乘一个系数 `k`）。这些都在 `computed` 里的 `lines` 中算好，谁要用谁拿。

### 第 4 步：把一对序号变成一条曲线——`slurPaths`

```js
slurPaths(bar, line) {
  const pairs = (bar.slurs || []).concat((bar.ties || []).map(i => [i, i + 1]));   // 延音线也当成一对
  return pairs.map(([a, e]) => {
    const s = line.items.find(i => i.type === "note" && i.ni === a);   // 起点音的布局
    const t = line.items.find(i => i.type === "note" && i.ni === e);   // 终点音的布局
    if (!s || !t) return null;
    const x1 = (s.x + s.accW) * line.k + DIGIT_W / 2;                 // 数字的中心
    const x2 = (t.x + t.accW) * line.k + DIGIT_W / 2;
    const hiDots = Math.max(0, ...[a, e].map(i => bar.notes[i].oct));  // 上面有高音点就再抬高一点
    const y = TOP - 20 - hiDots * 5, lift = Math.min(14, 6 + (x2 - x1) / 10);
    return {a: a + "-" + e, d: "M" + x1 + "," + y + " Q" + ((x1 + x2) / 2) + "," + (y - lift) + " " + x2 + "," + y};
  }).filter(Boolean);
}
```

返回的 `d` 是 SVG 路径语言：`M x1,y` 落笔，`Q 控制点 终点` 画一条二次贝塞尔曲线——控制点放在两音中间、比两端高 `lift` 像素，就成了一个弧。弧越长抬得越高（`lift` 随距离变化，封顶 14）。

### 第 5 步：模板里按数据生成元素

```html
<path v-for="sl in slurPaths(score.bars[b.bi], b)" :key="'s' + sl.a"
      :d="sl.d" fill="none" stroke="#1f2433" stroke-width="1.3"/>
```

就这一行。`v-for` 对每条弧生成一个 `<path>`，`:d` 把算好的路径塞进去。没有 Vue 的话你得自己 `document.createElementNS`、`setAttribute`、还要记得删掉旧的；有了 Vue，列表变了它自己增删。

### 第 6 步：为什么说"数据变了自动重画"

在编辑器里删掉第 4 个音（`bar.notes.splice(4, 1)`），会发生什么？

1. `notes` 变了 → `computed` 里的 `lines` 失效，Vue 重新算布局，每个音的 x 都变了；
2. 模板里 `slurPaths(...)` 依赖 `lines` 和 `bar.slurs` → 重新执行，算出新的路径；
3. `v-for` 发现这条弧的 `key` 还在，就只改它的 `d` 属性；弧线"自己"跑到新位置。

你没有写任何"当音被删除时，移动弧线"的代码。这就是第一节说的：**只管数据**。

### 第 7 步：自己动手验证

打开结果页，F12 → Console，输入：

```js
SCORE_VIEW.score.bars[22]     // 看第 23 小节的数据：notes / ties / slurs
```

想临时加一条弧试试（刷新就没了）：找到页面上 Vue 应用的实例不太方便，最简单的办法是改谱子文件里那一行、再刷新。或者在本地运行（`本地运行.ps1`）时改 `jianpu.js` 的 `lift`，保存刷新，看弧线高度变化——这是理解"模板 → 元素"最快的方法。

### 顺带说：弧线从哪来、为什么不让模型读

识谱时**不是**让大模型读弧线（试过：模型常把谱上的括号认成弧线，而且识谱慢十倍），而是用图像测量：数字上方"又宽又扁、墨迹稀疏"的连通块就是弧线，看它横跨了哪几个音；盖住相同音的是延音线（`~`），盖住不同音的才是圆滑线（`( )`），写进谱子文件，网页再按上面的办法画。

## 八、再往下学

- Vue 官方中文文档 <https://cn.vuejs.org/guide/>，看"基础"部分就够：模板语法、响应式基础、计算属性、条件渲染、列表渲染、事件处理、表单输入绑定、生命周期、组件基础。把文档右上角的 API 风格切到**选项式**，和网站代码对得上；要看懂课程再切到组合式。
- 网站没用、暂时不用学的：单文件组件 `.vue`、Vite 打包、vue-router、Pinia、Element Plus。等哪天网站要做成不刷新的单页应用、或者要登录了，再学。

下一讲：[作图](作图.md)：把唱的音高画成曲线（数据 → 图，用 ECharts，可以先跳过）；再下一讲：[数据——文件、JSON、队列](04-数据与任务.md)：结果、历史、谱库都存在哪里，为什么不用数据库，同一首歌交很多次时数据怎么记。
