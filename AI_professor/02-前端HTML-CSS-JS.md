# 第 2 讲：前端——HTML、CSS 和一点 JavaScript

> 目标：读完以后，你能说出首页上每一块是哪段 Python 拼出来的、用了哪条 CSS 规则、点一下时是哪几行 JavaScript 在动；能在浏览器里按 F12，找到"这个字为什么是绿色的"，当场改一条样式看效果；能自己改首页上的一句话、加一条样式，在本机看到变化。
>
> 先读第 0 讲（请求和响应）和第 1 讲（`page()`、`html.escape`、`static_url`）。本讲的代码都是 `网站/app.py`、`网站/summary.py`、`网站/static/*.js` 里真的代码，有的删了几行，用 `…` 表示。函数名、CSS 类名都能在仓库里搜到。

---

## 一、浏览器拿到一页时，手里有三样东西

第 0 讲说过，打开首页时服务器回的正文是一大段文字。这段文字里混着三种"语言"，各管一件事：

| 语言 | 管什么 | 打个比方 | 在这个网站里放在哪 |
|---|---|---|---|
| **HTML** | 页面上有什么：标题、按钮、输入框、表格 | 房子的墙和门 | `index()`、`job_page()`、`add_card()` 等函数里的 f-string |
| **CSS** | 长什么样：颜色、大小、间距、排成几列 | 装修 | `static/site.css` 一个文件（约 180 行），全站共用 |
| **JavaScript** | 点了以后会怎样：选中变色、显示文件名、自动刷新进度 | 电线和开关 | `JS_FILE`、`PROGRESS_JS` 两个字符串；几处页面里的小 `<script>`；`static/` 下的 `.js` 文件 |

浏览器拿到 HTML 后，从头到尾读一遍，在内存里建一棵"树"（叫 **DOM**，第五节讲），按 CSS 给树上每个节点算出位置和颜色，画到屏幕上；读到 `<script>` 就停下来执行里面的 JavaScript。

这个网站很特别的一点是：**没有单独的 `.html` 文件**，HTML 和小段 JavaScript 都是 Python 字符串，由 `page()` 拼成一个完整的页面；样式在 `static/site.css`（2026-10-15 以前也是 `app.py` 里的一个字符串，第二节和第七节讲为什么搬出来），结果页上的谱子和编辑器用的是 `static/` 里的 JS 文件。

## 二、`page()`：每一页的外壳

第 1 讲已经看过它。这里把它当 HTML 来读，一行一行看：

```python
def page(title, body, refresh=None, status=200, hero=None):
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    # 每页顶上一条紫色横条：标志 + "视唱练习"，点了回首页。首页的横条大一些，下面还有一句介绍（hero）
    logo = f'<img src="{static_url("logo.svg")}" alt="" width="30" height="30">'
    top = (f'<div class="top{"" if hero else " slim"}"><div class="in"><a class="brand" href="/">{logo}视唱练习</a></div>'
           + (f'<div class="hero">{hero}</div>' if hero else "") + '</div>')
    cls = ' class="home"' if hero else ""
    return HTMLResponse(f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">{meta}<title>{html.escape(title)}</title>
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" href="{static_url("logo.svg")}" type="image/svg+xml">
<link rel="apple-touch-icon" href="{static_url("apple-touch-icon.png")}"><link rel="stylesheet" href="{static_url("site.css")}">…</head>
<body{cls}>{top}<div class="wrap">{body}</div></body></html>""", status_code=status)
```

拼出来的 HTML（首页，去掉中间的内容）是这个样子：

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>视唱</title>
  <link rel="icon" href="/favicon.ico" sizes="48x48">
  <link rel="icon" href="/static/logo.svg?v=…" type="image/svg+xml">
  <link rel="apple-touch-icon" href="/static/apple-touch-icon.png?v=…">
  <link rel="stylesheet" href="/static/site.css?v=1792055312">
</head>
<body class="home">
  <div class="top"><div class="in"><a class="brand" href="/"><img src="/static/logo.svg?v=…" alt="">视唱练习</a></div>
                   <div class="hero"><h1>视唱练习：录音自动分析音准和节奏</h1><p>…</p></div></div>
  <div class="wrap"> ……index() 拼的那一大段…… </div>
</body>
</html>
```

逐行说：

- **`<!doctype html>`**：告诉浏览器"按现代标准来排版"。没有这一行，浏览器会进入"怪异模式"（为了兼容上世纪的老网页），宽度、边距的算法都不一样，很多 CSS 效果对不上。永远写在第一行。
- **`<html lang="zh-CN">`**：整页是简体中文。浏览器据此挑中文字形（同一个汉字，简体中文、日文字体的写法有细微差别）、决定要不要弹"翻译此页"，读屏软件也据此用中文朗读。
- **`<head>`**：放"关于这一页的信息"，不直接显示。**`<body>`**：显示出来的内容。
- **`<meta charset="utf-8">`**：页面里的文字是 UTF-8 编码。服务器回答的 `Content-Type: text/html; charset=utf-8`（第 0 讲）已经说过一遍了，这里是第二道保险——比如有人"另存为"把页面存成文件再打开，就只剩这一行能告诉浏览器编码。它必须放在 `<head>` 的最前面（浏览器只在开头一小段里找它），否则中文可能先被当成别的编码显示成乱码。
- **`<meta name="viewport" …>`**：**手机适配最关键的一行**。手机浏览器默认假装自己有大约 980 像素宽，把整页缩小了塞进屏幕——字小得要用手指放大。`width=device-width` 是"按手机屏幕的真实宽度来排版"，`initial-scale=1` 是"一开始不要缩放"。有了这行，下面 CSS 里的 `@media(max-width:600px)` 才会在手机上生效（第四节）。
- **`{meta}`**：只有传了 `refresh` 才有，`<meta http-equiv="refresh" content="60">` 让浏览器 60 秒后自己刷新。进度页用它给 JavaScript 兜底（第五节）。
- **`<title>{html.escape(title)}</title>`**：浏览器标签页上的字、收藏夹里的名字、微信转发时的标题。为什么要转义？`title` 不一定是写死的：结果页的标题是 `f"{who}{kind_t0}的分析结果"`，`who` 来自用户填过的昵称。不转义，有人把昵称写成 `</title><script>…`，就能往页面里塞脚本（第 1 讲的 XSS）。

  顺便看一个写这一讲时发现、已经改掉的小毛病：`job_page()` 以前在拼标题**之前**就把昵称 `html.escape` 了一次（因为标题还要放进 `<h1>`），`page()` 又转义一次。昵称里如果有 `&`，标签页上会显示成 `&amp;`。这叫"重复转义"，不危险，只是难看。现在改成：拼标题时不转义，`page()` 转义 `<title>`，`<h1>` 那里单独 `html.escape(title)`。规则是：**在"放进 HTML 的那一刻"转义一次**，不早也不晚。
- **`<link rel="stylesheet" href="…site.css?v=…">`**：告诉浏览器"样式在这个文件里，去拿"。浏览器读到这一行会再发一个 `GET /static/site.css?v=…`，拿到以后按里面的规则排版；**同一个网址第二次就用缓存**，打开别的页不再下载。`?v=` 后面是文件的修改时间（`static_url()`，第六节）：改了 `site.css`，网址跟着变，浏览器就会去拿新的。所以改样式只要把 `site.css` 复制到服务器、刷新，**不用重启网站**。
  以前这里是 `<style>{CSS}</style>`：`app.py` 里有一个 `CSS = """…"""` 的大字符串，每一页都把它整段塞进 `<head>`。那时有一个细节值得记住：`CSS` 是普通字符串而不是 f-string，因为 CSS 里满是 `{` `}`，写成 f-string 每个都得写成 `{{` `}}`。
- **三个 `<link rel="icon" …>`**：网站的小图标——浏览器标签上、收藏夹里、手机"添加到主屏幕"时显示的那个。`logo.svg` 是标志本身（简谱的三连音"1 3 5"，下面是录音里的三个音；2026-10-15 定稿时是"1 2 3"，11-01 换成谱上真实的三连音），新浏览器直接用它；老浏览器用 `/favicon.ico`（16、32、48 像素三张拼在一个文件里）；iPhone 用 `apple-touch-icon.png`（180 像素的方图，不带圆角——iPhone 会自己切圆角）。后两张都是从 `logo.svg` 生成的。浏览器不管页面写没写，都会自己来要一次 `/favicon.ico`，所以 `app.py` 里专门有一个路由回这个文件。
- **`top`**：每一页顶上的紫色横条，左边是标志和"视唱练习"，点了回首页。首页传了 `hero`（大标题和一句介绍），横条就大一些、带介绍；别的页面没有 `hero`，横条加上 `slim` 这个 class，变窄。**同一段 HTML，用一个 class 区分大小两种样子。**
  2026-10-22 起：标志改版（蓝紫底白图案，44 像素，见 `设计/标志/说明.md`），首页只放标志——"视唱练习"四个字放在 `<span class="brand-t">` 里，CSS `.top:not(.slim) .brand-t{display:none}` 只在首页藏起来（大标题里已经有），别的页面照常显示；名字另写在链接的 `title` 和 `aria-label` 里，读屏软件照样读得出。右边"我的历史"旁边多了一个语言切换 `<a class="top-lang" href="/lang?to=en">English</a>`（英文页面上写"中文"），`/lang` 记下 cookie 再回到刚才那一页。`<html lang=…>` 也跟着变：英文页面是 `lang="en"`，浏览器就不会再弹"翻译此页"。
- **`<body{cls}>`**：首页的 `<body>` 带 `class="home"`，别的页没有。CSS 里 `.home .wrap{margin-top:-24px}` 只对首页生效——让第一张白卡片往上顶 24 像素，压在紫色横幅的下沿上。**用一个 class 区分"是哪一页"**，是很常见的写法。
- **`<div class="wrap">{body}</div>`**：所有页面的内容都在这个盒子里，CSS 给它 `max-width:820px;margin:0 auto`：最宽 820 像素，左右自动留白居中。电脑上不会一行字拉得老长，手机上就是屏幕宽。

### 把 CSS 写在每一页里，还是放进单独的文件？

这个网站两种都用过。2026-10-15 以前，样式是 `app.py` 里一个约 18 KB 的字符串，每一页都带一份；那天搬进了 `static/site.css`。两种做法比一比：

| | 塞进每一页（以前） | 单独的 `site.css`（现在） |
|---|---|---|
| 请求数 | 一个请求拿到全部，打开就是排好版的 | 要多一个请求；网络很慢时可能先闪一下没样式的页面 |
| 缓存 | 每页都重新下载（nginx 压缩后约 4 KB） | 下载一次，之后各页都用缓存 |
| 改了以后 | 改的是 `app.py`，要重启网站才生效 | 复制 `site.css` 到服务器、刷新就生效，不用重启（`?v=` 防缓存） |
| 写起来 | 在 Python 字符串里写 CSS，编辑器不给颜色、语法提示 | 正常的 `.css` 文件，编辑器全力帮忙 |
| 页面大小 | 首页 27 KB、结果页 71 KB（不压缩） | 首页 9 KB、结果页 53 KB，样式另算一次 |

速度上差别很小（压缩后每页只省 4 KB 左右，用户一次只看两三页）。真正的理由是后两行：**改样式不用重启网站，自己动手改样式也方便**。搬的过程见第七节。

注意：搬出去以后**仍然是全站一份样式**，不是每页一份。所有页面的规则都在 `site.css` 里，每一页只用到其中自己的那部分（首页用 `.choice`、`.drop`，结果页用 `.tiles`、`.ftabs`……）。只对某一页生效的规则靠前面说的 `body.home` 这类 class 区分；极少数一次性的小调整直接写在标签上（`style="margin-top:10px"`）。

## 三、HTML：拿首页来认识标签

### 1. 一个标签由什么组成

首页上"上传谱子"那张卡片是这样一行（`index()` 里）：

```html
<label class="choice"><input type="radio" name="score" value="__image__" checked><b>上传谱子</b><span>截图、照片或 PDF，自动识谱</span></label>
```

拆开看：

```
<label class="choice">  …  </label>
 └─┬─┘ └─────┬──────┘
  标签名     属性（名字="值"）

<input type="radio" name="score" value="__image__" checked>
                                                   └──┬──┘
                                     只有名字、没有值的属性（"布尔属性"：写了就是真）
```

- 大多数标签成对出现，`<label>…</label>` 中间是它的"孩子"。`<input>`、`<meta>`、`<img>` 没有孩子，不用写结束标签。
- 标签可以一层套一层。上面这一行就是：`label` 里面套了 `input`、`b`、`span` 三个孩子。
- `class` 是给 CSS 和 JavaScript 用的"标签"，一个元素可以有好几个，用空格隔开：`class="tile warn"`、`class="card ov pair"`。
- `id` 是"全页唯一的名字"：`id="mainform"`、`id="imgbox"`。JavaScript 用 `document.getElementById('imgbox')` 一下就找到它。

### 2. 块和行内

| 标签 | 默认是 | 意思 | 本网站里的例子 |
|---|---|---|---|
| `div` | 块 | 一个没有含义的盒子，独占一行 | `<div class="card">`、`<div class="hint">` |
| `span` | 行内 | 一段没有含义的文字，夹在一行里 | `<span class="drag">，或把文件拖到这里</span>` |
| `p` | 块 | 一段话 | 出错页的"可能是录音太短……" |
| `h1`–`h4` | 块 | 一级到四级标题 | `<h1>{title}</h1>`、`<h2>和以前比</h2>` |
| `b` | 行内 | 加粗 | `<b>上传谱子</b>` |
| `a` | 行内 | 链接 | `<a href="/me">我的历史</a>` |
| `label` | 行内 | 输入框的说明文字 | `<label class="choice">` |

"块"的意思是：它自己占一整行，宽度默认撑满父亲。"行内"是：跟着文字一个挨一个排，宽度由内容决定。CSS 能改它们（`display:block`、`display:flex`），比如 `.choice b{display:block}` 让"上传谱子"几个字独占一行、说明文字掉到下一行。

### 3. 首页的骨架

`index()` 返回的 HTML（只留结构）：

```python
    return page("视唱", f"""
<div class="wx" id="wx">你正在微信里打开本页。如果选不到录音或图片文件，请点右上角 <b>…</b> → <b>在浏览器打开</b>。</div>
{cont}<form method="post" action="/upload" enctype="multipart/form-data" id="mainform">
<div class="card">
<div class="step"><div class="n">1</div><b>曲目</b></div>
<div class="choices">{choices}</div>
{img_box}
{lib_box}
</div>
<div class="card">
<div class="step"><div class="n">2</div><b>上传录音</b></div>
{filebox("file", "audio/*,.m4a,.mp3,.wav,.aac,.amr,.3gp,.ogg,.opus,.caf", "点击上传录音", required=True, icon=ICON_MIC, …)}
<details class="howto" id="howto-audio"><summary>怎么录音、怎么上传？</summary> … </details>
<div class="step" style="margin-top:14px"><div class="n">3</div><b>这段录音唱的是</b></div>
<div class="chips" style="margin:6px 0 2px">
<label class="chip on"><input type="radio" name="kind" value="solfege" checked>唱谱（哆来咪）</label>
<label class="chip"><input type="radio" name="kind" value="lyrics">唱词（歌词）</label></div>
…
</div>
<button type="submit" class="primary">开始分析</button>
<div class="privacy">{ICON_LOCK}<div>结果只能通过上传后得到的链接查看。…</div></div>
</form>
<div class="foot">当前排队：{waiting} 个 · 每段录音约需 1–2 分钟</div>
{JS_FILE}""", hero=hero)
```

画成树：

```
div.wrap
├── div#wx.wx                     微信提示（默认藏着，JS 发现是微信才显示）
├── div.card                      继续练习（{cont}，这台手机练过歌才有）
├── form#mainform                 整个上传表单
│   ├── div.card                  ① 曲目
│   │   ├── div.step              圆圈里的"1" + "曲目"
│   │   ├── div.choices           两张可选卡片（label.choice × 2）
│   │   ├── div#imgbox.sect       上传谱子的大框（filebox）
│   │   └── div#libbox.sect       谱库下拉框（默认 display:none）
│   ├── div.card                  ② 上传录音  ③ 唱谱还是唱词
│   ├── button.primary            开始分析
│   └── div.privacy               小锁和说明
├── div.foot                      当前排队
└── script                        JS_FILE
```

（`div#wx.wx` 是"id 为 wx、class 为 wx 的 div"的简写，F12 里也是这么显示的。）

看出规律了吗：**每一块都是一个 `div`，靠 `class` 告诉 CSS"我是卡片""我是步骤标题"**。HTML 只管结构，长什么样全交给 CSS——同样的 `<div class="card">` 在首页、结果页、出错页上长得一样，改 `.card` 一条规则，全站的卡片一起变。

### 4. 表单：最重要的是 `name`

第 0 讲讲过，表单提交时每个输入框按它的 `name` 变成一个字段，服务器按 `name` 对上函数参数。首页的表单里一共这几个：

| 输入框 | `name` | 交上去的值 | `upload()` 的参数 |
|---|---|---|---|
| 两张曲目卡片（单选） | `score` | `__image__` 或 `__library__` | `score: str = Form("")` |
| 上传谱子的框 | `score_image` | 图片文件 | `score_image: UploadFile = File(None)` |
| 谱库下拉框 | `library_song` | 选中的那个 `<option>` 的 `value` | `library_song: str = Form("")` |
| 上传录音的框 | `file` | 录音文件 | `file: UploadFile = File(...)` |
| 唱谱 / 唱词（单选） | `kind` | `solfege` 或 `lyrics` | `kind: str = Form("solfege")` |

几个要点：

- **单选框靠同一个 `name` 成为一组**。两个 `name="kind"` 的 `radio`，选了一个另一个自动取消；交上去的只有被选中的那个的 `value`。要是不小心把第二个写成 `name="kinds"`，两个就能同时选中，服务器也收不到 `lyrics`。
- **`checked`** 是"一开始就选中"。`index()` 里谱库卡片的 `checked` 是算出来的：`checked = "" if ocr_enabled() else " checked"`——能识谱时默认"上传谱子"，不能识谱（比如本机运行）时默认"谱库"。注意 `" checked"` 前面有个空格，拼进去才是 `value="__library__" checked`。
- **`required`** 是"必填"。录音框有，没选文件就点"开始分析"，浏览器自己弹出"请选择一个文件"，根本不发请求。但它只是方便用户——**服务器照样要检查**（第 1 讲：任何人都能绕过网页直接发请求）。
- **`accept`** 是"文件选择框里优先显示哪些文件"：`audio/*` 是所有音频，`.m4a` 这样的是扩展名。它也只是提示，用户照样能选别的文件，所以服务器还有 `audio_ext()` 和 `ffprobe` 把关。
- **`<select>` 和 `<option>`**：下拉框。`<option value="{html.escape(f)}">{html.escape(t)}</option>`——`value` 是交上去的（谱子文件名），中间的文字是给人看的（曲名）。两处都转义，因为谱库里有大家上传的曲名。
- **`<label>` 把文字和输入框绑在一起**。`label` 里面套着 `input`，点 `label` 的任何地方（卡片上的字、空白）都等于点了那个 `input`。这就是为什么整张 `.choice` 卡片都能点。另一种写法是不套，用 `for` 指过去：`<label for="abc">…</label> <input id="abc">`。首页上的 `<label class="t">谱库曲子</label>` 两样都没有，它只是一个加粗的小标题，点它不会打开下拉框——想改进的话给 `select` 加个 `id`、给 `label` 加个 `for` 就行。
- **`enctype="multipart/form-data"`**：有文件就必须写（第 0 讲）。结果页"给自己起个名字"的表单（`/me/name`）没有文件，就没写，按默认的 `name=张三` 这种格式交。

#### 隐藏字段 `type="hidden"`

`<input type="hidden" name="…" value="…">` 是看不见的输入框：页面上不显示，提交时照样带上，适合"这个值页面已经知道、不用让用户选"的情况。第 1 讲举过"再交一段"表单的例子；现在的 `add_card()` 改成了让用户自己点"唱谱 / 唱词"（因为既可以交另一种，也可以把同一种重唱一遍），所以这个网站目前没有用到隐藏字段。记住一点就够：**隐藏字段也是用户能改的**（F12 里改一下 `value`），服务器必须像对待普通输入一样检查它。

### 5. `filebox()`：一个透明的输入框盖在大框上

浏览器自带的文件选择按钮又小又丑，各家长得还不一样，而且改不了样式。`filebox()` 用了一个常见的办法：

```python
def filebox(name, accept, text, required=False, icon="", small=""):
    """大的上传框：可以点击，也可以把文件拖进来（电脑上）；选好后变绿、显示文件名和大小"""
    return (f'<label class="drop">{icon}<div class="big">{text}<span class="drag">，或把文件拖到这里</span></div>'
            f'<div class="small">{small}</div>'
            f'<div class="fname"></div>'
            f'<input type="file" name="{name}" accept="{accept}"{" required" if required else ""}></label>')
```

配合这几条 CSS：

```css
.drop{position:relative;display:flex;flex-direction:column;align-items:center;…;border:2px dashed #a5b4fc;…}
.drop input[type=file]{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%;height:100%}
.drop .fname{display:none;…}
.drop.has{border-style:solid;border-color:#69db7c;background:var(--good-soft)}
.drop.has .ic,.drop.has .big{color:var(--good)}.drop.has .fname{display:block}
```

- 真正的 `<input type="file">` 还在，但被 `position:absolute;inset:0` 拉到和整个大框一样大（`inset:0` 是 `top:0;right:0;bottom:0;left:0` 的简写），再 `opacity:0` 变成全透明。用户看到的是虚线框、图标和"点击上传录音"，**手指点下去点中的其实是那个透明的输入框**。
- 为什么用 `opacity:0` 而不是 `display:none`？`display:none` 的元素不占位置、点不到。透明的还在那里，点得到，拖文件进来也落在它身上。
- `.fname` 默认藏着。选好文件后 JavaScript 给大框加上 class `has`（第五节），`.drop.has .fname{display:block}` 让文件名出现，边框从虚线变成绿色实线。**JS 只加减一个 class，具体怎么变全写在 CSS 里**——这是本网站前端最常用的套路。
- 一个函数用了两次（谱子框、录音框），`add_card()` 里又用了一次，三处长得一模一样。**重复的 HTML 也要提成函数**，和第 1 讲说的 Python 代码一样。

### 6. `<details>` 和 `<summary>`：不用 JavaScript 的折叠

首页"怎么录音、怎么上传？"：

```html
<details class="howto" id="howto-audio"><summary>怎么录音、怎么上传？</summary>
<p class="tip-brand" data-brand="ios"><b>iPhone</b>：网页拿不到"语音备忘录"里的录音，要先存到"文件"里：…</p>
<p class="tip-brand" data-brand="android"><b>安卓</b>：…</p>
</details>
```

`<details>` 默认只显示 `<summary>` 那一行，点一下展开其余内容，再点收起——浏览器自带，不用写一行 JavaScript。结果页上还有两处：

```python
pro_html = ('<details class="pro" open><summary><b>专业分析</b>（从乐理角度）<span>音准、节奏与速度的详细数据，音高曲线，名词解释</span></summary>'
            + pro_html + '</details>')
```

```python
f'<details><summary>详细信息（给管理员看）</summary><pre style="white-space:pre-wrap;font-size:13.5px">'
f'{html.escape(tail)}</pre></details></div>'
```

- `open` 属性：一开始就是展开的。"专业分析"默认展开，想收起的人点标题。
- 分析失败时，日志的最后 1200 个字放进一个收着的 `<details>`：普通用户不会被一堆英文吓到，管理员点开就能看。`<pre>` 是"保留空格和换行原样显示"，`white-space:pre-wrap` 再让太长的行自动折行。
- `<p>` 上的 `data-brand="ios"`：以 `data-` 开头的属性是**给 JavaScript 用的自定义数据**，浏览器不管它。第五节的 JS 读它，决定 iPhone 上只显示 iPhone 那一段。

"专业分析"小三角的样式也是 CSS 做的：

```css
.pro summary{cursor:pointer;font-size:20px;list-style:none;padding:2px 0}.pro summary::-webkit-details-marker{display:none}
.pro summary:before{content:"▸ ";color:var(--accent)}.pro[open] summary:before{content:"▾ "}
```

先把浏览器自带的小三角去掉（`list-style:none` 管大多数浏览器，`::-webkit-details-marker` 管 Safari），再用 `:before` 自己画一个蓝色的。`.pro[open]` 是"带 `open` 属性的 `.pro`"——展开时 `<details>` 自动加上 `open`，三角就从 ▸ 变成 ▾。

### 7. 表格

"我的历史"（`my_history()`）：

```html
<table class="hist"><tr><th></th><th>时间</th><th>曲目</th><th>唱准的音</th><th>音准</th><th>速度</th></tr>{rows or '<tr><td colspan="6">还没有上传过。</td></tr>'}</table>
```

- `<table>` 是表格，`<tr>` 是一行（table row），`<th>` 是表头格子（加粗、灰底），`<td>` 是普通格子。
- `colspan="6"`：这一格横跨 6 列。一次都没上传时，一整行只放一句"还没有上传过。"
- 每一行开头的格子里是 `<input type="checkbox" name="pick" value="{x["jid"]}">`——多选框。勾两个点"对比"（第五节看它的 JS）。

"和以前比"（`compare_view()`）里的表格多了两个技巧：

```python
        trs += f'<tr class="{"cur" if r["jid"] == jid else ""}"><td>{num}</td><td>{r["when"]}</td><td>{r["kind"]}</td>{vals}</tr>'
    table = ('<h3 class="pb">每一次</h3><div class="tbl-wrap"><table class="hist prog"><tr><th>次</th><th>时间</th>…'
             f'<th>速度</th><th>音准</th><th>明显唱错</th></tr>{trs}</table></div>'
             '<p class="hint">蓝底的是这一次；点“第几次”在新窗口看那一次的结果。</p>')
```

- 当前这一次的那一行带 `class="cur"`，CSS `table.prog tr.cur td{background:var(--accent-soft);font-weight:600}` 让它变蓝底、加粗。
- 表格外面套了一个 `<div class="tbl-wrap">`，为什么？第四节第 10 小节讲。

### 8. 链接

```html
<a href="/me">我的历史</a>                                   普通链接：在当前窗口打开 /me
<a href="/job/{x}#add">《主，我邀请你》…</a>                 # 后面是"页内位置"
<a href="/job/…" target="_blank" rel="noopener">第 2 次</a>   在新窗口（新标签）打开
<a class="btn gray" href="javascript:history.back()">返回上一页</a>
```

- **`#add`**：网址里 `#` 后面的部分叫"片段"，不发给服务器。浏览器打开页面后，自动滚动到 `id="add"` 的元素——`add_card()` 的卡片正是 `<div class="card" id="add">`。所以首页"继续练习"里点一首歌，直接跳到结果页最底下"同一首歌再交一段录音"那里。
- **`target="_blank"`**：在新标签页打开。"和以前比"里点"第几次"用它，因为用户正在看对比，不想丢掉这一页。
- **`rel="noopener"`**：和 `target="_blank"` 配对写。不写的话，新打开的页面能通过 `window.opener` 拿到原来那一页、甚至把它悄悄换成别的网址（叫 "tabnabbing"）。我们的链接都指向自己的网站，风险不大，但这是好习惯：**看到 `target="_blank"` 就顺手写 `rel="noopener"`**（新版浏览器已经默认这样做，老手机上的浏览器不一定）。
- **`javascript:history.back()`**：点了不去任何网址，而是执行一句 JavaScript——"后退一页"，和按手机的返回键一样。出错页用它。
- `class="btn"`：链接也能长得像按钮，样式全靠 CSS（`button,.btn{…}` 那一条同时管 `<button>` 和带 `.btn` 的链接）。**该用 `<a>` 还是 `<button>`**：去另一个网址用 `<a>`；提交表单、在页面里做个动作用 `<button>`。

## 四、CSS：拿网站自己的样式来学

### 1. 一条规则长什么样

```css
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px 22px;margin:14px 0;
box-shadow:0 1px 2px rgba(31,36,51,.04),0 4px 14px rgba(31,36,51,.05)}
```

```
.card { background: var(--card); border: 1px solid var(--line); … }
└─┬─┘   └───┬────┘ └────┬─────┘
 选择器     属性        值
```

意思是："所有 class 里有 `card` 的元素：背景用 `--card` 那个颜色，1 像素实线边框，圆角 16 像素，内边距上下 20、左右 22，外边距上下 14、左右 0，两层很淡的阴影。"

`static/site.css` 为了紧凑（它原来是 `app.py` 里的字符串），一条规则写一行、好几条挤一行，读的时候按 `}` 断开就行。编辑器里装个格式化插件，也能一键把它展开成一条一行。

选择器是"选中哪些元素"。这个网站用到的几种：

| 选择器 | 选中谁 | 网站里的例子 |
|---|---|---|
| `h1` | 所有 `<h1>` | `h1{font-size:24.5px;…}` |
| `.card` | class 有 `card` 的 | `.card{…}` |
| `#feedback textarea` | id 是 `feedback` 的元素里面的 `textarea` | `#feedback textarea{font-family:inherit}` |
| `.drop .fname` | `.drop` 里面（任意深）的 `.fname` | 文件名那一行 |
| `.ftabs>*` | `.ftabs` 的**直接孩子**，不管是什么标签 | 两个标签页 |
| `.tile.warn` | **同时**有 `tile` 和 `warn` 的（中间没空格） | 黄色的指标块 |
| `button,.btn` | `<button>` **或者** `.btn`（逗号=两个都选） | 按钮样式 |
| `input[type=file]` | `type` 属性是 `file` 的 `input` | 透明的上传框 |
| `.pro[open]` | 有 `open` 属性的 `.pro` | 展开的"专业分析" |
| `button:hover` | 鼠标停在上面的按钮 | 按钮变深 |
| `.ftabs .on:after` | `.on` 元素"后面"生成的一个假元素 | 标签下面的蓝线 |

**最容易错的是空格**：`.tile.warn`（同一个元素两个 class）和 `.tile .warn`（`.tile` 里面的某个 `.warn`）完全不同。

### 2. 变量：`:root` 里的 `--accent`

CSS 的第一条：

```css
:root{--bg:#f3f5fa;--card:#fff;--ink:#1f2433;--ink2:#4b5263;--muted:#8a90a0;--line:#e3e7ef;
--accent:#4c6ef5;--accent-d:#3b5bdb;--accent-soft:#edf2ff;--good:#2b8a3e;--good-soft:#ebfbee;
--bad:#c92a2a;--bad-soft:#fff5f5;--warn:#fff4e6;--warn-line:#ffd8a8}
```

- `:root` 就是 `<html>` 这个最外层元素。在它上面定义的 `--名字` 是**自定义属性**（俗称 CSS 变量），里面所有元素都能用 `var(--名字)` 取。
- 网站的主色是一种蓝 `#4c6ef5`，叫 `--accent`；深一点的 `--accent-d` 用在文字、悬停；很淡的 `--accent-soft` 用在选中的卡片底色。按钮、步骤圆圈、选中的卡片边框、输入框获得焦点时的边框……几十处都写 `var(--accent)`。
- 好处：**想换主色，改一个地方**。第九节练习 1 就在 F12 里改它，整页一下子全变。
- 颜色写法：`#4c6ef5` 是红绿蓝各两位十六进制；`rgba(76,110,245,.35)` 是红绿蓝加透明度（0 全透明，1 不透明）——`button.primary` 的阴影就是主色的 35% 透明版。

不过也看得到"没贯彻到底"的地方：`.top{background:linear-gradient(135deg,#4c6ef5 0%,#7048e8 100%)}` 直接写了 `#4c6ef5`，`.tile` 的绿色写的是 `#ebfbee` 而不是 `var(--good-soft)`。所以改 `--accent` 时紫色横幅不会变。真实项目里常有这种情况，读代码时要留心。

### 3. 盒模型和 `box-sizing`

每个元素都是一个盒子，从里到外四层：

```
┌──────────── margin（外边距：和别人隔开，透明）────────────┐
│ ┌────────── border（边框）──────────────────────────────┐ │
│ │ ┌──────── padding（内边距：边框和内容之间）─────────┐ │ │
│ │ │                                                   │ │ │
│ │ │                 content（内容）                   │ │ │
│ │ │                                                   │ │ │
│ │ └───────────────────────────────────────────────────┘ │ │
│ └───────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────┘
```

CSS 的第二条只有一句，却是整个样式表的地基：

```css
*{box-sizing:border-box}
```

`*` 是"所有元素"。它改的是"`width` 指的是哪一层"：

- 浏览器默认（`content-box`）：`width` 只算内容。`width:100%` 再加上 `padding` 和 `border`，盒子就比父亲宽了。
- `border-box`：`width` 包括内容、`padding`、`border`。`width:100%` 就是不多不少和父亲一样宽。

看真实的例子：

```css
select,input[type=text],input[type=number],textarea{width:100%;padding:11px 12px;border:1.5px solid var(--line);…}
```

`.wrap` 最宽 820、左右各 16 的内边距，卡片又有左右 22 的内边距和 1 的边框，所以卡片里能放东西的宽度是 820 − 32 − 44 − 2 = 742 像素。下拉框写了 `width:100%`：

| | 下拉框实际占的宽度 |
|---|---|
| `content-box`（默认） | 742 + 12×2（padding）+ 1.5×2（border）= 769，**右边伸出卡片 27 像素** |
| `border-box`（本网站） | 742，正好 |

几乎所有现代网站开头都有这一行。

`margin:0 auto` 是另一个常用的：左右外边距都设成 `auto`，浏览器把剩下的空白平分到两边——块元素就居中了。`.wrap`、`.top .in`、`.hero` 都这样居中，而且都是 `max-width:820px`，所以横幅里的字和下面卡片左边是对齐的。

### 4. Flexbox：排成一行

`display:flex` 让一个元素的孩子们**横着排成一行**（或者竖着一列），并且能控制对齐、间距、谁伸谁缩。网站里到处都是。

**步骤标题 `.step`**（圆圈数字 + "曲目"）：

```css
.step{display:flex;align-items:center;gap:10px;margin:0 0 14px}
.step .n{flex:none;width:30px;height:30px;border-radius:50%;background:var(--accent);color:#fff;font-weight:700;
display:flex;align-items:center;justify-content:center;font-size:17px}
```

- `.step` 是 flex 容器：圆圈和文字排成一行，`align-items:center` 让它们**竖直方向居中对齐**（不然文字会贴在顶上），`gap:10px` 是中间空 10 像素。
- `.n` 自己：30×30 的方块，`border-radius:50%` 把方块变成圆。它**也是**一个 flex 容器，`align-items:center` + `justify-content:center` 把里面的数字放在正中——这是 CSS 里"上下左右居中"最简单的写法。
- `flex:none`：别缩。flex 默认在空间不够时会压缩孩子，手机上一挤，圆圈可能被压成椭圆。

**标签页 `.ftabs`**（"这一次的结果 | 和以前比"，`view_tabs()` 拼的）：

```python
    a = f'<span class="on">{t1}</span>' if view != "cmp" else f'<a href="/job/{jid}">{t1}</a>'
    b = f'<span class="on">{t2}</span>' if view == "cmp" else f'<a href="/job/{jid}?v=cmp">{t2}</a>'
    return f'<nav class="ftabs">{a}{b}</nav>'
```

```css
.ftabs{display:flex;gap:6px;border-bottom:1.5px solid var(--line);margin:4px 0 16px}
.ftabs>*{position:relative;padding:10px 22px 11px;font-size:19px;font-weight:600;color:var(--ink2);text-decoration:none;border-radius:10px 10px 0 0}
.ftabs a:hover{background:var(--accent-soft);color:var(--accent-d)}
.ftabs .on{color:var(--accent-d)}.ftabs .on:after{content:"";position:absolute;left:10px;right:10px;bottom:-1.5px;height:3px;border-radius:2px;background:var(--accent-d)}
```

- 两个标签横排，整条下面一根 1.5 像素的灰线。
- **当前标签是 `<span>`，另一个是 `<a>`**：当前那页不用再点，所以不是链接；`.ftabs a:hover` 只选 `a`，当前标签鼠标放上去也不会变色。HTML 的选择直接决定了交互，CSS 一行都不用多写。
- `.ftabs>*` 用 `>*` 同时选中 `span` 和 `a`，给它们一样的大小。`border-radius:10px 10px 0 0` 是"左上、右上圆角，下面两个直角"，悬停时的淡蓝底看起来像一个标签页。
- 蓝色下划线见下面第 6 小节。

**"继续练习"和"之前的报告" `.cont`**：

```css
.cont{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.cont a{display:flex;flex-direction:column;padding:8px 14px;border:1.5px solid var(--line);border-radius:12px;…}
.cont a:hover{border-color:#c5d3ff;background:var(--accent-soft)}.cont.prevs{margin:0 0 14px}.cont a span{font-size:13.5px;color:var(--muted)}
```

- `flex-wrap:wrap`：一行放不下就换行。手机上三四个小卡片自动排成两三行，电脑上一行。
- 每个 `<a>` 本身又是 `flex-direction:column`（竖着排）：里面的 `<b>《歌名》</b>` 和 `<span>交过 3 次…</span>` 本来是行内的、会挤在一行，变成 flex 的孩子以后就一上一下。
- `.cont.prevs`：同样的样式，在"和以前比"里换一个外边距。**加一个 class 做小变化**，不复制整套规则。

写这一讲时，CSS 里还留着 `.runs` / `.run` 两条规则（以前"唱谱 2 次 | 唱词 1 次"那一排按钮的样式），HTML 早就不用了，已经删掉。CSS 不会报"这条没人用"，删页面时要顺手删样式，否则样式表只会越来越长。

### 5. Grid：排成几列

Flex 管"一行"，Grid 管"一张格子"。结果页"总体"卡片里三个指标块（`summary.render()` 拼的）：

```python
        tiles = ('<div class="tiles">' + "".join(
            f'<div class="tile {lv}"><div class="tl">{e(n)}</div><div class="tv">{e(v)}</div><div class="tn">{e(t)}</div></div>'
            for n, v, t, lv in mets) + "</div>") if mets else ""
```

拼出来大致是（数字只是举例）：

```html
<div class="tiles">
  <div class="tile ok"><div class="tl">唱准的音</div><div class="tv">86%</div><div class="tn">… 个音里有 … 个唱准了</div></div>
  <div class="tile warn"><div class="tl">音准</div><div class="tv">有一段唱偏了</div><div class="tn">…</div></div>
  <div class="tile ok"><div class="tl">节奏</div><div class="tv">长短准确</div><div class="tn">长音也基本唱满了</div></div>
</div>
```

```css
.tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:6px}
```

- `grid-template-columns:repeat(3,1fr)`：分成 3 列，每列 `1fr`（一份）——三列一样宽，不管里面字多字少。用 flex 也能排，但 flex 的宽度会受内容影响，"有一段唱偏了"字多，那一块就会宽一些。要"整齐的几列"，用 grid。
- `.tl`、`.tv`、`.tn` 是 label / value / note 的缩写：小标题、大字结论、说明。

同样用 grid 的还有：首页两张曲目卡片 `.choices{display:grid;grid-template-columns:1fr 1fr;gap:10px}`，反馈的三个选项 `.fbopts{…repeat(3,1fr)…}`。

`summary.render()` 还有一个 `pdf=True` 的分支，把指标排成 `<table class="tiles">`，注释里写着原因："PDF 的排版引擎不支持网格布局"。**浏览器支持什么 CSS，要看是哪个"浏览器"**——生成 PDF 的程序也是一种浏览器，只是更老实。

### 6. 定位和伪元素：标签的下划线、标题前的小圆章

**`position:relative` + `position:absolute`** 是一对：`absolute` 的元素脱离正常排版，按 `top/left/right/bottom` 放在"最近一个 `position` 不是默认值的祖先"的某个位置。所以通常给父亲写 `relative`（自己位置不动，只是当个参照物），给孩子写 `absolute`。

标签页的蓝色下划线就是这样画的：

```css
.ftabs>*{position:relative;…}
.ftabs .on:after{content:"";position:absolute;left:10px;right:10px;bottom:-1.5px;height:3px;border-radius:2px;background:var(--accent-d)}
```

- **`:after`**（新写法是 `::after`，两种都认）是一个**伪元素**：HTML 里没有，CSS 在元素内容的最后面"变"出一个小盒子。必须写 `content`，哪怕是空的 `""`，否则不出现。
- `left:10px;right:10px`：左右各缩进 10 像素，所以线比文字区域短一点。
- `bottom:-1.5px`：往下伸出 1.5 像素——正好压在 `.ftabs` 那条 1.5 像素的灰色底线上。当前标签下面是一段蓝线"盖住"了灰线，看起来像标签和下面的内容连在一起。
- 不用伪元素的话，就得在 HTML 里多写一个空的 `<i></i>` 专门画线。**纯装饰的东西用伪元素，HTML 保持干净**。

"和以前比"卡片里，每个小标题前面有一个彩色圆章（✓ = ! ↺）：

```css
.ov h3{font-size:17px;margin:16px 0 8px;display:flex;align-items:center;gap:6px}
.ov.pair h3{font-size:15px;font-weight:700;margin:16px 0 6px}.ov.pair h3:before{color:#fff;border-radius:50%;width:18px;height:18px;font-size:12px;display:inline-flex;align-items:center;justify-content:center}
.ov.pair h3.pi{color:#d9480f}.ov.pair h3.pi:before{content:"!";background:#e8590c}
.ov.pair h3.pb{color:#5c5f66}.ov.pair h3.pb:before{content:"=";background:#868e96}
.ov.pair h3.pg{color:#2b8a3e}.ov.pair h3.pg:before{content:"✓";background:#2f9e44}
.ov.pair h3.pa{color:#c2255c}.ov.pair h3.pa:before{content:"↺";background:#d6336c}
```

对应 `compare_view()` 里：

```python
        for k, t, cls in (("better", "这一次比上一次好的地方", "pg"), ("still", "一直没改好的", "pb"),
                          ("again", "以前改好过、这一次又犯的", "pa"), ("new", "这一次新出现的问题", "pi")):
            if pr.get(k):
                body += f'<h3 class="{cls}">{t}</h3><ul>' + "".join(f"<li>{e(x)}</li>" for x in pr[k]) + "</ul>"
```

- Python 只决定"这个标题是哪一类"（`pg`/`pb`/`pa`/`pi`），颜色和图标全在 CSS。
- 共同的部分（白字、圆形、18×18、居中）写在 `.ov.pair h3:before` 一条里；每一类只写自己不同的 `content` 和 `background`。这种"公共的写一次、差异单独写"的分法，和 Python 里提函数是一个道理。
- `h3` 是 `display:flex`，所以伪元素圆章和文字自动排成一行、竖直居中。

"还可以改进的地方"前面的 1、2、3 也是伪元素，数字由 CSS **计数器**自动产生：

```css
.ov ol{counter-reset:n}.ov ol li{counter-increment:n;position:relative;padding-left:40px}
.ov ol li:before{content:counter(n);position:absolute;left:12px;top:11px;width:20px;height:20px;border-radius:50%;background:#ffe8cc;color:#d9480f;…}
```

`counter-reset:n` 在 `<ol>` 开头把计数器 `n` 归零，每个 `li` 加一，`content:counter(n)` 把当前值写出来。`li` 左边留出 40 像素，圆圈 `absolute` 放进这块空地。

**隐藏的单选框**：首页"唱谱 / 唱词"两个胶囊按钮里其实各有一个 `radio`：

```css
.chip{position:relative;border:1.5px solid var(--line);border-radius:999px;padding:6px 16px;cursor:pointer;background:#fff;…}
.chip input{position:absolute;opacity:0;pointer-events:none}
.chip.on{border-color:var(--accent);background:var(--accent);color:#fff}
```

- `border-radius:999px`：圆角大到超过高度的一半，两头就是半圆——胶囊形。
- 圆圈单选框被 `opacity:0` 藏起来，`pointer-events:none` 让它连点击都不接，点击落在外面的 `label` 上，`label` 再替它选中。
- 选中的那个要变蓝，靠 JavaScript 给 `label` 加 `.on`（第五节）。为什么不用纯 CSS？新的 CSS 有 `.chip:has(input:checked)`（"里面有被选中的 input 的 `.chip`"），一行就能做到，但它是 2022–2023 年才普及的，老手机、老版本微信里的浏览器不认。用 JS 加 class 哪里都能用。

### 7. 状态：`:hover`、`:focus`、`:disabled` 和动画

```css
button:hover,.btn:hover{background:var(--accent-d)}button:active{transform:translateY(1px)}
select:focus,input:focus,textarea:focus{outline:none;border-color:var(--accent)}
button.primary:hover{filter:brightness(1.06)}button.primary:disabled{opacity:.7;cursor:wait}
```

- `:hover`：鼠标停在上面。手机没有鼠标，手指点一下时有的浏览器会短暂触发，所以**不要把重要信息只放在 `:hover` 里**。
- `:active`：按下去的那一瞬间。按钮往下移 1 像素，有"按下去了"的感觉。
- `:focus`：输入框被点中、正在输入。把浏览器默认的粗外框（`outline`）去掉，换成主色边框。
- `:disabled`："开始分析"被 JS 禁用后（第五节），变半透明，鼠标变成"等待"的样子。
- `transition:border-color .15s`、`transition:all .15s`：属性变化时用 0.15 秒慢慢过渡，而不是一下跳过去。选中卡片时边框颜色是"渐变"过去的，就是它。

进度页的转圈和进度条：

```css
.spin{flex:none;width:26px;height:26px;border:3px solid #d0dbff;border-top-color:var(--accent);border-radius:50%;animation:sp 1s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
.pbar i{display:block;height:100%;width:0;border-radius:999px;background:linear-gradient(90deg,#4c6ef5,#7048e8);transition:width .9s ease}
```

- 转圈：一个圆形边框，四条边三条是淡蓝、只有上边是主色，然后 `@keyframes sp` 定义"转到 360 度"，`animation:sp 1s linear infinite` 每秒转一圈、匀速、永远转。一个 `<span class="spin"></span>`，没有图片，没有 JS。
- 进度条：JS 每 2 秒改一次 `width`（第五节），`transition:width .9s ease` 让它在 0.9 秒内滑过去，而不是一格一格跳。**JS 只给目标值，动画交给 CSS**。

### 8. `@media`：手机上换一种排法

CSS 里一共 4 处 `@media`：

```css
@media(max-width:600px){.row2,.choices{grid-template-columns:1fr}.hero h1{font-size:27px}.card{padding:16px}}
@media(max-width:480px){.tiles{gap:6px}.tile{padding:10px 8px}.tile .tv{font-size:18px}}
@media(max-width:520px){.ed-lab{width:100%;margin-bottom:-2px}.ed-btn{padding:7px 10px}}
@media(hover:none){.drag{display:none}}
```

- `@media(max-width:600px){…}`：**屏幕宽度不超过 600 像素时**，花括号里的规则才生效。首页两张曲目卡片在电脑上并排两列（`1fr 1fr`），手机上改成一列（`1fr`），不然每张卡片窄得字都挤成竖排；大标题小一点；卡片内边距从 22 缩到 16，给内容多留点地方。
- 480 以下：三个指标块还是三列（三个数字并排一眼能比较），但缩小间距、内边距和字号，免得"有一段唱偏了"挤不下。
- 520 以下：编辑器里按钮的标签单独占一行。
- `@media(hover:none)`：**这台设备没有"悬停"能力**（也就是触屏手机）。首页上传框里"，或把文件拖到这里"这几个字只在电脑上有意义，手机上藏掉。按"能不能悬停"判断比按宽度判断准：平板很宽，但也拖不了文件。

这些规则写在后面，而且只在条件满足时生效，所以会盖过前面同样优先级的规则（下面第 11 小节）。记得：没有第二节那行 `viewport`，手机会假装自己 980 像素宽，这些 `@media` 全都不会触发。

### 9. 字体

```css
body{margin:0;background:var(--bg);color:var(--ink);line-height:1.7;font-size:18px;
font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC","WenQuanYi Micro Hei",sans-serif}
```

`font-family` 是一张"候选名单"，浏览器从左往右找这台机器上有的第一个：苹方（苹果）、微软雅黑（Windows）、Noto Sans CJK（安卓、Linux）、文泉驿（老 Linux），都没有就用系统默认的无衬线字体。`font-size:18px` 比浏览器默认的 16 大，`line-height:1.7` 行距宽松，手机上读长段的点评不累。

`body{margin:0}`：浏览器默认给 `body` 8 像素外边距，去掉它，紫色横幅才能顶到屏幕边。

### 10. 表格太宽怎么办：`overflow-x:auto`

手机屏幕三百多像素宽，"和以前比"的表格有 7 列，放不下。两种处理：

```css
table{border-collapse:collapse;width:100%;font-size:15.5px;margin:8px 0;display:block;overflow-x:auto}
.tbl-wrap{overflow-x:auto;margin-top:12px}table.prog{font-size:14.5px;white-space:nowrap}
```

- 第一条管所有表格：`display:block` 把表格当成普通盒子，`overflow-x:auto` 是"横着放不下时，出现横向滚动条（手机上是左右滑）"，而不是把整页撑宽。整页被撑宽的后果是：用户上下滑的时候页面也左右晃，所有卡片都被拉宽、字变小。
- 第二种是"和以前比"用的：外面套一个 `<div class="tbl-wrap">` 负责滚动，表格自己保持表格的样子，再加 `white-space:nowrap`（格子里的字不折行），宽了就滑。把"滚动"交给外面一层，是更常见、更稳的写法——表格的列宽算法不被 `display:block` 打乱。
- `border-collapse:collapse`：相邻格子的边框合并成一条线，而不是两条线中间夹一道缝。

音高曲线图同理：`.ct-scroll{overflow-x:auto}.ct-scroll .ct{min-width:600px;…}`——图在手机上至少 600 像素宽（再窄就看不清），滑着看。

### 11. 层叠和优先级：两条规则打架听谁的

一个元素常常被好几条规则同时选中，它们设了同一个属性，就要决定听谁的。规则按顺序比：

1. **`!important`**（本网站没用，也不建议用）。
2. **写在元素上的 `style="…"`** 比样式表里的任何选择器都强。
3. **选择器的"分量"**（优先级，specificity）：数一数选择器里有几个 id、几个 class / 属性 / 伪类、几个标签名 / 伪元素，记成（id 数，class 数，标签数），从左往右比大小。
4. 分量一样，**写在后面的赢**。

拿指标块里的大字来看。"音准：有一段唱偏了"那一块是 `<div class="tile warn">`，里面 `<div class="tv">`。有两条规则都设了它的颜色：

```css
.tile .tl{…}.tile .tv{font-size:20px;font-weight:700;margin:2px 0;color:#2b8a3e}
.tile.warn .tv{color:#d9480f}
```

| 规则 | id | class | 标签 | 分量 |
|---|---|---|---|---|
| `.tile .tv` | 0 | 2 | 0 | (0,2,0) |
| `.tile.warn .tv` | 0 | 3 | 0 | (0,3,0) ← 赢 |

所以字是橙色 `#d9480f`。而 `font-size:20px`、`font-weight:700` 只有第一条设了，没人争，照样生效。**这就是"层叠"：每个属性单独比，最后的样子是好几条规则拼起来的。** `.tile` 的"ok"类型 CSS 里根本没写规则——绿色是 `.tile` 和 `.tile .tv` 的默认值，`warn` 和 `note` 才覆盖它。

再看"写在后面的赢"。CSS 里有：

```css
.ov h3{font-size:17px;margin:16px 0 8px;display:flex;align-items:center;gap:6px}
…
.ov.pair h3{font-size:15px;font-weight:700;margin:16px 0 6px}
```

"和以前比"卡片是 `class="card ov pair"`，两条都选中它的 `h3`。`.ov.pair h3` 是 (0,2,1)，`.ov h3` 是 (0,1,1)，前者分量大，字号 15。`display:flex` 只有前一条设了，照样生效——所以圆章和文字仍然排成一行。

一个分量相同、靠先后定胜负的例子：

```css
.btn.gray,button.gray{background:#edf0f5;color:var(--ink)}.btn.gray:hover,button.gray:hover{background:#e1e5ee}
```

悬停在灰按钮上时，`button:hover,.btn:hover{background:var(--accent-d)}`（(0,2,0)，`.btn` 加 `:hover`）和 `.btn.gray:hover`（(0,3,0)）都选中它，后者分量大，所以灰按钮悬停是变深灰，而不是变成蓝色。如果当初只写 `.gray:hover`（(0,2,0)），它和 `.btn:hover` 一样重，就得靠"写在后面"取胜——这类"顺序一换样式就坏"的规则很脆弱，所以宁可多写一个 class，让分量说话。

最后，`style="…"` 最强：首页谱库框是 `<div id="libbox" class="sect" style="display:none">`，JS 显示它时也是改 `style`（`lbox.style.display = 'block'`）。用 `style` 而不是 class，是因为这个"显示 / 隐藏"完全由 JS 控制，和样式表没关系。

## 五、JavaScript：不用框架，直接动页面

### 1. 脚本在哪里、什么时候运行

`JS_FILE` 拼在首页 HTML 的**最后**（`{JS_FILE}""", hero=hero)`），结果页也是放在 `add_card()` 后面。浏览器从上往下读 HTML，读到 `<script>` 就停下来执行。放在最后，执行时上面所有元素都已经建好了，`document.querySelector('.drop')` 一定找得到。如果放在 `<head>` 里，执行的时候页面还是空的，什么都找不到——这是初学者最常见的"JS 不起作用"的原因。

### 2. DOM：页面在 JavaScript 眼里的样子

浏览器把 HTML 读成一棵树，树上每个节点是一个对象，这棵树叫 **DOM**（文档对象模型）。JavaScript 通过它读、改页面。本网站用到的全部操作：

| 写法 | 意思 | 例子（来自 `JS_FILE`、`PROGRESS_JS`） |
|---|---|---|
| `document.getElementById('x')` | 找 id 为 x 的元素 | `document.getElementById('imgbox')` |
| `document.querySelector('选择器')` | 找第一个符合 CSS 选择器的 | `document.querySelector('input[name=file]')` |
| `document.querySelectorAll('选择器')` | 找全部，返回一个列表 | `document.querySelectorAll('.drop')` |
| `元素.querySelector(…)` | 只在这个元素里面找 | `d.querySelector('.fname')` |
| `元素.classList.add('has')` / `.remove` | 加 / 去掉一个 class | 上传框变绿 |
| `元素.classList.toggle('on', 真假)` | 真就加，假就去掉 | 胶囊按钮变蓝 |
| `元素.textContent = '…'` | 改里面的文字 | 显示文件名、进度百分比 |
| `元素.style.display = 'none'` | 改 `style` 属性里的一项 | 藏起谱库框 |
| `元素.getAttribute('data-brand')` | 读属性 | 判断是 iPhone 那一段还是安卓 |
| `元素.setAttribute('accept', '…')` | 改属性 | iPhone 上改上传框的 `accept` |
| `元素.checked`、`元素.files`、`元素.disabled` | 输入框的状态 | 选中没有、选了哪些文件、能不能点 |

注意 CSS 选择器在这里**原样复用**：CSS 里怎么选，JS 里就怎么找。学会第四节的选择器，这一半也会了。

`textContent` 和 `innerHTML` 的区别要记住：`textContent = '✓ ' + 文件名` 把文件名当**纯文字**放进去；如果写 `innerHTML = '✓ ' + 文件名`，文件名里的 `<img src=x onerror=…>` 就会被当成 HTML 执行——又是 XSS。本网站显示用户给的东西一律用 `textContent`。

### 3. 事件：用户做了什么

```javascript
元素.addEventListener('事件名', function(ev){ …发生时做的事… });
```

"监听"：先登记一个函数，等事件发生时浏览器来调用它。本网站用到的事件：

| 事件 | 什么时候发生 | 用在哪 |
|---|---|---|
| `change` | 单选框、多选框、文件框的值变了 | 胶囊按钮、选了文件、历史页勾选 |
| `submit` | 表单要提交了 | 禁用"开始分析"、历史页的对比 |
| `dragenter` / `dragover` / `dragleave` / `drop` | 拖文件进来 / 在上面 / 离开 / 松手 | 电脑上往大框里拖文件 |

`ev`（事件对象）里有这次事件的详细信息，`ev.preventDefault()` 是"别做浏览器默认的那件事"。

### 4. `JS_FILE` 逐段读

**① 胶囊按钮选中变蓝**

```javascript
document.querySelectorAll('.chip input').forEach(function(r){ r.addEventListener('change', function(){
  document.querySelectorAll('.chip').forEach(function(l){ var i = l.querySelector('input'); if (i && i.name === r.name) l.classList.toggle('on', i.checked); }); }); });
```

给每个胶囊里的 `radio` 登记：一变化，就把**同一组**（`name` 相同）的所有胶囊按"选没选中"加上或去掉 `.on`。为什么要遍历所有的？因为单选框选中 B 时，A 是被**自动**取消的，A 自己不会触发 `change`——只能在 B 变化时把整组都刷一遍。

（下面的 `syncRadios()` 其实也会刷新所有 `.chip`，所以这一段和它有重叠。功能没问题，只是多做了一遍——读老代码常会碰到这种"后来加的把先前的包含了"的情况。）

**② 文件大小写成人话**

```javascript
function fmtSize(n){ return n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB'; }
```

`a ? b : c` 是"a 成立就是 b，否则 c"，和 Python 的 `b if a else c` 一样。1048576 = 1024 × 1024，大于 1 MB 写"2.3 MB"，否则写"350 KB"，最少写"1 KB"（不会出现"0 KB"）。

**③ 上传框：显示文件名、支持拖进来**

```javascript
document.querySelectorAll('.drop').forEach(function(d){
  var inp = d.querySelector('input[type=file]'), nm = d.querySelector('.fname');
  function show(){
    if (inp.files.length) { d.classList.add('has'); nm.textContent = '✓ ' + inp.files[0].name + '（' + fmtSize(inp.files[0].size) + '）'; }
    else { d.classList.remove('has'); }
  }
  inp.addEventListener('change', show);
  ['dragenter', 'dragover'].forEach(function(e){ d.addEventListener(e, function(ev){ ev.preventDefault(); d.classList.add('over'); }); });
  ['dragleave', 'drop'].forEach(function(e){ d.addEventListener(e, function(){ d.classList.remove('over'); }); });
  d.addEventListener('drop', function(ev){ ev.preventDefault(); if (ev.dataTransfer.files.length) { inp.files = ev.dataTransfer.files; show(); } });
});
```

- 页面上可能有两个上传框（谱子、录音），`forEach` 对每个都做一遍。`d`、`inp`、`nm` 在每一轮里各是各的，`show` 函数"记住"了自己这一轮的三个变量（这叫**闭包**）——所以选了录音，变绿的是录音框，不会是谱子框。
- `inp.files` 是选中的文件列表，`files[0].name`、`.size` 是名字和字节数。文件**还没上传**，这些信息浏览器本地就有。
- 拖拽：`dragover` 时必须 `ev.preventDefault()`，否则浏览器不允许在这里松手；`drop` 时也要 `preventDefault()`，否则浏览器的默认行为是"打开这个文件"——用户的页面会被换成一段录音的播放页。拖进来时加 `.over`（CSS `.drop:hover,.drop.over{…}` 让框变深），离开或松手时去掉。
- `inp.files = ev.dataTransfer.files`：把拖进来的文件塞给那个透明的输入框。这样提交时和"点选的"完全一样，服务器分不出来，也不用分。

**④ 曲目卡片：选哪个就显示哪个框**

```javascript
function syncRadios(){
  document.querySelectorAll('.choice, .chip').forEach(function(l){ var r = l.querySelector('input'); l.classList.toggle('on', r.checked); });
  var img = document.querySelector('input[name=score][value=__image__]'), box = document.getElementById('imgbox');
  if (box) box.style.display = (img && img.checked) ? 'block' : 'none';
  var lib = document.querySelector('input[name=score][value=__library__]'), lbox = document.getElementById('libbox');
  if (lbox) lbox.style.display = (lib && lib.checked) ? 'block' : 'none';
}
document.querySelectorAll('.choice input, .chip input').forEach(function(r){ r.addEventListener('change', syncRadios); });
syncRadios();
```

- 选"上传谱子"：显示 `#imgbox`、藏起 `#libbox`；选"谱库"反过来。
- `input[name=score][value=__image__]`：两个属性条件连写，"name 是 score **并且** value 是 `__image__`"。
- 最后一行 `syncRadios();` 页面一打开就先执行一次：本机运行时默认选中的是"谱库"，HTML 里 `#libbox` 写的是 `display:none`，不先同步一次，用户就看不到下拉框。还有一种情况：用户选好以后按了后退又回来，浏览器可能记住了他上次选的单选框，但 `.on` 的 class 是 HTML 里写死的那个——一打开就同步，两者才对得上。**页面状态以输入框为准，样式每次从它算出来。**

**⑤ 在微信里打开时提醒一句**

```javascript
if (/MicroMessenger/i.test(navigator.userAgent)) { var wx = document.getElementById('wx'); if (wx) wx.style.display = 'block'; }
```

`navigator.userAgent` 是浏览器自报的身份（第 0 讲请求头里的 `User-Agent`），微信内置浏览器里带 `MicroMessenger`。`/…/i` 是正则表达式，`i` 不分大小写，`.test()` 返回真假。微信里有时选不到文件，所以提示"在浏览器打开"。`.wx` 默认 `display:none`，这里才显示。

**⑥ iPhone：直接进"文件"**

```javascript
var isIOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
if (isIOS) {
  var au = document.querySelector('input[name=file]');
  if (au) au.setAttribute('accept', '.m4a,.mp3,.wav,.aac,.caf,.amr,.3gp,.ogg,.opus,.flac');
}
```

- 后半句是专门对付 iPad 的：新版 iPad 的 Safari 自称是 Mac（`MacIntel`），只能靠"有多点触控"把它认出来——Mac 电脑没有触屏。
- 代码上面的注释说了原因：`accept` 里有 `audio/*` 时，iPhone 点上传会弹出"照片图库 / 拍照或录像 / 选取文件"三项，录音其实只能在"文件"里找到；只写扩展名，就直接进"文件"。**同一个属性，不同的系统理解不一样**，这种事只能靠真机试出来。

**⑦ "怎么录音"：只显示自己手机的那一段**

```javascript
(function(){
  var ha = document.getElementById('howto-audio');
  if (!ha) return;
  var key = isIOS ? 'ios' : (/Android|HarmonyOS/i.test(navigator.userAgent) ? 'android' : '');
  if (!key) return;
  ha.querySelectorAll('.tip-brand').forEach(function(p){ p.style.display = p.getAttribute('data-brand') === key ? '' : 'none'; });
  ha.open = true;
})();
```

- `(function(){ … })();` 是"定义一个函数并马上执行"。为什么不直接写？为了里面能 `return`（中途退出），也为了 `ha`、`key` 这些变量只在里面有效，不和页面上别的脚本抢名字。
- iPhone 上藏起安卓那段、安卓上藏起 iPhone 那段；电脑上（`key` 为空）两段都显示。`style.display = ''` 是"清掉我设的值，回到 CSS 原来的样子"。
- `ha.open = true`：把 `<details>` 展开——手机用户最需要这段说明，直接摊开给他们看；电脑上保持收起。

**⑧ 点"开始分析"后禁用按钮**

```javascript
var mf = document.getElementById('mainform');
if (mf) mf.addEventListener('submit', function(){ var b = mf.querySelector('button.primary'); b.disabled = true; b.textContent = '正在上传，请稍候…'; });
```

- 一段 10 MB 的录音在慢网络上要传十几秒。这期间页面看起来没反应，用户很可能再点一次——就传了两遍、排了两个任务。禁用按钮、改成"正在上传，请稍候…"，用户知道在动，也点不了第二次。CSS `button.primary:disabled{opacity:.7;cursor:wait}` 让它看起来"按不动"。
- 没有 `preventDefault()`，所以表单照常提交，只是顺便改了按钮。
- 如果用户没选录音，`required` 让浏览器在**触发 `submit` 之前**就拦下来，这段代码不会执行，按钮不会被错误地禁用。

### 5. 一段脚本，两个页面用：处处 `if (…)`

`JS_FILE` 不只在首页用，结果页最后也带着它（`tail = "" if job.get("mismatch") else add_card(jid, job) + JS_FILE`），因为"再交一段"的卡片里也有上传框和胶囊按钮。可是结果页上没有 `#imgbox`、`#libbox`、`#mainform`、`#howto-audio`。所以你会看到处处是：

```javascript
if (box) box.style.display = …;
if (lbox) lbox.style.display = …;
var ha = document.getElementById('howto-audio');
if (!ha) return;
if (mf) mf.addEventListener(…);
```

`getElementById` 找不到时返回 `null`，`null.style` 会报错，**一行报错，后面的脚本全部不执行**。所以凡是"这一页可能没有"的元素，用之前先判断。

### 6. 写在 Python f-string 里的 JavaScript：`{{` 和 `}}`

`JS_FILE`、`PROGRESS_JS` 是普通字符串，花括号照写。但有几处脚本直接写在 f-string 里，比如反馈卡片（`feedback_card()`）：

```python
<script>document.querySelectorAll('.fbopt input').forEach(function(r){{ r.addEventListener('change', function(){{
document.querySelectorAll('.fbopt').forEach(function(l){{ l.classList.toggle('on', l.querySelector('input').checked); }}); }}); }});</script>"""
```

f-string 里 `{` 是"这里要填 Python 变量"，所以 JavaScript 自己的花括号要写成 `{{`、`}}`，输出时才变回 `{`、`}`。少写一个，Python 直接报语法错误或者把 JS 当变量名去找。这是"在 Python 里拼前端"最烦人的地方，也是 JS 大段的时候最好单独放进 `static/*.js` 的原因之一。

### 7. 拦下表单自己跳转：历史页的"对比"

`my_history()` 里，表格外面是一个 `GET` 表单，每行一个 `name="pick"` 的多选框：

```html
<form method="get" action="/compare" id="cmp"> … <button class="btn" type="submit" id="cmpbtn" disabled>对比勾选的两次</button> …</form>
```

```javascript
(function(){var f=document.getElementById('cmp'),b=document.getElementById('cmpbtn');function u(){var c=f.querySelectorAll('input[name=pick]:checked');b.disabled=c.length!==2;}
f.addEventListener('change',u);f.addEventListener('submit',function(e){var c=f.querySelectorAll('input[name=pick]:checked');if(c.length!==2){e.preventDefault();return;}
e.preventDefault();location.href='/compare?a='+c[0].value+'&b='+c[1].value;});})();
```

（Python 里写的是 `{{ }}`，这里还原成了浏览器收到的样子。）

- 监听整个表单的 `change`：任何一个多选框变化都会**冒泡**到表单上，不用给每个多选框单独登记。正好勾了两个，按钮才能点。
- `:checked` 是伪类，"被勾上的"。
- 提交时 `e.preventDefault()` 拦下表单的默认行为，自己拼网址跳过去。为什么？浏览器默认会交成 `/compare?pick=25c2…&pick=d9cc…`，而服务器的 `compare(a: str = "", b: str = "")` 要的是 `a` 和 `b`。用 JS 改成 `?a=…&b=…`。
- 那为什么还要写成 `<form>`、用 `submit` 事件，而不是一个普通按钮加 `click`？按回车也能提交、读屏软件知道这是表单——用 HTML 原本的东西，再用 JS 补一点，是稳妥的写法。

### 8. `PROGRESS_JS`：不刷新页面，每 2 秒问一次

```javascript
(function(){
  var bar = document.getElementById('pbar'), txt = document.getElementById('ptxt'), num = document.getElementById('pnum');
  var st0 = bar.getAttribute('data-status');
  function tick(){
    fetch(location.pathname + '/progress', {cache: 'no-store'}).then(function(r){ return r.json(); }).then(function(p){
      if (p.status !== st0) { location.reload(); return; }
      bar.style.width = p.pct + '%'; num.textContent = p.pct + '%'; txt.textContent = p.msg;
    }).catch(function(){});
  }
  setInterval(tick, 2000); tick();
})();
```

它配合 `progress_card()` 拼的 HTML：

```python
    return (f'<div class="card"><div class="status"><span class="spin"></span><span id="ptxt">{html.escape(msg)}</span></div>'
            f'<div class="pwrap"><div class="pbar"><i id="pbar" data-status="{job.get("status")}" style="width:{pct}%"></i></div>'
            f'<span class="pnum" id="pnum">{pct}%</span></div><div class="hint">{note}</div></div>{PROGRESS_JS}')
```

一行一行：

- **`data-status="{job.get("status")}"`**：Python 把"拼这一页时的状态"（`queued`、`running` 或 `ocr`）写在进度条上。JS 用 `getAttribute('data-status')` 读出来存成 `st0`。**服务器给 JS 传一点数据，最简单的办法就是写进 `data-` 属性。**传一大块数据时（比如整份谱子）才用 `window.SCORE_VIEW = {…}`。
- **`style="width:{pct}%"`**：一打开就是当前进度，不用等 JS 第一次问回来才从 0 开始。
- **`fetch(网址, 选项)`**：在后台发一个 HTTP 请求，页面不动。`location.pathname` 是当前网址的路径部分（`/job/25c2…`），拼上 `/progress` 就是第 0 讲那个返回 JSON 的接口。`{cache: 'no-store'}`：不许用缓存——同一个网址每 2 秒问一次，万一浏览器觉得"刚问过"直接拿旧答案，进度条就不动了。
- **`.then(…)`**：`fetch` 不会马上得到结果（网络要时间），它返回一个 **Promise**（"等结果出来了再通知你"）。`.then(函数)` 登记"结果来了以后做什么"。第一个 `.then` 拿到的 `r` 是响应，`r.json()` 把正文的 JSON 文字解析成 JavaScript 对象（也要等，所以又是一个 Promise）；第二个 `.then` 拿到的 `p` 就是 `{status: "running", pct: 47, msg: "测音高……"}`。
- **JSON** 是什么：一种用文字表示数据的格式，写法几乎就是 JavaScript 的对象和数组（也和 Python 的字典、列表很像）。服务器的 `return {"status": …, "pct": …, "msg": …}` 被 FastAPI 变成 JSON 文字，传过网络，这里 `r.json()` 再变回对象。**两种语言之间传数据，靠的就是 JSON。**
- **`if (p.status !== st0) { location.reload(); return; }`**：状态变了（`running` → `done`，或者 `ocr` → `queued`、`need_part`），整页重新加载。这时服务器的 `job_page()` 会按新状态拼出完全不同的页面（结果页、选声部页）。JS 不用知道新页面长什么样——**复杂的事交给服务器，JS 只负责"该刷新了"**。`!==` 是"不等于"（严格比较，不做类型转换）。
- **没变**：改进度条宽度、百分比、说明文字。宽度变化由 CSS `transition:width .9s` 变成平滑的动画。
- **`.catch(function(){})`**：网络断了、服务器正在重启，`fetch` 失败，什么都不做——2 秒后下一次 `tick` 再试。不写 `catch`，控制台里会一直冒红字（不影响功能，但难看）。
- **`setInterval(tick, 2000); tick();`**：每 2000 毫秒执行一次；后面再手动调一次，不用干等头 2 秒。
- **兜底**：进度页的 `page(…, refresh=60)` 还加了 `<meta http-equiv="refresh" content="60">`。万一 JS 出错、或者某个浏览器禁用了 JS，60 秒后浏览器也会自己刷新，用户最多多等一分钟。

这种"每隔一会儿问一次"叫**轮询**（polling）。更高级的做法是服务器主动推（WebSocket、Server-Sent Events），但要多维护一条长连接；对"一分钟出结果、几个人同时在等"的情况，每 2 秒一个几十字节的请求完全不是负担。又是第 1 讲那句话：先用最简单的。

### 9. 脚本里的中英文：`window.T`（2026-10-23）

页面上的提示、按钮文字有不少是 JavaScript 现写的（"正在上传，请稍候…"、谱子上点音的说明）。`page()` 在 `<head>` 里放了一小段脚本（`i18n.js_head()`）：

```html
<script>window.LANG="en";window.I18N={…只有脚本用到的约 220 句…};
window.T=function(s,v){var t=(window.LANG==='en'&&window.I18N[s])||s; …把 {n} 换成 v.n…; return t;};</script>
```

脚本里就写 `T('正在上传，请稍候…')`、`T('{n} 拍/分', {n: this.bpm})`，和 Python 那边一个规矩：中文当钥匙，英文页面上换成英文。对照表只在英文页面上发，中文页面上 `I18N` 是空的，`T` 原样返回。Vue 的模板里用不了外面的函数，所以 `scoreview.js`、`editor.js`、`jianpu.js` 在 `methods` 里各加了一个 `T(s, v) { return window.T(s, v); }`，模板里写 `{{ T('▶ 听示范') }}`、`:title="T('…')"`。

## 六、谱子为什么用 Vue，以及 `static_url()`

上面这些 JS 都是"找到元素 → 改一个 class 或一段文字"，一两处联动，直接写最省事。结果页的彩色简谱就不一样了：几百个音要按测量结果上色，点一个音要高亮、下面出现这个音的数据和"听这一小节"按钮，播放时唱到哪个音哪个音亮、曲线图上的竖线跟着走，AI 示范在后台做好了下拉框里要多出选项……这些状态彼此牵连，用 `classList` 一处处去改，很快就会出现"停止播放了某个音还亮着"这种漏网之鱼。所以 `score_card()` 只放一个空盒子和数据：

```python
    return (f'{fix}{accomp}'
            f'<div id="score-view" class="sv-box"></div>'
            f'<script>window.SCORE_VIEW = {js_data(view)};</script>'
            f'{vue_scripts()}<script src="{static_url("scoreview.js")}"></script>')
```

`static/scoreview.js` 用 `Vue.createApp({…}).mount("#score-view")` 接管这个盒子：数据放在 `data()` 里（选中了哪个音 `sel`、正在放什么 `mode`……），模板里写"选中的音用蓝色"，数据一变页面自动跟着变。谱子本身由 `jianpu.js` 用 SVG 画，每个音是一个 `<text>`，颜色是它的 `fill` 属性（`color(bi, ni)` 算出来的 `#e03131` 这样的值），**不是 CSS**——第八节用 F12 看的时候会发现这一点。Vue 的细节见 [第 3 讲：Vue 教程](Vue教程.md)。

`vue_scripts()`（Vue 和两个共用脚本）和 `scoreview.js` 的网址都由 `static_url()` 在每次拼页面时生成，形如 `/static/scoreview.js?v=1792047853`，`?v=` 后面是文件的修改时间：文件一改，网址就变，浏览器只好重新下载，不会用缓存里的旧版本。原理见第 1 讲第九节。注意 `CSS` 和 `JS_FILE` 不需要这一套——它们每次都随页面现场发下来，本来就是新的。

## 七、为什么这样分：写在 app.py 里，还是单独的文件？什么时候用 Vue？

读到这里你可能会问两个问题：一般的网站都有单独的 `.html`、`.css`、`.js` 文件，这个网站为什么大部分写在 `app.py` 里？为什么一开始没用 Vue，后来又用了？答案都不是"因为网页简单"这么一句话，而是**按需要一步步长出来的**。

### 1. 现在到底什么在哪

| 东西 | 在哪 | 有多少 |
|---|---|---|
| 页面的 HTML | `app.py` 里的 f-string（`index()`、`job_page()`、`add_card()`……） | 15 处 `page(…)` |
| 全站的 CSS | `static/site.css`（2026-10-15 从 `app.py` 搬出来） | 约 180 行、18 KB |
| 小段 JavaScript | `app.py` 里的 `JS_FILE`（42 行）、`PROGRESS_JS`（12 行），还有几页各自几行 | 一共一两百行 |
| 谱子、播放、编辑器 | `static/jianpu.js`、`scoreview.js`、`player.js`、`editor.js`（用 Vue） | 各 180–270 行 |
| Vue 本身 | `static/vue.global.prod.js` | 约 150 KB，不改它 |

所以并不是"全都塞在 `app.py` 里"：**小的、只属于某一页的放在 `app.py`；大的、几页共用的、需要单独调试的放成单独的文件**（`.js`，以及现在的 `site.css`）。

### 2. 为什么 HTML、小段 JS（以前还有 CSS）写在 app.py 里

网站是从"一个 FastAPI 程序、几个页面"开始的（第 0 讲）。那时候：

- **一个文件就是整个网站**。改一个按钮的字，找 `app.py`、改、复制到服务器、重启，完事。不用在三四个文件之间来回跳，也不用记"这个 CSS 类在哪个文件里定义"。
- **页面和数据靠得很近**。结果页上几乎每一块都要用到这次的数据（曲名、唱准的比例、第几次……），用 f-string 当场拼最直接：`f'<h2>和以前比</h2>{head}{body}'`。
- **不需要任何构建工具**。没有打包、没有编译，浏览器拿到的就是代码里写的。
- **一个人开发、经常改样式**。CSS 写在字符串里，重启后马上生效，不用担心浏览器缓存了旧的样式文件（第二节那张表）。后来有了 `static_url()` 的 `?v=`，这个顾虑就没有了，样式也就搬了出去。

代价也是实实在在的，这几讲里都碰到过：

| 代价 | 在哪碰到 |
|---|---|
| `app.py` 两千多行，找东西靠搜索 | 第 1 讲第二节 |
| HTML 写在 Python 字符串里，编辑器不帮你检查标签有没有配对、CSS 有没有拼错 | 本讲第四节那两条没人用的样式，就是这样留下来的 |
| 每一处用户给的文字都要自己 `html.escape`，忘一处就是漏洞；转两次又会显示错 | 第 1 讲第十一节、本讲第二节的"重复转义" |
| JavaScript 写在 f-string 里，花括号要写成 `{{ }}` | 本讲第五节第 6 小节 |
| CSS 每页都重新下载 18 KB（已解决：搬进了 `site.css`） | 本讲第二节 |
| 做设计的人很难只改样式而不碰 Python | 现在只有一个人改，还不是问题 |

**什么时候该拆出去**（出现一两条就值得动手）：

- 页面多了一倍，或者 `app.py` 超过三四千行，改一处要先找半天。
- 不止一个人改网站，尤其是有人只管样式和页面。
- 同一段 HTML 在好几页重复出现（比如每页都要同样的页头、页脚）。
- 想让浏览器缓存样式和脚本，页面打开更快。

**拆的顺序**（每一步都能单独做、单独上线）：

1. **（2026-10-15 已做）** CSS 搬进 `static/site.css`，`page()` 里换成 `<link rel="stylesheet" href="{static_url("site.css")}">`。做法：让 Python 先把 `CSS` 字符串算出来（`ast.literal_eval`，保证里面的转义字符一个不差），原样写进 `site.css`；删掉 `app.py` 里那 178 行；部署前后各抓一次首页、结果页、对比页、历史页，除了样式那一行，其余内容逐字比对完全一样。`app.py` 从 2227 行变成 2049 行。
2. 小段 JavaScript 搬进 `static/site.js`，同样用 `static_url()` 引用，花括号不用再写两遍。
3. HTML 换成 Jinja2 模板（`templates/result.html` 这样的文件）：HTML 和 Python 分开，**默认自动转义**，忘了写 `escape` 也安全；同样的页头页脚写一次，各页"继承"。

### 3. 为什么一开始没有 Vue，后来又有了

最早的几页是这样的：首页是一张表单；进度页是一个进度条；结果页是分析完就不再变的报告。这种页面：

- **服务器拼好整页 HTML，浏览器照着画**，就够了；
- 需要动的地方很少：选了"上传谱子"就显示上传框、选了文件就显示文件名、进度条每 2 秒变一次——每一样十几行原生 JavaScript（第五节）就能做完。

这时候加 Vue，等于为了几十行代码多下载 150 KB，再多学一套写法，不划算。

2026-10-14（开发过程记录 7.18）要做两样新东西，情况变了：

- **可以点的彩色简谱**：每个音有自己的颜色；点一个音，那一小节高亮、下面出现这个音的测量数据和"听这一小节"的按钮；播放的时候高亮跟着一小节一小节往前走；换了"声音""速度"，按钮和提示跟着变。
- **谱子编辑器**：选中一个音，改音高、改时值、加高低音点、加连音线、删小节……每改一下，谱子马上重画，拍数不对的小节变红。

这些都是"**页面上有很多状态，用户一动，好几处要一起变**"。用原生 JavaScript 写，每一处变化都要自己去找 DOM、自己改：选中了一个音，要记得改音的颜色、改下面的信息框、改两个大按钮的说明、改播放从哪一小节开始……漏改一处，页面就和数据对不上。Vue 的做法是反过来：**你只改数据（`this.sel = …`），页面上所有用到它的地方自动跟着变**（[第 3 讲](Vue教程.md)）。到了这一步，Vue 省下的力气远大于它的成本。

### 4. 什么情况下用 Vue，什么情况下不用

| 页面是什么样 | 用什么 | 这个网站里的例子 |
|---|---|---|
| 表单，交了就跳到别的页 | 纯 HTML | 首页上传、提交反馈 |
| 显示一份不会再变的结果 | 服务器拼 HTML | 总体、和以前比、专业分析 |
| 一两处小变化：显示/隐藏、显示文件名、几秒刷新一个数字 | 原生 JavaScript，十几行 | `JS_FILE`、`PROGRESS_JS` |
| 很多状态，用户一动好几处一起变；同一份数据在几处显示要保持一致 | Vue | 彩色简谱 + 播放器（`scoreview.js`）、谱子编辑器（`editor.js`） |
| 同一个复杂部件在几页重复用 | Vue 组件 | 简谱组件 `jianpu.js`，结果页和编辑器共用 |
| 整个网站都是这种交互页面、页面之间切换不想刷新、几个人一起开发 | Vue 的"完整用法"：`.vue` 文件 + Vite 打包 + vue-router | 这个网站还用不着（见第 3 讲开头） |

一句话：**先用最简单的办法；当你发现自己在手动同步很多处页面、改一处常常漏另一处时，就是该用 Vue 的时候。** 这个网站现在的样子——大部分页面服务器拼、两块复杂的地方用 Vue——就叫"渐进增强"：哪里需要才在哪里加，不为了用框架而用框架。

## 八、F12：浏览器自带的"透视眼"

电脑上的 Chrome、Edge（Firefox、Safari 也有，名字略不同）按 **F12**，或者在页面上**右键 → 检查**，打开开发者工具。最常用的几个面板：

| 面板（中文界面） | 英文 | 用来 |
|---|---|---|
| 元素 | Elements | 看 DOM 树和每个元素的 CSS，当场改 |
| 控制台 | Console | 看 JS 报错；直接敲 JavaScript |
| 网络 | Network | 看每个请求和响应（第 0 讲用过） |
| 应用 | Application | 看 cookie、本地存储 |
| （左上角手机图标） | Device toolbar | 模拟手机屏幕 |

### 1. 元素面板：找到一块，看它的样式

在一个分析完的结果页上：

1. 点开发者工具左上角的**箭头图标**（"选择元素"，快捷键 Ctrl+Shift+C），鼠标移到"总体"里黄色的那个指标块上——它会被高亮，旁边标出 `div.tile.warn  230 × 112` 这样的尺寸。点一下。
2. 左边的 DOM 树跳到 `<div class="tile warn">`。点开它的小三角，能看到 `div.tl`、`div.tv`、`div.tn`——和第四节第 5 小节里 `summary.render()` 拼的一模一样。**你在 Python 里拼的字符串，就变成了这棵树。**
3. 右边的**样式**（Styles）窗格，从上到下列出所有选中它的规则，分量大的、写在后面的在上面。点 `div.tv`，你会看到：

   ```
   .tile.warn .tv {  color: #d9480f;  }
   .tile .tv {  font-size: 20px;  font-weight: 700;  margin: 2px 0;  color: #2b8a3e;  }   ← color 被划掉
   ```

   **被划掉的就是"打架输了"的**——第四节第 11 小节讲的优先级，这里一目了然。
4. 每个属性前面有个**勾选框**。把 `.tile.warn .tv` 的 `color` 勾掉，字立刻变绿（露出下面那条规则的值）；再勾上。点属性的值，可以直接改：把 `20px` 改成 `40px`，回车。
5. 在规则里空白处点一下，可以**加新属性**：给 `.tile` 加一个 `transform: rotate(-3deg)` 试试。
6. 想知道"这个颜色到底是哪条规则给的"：切到**计算样式**（Computed）标签，找到 `color`，点开它左边的三角，列出所有设过 `color` 的规则和最终胜出的那条，点规则名字跳回 Styles 里那一行。规则右边有 `(index):…` 这样的位置——因为我们的 CSS 写在页面里的 `<style>` 中，所以显示的是"页面本身"，不是某个 `.css` 文件。
7. 看 `:hover` 的样式：鼠标一离开元素，悬停效果就消失，没法看。在 Styles 窗格上方点 **`:hov`**，勾上 `:hover`，元素就"一直被悬停着"。拿"和以前比"标签页里那个不是当前页的标签试试：`.ftabs a:hover` 生效，底色变淡蓝。
8. 看伪元素：在 DOM 树里，`.ftabs` 下当前的 `<span class="on">` 里有一个 `::after`，点它，右边就是蓝色下划线那条规则。改 `height: 3px` 为 `10px`，看下划线变粗。
9. 双击 DOM 树里的文字，可以直接改字；右键一个元素 → "删除元素"，它就从页面上消失。**这些修改只在你这个浏览器、这一次有效**，刷新就恢复。所以放心改——这也说明了第 1 讲那句话：页面上的东西（包括隐藏字段的值）用户都能随便改，服务器不能相信。

再点谱子上的一个音试试：DOM 树跳到一个 `<text … fill="#e03131">`，Styles 窗格里却没有设颜色的规则——颜色是 Vue 写在 `fill` 属性上的（第六节）。**找不到 CSS 规则时，看看是不是属性或者 `style="…"` 给的。**

### 2. 控制台：直接和页面说话

切到**控制台**（Console），最下面一行可以敲 JavaScript，回车执行，立刻看到结果。在结果页上试试：

```javascript
document.querySelectorAll('.tile').length          // 有几个指标块 → 3
[...document.querySelectorAll('.tile .tv')].map(e => e.textContent)   // 每块的大字 → ['86%', '有一段唱偏了', '长短准确']
document.querySelector('h1').textContent           // 标题
SCORE_VIEW                                         // score_card() 放进来的全部数据，可以点开一层层看
SCORE_VIEW.score.bars.length                       // 谱子有几个小节
Object.keys(SCORE_VIEW.marks).length               // 测到了几个音
document.cookie                                    // 看不到 sid——因为它是 HttpOnly（第 0 讲）
```

- `[...列表]` 把 `querySelectorAll` 返回的列表变成真正的数组，才能用 `.map`。`e => e.textContent` 是箭头函数，等于 `function(e){ return e.textContent; }`。
- `SCORE_VIEW` 就是 `window.SCORE_VIEW`，挂在 `window` 上的变量全局都能直接用。在这里看到的就是 `score_card()` 里那个 `view` 字典，Python 的字典经过 `js_data()`（`json.dumps`）变成了 JavaScript 对象——第五节说的"两种语言之间传数据，靠 JSON"。
- `document.cookie` 是空的（或者没有 `sid`），而 Application → Cookies 里明明有 `sid`，HttpOnly 那一列打了勾。这就是 `httponly=True` 的效果：页面上的 JS 读不到。

**控制台还是看报错的地方**。JS 出错时（比如第五节第 5 小节说的 `null.style`），页面不会提示任何东西，只是"按了没反应"；控制台里会有一行红字，写着错在哪个文件第几行。**"点了没反应"，第一件事就是打开控制台看红字。**

### 3. 网络面板（简要）

第 0 讲已经用过：看请求的方法、状态码、请求头、响应。前端常用的两个技巧：

- 进度页上，过滤框里输入 `progress`，只看轮询请求，每 2 秒多一行；点开 Response 看 JSON，和第五节第 8 小节对上。
- 勾上 **Disable cache**（停用缓存），只要开发者工具开着，浏览器就不用缓存。改了 `static/` 里的 JS 却怀疑浏览器在用旧的，就勾它（虽然我们有 `static_url()`，多一道保险）。

### 4. 模拟手机：设备工具栏

点开发者工具左上角那个**手机和平板的小图标**（Ctrl+Shift+M），页面变成手机大小。上面可以选机型（iPhone、Pixel……），或者直接拖边缘改宽度。

在首页上把宽度从 700 慢慢拖到 500，盯着"曲目"那两张卡片：过了 600 的那一刻，它们从并排变成上下排——第四节第 8 小节的 `@media(max-width:600px)` 生效了。在元素面板里点 `.choices`，Styles 里能看到 `@media (max-width: 600px)` 下面那条规则，宽度拉回 600 以上，它就变成灰色（不生效）。

选了手机机型以后，首页上传框里"，或把文件拖到这里"一般也会消失：模拟器同时模拟了触屏、"不能悬停"，`@media(hover:none)` 生效（没消失的话，刷新一下页面）。

模拟器只是改宽度和 User-Agent，**不是真手机**：上面说的 iPhone 选文件、微信里打开这类问题，只有拿真机才能试出来。

## 九、动手

1. **一下子换掉主色**。打开首页，F12 → 元素，在 DOM 树里点最上面的 `<html>`，Styles 里找到 `:root` 那条规则，把 `--accent: #4c6ef5` 改成 `#e8590c`（橙色）。看哪些东西变了（步骤圆圈、选中的卡片边框、按钮……），哪些没变（紫色横幅、"开始分析"按钮的渐变）。对照第四节第 2 小节，说出没变的那些是因为 CSS 里哪一行直接写了颜色。

2. **当场加一条规则**。在结果页上，Styles 窗格右上角有一个 **+**（新建样式规则），点它，输入：

   ```css
   .tile.warn { outline: 3px dashed red; }
   ```

   黄色的指标块被红色虚线圈出来。再把选择器改成 `.tile .warn`（中间加空格），虚线消失了——为什么？（提示：第四节第 1 小节最后一段。）

3. **用控制台数东西**。在一个结果页的控制台里：
   - 数有几个 `.tile`：`document.querySelectorAll('.tile').length`。
   - 把所有指标块的大字改成"满分"：`document.querySelectorAll('.tile .tv').forEach(e => e.textContent = '满分')`。截个图，然后刷新——又变回来了。想一想：为什么"在 F12 里把分数改高"骗不了老师？（提示：分数是谁算的、存在哪里。）
   - 在"和以前比"那一页，数一数表格有几行：`document.querySelectorAll('table.prog tr').length`，减去表头那一行，是不是等于"第几次"？

4. **看优先级**。在结果页的元素面板里选中"和以前比"卡片里一个 `h3`，在 Styles 里找出设置 `font-size` 的所有规则，哪条被划掉了？算一算两条规则的分量，验证第四节第 11 小节。

5. **在手机宽度下检查**。用设备工具栏把宽度设成 360，从上到下看一遍首页和一个结果页。有没有哪里被撑出了横向滚动条（页面能左右晃）？找到是哪个元素（提示：在元素面板里从外往里点，看哪个盒子比 360 宽）。

6. **在本机改首页**。按 `网站/部署说明.md` 的"在自己电脑上试运行"：PowerShell 里 `cd` 到 `视唱网站\网站`，运行 `.\本地运行.ps1`，浏览器打开 `http://localhost:8090/`。（本机默认没有识谱模型，首页只有"选择谱库曲子"一张卡片——这正好验证了 `checked = "" if ocr_enabled() else " checked"`。）然后：
   - 在 `app.py` 的 `index()` 里找到 `<div class="hint">同一首歌再交（唱谱、唱词都行），会自动和以前每一次比。</div>`，改几个字，保存。窗口里会看到 uvicorn 因为 `--reload` 自动重启，刷新浏览器就是新的。
   - 在 `static/site.css` 最后加一行 `.foot{color:var(--accent);font-weight:700}`，保存、刷新（不用等重启），最底下"当前排队"那行变蓝加粗。再想一想：如果你把这条规则加在文件最前面，而后面已经有一条 `.foot{…color:var(--muted)…}`，结果会怎样？试一试。
   - 给谱库下拉框加上 `id="libsel"`，给它上面的 `<label class="t">谱库曲子</label>` 加上 `for="libsel"`。刷新，点"谱库曲子"这几个字，下拉框是不是获得了焦点（边框变蓝）？
   - 改完记得用 Git 看一下改了什么，不想要的改回去。

7. **读一段没讲过的代码**。`feedback_card()` 里"AI 的分析准不准？"三个大按钮（`.fbopt`）是怎么做到"点哪个哪个变蓝"的？找到它的 HTML、CSS（`.fbopt`、`.fbopt input`、`.fbopt.on`）和 `<script>`，说出它和首页胶囊按钮（`.chip`）的做法哪里一样、哪里不一样。

8. **找一条没人用的 CSS**。在本机运行的结果页上，控制台里输入 `document.querySelectorAll('.jp').length`，再用编辑器在 `网站/` 下搜索 `class="jp"`，看看 `.jp` 那一组规则是谁在用（提示：不是结果页的彩色谱子，它用的是 SVG）。如果谁都不用，它就是下一条该删的样式。

下一讲：[Vue 教程](Vue教程.md)——结果页上的彩色简谱、播放器和谱子编辑器是怎么用 Vue 写的：响应式数据、模板、组件。
