# -*- coding: utf-8 -*-
"""
英文对照表（10-22，Claude 翻译）：中文原句 → 英文。程序里写 T("中文")，英文页面上就换成这里的英文（见 i18n.py）。
  - 改了程序里的中文句子，这里也要改（钥匙是整句中文，差一个字就找不到，页面上会露出中文）；
    test_i18n.py 会把英文页面上漏翻的中文找出来。
  - {n}、{song} 这些是占位，中英文里要一样。
  - 用词：唱谱 = solfège（do re mi），唱词 = lyrics，小节 = bar，拍/分 = BPM，示范 = demo，谱库 = song library，
    识谱 = score reading，"1" 保留（简谱的主音），我的历史 = My history，钥匙链接 = key link。
    谱子那一块用"我"（my recording / play my singing），其他地方对用户说 you。不用 he / she。
"""
import re

EN = {
    # ---------------- 每页都有
    "视唱练习": "Sight-Singing",
    "视唱练习 · 回首页": "Sight-Singing · back to the home page",
    "我的历史": "My history",
    "视唱": "Sight-Singing",
    "出错了": "Something went wrong",
    "返回上一页": "Go back",
    "回到首页": "Home page",
    "回首页": "Home page",
    "首页": "Home page",
    "没有这个页面": "This page doesn't exist",
    "不支持这种访问方式": "This kind of request isn't supported",
    "文件太大了": "The file is too large",
    "请先选择录音文件": "Please choose a recording first",
    "表单没有填完整，请返回检查": "The form isn't complete. Please go back and check it",
    "保留 {n} 天后自动删除": "are deleted automatically after {n} days",
    "会一直保留": "are kept",
    "再练一遍，或者换一首歌？": "Practise again, or try another song?",
    "回首页，上传新的录音": "Home page: upload a new recording",
    "想换一首歌？": "Want to try another song?",
    "回首页，上传别的歌": "Home page: upload another song",
    "，": ", ", "。": ". ", "、": ", ", "；": "; ", "：": ": ",
    "（{k}）": " ({k})", "（{x}）": " ({x})", "（{n} 次）": (" (1 try)", " ({n} tries)"),
    "{n} 个": "{n}", "{n} 次": ("1 try", "{n} tries"),
    "第 {n} 次": "Try {n}",
    "以前": "earlier",
    "这首歌": "this song",
    "未命名": "Untitled",

    # ---------------- 首页
    "视唱练习：音准节奏自动分析": "Sight-Singing: automatic pitch and rhythm feedback",
    "唱得准不准，一听就知道。上传谱子和录音（清唱或带钢琴伴奏都可以）":
        "Find out how accurately you sang. Upload a score and a recording (unaccompanied or with piano).",
    "你正在微信里打开本页。如果选不到录音或图片文件，请点右上角 <b>…</b> → <b>在浏览器打开</b>。":
        "You're viewing this page inside WeChat. If you can't choose a recording or picture, tap <b>…</b> at the top right → <b>Open in browser</b>.",
    "曲目": "Song",
    "上传谱子": "Upload a score",
    "截图、照片或 PDF，自动识谱": "Screenshot, photo or PDF; the notes are read automatically",
    "选择谱库曲子": "Choose from the song library",
    "谱库里已有 {n} 首（大家上传过的也在里面）": ("1 song so far (including ones others have uploaded)", "{n} songs so far (including ones others have uploaded)"),
    "谱库曲子": "Library song",
    "请选择曲目": "Choose a song",
    "<b>还没有选曲目。</b>请在上面的下拉框里选一首，再点下面的按钮。谱库里没有的歌，请选“上传谱子”。":
        '<b>No song chosen yet.</b> Pick one from the list above, then tap the button below. If the song isn\'t in the library, choose "Upload a score".',
    "点击上传谱子": "Tap to upload a score",
    "，或把文件拖到这里": ", or drag a file here",
    "截图、手机照片或 PDF · 不超过 {mb} MB · PDF 最多 {pages} 页": "Screenshot, phone photo or PDF · up to {mb} MB · PDFs up to {pages} pages",
    "要上传 PDF 文件？": "Uploading a PDF?",
    "点这里选 PDF": "Tap here to choose a PDF",
    "<b>还没有选到谱子图片。</b>在微信里，聊天里收到的图片有时选了也传不上来：请先长按那张图片，点“保存到手机”，再点“点击上传谱子”从相册里选；或者点右上角 … 选“在浏览器打开”再传。":
        "<b>No score picture chosen yet.</b> In WeChat, a picture received in a chat sometimes doesn't get through even when you select it: "
        "press and hold the picture, tap \"Save to phone\", then tap \"Tap to upload a score\" and choose it from your photos; "
        "or tap … at the top right, choose \"Open in browser\" and upload from there.",
    "用手机拍谱子时，尽量拍正、拍清楚、光线均匀；<b>不要在谱子上画圈、做标记</b>。识谱一般十几秒到两三分钟（多页 PDF 更久），识别完直接开始分析。合唱谱（有 S. A. T. B. 等声部）会先问你唱哪个声部。":
        "When photographing a score, keep it straight, sharp and evenly lit; <b>don't circle or mark anything on it</b>. "
        "Reading the score usually takes from about ten seconds to two or three minutes (longer for multi-page PDFs), and analysis starts right after. "
        "For choir scores (with S. A. T. B. parts) you'll be asked which part you sing.",
    "上传录音": "Upload a recording", "上传自己录的音频": "Upload an audio file you recorded",
    "不传也可以：只上传谱子，电脑按谱子唱给你听": "Optional: upload just the score and the computer will sing it for you",
    "点击上传音频文件": "Tap to upload an audio file",
    "手机录音 m4a、mp3、amr、wav 等 · 不超过 {mb} MB · 建议 1–2 分钟以内": "Phone recordings: m4a, mp3, amr, wav and more · up to {mb} MB · ideally under 1–2 minutes",
    "怎么录音、怎么上传？": "How do I record and upload?",
    "这段录音唱的是": "This recording is",
    "可以不选，电脑会自己听出来": "optional; the computer can tell",
    "唱谱（哆来咪）": "Solfège (do re mi)",
    "唱词（歌词）": "Lyrics",
    "同一首歌再交（唱谱、唱词都行），会自动和以前每一次比。": "Submit the same song again (solfège or lyrics) and it's compared with every earlier try automatically.",
    "只要谱子，听 AI 唱": "Score only: hear the AI sing it",
    "开始分析": "Start analysis", "生成 AI 示范": "Make the AI demo", "开始分离": "Start splitting",
    '结果只能通过上传后得到的链接查看。为了把同一个人每次的练习放在一起比，网站会记下设备的一些特征（屏幕、型号、显卡等）和录音里的声音特征，只在本网站里用。这台手机（浏览器）上传过的结果都在 <a href="/me">我的历史</a> 里，录音和分析结果{keep}。':
        'Results can only be seen through the link you get after uploading. To compare each person\'s practice over time, the site records some features of your device '
        '(screen, model, graphics and so on) and of the voice in your recordings, used only on this site. Everything uploaded from this phone (browser) is in '
        '<a href="/me">My history</a>; recordings and results {keep}.',
    "当前排队：{n} 个 · 每段录音约需 1–2 分钟": "In the queue now: {n} · each recording takes about 1–2 minutes",
    '<p class="tip-brand" data-brand="ios"><b>iPhone</b>：网页拿不到"语音备忘录"里的录音，要先存到"文件"里：<br>\n'
    '① 打开"语音备忘录"（Voice Memos），点红色圆钮开始录，唱完再点一下停止；<br>\n'
    '② 点这段录音旁边的 <b>···</b> → <b>分享</b>（Share），在弹出的面板里<b>往上推</b>：上面一排是 App 图标，不要点；下面的<b>文字列表</b>里有 <b>存储到"文件"</b>（Save to Files）。没有的话，拉到最底下点"编辑操作"（Edit Actions），把它加上；<br>\n'
    '③ 选"我的 iPhone"（On My iPhone），点"存储"（Save）；<br>\n'
    '④ 回到这里点"点击上传音频文件"，在<b>"最近使用"</b>（Recents）里就能看到它。</p>':
        '<p class="tip-brand" data-brand="ios"><b>iPhone</b>: web pages can\'t reach recordings in Voice Memos, so save it to Files first:<br>\n'
        '① Open Voice Memos, tap the red button to record, and tap it again when you finish;<br>\n'
        '② Tap <b>···</b> next to the recording → <b>Share</b>, and <b>swipe up</b> on the panel: ignore the row of app icons; in the <b>text list</b> below, choose <b>Save to Files</b>. If it isn\'t there, scroll to the bottom, tap Edit Actions and add it;<br>\n'
        '③ Choose On My iPhone and tap Save;<br>\n'
        '④ Come back here, tap "Tap to upload an audio file", and you\'ll find it under <b>Recents</b>.</p>',
    '<p class="tip-brand" data-brand="android"><b>安卓</b>：<br>\n'
    '① 打开"录音机"（有的叫"录音"），点红色按钮开始录，唱完点停止并保存；<br>\n'
    '② 回到这里点"点击上传音频文件"，选<b>"文件管理"</b>（或"文件"）；<br>\n'
    '③ 点<b>"最近"</b>或<b>"音频"</b>，刚录的那段一般在最上面。找不到的话，到 Recordings、Sounds 或"录音"文件夹里找。</p>':
        '<p class="tip-brand" data-brand="android"><b>Android</b>:<br>\n'
        '① Open the Recorder app, tap the red button to record, then stop and save when you finish;<br>\n'
        '② Come back here, tap "Tap to upload an audio file" and choose <b>Files</b> (or File manager);<br>\n'
        '③ Tap <b>Recent</b> or <b>Audio</b>; the new recording is usually at the top. If not, look in the Recordings, Sounds or Recorder folder.</p>',
    "继续练习": "Keep practising",
    "不用再传谱子，交完会和以前每一次比": "No need to upload the score again; it's compared with every earlier try",
    "交过 {n} 次 · 最近 {d}": ("1 try · last {d}", "{n} tries · last {d}"),

    # ---------------- 上传出错
    "PDF 超过 {n} 页，请只保留谱子那几页": "The PDF has more than {n} pages. Please keep only the pages with the score",
    "这不像是录音文件（{ext}）。请上传手机录的录音，m4a、mp3、wav 等格式都可以": "This doesn't look like a recording ({ext}). Please upload a phone recording; m4a, mp3, wav and similar formats all work",
    "录音文件是空的，或者超过了 {mb} MB": "The recording is empty or larger than {mb} MB",
    "谱子文件是空的，或者超过了 {mb} MB": "The score file is empty or larger than {mb} MB",
    "今天的识谱次数（{n} 次）已经用完了，请明天再试，或者从谱子库里选曲目": "Today's score-reading limit ({n}) has been reached. Please try again tomorrow, or choose a song from the library",
    "没有这个结果": "This result doesn't exist",
    "没有这个结果（可能已经过期删除了）": "This result doesn't exist (it may have been deleted)",
    "PDF 里没有内容": "The PDF is empty",
    "服务器的存储空间不够了，暂时不能上传。请告诉管理员。": "The server is out of storage space, so uploads are paused. Please tell the administrator.",
    "现在用的人太多，请过几分钟再试。": "Too many people are using the site right now. Please try again in a few minutes.",
    "还没有选曲目：请在“选择谱库曲子”下面的下拉框里选一首；谱库里没有的歌，请选“上传谱子”。":
        "No song chosen yet: pick one from the list under \"Choose from the song library\". If the song isn't in the library, choose \"Upload a score\".",
    "识谱功能暂时没有开放，请从谱子库里选曲目": "Score reading isn't available at the moment. Please choose a song from the library",
    "没有收到谱子图片。在微信里，聊天里收到的图片有时选了也传不上来：请先长按那张图片，点“保存到手机”，再点“点击上传谱子”从相册里选；或者点右上角 … 选“在浏览器打开”再传。":
        "No score picture was received. In WeChat, a picture received in a chat sometimes doesn't get through even when you select it: press and hold the picture, "
        "tap \"Save to phone\", then tap \"Tap to upload a score\" and choose it from your photos; or tap … at the top right, choose \"Open in browser\" and upload from there.",
    "谱子请用图片（截图、照片）或 PDF": "Please upload the score as a picture (screenshot or photo) or a PDF",
    "请上传谱子（或者选择谱子库里的曲目）和你唱的录音；只想听电脑按谱子唱，只上传谱子也可以":
        "Please upload a score (or choose a song from the library) and your recording. To just hear the computer sing the score, upload only the score",
    "没有这个曲目": "This song doesn't exist",
    "开始时间要填数字": "The start time must be a number",
    "这个文件里没有找到声音，请确认上传的是录音文件": "No sound was found in this file. Please check that it's a recording",
    "谱子文件打不开，请换一个文件": "The score file can't be opened. Please try another file",
    "这次还没有分析完，请分析完再交": "This try hasn't finished analysing yet. Please wait until it's done",
    "这次没有谱子，不能再交；请回首页上传": "This try has no score, so you can't submit again here. Please upload from the home page",
    "没有这两次结果": "These two results don't exist",
    "没有这个文件": "This file doesn't exist",
    "还没有生成": "Not ready yet",
    "这次的录音没有保留": "The recording for this try wasn't kept",
    "还没有分析完": "Not finished analysing yet",
    "正在分析中，请分析完再删除": "Analysis is in progress. Please delete it after it finishes",
    "没有权限": "Not allowed",
    "页面过期了，请刷新管理员页再操作": "This page has expired. Please reload the admin page and try again",
    "没有这个人": "This person doesn't exist",

    # ---------------- 再交一段
    "同一首歌再交一段录音": "Submit another recording of the same song",
    "再唱一遍{song}，不用再传谱子。每次都会留着，交完会有一份和前面每一次比的结果。":
        "Sing {song} again without uploading the score. Every try is kept, and you'll get a comparison with all your earlier tries.",
    "点击上传{song}的音频文件": "Tap to upload an audio file of {song}",
    "不超过 {mb} MB": "Up to {mb} MB",
    "上传并分析": "Upload and analyse",
    "看上一次的结果": "See the previous result",
    "继续练习{song}": "Keep practising {song}",

    # ---------------- 进度
    "排队中，前面还有 {n} 个": "In the queue; {n} ahead of you",
    "正在把人声和伴奏分开（有伴奏的录音才需要）": "Separating the voice from the accompaniment (only for accompanied recordings)",
    "正在分析速度和节奏": "Analysing tempo and rhythm",
    "正在写总体评价": "Writing the overall feedback",
    "只唱了前面一部分，正在按唱的小节重新分析": "Only the first part was sung; re-analysing just those bars",
    "整首唱了好几遍，正在一遍一遍地重新分析": "The whole song was sung more than once; re-analysing it one time through after another",
    "正在读取录音": "Reading the recording",
    "正在测量音高": "Measuring pitch",
    "正在和谱子对齐": "Lining up with the score",
    "正在画音高曲线": "Drawing the pitch curve",
    "正在写报告": "Writing the report",
    "正在找出谱子里的每一行": "Finding each line of the score",
    "正在逐行识别音符": "Reading the notes line by line",
    "正在用第二个模型复核没把握的行": "Double-checking uncertain lines with a second model",
    "正在仔细重认难认的行": "Carefully re-reading the hard lines",
    "{what}（{used}）": "{what} ({used})",
    "第 {p}/{n} 页：{what}": "Page {p}/{n}: {what}",
    "已用 {m} 分 {s} 秒": "{m} min {s} s so far",
    "已用 {s} 秒": "{s} s so far",
    "完成": "Done",
    "正在识谱": "Reading the score",
    "识谱一般需要十几秒到两三分钟，多页的 PDF 更久。": "Reading a score usually takes from about ten seconds to two or three minutes; longer for multi-page PDFs. ",
    "识别完就请电脑按谱子唱给你听（AI 示范）。": "When it's done, the computer will sing the score for you (AI demo).",
    "识别完直接开始分析录音。": "When it's done, analysis of your recording starts automatically.",
    "分析一般需要 1 分钟左右，完成后自动显示结果。": "Analysis usually takes about a minute; the result appears automatically. ",
    "分析完会加进这首歌的练习记录。": "It will be added to your practice record for this song.",
    "没有认出谱子": "The score couldn't be read",
    "请换一张更清楚、更端正的谱子图片再试，或者回首页从谱库里选曲子。": "Please try a clearer, straighter picture of the score, or choose a song from the library on the home page.",
    "分析没有成功": "Analysis didn't succeed",
    "可能是录音太短、太安静，或者文件格式读不出来。可以换一段录音再试。": "The recording may be too short or too quiet, or its format couldn't be read. Try another recording.",
    "详细信息（给管理员看）": "Details (for the administrator)",

    # ---------------- 合唱谱选声部
    "还差一步：选声部": "One more step: choose your part",
    "还差一步：选你唱的声部": "One more step: choose the part you sing",
    "<b>分析还没有开始。</b>请在下面选一项，再点<b>“选好了，开始分析”</b>。不选的话会一直停在这一步。":
        "<b>Analysis hasn't started yet.</b> Choose one option below, then tap <b>\"Done, start analysis\"</b>. Until you choose, it stays at this step.",
    "选好了，开始分析": "Done, start analysis",
    "识谱加分析一共大约 1～3 分钟，完成后自动显示结果。钢琴前奏、间奏会自动跳过。": "Reading and analysis take about 1–3 minutes in total; the result appears automatically. Piano introductions and interludes are skipped.",
    "你上传的谱子（对照着看是哪一行）": "The score you uploaded (to check which line is which)",
    "电脑看到谱子里有 {n} 个声部（{n} 行音符上下排在一起），你唱哪个声部？": "The computer sees {n} parts ({n} lines of notes stacked together). Which part do you sing?",
    "合唱、带和声的谱子会把几个声部上下排在一起（左边有方括号）。只识别你唱的那个声部，分析时也只和它对照；其余声部电脑之后在后台认出来，放进谱子库，唱别的声部的人可以直接选。只有一行的段落是大家一起唱的，不管选哪个都会唱。":
        "Choir and harmony scores stack several parts (with a bracket on the left). Only the part you sing is read and used for analysis; the other parts are read later in the background and added to the score library, so singers of those parts can pick them directly. Passages with a single line are sung by everyone, whichever you choose.",
    "这是一份合唱谱，你唱哪个声部？": "This is a choir score. Which part do you sing?",
    "谱子里有 {parts}。": "The score has {parts}. ",
    "只识别你唱的声部，又快又准，分析时也只和这个声部对照。": "Only your part is read, which is faster and more accurate, and the analysis compares against that part only.",
    "全部（只有一个声部的谱子选这个）": "All (choose this for single-part scores)",
    "女高音": "Soprano", "女低音": "Alto", "男高音": "Tenor", "男低音": "Bass",
    "谱子是总谱：左边写着声部（S. 女高音、A. 女低音、T. 男高音、B. 男低音；Ⅰ Ⅱ Ⅲ 是第一、第二、第三声部），合在一行的是这几个声部唱的一样。<b>蓝色加粗的是我唱的声部</b>，播放时竖线在这一行走；灰色的是别的声部，对照着看。":
        "This is the full score: the parts are marked on the left (S. soprano, A. alto, T. tenor, B. bass; Ⅰ Ⅱ Ⅲ are parts 1, 2, 3); parts sharing a line sing the same notes. <b>The bold blue part is the one I sing</b> and the cursor moves along it during playback; the grey parts are for reference.",
    "第一声部": "Part 1", "第二声部": "Part 2", "第三声部": "Part 3",
    "第一声部（上面一行）": "Part 1 (top line)", "一般是主旋律，大多数人唱这个声部": "usually the melody; most people sing this part",
    "第二声部（下面一行）": "Part 2 (lower line)", "一般是和声": "usually the harmony",
    "第三声部（最下面一行）": "Part 3 (bottom line)",
    "第一声部，一般是主旋律（上面一行）": "Part 1, usually the melody (top line)", "第二声部，和声（下面一行）": "Part 2, harmony (lower line)",
    "谱子只有一行旋律": "The score has only one melody line",
    "不分声部，电脑看错了就选这个": "No separate parts; choose this if the computer got it wrong",

    # ---------------- 结果页
    "{who}的唱谱分析结果": "{who}'s solfège analysis",
    "{who}的唱词分析结果": "{who}'s lyrics analysis",
    "唱谱的分析结果": "Solfège analysis",
    "唱词的分析结果": "Lyrics analysis",
    "{who}的分析结果": "{who}'s analysis",
    "分析结果": "Analysis",
    "AI 示范（只上传了谱子）": "AI demo (score only)",
    "唱谱": "solfège", "唱词": "lyrics",
    "曲目：": "Song: ",
    "文件：": "File: ",
    "上传于": "Uploaded",
    "录音：": "Recording: ",
    "结果{keep}，收藏本页链接就能随时再看。": "Results {keep}; bookmark this page to come back to it any time.",
    "（这台手机上传过的都在，可以两次对比）": " (everything from this phone is there, and you can compare two tries)",
    "记到我的历史": "Add to My history",
    "（来自谱子截图）": " (from a score photo)",
    "（未对照谱子）": "(no score)",
    "总体": "Overview",
    "谱子": "Score",
    "下载 PDF 报告": "Download PDF report",
    "PDF 暂时生成不了，请过一会儿再试。": "The PDF could not be made just now. Please try again in a while.",
    "PDF 里有这一页的全部内容：总体、谱子（带颜色）、更多专业测量分析意见（音高曲线和详细数据）。手机、电脑都能打开，可以转发。":
        "The PDF has everything on this page: overview, score (in colour) and detailed measurements (pitch curve and data). It opens on phones and computers and can be shared.",
    "在微信里如果下载不了 PDF，请点右上角 <b>…</b> → <b>在浏览器打开</b>，再点“下载 PDF 报告”。":
        "If the PDF won't download in WeChat, tap <b>…</b> at the top right → <b>Open in browser</b>, then tap \"Download PDF report\".",
    '<b>录音和谱子好像对不上。</b>和{song}的谱子比，只有 {ok}% 的音唱准，还有 {miss}% 的音没测到（同一首歌一般九成以上唱准）。'
    '可能是唱的是别的歌，或者选错了谱子；有钢琴伴奏、唱得很轻或很不准，也会这样。<br>'
    '唱的是别的歌的话，请 <a href="/">回首页</a> 换成那首歌的谱子再传。下面的结果仅供参考。':
        '<b>The recording and the score don\'t seem to match.</b> Compared with the score of {song}, only {ok}% of the notes were in tune and {miss}% weren\'t detected '
        '(the same song usually scores over 90%). Perhaps a different song was sung or the wrong score was chosen; piano accompaniment, very soft or very inaccurate singing '
        'can also cause this.<br>If it was a different song, please go back to the <a href="/">home page</a> and upload it with that song\'s score. The results below are for reference only.',
    '<b>录音和谱子好像对不上。</b>和{song}的谱子比，只有 {ok}% 的音唱准（同一首歌一般九成以上唱准）。'
    '可能是唱的是别的歌，或者选错了谱子；有钢琴伴奏、唱得很轻或很不准，也会这样。<br>'
    '唱的是别的歌的话，请 <a href="/">回首页</a> 换成那首歌的谱子再传。下面的结果仅供参考。':
        '<b>The recording and the score don\'t seem to match.</b> Compared with the score of {song}, only {ok}% of the notes were in tune '
        '(the same song usually scores over 90%). Perhaps a different song was sung or the wrong score was chosen; piano accompaniment, very soft or very inaccurate singing '
        'can also cause this.<br>If it was a different song, please go back to the <a href="/">home page</a> and upload it with that song\'s score. The results below are for reference only.',
    '<b>录音和谱子好像对不上。</b>录音的旋律走向和{song}的谱子对不起来，可能唱的是别的歌，或者选错了谱子。<br>'
    '唱的是别的歌的话，请 <a href="/">回首页</a> 换成那首歌的谱子再传。下面的结果仅供参考。':
        '<b>The recording and the score don\'t seem to match.</b> The shape of the melody in the recording doesn\'t follow the score of {song}; '
        'perhaps a different song was sung or the wrong score was chosen.<br>If it was a different song, please go back to the '
        '<a href="/">home page</a> and upload it with that song\'s score. The results below are for reference only.',
    "<b>这段录音你以前传过</b>（是同一个录音文件），没有再分析一遍，下面是 {when} 那一次的结果。想看进步，请重新唱一遍再传。":
        "<b>You've uploaded this recording before</b> (it's the same file), so it wasn't analysed again; below is the result from {when}. To see progress, please sing it again and upload the new recording.",
    '这段录音和 <a href="/job/{ref}">{when} 传的那一段</a>是<b>同一个录音文件</b>，结果完全一样，所以不放进"和以前比"。想看进步，请重新唱一遍再传。':
        'This recording is <b>the same file</b> as <a href="/job/{ref}">the one uploaded {when}</a>, with identical results, so it isn\'t included in "Compared with earlier tries". To see progress, please sing it again and upload the new recording.',
    '这段录音和{song}的谱子对不上，可能是别的歌，所以没有加进这首歌的练习记录。唱的是别的歌的话，请回 <a href="/">首页</a> 上传。':
        'This recording doesn\'t match the score of {song}; it may be a different song, so it wasn\'t added to this song\'s practice record. If it was a different song, please upload it from the <a href="/">home page</a>. ',
    "回到原来那一段": "Back to the original recording",
    # 音高曲线
    "黑点：你唱的音高": "Black dots: the pitch you sang",
    "红线：谱子上该唱的音高": "Red lines: the pitch in the score",
    "绿线：每小节开头": "Green lines: start of each bar",
    "左边：简谱唱名": "Left: jianpu note names",
    "黑点压在红线上就是唱准了；一整段黑点都在红线上方（或下方），是那一段整体唱高（或唱低）了；只有个别地方离开红线，是那个音唱偏了。红线按你唱的“1”的高度来画。":
        "Dots on the red line mean in tune; a whole stretch of dots above (or below) the line means that section was sung high (or low) overall; a few dots off the line mean those notes were off. The red lines are drawn from the pitch of the \"1\" you sang.",
    "这次没有画出音高曲线。": "No pitch curve could be drawn this time.",
    "音高曲线": "Pitch curve",
    "黑线：你唱的音高": "Black line: the pitch you sang",
    "灰色竖线：每小节开头": "Grey vertical lines: start of each bar",
    "圆头条是谱子上该唱的音，颜色表示唱得准不准（和上面谱子同一个标准）：": "The rounded bars are the notes in the score; their colour shows how accurately each was sung (same standard as the score above):",
    "唱准了": "In tune", "偏了一点": "A little off", "偏得多": "Far off", "没测到": "Not detected",
    "点一下（电脑上把鼠标移上去）条，看这个音偏了多少。黑线压在条上就是唱准了；一整段黑线都在条的上方（或下方），是那一段整体唱高（或唱低）了。条按你唱的“1”的高度来画。左边是简谱唱名：3 和 4、7 和高1 之间是半音，其余相邻两个唱名之间是全音，间距是半音的 2 倍（每条浅色细线是一个半音）。":
        "Tap a bar (or hover over it on a computer) to see how far that note was off. The black line on a bar means in tune; a whole stretch of line above (or below) the bars means that section was sung high (or low) overall. "
        "The bars are drawn from the pitch of the \"1\" you sang. On the left are the jianpu note names: 3–4 and 7–high 1 are semitones; all other neighbours are whole tones, twice as far apart (each faint line is one semitone).",
    "第{n}小节": "Bar {n}", "第2遍": "2nd time",
    "更多专业测量分析意见": "Detailed measurements and comments",
    "音准、节奏与速度的详细数据，音高曲线，名词解释": "Detailed pitch, rhythm and tempo data, the pitch curve, and a glossary",
    # 谱子卡片
    "谱子和示范": "Score and demo",
    "“听示范”是电脑按谱子唱的示范：下面可以选声音——普通 AI 声音、电子人声或钢琴；点“下载示范音频”可以把选的声音存下来。":
        "\"Play demo\" plays the computer singing the score. You can choose the voice below (AI voice, electronic voice or piano); tap \"Download demo audio\" to save the voice you chose.",
    "“听示范”是电脑按谱子唱的示范：下面可以选声音——克隆我自己的 AI 声音、普通 AI 声音、电子人声或钢琴；点“下载示范音频”可以把选的声音存下来。":
        "\"Play demo\" plays the computer singing the score. You can choose the voice below (an AI clone of my voice, an AI voice, an electronic voice or piano); tap \"Download demo audio\" to save the voice you chose.",
    "这段录音里有钢琴等伴奏：电脑已经把人声单独分离出来做分析，节拍按伴奏的速度计算；“听我唱”放的是分离出的人声加上调轻了的钢琴。":
        "This recording has piano (or other) accompaniment: the computer separated the voice for analysis, and the beat follows the accompaniment's tempo. \"Play my singing\" plays the separated voice with the piano turned down. ",
    "“听我唱”放的是我的录音。": "\"Play my singing\" plays my recording. ",
    "这份谱子是电脑从我上传的图片里识别出来的，可能会认错。": "This score was read by the computer from the picture I uploaded, so it may contain mistakes. ",
    "这份谱子用的是谱子库里有人核对过的{song}（和我上传的图片是同一首）。":
        "This score is the checked version of {song} from the score library (the same song as the picture I uploaded). ",
    "这份谱子来自对图片或者 PDF 进行 OCR 识别，可能会有错。": "This score was read from a picture or PDF by the computer, so it may contain mistakes. ",
    "✏️ 改正谱子错误": "✏️ Fix the score",
    "如果发现<b>谱子本身和原谱不一样</b>，可以点 {btn} 改正，改好后 AI 示范会按改好的谱子重新做。":
        "If <b>the score itself differs from the original</b>, tap {btn} to fix it; the AI demo will then be remade from the corrected score.",
    "如果发现<b>谱子本身和原谱不一样</b>（而不是自己唱错了），可以点 {btn} 改正，改好后会重新分析。":
        "If <b>the score itself differs from the original</b> (rather than my singing being off), tap {btn} to fix it; the recording will then be analysed again.",
    "和伴奏同音，测不出": "Same pitch as the accompaniment; can't be measured",
    "这一段整体唱偏了": "This passage as a whole was off",
    "长": "L", "短": "S", "长短": "L/S",
    "这个音唱长了、唱短了（点它看几拍）": "this note was held too long / too short (tap it to see the beats)",
    '灰色并标着"不唱"的小节是前奏、间奏或尾奏，示范不唱。': 'Grey bars marked "not sung" are introductions, interludes or endings; the demo doesn\'t sing them.',
    "每个音的颜色表示它和前后的音唱得准不准。黄色、红色的音表示自己唱偏了，红色比黄色偏离程度更大。":
        "Each note's colour shows how accurately it was sung relative to its neighbours. Yellow and red notes were off; red is further off than yellow. ",
    "每个音的颜色表示它和前后的音唱得准不准，和“唱准”扣分一个标准：黄色偏了 0.55 到 1.10 个半音，红色偏了 1.10 个半音以上；有黄色、红色音的小节，一个小节扣 1 分。不到 0.15 秒的音太短，不算。":
        "Each note's colour shows how accurately it was sung relative to its neighbours, using the same rule as the In-tune score: yellow is 0.55 to 1.10 semitones off, "
        "red is 1.10 semitones or more; each bar with a yellow or red note loses 1 point. Notes shorter than 0.15 seconds are too short and are not counted. ",
    "太短（不到 0.15 秒），听不出高低，不算": "Too short (under 0.15 s) to hear the pitch; not counted",
    "这一小节测得不可靠，不算": "This bar's measurement is unreliable; not counted",
    "（{x} 个半音）": " ({x} semitones)",
    # 音高曲线挪到谱子下面（10-30，app.curve_view）
    "点上面谱子里的“听我唱”或“听示范”，竖线会跟着在谱子和曲线上一起走；放示范时，竖线跳到你唱同一个音的地方（绿色虚线）。黑线是你唱的音高，圆头条是谱上该唱的音。点谱上的音，曲线会滚到那个音。":
        "Tap “Play my singing” or “Play demo” in the score above: a line follows along in both the score and this curve; during the demo it jumps to where you sang the same note (green dashed line). "
        "The black line is the pitch you sang; the rounded bars are the notes in the score. Tap a note in the score and the curve scrolls to it.",
    "怎么看这张图？": "How to read this chart", "数字右上角的 ① ②：只有那一遍唱偏了（第 1 遍、第 2 遍）": "① ② at the top right of a note: only that time was off (1st, 2nd)", "音准、节奏与速度的详细数据，名词解释": "Detailed pitch, rhythm and tempo data; glossary",
    # 小节尺（10-30，curve.js）、分数框的刻度条（10-30，summary.render）
    "现在看的是第 {a}–{b} 小节": "Showing bars {a}–{b}", "现在看的是第 {a} 小节": "Showing bar {a}", "拖动方框或点小节号，看整首": "Drag the box or tap a bar number to move through the song",
    "不到 85 分红色，85–95 分黄色，超过 95 分绿色": "Red below 85, yellow 85–95, green above 95",
    # 谱子可能选错时不给分（10-28，app.score_doubt）
    "分数": "Scores", "先不打分": "Not scored", "谱子可能选错，没打分": "Score may be the wrong one; not scored",
    "谱子可能选错了（见上面的提示），分数不准，先不给": "The score may be the wrong one (see the note above), so no scores are given",
    '灰色并标着"不唱"的小节是前奏、间奏或尾奏，只是照谱列出，不分析、示范也不唱。':
        'Grey bars marked "not sung" are introductions, interludes or endings; they\'re shown as in the score but not analysed, and the demo doesn\'t sing them.',
    "只上传了谱子、没有录音：下面是电脑按谱子唱的示范。选好声音点<b>“▶ 听示范”</b>，点<b>“下载示范音频”</b>可以把这个声音存下来。想知道自己唱得准不准，回首页把谱子和<b>自己唱的录音</b>一起上传。<br>以后在<a href=\"/me\">\"我的历史\"</a>最下面的\"AI 示范\"里能找到，也可以收藏本页链接。":
        "Only a score was uploaded, without a recording: below is the computer singing the score. Choose a voice and tap <b>\"▶ Play demo\"</b>; tap <b>\"Download demo audio\"</b> to save it. "
        "To find out how accurately you sing, upload the score together with <b>your own recording</b> on the home page.<br>You'll find this page later under \"AI demos\" at the bottom of "
        "<a href=\"/me\">\"My history\"</a>, or you can bookmark it.",
    "AI 示范：{t}": "AI demo: {t}",
    "不唱": "not sung", "最后一遍": "last time", "（不唱）": " (not sung)", "（最后一遍）": " (last time)",
    "小节编号和前面说的“第几小节”对应。": "Bar numbers match the \"bar N\" mentioned above.",
    # 反馈
    "AI 分析得准吗？": "Was the AI analysis accurate?",
    "准确": "Accurate", "部分对": "Partly", "不准": "Not accurate",
    "已收到，谢谢你的反馈！": "Received. Thank you for your feedback!",
    "想说的话": "Your comments",
    "哪里不对？": "What was wrong?",
    "上面准不准可以不选，直接写就行": "You can skip the rating above and just write",
    "手机上可以点键盘上的{mic}说话输入；说中文，建议用中文键盘。":
        "On a phone, tap {mic} on the keyboard to dictate.",
    "提交反馈": "Send feedback",
    # 总评
    "唱得好的地方": "What went well",
    "还可以改进的地方": "What to improve",
    "下一步建议": "Next step",
    "练法：": "How to practise: ",
    "音准": "Pitch", "节奏": "Rhythm", "速度": "Tempo",
    "没法评判的音": "Notes that can't be judged",
    "唱了几遍": "Times sung",
    "不到 1 分钟": "takes under a minute",
    "大约 1 分钟": "takes about a minute",
    "大约 {n} 分钟": "takes about {n} minutes",
    "这段录音 {m} 分 {s} 秒，分析{how}": "This recording is {m}:{s}; the analysis {how}",
    "（有伴奏：要先把人声和伴奏分开，久一些）": " (it has accompaniment, so the voice is separated first, which takes longer)",
    "，完成后自动显示结果。": ". The result appears automatically when it's done.",
    "<b>录音里几乎听不到歌声。</b>谱上有 {total} 个音，只测到 {got} 个。可能传的是伴奏带或别的录音，或者离手机太远、声音太轻。下面的结果没有意义；请靠近手机重新唱一段再传。": "<b>Almost no singing can be heard in this recording.</b> The score has {total} notes; only {got} were detected. It may be an accompaniment track or another recording, or the singer was far from the phone or very quiet. The results below are not meaningful; please sing again close to the phone and upload it.",
    "（分离出来的人声几乎是空的：伴奏比人声响 {r} dB，像是伴奏带。）": " (The separated voice is almost empty: the accompaniment is {r} dB louder than the voice, so it looks like an accompaniment track.)",
    "谱子没有改动，所以没有保存。只看不改不算核对过；发现错了改好再保存，没错就点“取消”回到结果页。": "Nothing was changed, so nothing was saved. Just looking doesn't count as checking; if you find a mistake, fix it and save; if not, click \"Cancel\" to go back to the result.",
    "接下来不用再做什么：": "Nothing more to do:",
    "已经交过的结果不受影响（每次结果用的是它自己那一份谱子）；": "results already submitted are not affected (each result keeps its own copy of the score);",
    "以后有人上传这首歌的谱子图片，会直接用这一份；别人改了这首歌的谱子，也压不过这一份，除非管理员再确认一次；": "when someone uploads a picture of this song's score, this version is used directly; edits by others won't override it unless an admin confirms again;",
    "这首歌“谱子可能写错”的提示（{n} 处）算看过了、没写错，不再列出。": "the \"may be written wrong\" notes for this song ({n}) are marked as checked and correct, and won't be listed again.",
    "回到结果页": "Back to the result",
    "回管理员页": "Back to the admin page",
    "已确认": "Confirmed",
    "已确认：谱子库里的《{t}》以后以这一份为准。": "Confirmed: this is now the reference version of \"{t}\" in the score library.",
    "这份谱子不在谱子库里，不用确认。": "This score isn't in the score library, so there's nothing to confirm.",
    "确认谱子无误（管理员）": "Confirm the score is correct (admin)",
    "这几个音可能写错了": "These notes may be written wrong",
    "：不同的人在这里都唱成了同一个别的音，多半是谱子写错了。请对照原谱看一下，点一下跳到那个音。": ": several different people all sang the same other note here, so the score is probably wrong. Please check against the original; click to jump to the note.",
    "第 {b} 小节第 {k} 个音：谱上 {a}，{n} 个人里有 {m} 个唱成 {c}": "Bar {b}, note {k}: written {a}; {m} of {n} people sang {c}",
    "第 {b} 小节第 {k} 个音": "Bar {b}, note {k}",
    "谱上写的": "Written",
    "大家唱成了": "Sung as",
    "几个人": "People",
    "{n} 个人里有 {m} 个": "{m} of {n}",
    "对照原谱看": "Check against the original",
    "谱子可能写错": "Possible score mistakes",
    "谱子可能写错的音": "Notes that may be written wrong",
    "位置": "Where",
    "三个以上不同的人在同一首歌的同一个音上，都唱成了同一个别的音：多半是谱子写错了。请打开编辑器对照原谱看；谱子真错了就改好保存，没错就不用管。": "Three or more different people sang the same other note at the same place in a song: the score is probably wrong there. Open the editor and check against the original; if it really is wrong, fix and save; if not, leave it.",
    "没有跑调": "No drifting", "有一段唱偏了": "One section drifted",
    "调突然变过": "Sudden pitch shift",
    "长短准确": "Note lengths accurate", "长音偏短": "Long notes short", "长短不太稳": "Note lengths uneven",

    # ---------------- 和以前比
    "这一次的结果": "This try",
    "和以前比<i>和前 {n} 次</i>": "Compared with earlier tries<i>vs. the previous {n}</i>",
    "和以前比": "Compared with earlier tries",
    "这是这首歌的第 {n} 次（{kind}），下面是和前面 {m} 次比的结果。之前的报告（点开是新窗口）：":
        "This is try {n} of this song ({kind}); below it's compared with the previous {m}. Earlier reports (open in a new window):",
    "没有成功": "failed", "还在分析": "still analysing",
    "这一次比上一次好的地方": "Better than last time",
    "一直没改好的": "Still not fixed",
    "以前改好过、这一次又犯的": "Fixed before, but back this time",
    "这一次新出现的问题": "New this time",
    "唱准的音：第 {n} 次 {a}% → 这一次 {b}%": "Notes in tune: try {n} {a}% → this try {b}%",
    "，进步了": ", an improvement", "，差不多": ", about the same", "，比上一次少了一些": ", a little lower than last time",
    "可以交给老师了。": "Ready to hand in to the teacher.",
    "建议": "Advice",
    "调很稳": "Steady key",
    "第 {n} 次（这一次）": "Try {n} (this one)",
    "每一次": "Every try", "次": "Try", "时间": "Time", "谱/词": "Solfège/lyrics", "唱准": "In tune",
    "速度（拍/分）": "Tempo (BPM)", "明显唱错": "Clear mistakes",
    "蓝底的是这一次；点“第几次”在新窗口看那一次的结果。": "The blue row is this try; tap \"Try N\" to see that result in a new window.",
    "这一次和上一次逐小节对比": "Compare this try with the previous one, bar by bar",

    # ---------------- 我的历史
    "{name}的历史": "{name}'s history",
    "这个人的历史": "This person's history",
    "你上传过的结果，共 {n} 次": ("Your uploads: 1 in total", "Your uploads: {n} in total"),
    "；另有 {n} 个 AI 示范（只上传了谱子）": ("; plus 1 AI demo (score only)", "; plus {n} AI demos (score only)"),
    '。勾选两次点"对比"，可以看每一小节的变化。': '. Tick two and tap "Compare" to see the change in every bar.',
    "还没有上传过录音；有 {n} 个 AI 示范（只上传了谱子），在下面。": ("No recordings uploaded yet; 1 AI demo (score only) is below.", "No recordings uploaded yet; {n} AI demos (score only) are below."),
    "还没有上传过。": "Nothing uploaded yet.",
    "对比勾选的两次": "Compare the two ticked",
    "勾选两次（同一首歌的最有意义），看每一小节的变化。点时间打开那一次的结果。": "Tick two tries (most useful for the same song) to see the change in every bar. Tap a time to open that result.",
    "再勾一次": "Tick one more", "点按钮看两次的对比": "Tap the button to compare", "只能勾两次": "Tick only two",
    "说明": "Notes", "唱准的音": "Notes in tune",
    "有小节偏 {x} 半音": "A bar off by {x} semitones",
    "重复上传（同 {when}）": "Duplicate upload (same as {when})",
    "和那一次是同一个录音文件": "The same recording file as that try",
    "有伴奏": "accompanied",
    "给自己起个名字（可不填）": "Give yourself a name (optional)",
    "保存": "Save",
    "📌 保存好你的历史链接": "📌 Save your history link",
    "换了手机、清了微信缓存、换了浏览器，网站就认不出你了。<b>把下面这个链接存好</b>，以后点它就能接上你的全部历史：":
        "If you change phones, clear WeChat's cache or switch browsers, the site won't recognise you. <b>Save the link below</b>; opening it later reconnects your whole history:",
    "复制链接": "Copy link",
    "<li>点<b>复制链接</b>；</li><li>打开微信，发给<b>文件传输助手</b>（或者存到微信<b>收藏</b>里）；</li><li>以后找不到历史了，<b>在微信里</b>点这个链接就行。不要复制到手机自带的浏览器里打开（可能会被拦下来）。</li>":
        "<li>Tap <b>Copy link</b>;</li><li>open WeChat and send it to <b>File Transfer</b> (or save it in WeChat <b>Favorites</b>);</li><li>if your history ever goes missing, just open this link <b>in WeChat</b>. Don't copy it into your phone's built-in browser (it may be blocked there).</li>",
    "这个链接等于你的钥匙，<b>只给自己用，别发给别人、别发到群里</b>：别人点了，网站就会把那个人当成你——能看到你的全部录音，那个人以后上传的也会算到你名下。":
        "This link is your key. <b>Keep it to yourself; don't send it to anyone or to a group</b>: whoever opens it will be treated by the site as you, "
        "will see all your recordings, and anything they upload afterwards will count as yours.",
    "已复制 ✓": "Copied ✓", "请长按上面的链接复制": "Press and hold the link above to copy it",
    "没有录音，只有电脑按谱子唱的示范（普通 AI 声音、电子人声、钢琴），可以听、可以下载。": "No recording, just the computer singing the score (AI voices, electronic voice, piano), to listen to or download.",
    "示范": "Demo", "示范做好了": "Ready", "正在生成": "Generating",

    # ---------------- 两次对比
    "两次对比": "Two tries compared",
    "前一次": "Earlier", "后一次": "Later",
    "后一次比前一次唱准的音多了 {n} 个百分点": ("The later try has 1 percentage point more notes in tune", "The later try has {n} percentage points more notes in tune"),
    "后一次比前一次少了 {n} 个百分点": ("The later try has 1 percentage point fewer", "The later try has {n} percentage points fewer"),
    "两次唱准的比例一样": "Both tries have the same share of notes in tune",
    "；{up} 个小节进步，{down} 个小节退步。": "; bars improved: {up}, got worse: {down}.",
    "<b>这两次是同一个录音文件传了两次</b>，测出来的数据一模一样，所以没有变化；想看进步，请重新唱一遍再传。":
        "<b>These are the same recording uploaded twice</b>, so the measurements are identical and nothing changed. To see progress, please sing it again and upload the new recording.",
    "同一首歌的两次。": "Two tries of the same song. ",
    "<b>注意：两次不是同一首歌</b>，小节号对不上，只能比总体。": "<b>Note: these are different songs</b>, so the bar numbers don't line up and only the totals can be compared. ",
    "每一小节": "Bar by bar",
    '偏移：这一小节整体比谱子高（+）或低（−）了几个半音，超过 ±0.70 标 ⚠️；"准"是扣掉附近整体偏移后唱准的音数。':
        'Shift: how many semitones the whole bar was above (+) or below (−) the score, marked ⚠️ beyond ±0.70. "In tune" counts the notes in tune after removing the overall shift of the surrounding bars.',
    "小节": "Bar", "变化": "Change",
    "{off}　{ok}/{n} 准": "{off}  {ok}/{n} in tune",
    "（第 {n} 遍）": " (time {n})",
    "好多了": "much better", "好一些": "better", "差了不少": "much worse", "差了一些": "worse", "差不多": "about the same",
    "返回我的历史": "Back to My history",

    # ---------------- 改正谱子错误
    "改正谱子错误": "Fix the score",
    "纠正识谱认错的地方（音高、高低音点、时值、小节）。改完保存，会用改好的谱子重新分析这段录音，并把它作为一份参考加进谱库。":
        "Correct anything the score reading got wrong (pitch, octave dots, note lengths, bars). When you save, the recording is analysed again with the corrected score, which is also added to the song library as a reference.",
    "对照原谱（点开）": "Original score (tap to open)",
    "现在正在分析，请分析完再改": "Analysis is in progress. Please edit after it finishes",
    "谱子是空的": "The score is empty",
    "数据格式不对": "The data format is wrong",
    "谱子第{i}页": "Score, page {i}",

    # ---------------- PDF
    "视唱分析报告": "Sight-singing report",
    "{who}的视唱分析报告": "{who}'s sight-singing report",

    # ---------------- 删除
    "已删除": "Deleted", "已删除。": "Deleted.",

    # ---------------- 管理员
    "管理员": "Admin",
    "无名": "Unnamed", "·男": " · male", "·女": " · female",
    "（没记名的老结果）": "(older results with no owner)",
    "浏览器 {a} 和 {b} 的声音不像（相似度 {sim}，同一个人一般 0.6 以上），可能是两个人，可以用下面的“拆开”":
        "Browsers {a} and {b} don't sound alike (similarity {sim}; the same person is usually above 0.6). They may be two people; use \"Split\" below",
    "有 {n} 次录音的声音不像这个人自己的声音（表里标了“声音不像”），可能是别人用这台手机传的，或者传的是别人的录音，可以用下面的“移给”或“标为不是本人”":
        "{n} recordings don't sound like this person's own voice (marked “Voice differs” in the table): someone else may have used this phone, or the recording is someone else's. Use “Move to” or “Mark as not this person” below.",
    # 管理员页"按功能"、案例（11-09）
    "按功能：": "By feature:",
    "案例": "Example",
    "所有人用“{f}”的记录，共 {n} 次": "Everyone's uses of “{f}”: {n} in total",
    "，其中案例 {n} 个（排在最前面）": (", including 1 example (listed first)", ", including {n} examples (listed first)"),
    "。点名字到这个人的页面。": ". Click a name to open that person's page.",
    "还没有。": "None yet.",
    "长度": "Length",
    "有": "Yes",
    "做好了": "Ready",
    # 音频工具·分离钢琴和其他乐器（11-09）
    "分离钢琴和其他乐器": "Split piano from other instruments",
    "_钢琴": "_piano",
    "_去掉钢琴": "_no_piano",
    "{t}（钢琴和其他乐器）": "{t} (piano / other instruments)",
    "上传要分离的曲子": "Upload the piece to split",
    "下载钢琴": "Download piano",
    "下载去掉钢琴的": "Download without piano",
    "其他（去掉钢琴）": "Other (piano removed)",
    "只留下钢琴。": "Piano only.",
    "去掉了钢琴，剩下小提琴、人声和别的乐器，可以跟着钢琴伴奏之外的声部练，或者单独听旋律。":
        "Piano removed: violin, voice and other instruments remain — practise the non-piano parts or listen to the melody on its own.",
    "钢琴，MP3，{k} kbps": "piano, MP3, {k} kbps",
    "去掉钢琴的，MP3，{k} kbps": "without piano, MP3, {k} kbps",
    "分离是电脑做的：钢琴和小提琴这类乐器分得没有人声和伴奏那么干净，钢琴很轻的地方可能留在另一路里。请用于教会的练习和敬拜。":
        "The split is done by computer: instruments like piano and violin don't separate as cleanly as voice and accompaniment, and quiet piano passages may stay in the other track. Please use it for church practice and worship.",
    "只上传一首歌（mp3、m4a、wav 等，{m} 分钟以内），不用谱子，也不分析唱得准不准。三样工具：<b>分离伴奏和人声</b>（伴奏、人声分成两个文件）；<b>歌曲移调</b>（整首歌升高或降低几个半音，速度不变）；<b>分离钢琴和其他乐器</b>（比如小提琴和钢琴的曲子，钢琴、其他分成两个文件）。做好的都可以听、可以下载。":
        "Upload just a song (mp3, m4a, wav etc., up to {m} minutes) — no score needed, nothing is graded. Three tools: <b>split accompaniment and vocals</b> (two separate files); <b>change key</b> (raise or lower the whole song by a few semitones, same tempo); <b>split piano from other instruments</b> (e.g. a violin-and-piano piece: piano and the rest as two files). You can play and download the results.",
    "只上传一首歌：分离伴奏和人声、整首歌移调、分离钢琴和其他乐器，可以下载":
        "Upload a song: split accompaniment and vocals, change the key, or split piano from other instruments; all downloadable",
    "把钢琴和其他乐器分开一般要半分钟到一两分钟（前面有人在分的话要多等一会儿），完成后自动显示结果。":
        "Splitting piano from the other instruments usually takes half a minute to a couple of minutes (longer if others are ahead of you); the result appears automatically.",
    "正在把钢琴和其他乐器分开（{used}）": "Splitting piano from other instruments ({used})",
    "没能把钢琴和其他乐器分开": "Couldn't split the piano from the other instruments",
    "钢琴和其他乐器：{t}": "Piano and other instruments: {t}",
    "钢琴那一路几乎没有声音（比其他轻 {n} dB）：这段音频里可能没有钢琴。":
        "The piano track is almost silent ({n} dB quieter than the rest): there may be no piano in this audio.",
    "首页“音频工具”选了“分离钢琴和其他乐器”：下面是网站分开的<b>钢琴</b>和<b>其他</b>（去掉钢琴后剩下的：小提琴、人声、别的乐器），都可以听、可以下载。":
        "“Split piano from other instruments” from Audio tools on the home page: below are the <b>piano</b> and the <b>rest</b> (everything left after removing the piano: violin, voice, other instruments). Play or download either.",
    "首页“音频工具”里分离伴奏和人声、歌曲移调、分离钢琴的：都可以听、可以下载。不是练习，不算进上面的记录。":
        "From Audio tools on the home page (split accompaniment and vocals, change key, split piano): play and download them here. Not practice, not counted above.",
    # 音频工具：分离伴奏和人声、歌曲移调（11-09）
    "音频工具": "Audio tools",
    "歌曲移调": "Change key",
    "只上传一首歌：分离伴奏和人声，或者整首歌移调，可以下载": "Upload a song: split accompaniment and vocals, or change the key of the whole song; both downloadable",
    "只上传一首歌（mp3、m4a、wav 等，{m} 分钟以内），不用谱子，也不分析唱得准不准。两样工具：<b>分离伴奏和人声</b>（伴奏、人声分成两个文件）；<b>歌曲移调</b>（整首歌升高或降低几个半音，速度不变）。做好的都可以听、可以下载。":
        "Upload just a song (mp3, m4a, wav etc., up to {m} minutes) — no score needed, nothing is graded. Two tools: <b>split accompaniment and vocals</b> (two separate files) and <b>change key</b> (raise or lower the whole song by a few semitones, same tempo). You can play and download the results.",
    "用哪个工具": "Which tool",
    "移多少": "How far",
    "请选择升高还是降低、几个半音": "Choose up or down, and how many semitones",
    "升高 {n} 个半音": ("Up 1 semitone", "Up {n} semitones"),
    "降低 {n} 个半音": ("Down 1 semitone", "Down {n} semitones"),
    "一个半音就是钢琴上相邻的两个键。升高 2 个半音：原来 1=C，变成 1=D。伴奏和人声一起升降，速度不变。":
        "A semitone is the step between two neighbouring piano keys. Up 2 semitones: 1=C becomes 1=D. Accompaniment and vocals move together; the tempo stays the same.",
    "<b>还没有选移多少。</b>请在上面的下拉框里选升高还是降低、几个半音。": "<b>You haven't chosen how far yet.</b> Pick up or down and how many semitones in the box above.",
    "<b>还没有选要处理的歌。</b>请先点上面的框选好音频文件（框会变绿、显示文件名），再点下面的按钮。":
        "<b>No song selected yet.</b> Tap the box above to choose an audio file (it turns green and shows the file name), then press the button below.",
    "上传要移调的歌": "Upload the song to change key",
    "开始移调": "Change key",
    "请先选择要移调的歌（音频文件）": "Please choose the song (audio file) to change key first",
    "请选择升高还是降低、几个半音（1–{m} 个）": "Please choose up or down and how many semitones (1–{m})",
    "歌曲移调：{t}": "Change key: {t}",
    "移调一般几秒到半分钟，完成后自动显示结果。": "Changing the key usually takes a few seconds to half a minute; the result appears automatically.",
    "正在移调（{used}）": "Changing key ({used})",
    "正在移调": "Changing key",
    "移好了": "Done",
    "没能移调": "Couldn't change the key",
    "首页“音频工具”选了“歌曲移调”：整首歌（伴奏和人声一起）{w}，速度不变。比如原来是 1=C，现在是 1={k}。":
        "“Change key” from Audio tools on the home page: the whole song (accompaniment and vocals together) moved {w}, same tempo. For example 1=C is now 1={k}.",
    "<br>以后在<a href=\"/me\">“我的历史”</a>最下面的“音频工具”里能找到，也可以收藏本页链接。":
        "<br>You can find it later under “Audio tools” at the bottom of <a href=\"/me\">My history</a>, or bookmark this page.",
    "移调后（{w}）": "New key ({w})",
    "整首歌换了调，速度没变，可以跟着唱。": "The whole song in the new key, same tempo — sing along.",
    "下载移调后的": "Download new key",
    "移调后的，MP3，192 kbps": "new key, MP3, 192 kbps",
    "上传的原始音频，没有处理过，可以对照着听。": "The audio you uploaded, untouched, for comparison.",
    "移调是电脑做的：移得越多，声音越容易有一点发闷或者发虚。请用于教会的练习和敬拜。":
        "The key change is done by computer: the further you move it, the more the sound may get a little dull or thin. Please use it for church practice and worship.",
    "_升高{n}个半音": "_up{n}",
    "_降低{n}个半音": "_down{n}",
    "分离伴奏和人声、歌曲移调，不是练习": "split accompaniment and vocals, change key — not practice",
    "首页“音频工具”里分离伴奏和人声、歌曲移调的：都可以听、可以下载。不是练习，不算进上面的记录。":
        "From Audio tools on the home page (split accompaniment and vocals, change key): play and download them here. Not practice, not counted above.",
    "不是本人": "Not this person",
    "标为不是本人": "Mark as not this person",
    "比如：原唱，女声": "e.g. original singer, female",
    "标为不是本人：要先勾选结果": "Mark as not this person: tick some results first",
    "已把 {n} 次结果标成不是本人": ("Marked 1 result as not this person", "Marked {n} results as not this person"),
    "测试用的、别人的录音：还归上传的人，“我的历史”里注明不是本人，不画进进步曲线，不算声纹，不和本人的练习比。":
        "For test uploads or someone else's recordings: they stay with the uploader, are labelled “Not this person” in My history, and are left out of the progress chart, the voiceprint and practice comparisons.",
    "男声": "Male voice",
    "有 {n} 次录音的声音不像这个人的其他录音（表里标了“声音不像”），可能是别人用这台手机传的，可以用下面的“移给”":
        ("1 recording doesn't sound like this person's others (marked \"voice differs\" in the table). Someone else may have used this phone; use \"Move to\" below",
         "{n} recordings don't sound like this person's others (marked \"voice differs\" in the table). Someone else may have used this phone; use \"Move to\" below"),
    "状态": "Status", "备注": "Notes", "反馈": "Feedback",
    "录音和谱对不上": "Recording doesn't match score",
    "声音不像": "Voice differs",
    "管理员归的": "Assigned by admin",
    "颤音试算": "Vibrato trial", "试算": "Trial",
    "：唱准 {a}，唱稳 {b}": ": in tune {a}, steady key {b}",
    "颤音宽的音改用 RMVPE 测的颤音中心，重算了唱准、唱稳":
        "notes with wide vibrato were re-measured at the vibrato centre (RMVPE), and the in-tune and steady-key scores recalculated",
    '<b>这是试算的副本</b>：{what}，别的和<a href="/job/{ref}">原来的结果</a>一样。只给管理员对比用，不进历史。':
        '<b>This is a trial copy</b>: {what}; everything else is the same as the <a href="/job/{ref}">original result</a>. '
        'For admin comparison only; not in anyone\'s history.',
    "失败": "Failed", "等选声部": "Waiting for part", "识谱中": "Reading score", "排队": "Queued", "分析中": "Analysing",
    "（没认出谱子）": " (score not read)", "（分析出错）": " (analysis error)",
    "拆开：要勾选一部分浏览器（不能一个不选，也不能全选）": "Split: tick some of the browsers (not none, and not all)",
    "已拆开：浏览器 {ids} 成了另一个人": "Split: browsers {ids} are now another person",
    "合并：至少勾选两个人": "Merge: tick at least two people",
    "已合并：": "Merged: ",
    "移给：要勾选结果，并选好移给谁": "Move: tick results and choose who to move them to",
    "已把 {n} 次结果移给 {who}": ("Moved 1 result to {who}", "Moved {n} results to {who}"),
    "改名字：没有这个人": "Rename: this person doesn't exist",
    "已把 {old} 改成 {new}": "Changed {old} to {new}",
    "（不填名字）": "(no name)",
    "男": "male", "女": "female", "性别没标": "gender not set", "没标": "Not set",
    "只能撤销最近一次还没撤销的操作": "Only the most recent action that hasn't been undone can be undone",
    "已撤销：": "Undone: ",
    "复制钥匙链接": "Copy key link",
    "请长按链接复制": "Press and hold the link to copy it",
    "<b>只发给本人</b>（比如本人换了手机、历史找不到了）：别人的手机打开会被当成本人，以后传的练习会混进本人的历史。你自己登录过管理员页的浏览器打开不会切换身份。":
        "<b>Send it only to the person themselves</b> (for example, if they changed phones and lost their history): anyone else's phone that opens it will be treated as that person, "
        "and its future uploads will mix into their history. Opening it in a browser where you've logged in to the admin page won't switch identity.",
    "你在管理员的浏览器上打开了别人的钥匙链接，网站认出是你，已经自动改成只读查看，你自己的身份没有变。":
        "You opened someone else's key link in an admin browser. The site recognised you and switched to read-only viewing; your own identity hasn't changed.",
    "管理员只读查看（不会改变你自己的身份）。": "Admin read-only view (your own identity doesn't change).",
    "回管理员页": "Back to admin", "我自己的历史": "My own history",
    "只读查看": "Read-only view",
    "选了就保存": "Saves as soon as you choose",
    "钥匙链接（/me?key=…）：只发给本人，比如本人换了手机、历史找不到了": "Key link (/me?key=…): send it only to the person themselves, for example if they changed phones and lost their history",
    "已复制 ✓ 只发给本人": "Copied ✓ send it only to them",
    "没复制上：进这个人的页面里长按链接复制": "Couldn't copy: open this person's tab and press and hold the link",
    "人": "Person", "性别": "Gender", "手机 / 浏览器": "Phone / browser", "第一次": "First", "最近": "Latest", "上传": "Uploads",
    "练的歌": "Songs practised", "最近一次唱准": "Latest notes in tune", "最近一次节奏": "Latest rhythm", "可疑": "Flags",
    "合并勾选的人": "Merge the ticked people",
    "确实是同一个人、网站没认出来时用（比如换了手机）。": "Use when they really are one person and the site didn't recognise it (for example after changing phones).",
    "“性别”一栏选了就保存（和各人页里“名字”旁边的是同一个）：AI 示范照它选男声女声，也是检验电脑判断男女准不准的标准答案。":
        "The \"Gender\" column saves as soon as you choose (the same setting as next to \"Name\" on each person's tab): the AI demo uses it to pick a male or female voice, and it's the reference for checking the computer's own guess.",
    "谁": "Who", "网址": "URL", "原因": "Reason", "准不准": "Accurate?", "意见": "Comment",
    "没有。": "None.",
    "已撤销（{when}）": "Undone ({when})", "撤销": "Undo", "做了什么": "What was done",
    "每次操作前都把要改的记录备份在服务器的 admin_undo 文件夹里；只能从最近一次开始往前撤。": "Before each action, the affected records are backed up in the server's admin_undo folder; actions can only be undone starting from the most recent.",
    "还没有操作过。": "No actions yet.",
    "把上面勾选的结果移给": "Move the ticked results to",
    "移过去": "Move",
    "别人用这台手机传的、或者没记名的老结果找到主人时用。": "Use for uploads made by someone else on this phone, or to give older unowned results to their owner.",
    "10-15 之前还没有“我的历史”，这些结果没记是谁传的。认出是谁的，勾选后移过去。": "Before 10-15 there was no \"My history\", so these results have no owner. When you recognise whose they are, tick them and move them.",
    "手机 / 浏览器：": "Phone / browser: ",
    "上传 {n} 次": ("1 upload", "{n} uploads"),
    "只读查看这个人的历史": "View this person's history (read-only)",
    "名字": "Name", "比如：负责人": "e.g. 负责人",
    "名字只有管理员页和本人的“我的历史”里看得到；性别用来给 AI 示范选男声女声、检验电脑判断的男女。":
        "Names are only visible on the admin page and in the person's own \"My history\"; gender is used to pick a male or female AI demo voice and to check the computer's guess.",
    "这个人用过的浏览器": "Browsers this person has used",
    "编号": "ID",
    "把勾选的拆成另一个人": "Split the ticked into another person",
    "网站把两个人当成了一个人时用；拆开后不会再自动连上。": "Use when the site has merged two people into one; once split, they won't be linked automatically again.",
    "还没有上传。": "No uploads yet.",
    "退出管理员登录：再打开管理员页要重新输入用户名和密码": "Log out of admin: you'll need to enter the username and password again to open the admin page",
    "退出登录": "Log out",
    "共 {p} 个人、{j} 次上传。时间是北京时间。这一页要用户名和密码才能打开。看别人的历史请用各人页里的“只读查看这个人的历史”，<b>不要打开别人的钥匙链接</b>。":
        "{p} people, {j} uploads. Times are Beijing time. This page needs a username and password. To look at someone's history, use \"View this person's history (read-only)\" on their tab; <b>don't open other people's key links</b>.",
    "我自己的历史（普通页面）": "My own history (normal page)",
    "总览": "Overview", "最近活动": "Recent activity", "失败和反馈": "Failures and feedback", "操作记录": "Action log", "每个人：": "People:",
    "每个人": "Everyone",
    "最近活动（最近 200 次上传）": "Recent activity (last 200 uploads)",
    "上传失败": "Failed uploads",
    "最近连续 {n} 段都失败了，多半是程序或后台服务出了问题，请看“最近活动”":
        "The last {n} uploads all failed. The program or a background service is probably at fault; see \"Recent activity\"",
    "最近 24 小时有 {n} 段失败，见“最近活动”": ("1 upload failed in the last 24 hours; see \"Recent activity\"",
                                         "{n} uploads failed in the last 24 hours; see \"Recent activity\""),
    "硬盘 {path} 用了 {pct}%，还剩 {free} GB": "Disk {path} is {pct}% full, {free} GB left",
    "后台服务 {name}（{what}）没在运行：{state}": "Background service {name} ({what}) isn't running: {state}",
    "伴奏分离": "accompaniment separation", "AI 示范": "AI demo",
    "识谱、写总评的大模型（Qwen）": "model for score reading and summaries (Qwen)",
    "识谱复核、翻英文的大模型（Gemma）": "model for score checking and English translation (Gemma)",
    "带宽记录": "bandwidth log", "显卡记录": "GPU log",
    "✓ 没发现问题：后台服务都在运行，硬盘够用，最近没有分析失败。":
        "✓ No problems found: background services are running, disk space is fine, and no recent analyses failed.",
    "微信": "WeChat", "小米浏览器": "Xiaomi Browser", "华为浏览器": "Huawei Browser", "其他": "other",

    # ---------------- 浏览器里（scoreview.js、jianpu.js、curve.js、editor.js、player.js 和页面里的小段脚本）
    "约 {n} 拍": "about {n} beats",
    "四分之一拍": "a quarter beat", "半拍": "half a beat", "四分之三拍": "three quarters of a beat", "一拍": "one beat",
    "一拍半": "one and a half beats", "两拍": "two beats", "三拍": "three beats", "四拍": "four beats",
    "我唱速度": "my tempo", "我唱速度的 {r} 倍": "{r} × my tempo", "谱上": "score",
    "克隆我自己的声音": "AI clone of my voice",
    "按谱上的调": "in the score's key", "按我唱的“1”的高度": "at the pitch of the \"1\" I sang",
    "。下载是 MP3，按谱上的速度。": ". The download is an MP3 at the score's tempo.",
    "浏览器现场合成。下载是 WAV，按现在选的速度和“1”的高度。": "Made live in the browser. The download is a WAV at the tempo and \"1\" pitch chosen now.",
    "电子人声（{g}），只唱音高、不唱字。": "Electronic voice ({g}): sings the pitches only, no words. ",
    "钢琴。": "Piano. ",
    "这份谱子没有歌词": "this score has no lyrics", "这个声音只会唱谱": "this voice only sings solfège", "唱歌词的示范还没做好": "the lyrics demo isn't ready yet",
    "第 {b} 小节 第 {n} 个音：谱上是 {note}": "Bar {b}, note {n}: the score has {note}",
    "休止符": "a rest",
    "第 {p} 遍：": "Time {p}: ",
    "钢琴和我唱的是同一个音，分不出哪份是我的，没法单独评判": "The piano played the same note I sang, so my voice can't be told apart and it can't be judged",
    "没测到（可能唱得太轻、被杂音盖住，或者漏唱了）": "Not detected (perhaps too soft, covered by noise, or skipped)",
    "唱准了 ✓": "In tune ✓",
    "比该唱的高了一点": "A little higher than it should be", "比该唱的高了不少": "Quite a bit higher than it should be",
    "比该唱的低了一点": "A little lower than it should be", "比该唱的低了不少": "Quite a bit lower than it should be",
    "高了一点": "a little high", "高了不少": "quite a bit high", "低了一点": "a little low", "低了不少": "quite a bit low",
    "；另外这一段整体唱{how}（心里的“1”跑了）": "; also, this whole passage was {how} (the \"1\" in my head drifted)",
    "；节奏：长短也准 ✓": "; rhythm: length right too ✓",
    "；节奏：{lw}，谱上{exp}，唱了约 {act} 拍": "; rhythm: {lw}, the score has {exp}, I sang about {act} beats",
    "唱长了": "too long", "唱短了": "too short",
    "这个音没有分析到（可能不在唱的那几小节里）": "This note wasn't analysed (it may be outside the bars that were sung)",
    "{n} 拍/分": "{n} BPM",
    "正在播放：我唱的录音": "Playing: my recording",
    "正在播放 AI 示范：{v}": "Playing AI demo: {v}",
    "这一小节没有分析到，没法播放": "This bar wasn't analysed, so it can't be played",
    "正在播放：我唱的第 {b} 小节": "Playing: my bar {b}",
    "（第 {p} 遍）": " (time {p})",
    "正在播放示范": "Playing demo",
    "：第 {b} 小节": ": bar {b}",
    "（从第 {b} 小节开始）": " (from bar {b})",
    "这一小节没有示范": "No demo for this bar",
    "，第 {b} 小节": ", bar {b}",
    "微信里不能下载文件：点右上角 … 选“在浏览器打开”，再点“下载示范音频”。": "Files can't be downloaded in WeChat: tap … at the top right, choose \"Open in browser\", then tap \"Download demo audio\".",
    "下载被电脑上的下载工具（比如 IDM）接管了：请在它弹出的窗口里点“开始下载”。": "A download tool on this computer (such as IDM) took over the download: click \"Start download\" in its window.",
    "下载的是：{w}": "Downloaded: {w}",
    "_唱词": "_lyrics", "_唱谱": "_solfege",
    "{n} 拍/分（谱上的速度）": "{n} BPM (the score's tempo)",
    "，MP3，": ", MP3, ", "，WAV，": ", WAV, ",
    "服务器回了 {n}": "the server replied {n}",
    "没能下载：": "Couldn't download: ",
    "电子人声": "electronic voice", "钢琴": "Piano", "拍每分": "bpm",
    "电子人声（{g}）": "Electronic voice ({g})",
    "没能生成音频：": "Couldn't make the audio: ",
    "我的录音": "My recording",
    "■ 停止": "■ Stop", "▶ 听我唱": "▶ Play my singing", "▶ 听示范": "▶ Play demo",
    "我的录音放快或放慢（音高不变），放的时候也能改；示范的速度会按同样比例跟着变，方便两边一起放慢对照":
        "Play my recording faster or slower (same pitch), even while it's playing; the demo tempo changes in proportion, so both can be slowed down together for comparison",
    "倍速": "Speed", "{r} 倍": "{r}×", "原速": "Normal",
    "后退 10 秒": "Back 10 seconds", "−10 秒": "−10 s", "前进 10 秒": "Forward 10 seconds", "+10 秒": "+10 s",
    "示范用什么声音唱": "The voice for the demo",
    "更多普通 AI 声音（试听，挑一个喜欢的）": "More AI voices (try them and pick one you like)",
    "AI 示范、电子人声、钢琴的速度（拍/分）": "Tempo of the AI demo, electronic voice and piano (BPM)",
    "AI 示范唱词（唱歌词），还是唱谱（唱哆来咪）": "Whether the AI demo sings the lyrics or solfège (do re mi)",
    "唱谱 / 唱词": "Solfège / lyrics",
    "唱谱（{why}）": "Solfège ({why})",
    "“1”的高度": "Pitch of \"1\"",
    "我唱的“1”（{hz} Hz）": "The \"1\" I sang ({hz} Hz)",
    "{k}（女声）": "{k} (female voice)", "{k}（男声，低一组）": "{k} (male voice, an octave lower)",
    "“1”的高度：{x}": "pitch of \"1\": {x}",
    "其他高度": "Other pitches",
    "{k}（比谱上高 {n} 个半音）": ("{k} (1 semitone above the score)", "{k} ({n} semitones above the score)"),
    "{k}（比谱上低 {n} 个半音）": ("{k} (1 semitone below the score)", "{k} ({n} semitones below the score)"),
    "{k}（低两组）": "{k} (two octaves lower)",
    "{k}（低一组，再低 {n} 个半音）": ("{k} (an octave and 1 semitone lower)", "{k} (an octave and {n} semitones lower)"),
    "正在按新的“1”的高度做这个声音的示范。": "Making this voice's demo at the new pitch of \"1\".",
    "正在做这个声音唱歌词的示范。": "Making this voice's demo with lyrics.",
    "这个声音的示范第一次用，正在做。": "This voice is being used for the first time, so its demo is being made.",
    "大约还要 {n} 秒，好了会自动换上。": ("About 1 more second; it will switch over by itself.", "About {n} more seconds; it will switch over by itself."),
    "马上就好……": "Almost done…", "正在排队……": "Waiting in line…",
    "没能做出来，请换一个高度或声音。": "Couldn't make this demo. Please choose another pitch or voice.",
    "声音相似度 {s}（两边各 {a}、{b} 段；同一个人一般 0.8 以上，不同的人一般 0.5 以下）": "Voice similarity {s} ({a} and {b} recordings; the same person is usually above 0.8, different people below 0.5)",
    "一个女声、一个男声": "One female voice, one male voice", "都是女声": "Both female voices", "都是男声": "Both male voices",
    "平时唱的音高差不多（差 {n} 个半音）": "Usually sing at a similar pitch ({n} semitones apart)",
    "平时唱的音高差得多（差 {n} 个半音）": "Usually sing at very different pitches ({n} semitones apart)",
    "同一个微信（微信给网页的编号一样）": "Same WeChat (WeChat gives the page the same ID)",
    "手机型号一样：{m}": "Same phone model: {m}", "练过同一首歌：{s}": "Practised the same song: {s}",
    "一边停用后一个月内另一边才开始用，像是换了手机或浏览器": "One stopped and the other started within a month, as if they changed phone or browser",
    "把握较大": "Fairly likely", "有可能": "Possible", "和": "and", "分": "points",
    "是同一个人，合并": "Same person, merge", "不是，不再提示": "Not the same, stop suggesting", "恢复提示": "Suggest again",
    "已经否定过的 {n} 条": ("1 rejected suggestion", "{n} rejected suggestions"), "现在没有要确认的。": "Nothing to confirm right now.",
    "可能是同一个人（请确认）": "Possibly the same person (please confirm)",
    "电脑把声音、平时唱的音高、男女、微信、手机型号、练的歌这些线索合起来估的，只是建议，不会自动合并。确认是同一个人就点“合并”（可以在“操作记录”里撤销）；不是就点“不再提示”。": "The computer combined clues such as voice, usual singing pitch, male/female, WeChat, phone model and songs practised. These are only suggestions and nothing is merged automatically. If it is the same person, click \"merge\" (you can undo it under \"Action log\"); if not, click \"stop suggesting\".",
    "已恢复提示：": "Suggesting again: ", "已记下不是同一个人：": "Noted as not the same person: ",
    "这段点评的英文版正在准备，过一会儿刷新就是英文。": "The English version of this feedback is being prepared; refresh in a moment.",
    "休止符不能连。": "Rests can't be joined.",
    "字比音多，多出来的并到了最后一个音上。": "There were more words than notes; the extra ones were put on the last note.",
    "已经复制了 {n} 个小节，放在第 {b} 小节起；改一改不一样的音和歌词。": ("Copied 1 bar, starting at bar {b}; now change the notes and lyrics that differ.", "Copied {n} bars, starting at bar {b}; now change the notes and lyrics that differ."),
    "连音线": "Tie / slur",
    "一样高的两个音：延音线（唱成一个长音）；不一样高：圆滑线（一个字唱几个音）。连好后选中下一个音，可以接着往后连": "Two notes at the same pitch: a tie (sung as one long note); different pitches: a slur (one syllable over several notes). The next note is then selected, so you can keep extending it",
    "连到下一个音": "Join to next note",
    "去掉连音线": "Remove tie / slur",
    "歌词": "Lyrics",
    "第 {k} 段": "Verse {k}",
    "这一小节的歌词": "Lyrics of this bar",
    "一个音一个字，空格隔开；没有字的音写 _": "One syllable per note, separated by spaces; write _ for a note without a syllable",
    "再加一段歌词": "Add a verse",
    "复制": "Copy",
    "把从这一小节起的": "Copy",
    "个小节复制一份，放在后面": "bars starting from this one, and put them right after",
    "原谱没有打开，请再试一次。": "The original score didn't open. Please try again.",
    "没有认成，请再试一次。": "It wasn't recognised. Please try again.",
    "已从原谱插入 {n} 个小节（从第 {a} 小节起，橙色框里那几个），请对照原谱核对一遍。": ("Inserted 1 bar from the original score (bar {a}); please check it against the original.", "Inserted {n} bars from the original score (starting at bar {a}); please check them against the original."),
    "网络出了问题，请再试一次。": "There was a network problem. Please try again.",
    "原谱": "Original",
    "从原谱插入一行": "Insert a line from the original",
    "识谱漏了一行时用：在原谱上点那一行，电脑只认这一行，插进来。": "Use this when a line was missed: click that line on the original score, and the computer reads just that line and inserts it.",
    "关掉": "Close",
    "在原谱上点漏掉的那一行（框是电脑找到的每一行，深色的是谱子行）；框得不对，电脑上可以按住鼠标在图上拖一个框。": "Click the missing line on the original score (boxes are the lines the computer found; the darker ones are music lines). If a box is wrong, on a computer you can drag a box on the image with the mouse.",
    "正在打开原谱……": "Opening the original score…",
    "插在": "Insert",
    "最前面": "at the very beginning",
    "第 {b} 小节后面": "after bar {b}",
    "正在认这一块，大约半分钟……": "Reading this part, about half a minute…",
    "认这一行并插入": "Read this line and insert it",
    "这一块没认出来：{e}": "This part couldn't be read: {e}",
    "这一块里没有找到音符，换一块试试。": "No notes were found in this part; try another part.",
    "这份谱子不是看图识谱来的": "This score didn't come from a picture",
    "请先选中要成为新小节第一个音的那个音。": "First select the note that should become the first note of the new bar.",
    "识谱漏了小节线、几个小节并成了一个时用：选中新小节的第一个音，点这里": "Use this when a barline was missed and several bars became one: select the first note of the new bar and click here",
    "在这个音前面加小节线": "Add a barline before this note", "和下一小节合并": "Merge with the next bar",
    "{v} 一般低一组唱，按现在选的 {k} 唱会偏高；要听它常用的高度，请选“低一组”。": "{v} usually sings an octave lower; at the selected {k} it will sound high. To hear its usual range, choose “an octave lower”.",
    "我唱的“1”": "My “1”", "我唱的“1”（{hz} Hz，约 {note}）": "My “1” ({hz} Hz, about {note})", "1={note}（{hz} Hz": "1={note} ({hz} Hz",
    "，低一组，男声常用）": ", an octave lower, usual for male voices)", "，中央 C 这一组，女声常用）": ", the octave of middle C, usual for female voices)",
    "，比谱上高 {n} 个半音）": ", {n} semitones above the written key)", "，比谱上低 {n} 个半音）": ", {n} semitones below the written key)",
    "，低两组）": ", two octaves lower)", "，低一组再低 {n} 个半音）": ", an octave and {n} semitones lower)",
    "整首歌的“1”有多高：钢琴、电子人声、所有 AI 声音共用，换声音不改高度。AI 声音没按这个高度做过的，电脑现做一份（大约一分钟），做好的会留着": "How high “1” is for the whole song: shared by the piano, the electronic voice and every AI voice; changing the voice doesn't change it. If an AI voice hasn't been made at this pitch yet, the computer makes it now (about a minute) and keeps it",
    "我唱的高度": "My own pitch", "合适的高度（女声）": "Comfortable pitches (female voices)", "合适的高度（男声）": "Comfortable pitches (male voices)",
    "谱上的调": "The key as written", "1={note}（{hz} Hz）": "1={note} ({hz} Hz)", " · 旋律 {lo}–{hi}": " · melody {lo}–{hi}", "（推荐）": " (recommended)",
    "  约半分钟": "  about half a minute", "对 {v} 偏高（最高到 {n}）。": "Too high for {v} (up to {n}).", "对 {v} 偏低（最低到 {n}）。": "Too low for {v} (down to {n}).",
    "改用推荐：{x}": "Use the recommended pitch: {x}",
    "删除：要先勾选结果": "Delete: tick the results first", "有 {n} 次结果正在分析，请分析完再删": ("1 result is being analysed; delete it after it finishes", "{n} results are being analysed; delete them after they finish"),
    "已删除 {n} 次结果，放进了回收站（{d} 天内可以在“操作记录”里撤销）": ("Deleted 1 result and moved it to the bin (you can undo it under “Action log” within {d} days)", "Deleted {n} results and moved them to the bin (you can undo it under “Action log” within {d} days)"),
    "确定删除勾选的这些结果吗？会先放进回收站，{d} 天内可以撤销。": "Delete the ticked results? They go to the bin first and can be restored within {d} days.",
    "请先勾选要删除的结果": "Tick the results to delete first", "删除勾选的 AI 示范": "Delete the ticked AI demos", "删除勾选的结果": "Delete the ticked results",
    "测试的、传错的可以删：先放进回收站，{d} 天内可以在“操作记录”里撤销，之后才真正删掉。": "For tests and wrong uploads: they go to the bin first, can be undone under “Action log” within {d} days, and are only deleted for good after that.",
    "先用手机自带的录音机录好，再选这个文件（网页上不能直接录音）": "Record with your phone's own recorder app first, then choose that file (this page can't record by itself)",
    "❚❚ 暂停": "❚❚ Pause", "▶ 继续": "▶ Resume", "（已暂停）": " (paused)",
    "换一个高度，电脑要按新的高度把这个声音重新做一遍（大约一分钟），做好的会留着，下次直接能听": "To change the pitch, the computer makes this voice again at the new pitch (about a minute); it is kept, so next time it plays right away",
    "正在按新的“1”的高度做这个声音的示范，大约一分钟，好了会自动换上。": "Making this voice's demo at the new pitch of \"1\". It takes about a minute and will switch over by itself when ready.",
    "这个高度的示范还在做，好了就能听": "The demo at this pitch is still being made; you can listen once it's ready",
    "参数不对": "Invalid request", "示范还没有做好": "The demo isn't ready yet", "这个声音换不了高度": "This voice's pitch can't be changed",
    "算不出这个高度": "Couldn't work out this pitch", "这次结果换高度的次数太多了": "Too many pitch changes for this result",
    "放示范之前，先用“嗒”声数一小节的拍子": "Before the demo, count in one bar with clicks",
    "先数一小节": "Count in one bar",
    "AI 示范（普通 AI 声音）正在生成，大约一两分钟，好了会自动出现在“声音”里。": "The AI demo (AI voices) is being generated; it takes a minute or two and will appear in the voice list automatically. ",
    "AI 示范（克隆我自己的 AI 声音、普通 AI 声音）正在生成，大约一两分钟，好了会自动出现在“声音”里。": "The AI demo (an AI clone of my voice and AI voices) is being generated; it takes a minute or two and will appear in the voice list automatically. ",
    "更多普通 AI 声音还在陆续生成。": "More AI voices are still on the way.",
    "把现在选的这个声音存下来：AI 声音是 MP3，电子人声、钢琴是 WAV": "Save the voice chosen now: AI voices as MP3, electronic voice and piano as WAV",
    "正在下载…": "Downloading…", "正在生成…": "Generating…", "下载示范音频": "Download demo audio",
    "已选第 {b} 小节：这两个大按钮会从第 {b} 小节开始放。": "Bar {b} selected: the two big buttons will play from bar {b}.",
    "（这次的录音没有保留，只能听示范）": "(the recording for this try wasn't kept, so only the demo can be played)",
    "▶ 听我唱这一小节": "▶ Play my singing of this bar", "▶ 听示范这一小节": "▶ Play the demo of this bar",
    "<b>👆 点谱上的任何一个音</b>，可以<b>单独听这一小节</b>的示范；两个大按钮也会从那一小节开始放。":
        "<b>👆 Tap any note in the score</b> to <b>hear just that bar</b> of the demo; the two big buttons will also start from that bar.",
    "<b>👆 点谱上的任何一个音</b>，可以：① 看这个音唱得准不准　② <b>单独听这一小节</b>（我唱的 / 示范）":
        "<b>👆 Tap any note in the score</b> to: ① see how accurately it was sung  ② <b>hear just that bar</b> (my singing / the demo)",
    "({n}拍)": "({n} beats)",
    "这个浏览器不支持": "this browser doesn't support it",
    "唱高了 {x} 个半音": "{x} semitones high", "唱低了 {x} 个半音": "{x} semitones low",
    "（第2遍）": " (2nd time)", "，谱上：": ", score: ",
    "（和前后的音比）": " (relative to the notes around it)",
    "应唱 {a} Hz，实唱 {b} Hz": "Target {a} Hz, sung {b} Hz", "应唱 {a} Hz": "Target {a} Hz",
    "（像唱成了 {x}）": " (sounds like {x})",
    "另外这一段整体唱高了 {x} 个半音（心里的“1”跑了）": "Also, this whole passage was {x} semitones high (the \"1\" in your head drifted)",
    "另外这一段整体唱低了 {x} 个半音（心里的“1”跑了）": "Also, this whole passage was {x} semitones low (the \"1\" in your head drifted)",
    # 调突然变了（10-27，curve.js / scoreview.js / app.curve_view / report_pdf.NOTE_SLIP）
    "比前面几小节高了 {x} 个半音（调突然升了）": "{x} semitones higher than the bars just before (the key suddenly went up)",
    "比前面几小节低了 {x} 个半音（调突然掉了）": "{x} semitones lower than the bars just before (the key suddenly dropped)",
    "比前后几小节高了 {x} 个半音（这一段调突然变了）": "{x} semitones higher than the bars around it (the key suddenly shifted here)",
    "比前后几小节低了 {x} 个半音（这一段调突然变了）": "{x} semitones lower than the bars around it (the key suddenly shifted here)",
    "第{n}小节的 {x} 唱了 {a} Hz，这里唱了 {b} Hz": "The {x} in bar {n} was sung at {a} Hz; here it was {b} Hz",
    "照前面的调该唱约 {g} Hz（虚线框），按全曲的“1”是 {a} Hz": "In the key of the bars before, it should be about {g} Hz (dashed box); by the whole song's \"1\" it is {a} Hz",
    "照前后的调该唱约 {g} Hz（虚线框），按全曲的“1”是 {a} Hz": "In the key of the bars around it, it should be about {g} Hz (dashed box); by the whole song's \"1\" it is {a} Hz",
    "橙色虚线框：调突然变了的地方，照旁边几小节的调该唱到的高度。条是按全曲的“1”画的，这几个音要和虚线框比；旁边写着同一个唱名前后各唱了多少 Hz。":
        "Orange dashed box: where the key suddenly shifted, the pitch the note should have in the key of the neighbouring bars. The bars are drawn from the whole song's \"1\", so compare these notes with the dashed box; the labels show how many Hz the same note was sung at before and after.",
    "橙色框：调突然变了的地方，照旁边几小节的调该唱到的高度。条是按全曲的“1”画的，这几个音要和橙色框比；旁边写着同一个唱名前后各唱了多少 Hz。":
        "Orange box: where the key suddenly shifted, the pitch the note should have in the key of the neighbouring bars. The bars are drawn from the whole song's \"1\", so compare these notes with the orange box; the labels show how many Hz the same note was sung at before and after.",
    # 每小节整体偏高 / 偏低的小柱子（10-27，curve.js / curve_data.draw_images / app.curve_view / report_pdf.NOTE_OFFS）
    "每小节整体偏高（↑）或偏低（↓），和全曲的“1”比": "How high (↑) or low (↓) each bar was overall, against the whole song's \"1\"",
    "整体不偏": "Not off overall",
    "谱": "Score",
    # 音准扣分（10-28，summary.pitch_points）
    "唱稳": "Steady key", "{v} 分": "{v} points", "没有扣分": "No deductions",
    "唱准 {a} 分": "In tune {a} points", "唱准：第 {n} 次 {a} 分 → 这一次 {b} 分": "In tune: try {n} {a} points → this time {b} points",
    "后一次比前一次唱准多了 {n} 分": ("The later try scored {n} point higher for in tune", "The later try scored {n} points higher for in tune"),
    "后一次比前一次唱准少了 {n} 分": ("The later try scored {n} point lower for in tune", "The later try scored {n} points lower for in tune"),
    "两次唱准一样": "Both tries scored the same for in tune",
    "没有扣分，从头到尾调都很稳": "No deductions: steady key from start to finish",
    "没有扣分：同一个音每次都唱得差不多，调也很稳": "No deductions: the same note sung the same each time, and a steady key",
    "越唱越高": "Drifted up", "越唱越低": "Drifted down", "同一个音有时高有时低": "Same note sometimes high, sometimes low",
    "{n} 个小节有音唱偏": ("1 bar with an off note", "{n} bars with off notes"),
    "第 {bars} 小节有音唱偏": ("Off notes in bar {bars}", "Off notes in bars {bars}"),
    "{d} 总是唱高": "{d} always sung high", "{d} 总是唱低": "{d} always sung low",
    "和伴奏不在一个调": "Not in tune with the accompaniment", "调走了": "Drifted off key",
    "−{n} 分": ("−{n} point", "−{n} points"), "长短准": "Right length",
    "第 {a} 小节调突然变了": "Sudden pitch shift at bar {a}", "第 {a}–{b} 小节调突然变了": "Sudden pitch shift in bars {a}–{b}",
    "第 {a} 小节（第{k}遍）调突然变了": "Sudden pitch shift at bar {a} (time {k})",
    "第 {a}–{b} 小节（第{k}遍）调突然变了": "Sudden pitch shift in bars {a}–{b} (time {k})",
    "音准怎么扣的分（每扣 1 分都是一处能练的地方）": "How the pitch points were taken off (each point is one place you can practise)",
    "每个音和前后的音比，距离对不对（音程）": "Each note against the notes around it: is the distance right (the interval)",
    "心里的“1”稳不稳，整段有没有一起跑高、跑低（调）": "Is your “1” steady: did a whole stretch drift up or down together (the key)",
    "每个音唱对了没有（和前后的音比，偏了多少）": "Was each note right (how far off it was against the notes around it)",
    "前后唱得一样不一样（同一个音每次一样吗，心里的“1”变了没有）": "Did you sing the same way throughout (the same note the same each time, your “1” not moving)",
    "同一个音每次唱得一样不一样，心里的“1”有没有跑（调）": "Is the same note sung the same each time, and did your “1” wander (the key)",
    # 11-04：规则缩短（浅蓝框）
    "唱偏的音：每个音和前后的音比（扣掉附近几小节整体的高低），偏到 0.55 个半音以上（谱上标黄，1.10 以上标红），这个小节扣 1 分；不到 0.15 秒的音不算。":
        "Off notes: each note against the notes around it (after taking away how high or low the nearby bars were overall). 0.55 semitones or more off (yellow in the score, red from 1.10) costs that bar 1 point; notes shorter than 0.15 seconds don't count.",
    "唱偏的音（音程不准）：每个音先算它和全曲的“1”比高低多少，再减去附近几小节（这一小节和前后各一小节）整体的高低，就是和前后的音比（一种差分，和“每个小节的整体偏移”表里“比上一小节”那一列一个道理）。剩下还偏半个半音以上的（一般人听得出来），有这样的音的小节，一个小节扣 1 分。":
        "Off notes (wrong interval): for each note we first take how high or low it was against the whole song's “1”, then subtract how high or low the bars around it were overall (this bar and one on each side), so it is compared with the notes around it (a kind of difference, like the “vs. previous bar” column in the bar table). If it is still more than half a semitone off (most people can hear this), the bar loses 1 point.",
    "唱偏的音：每个音先算它和全曲的“1”比高低多少，再减去附近几小节（这一小节和前后各一小节）整体的高低，就是和前后的音比（一种差分，和“每个小节的整体偏移”表里“比上一小节”那一列一个道理）。剩下还偏半个半音以上的（一般人听得出来），有这样的音的小节，一个小节扣 1 分。":
        "Off notes: for each note we first take how high or low it was against the whole song's “1”, then subtract how high or low the bars around it were overall (this bar and one on each side), so it is compared with the notes around it (a kind of difference, like the “vs. previous bar” column in the bar table). If it is still more than half a semitone off (most people can hear this), the bar loses 1 point.",
    "{note}：应唱 {a} Hz，实唱 {b} Hz，和全曲的“1”比 {dev}；附近几小节整体 {loc}；{dev} − ({loc}) = {x}":
        "{note}: target {a} Hz, sung {b} Hz, {dev} against the whole song's “1”; the bars around it {loc} overall; {dev} − ({loc}) = {x}",
    "唱偏的音：扣掉附近的调以后偏了半个半音以上（一般人听得出来）。有这样的音的小节，一个小节扣 1 分。":
        "Off notes: more than half a semitone off after allowing for the key around them (most people can hear this). 1 point per bar that has such a note.",
    "把那个音和它前面的音单独慢唱几遍，用钢琴对照。": "Sing that note and the one before it slowly a few times, checking against a piano.",
    "某个唱名总是唱高或唱低：同一个唱名至少 5 个音，平均偏 0.25 个半音以上，每 0.25 个半音扣 1 分。":
        "A scale degree always sung high or low: at least 5 notes of the same degree, off by 0.25 semitones or more on average; 1 point per 0.25 semitones.",
    "用钢琴弹“1”和这个音，对照着唱，记住它的位置。": "Play “1” and this note on a piano and sing along, to learn where it sits.",
    "和伴奏不在一个调：整首和录音里的钢琴差 0.30 个半音以上，每 0.25 个半音扣 1 分。":
        "Not in tune with the accompaniment: the whole song is 0.30 semitones or more away from the piano in the recording; 1 point per 0.25 semitones.",
    "开口前先跟着前奏哼出“1”，唱的时候多听钢琴。": "Before you start, hum “1” along with the introduction, and keep listening to the piano while you sing.",
    "调突然变了：每一处按变了多少扣，每 0.25 个半音扣 1 分。": "Sudden pitch shift: each one costs 1 point per 0.25 semitones of the shift.",
    "在那一小节前停一下，轻轻唱“3 2 1”重新找准“1”再接着唱。": "Pause before that bar, sing “3 2 1” softly to find “1” again, then carry on.",
    "调走了：各小节的调最高到最低差了 1 个半音以上，超出的部分每 0.25 个半音扣 1 分。":
        "Drifted off key: the key of the bars moved more than 1 semitone from highest to lowest; 1 point per 0.25 semitones beyond that.",
    "在反复开头、长音之后、换段落的地方停一下，轻轻唱“3 2 1”重新找准“1”。":
        "At the start of a repeat, after long notes and at new sections, pause and sing “3 2 1” softly to find “1” again.",
    # 唱稳按文献（11-04，summary.pitch_points 的"跑调""散开"）
    "越唱越高或越唱越低：最后三分之一和开头三分之一比，调差了多少（一直往一个方向走才算）；0.30 个半音以内不扣，每多 0.05 扣 1 分。":
        "Drifting up or down: how far the key of the last third moved from the first third (only if it kept moving one way); up to 0.30 semitones is free, then 1 point per 0.05.",
    "唱的时候常回想开头的“1”；在反复开头、长音之后停一下，轻轻唱“3 2 1”对一下。":
        "Keep the opening “1” in mind as you sing; at the start of a repeat and after long notes, pause and sing “3 2 1” softly to check.",
    "同一个音有时高有时低：同一个谱上的音（至少 5 个）每次唱得差多少（标准差；总是偏高、偏低算在唱准里）；0.22 个半音以内不扣，每多 0.01 扣 1 分。和“唱偏的音”不同：那里看一个音偏没偏，这里看同一个音几次之间差多少；偏得多的音两边都算。":
        "Same note sometimes high, sometimes low: how much the same written note (at least 5 of it) varies from time to time (the standard deviation; always high or low counts under In tune); up to 0.22 semitones is free, then 1 point per 0.01. Unlike off notes, which ask whether one note was off, this asks how much the same note differs from time to time; a note that is far off counts in both.",
    # 扣分明细下面的算式（11-04 你说唱稳每扣 1 分都要说明白，summary.why_lines）
    "（黄）": " (yellow)", "（红）": " (red)", "（按 1 算）": " (counted as 1)", "{a}到{b}": "{a} to {b}",
    "开头三分之一（{a}）的调 {h}，最后三分之一（{b}）的调 {t}（就是曲线下面每小节的小柱子，取中间的数）":
        "Key of the first third ({a}) {h}, of the last third ({b}) {t} (these are the small bars under the curve, taking the middle value)",
    "差 {d}，比 {ok} 多 {x}，每多 0.05 扣 1 分：扣 {p} 分": "Difference {d}, {x} above {ok}, at 1 point per 0.05: {p} off",
    "各小节的调一直在往高走，不是来回晃（直线拟合 p = {pv}，小于 0.05 才算）":
        "The key of the bars kept moving up, not just wavering (straight-line fit p = {pv}; it only counts below 0.05)",
    "各小节的调一直在往低走，不是来回晃（直线拟合 p = {pv}，小于 0.05 才算）":
        "The key of the bars kept moving down, not just wavering (straight-line fit p = {pv}; it only counts below 0.05)",
    "{x} 个半音，每 0.25 个半音扣 1 分：扣 {p} 分": "{x} semitones, at 1 point per 0.25 semitones: {p} off",
    # 谱上的 ↑↓（11-04，summary.spread_marks、jianpu.js、scoreview.js）
    # 散开拆成一处一处（11-04 你说把 −5 拆成五个 −1，问 0.29 怎么算的，summary.spread_head / spread_part_lines / spread_marks）
    "每个音你平常唱多少、散开多少：{list}": "How you usually sing each note, and its spread: {list}",
    "{note}（{n} 次）平常 {m}、散开 {s}": "{note} ({n} times) usually {m}, spread {s}",
    "合起来的散开 = √(每个音每次离平常的差，平方后全部加起来 ÷ 每个音的“次数 − 1”加起来) = √({ss} ÷ {df}) = {s}（次数多的音分量大）":
        "Overall spread = √(every gap from your usual, squared and added up over all notes ÷ the sum of each note's “times − 1”) = √({ss} ÷ {df}) = {s} (notes sung more often count more)",
    "{s} 比 {ok} 多 {d}，每多 0.01 扣 1 分：一共扣 {p} 分。下面每一条是一处这次唱得和平常不一样的地方，把它唱到和平常一样，就少扣那几分":
        "{s} is {d} above {ok}, at 1 point per 0.01: {p} off in all. Each line below is one place where you sang a note differently from usual; sing it the usual way and those points come back",
    "你平常唱 {note} 是 {m}（{n} 次的平均），{where}唱的是 {x}": "You usually sing {note} at {m} (average of {n} times); in {where} you sang {x}",
    "把这里唱到和平常一样：散开 {a} → {b}，少扣 {p} 分": "Sing this the usual way: spread {a} → {b}, {p} fewer off",
    "这一次比你平常唱这个音高（↑）或低（↓）：唱稳扣分的地方": "This time higher (↑) or lower (↓) than you usually sing this note: where Steady key lost points",
    "；唱稳扣分：比你平常唱这个音高了 {x} 个半音": "; Steady key points: {x} semitones higher than you usually sing this note",
    "；唱稳扣分：比你平常唱这个音低了 {x} 个半音": "; Steady key points: {x} semitones lower than you usually sing this note",
    "用钢琴弹“1”和这个音，多唱几遍，每次都唱到同一个位置。":
        "Play “1” and this note on a piano and sing it several times, landing in the same place every time.",
    # 调突然变了的括线（10-28，summary.slip_spans、curve.js、jianpu.js、report_pdf）；点条的说明里的半音数
    "橙色括线：调突然变了的地方，括线上写着怎么变的。": "Orange bracket: where the key suddenly shifted; the bracket says how.",
    "橙色虚线框：照旁边几小节的调该唱到的高度。条是按全曲的“1”画的，这几个音要和虚线框比。":
        "Orange dashed box: the pitch these notes should have had in the key of the bars around them. The bars are drawn from the whole song's “1”, so compare these notes with the dashed box.",
    "橙色框：调突然变了的地方，照旁边几小节的调该唱到的高度。条是按全曲的“1”画的，这几个音要和橙色框比。":
        "Orange box: where the key suddenly shifted, the pitch these notes should have had in the key of the bars around them. The bars are drawn from the whole song's “1”, so compare these notes with the orange box.",
    "第 {a} 小节：": "Bar {a}: ", "第 {a}–{b} 小节：": "Bars {a}–{b}: ",
    "（不高不低）": " (spot on)", "（高 {x} 个半音）": " ({x} semitones high)", "（低 {x} 个半音）": " ({x} semitones low)",
    "这一小节整体偏高 {x} 个半音（下面的小柱子）": "This bar was {x} semitones high overall (the small bars below)",
    "这一小节整体偏低 {x} 个半音（下面的小柱子）": "This bar was {x} semitones low overall (the small bars below)",
    "测量可疑、没有算的小节（整个小节和前后都差了一个全音以上，多半是测错了）：":
        "Bars not counted because the measurement looks wrong (the whole bar is more than a whole tone away from the bars on both sides): ",
    "{hz} Hz，比第{n}小节的 {x} 低 {d}": "{hz} Hz, {d} lower than the {x} in bar {n}",
    "{hz} Hz，比第{n}小节的 {x} 高 {d}": "{hz} Hz, {d} higher than the {x} in bar {n}",
    '<b>这份谱子可能选错了。</b>这段录音里唱了约 {total} 秒，可只有一小段对上了{song}的谱子，还有约 {left} 秒唱的不在这份谱子里——多半唱的是另一个版本（段落、反复不一样），或者别的歌。下面的结果只算对上的那一小段，仅供参考。':
        "<b>This may be the wrong score.</b> About {total} seconds of singing in this recording, but only a short stretch matched the score of {song}; "
        "about {left} seconds of the singing isn't in this score. Most likely another version was sung (different sections or repeats), or a different song. "
        "The results below only cover the short stretch that matched; for reference only.",
    "同一段录音按{song}分析的结果：": "The same recording analysed with {song}: ",
    "{when} 那一次": "the one at {when}",
    "、": ", ",
    '唱的是别的版本或别的歌的话，请 <a href="/">回首页</a> 选对谱子再传。': 'If you sang another version or a different song, please go <a href="/">back to the home page</a>, choose the right score and upload again.',
    "这次没唱": "not sung this time",
    '灰色并标着"这次没唱"的小节，这次录音里没有唱，没有分析。': 'Grey bars marked "not sung this time" were not sung in this recording and were not analysed.',
    "前面几小节的调唱偏了，到这里一下子回来了": "The bars before had drifted off key; here it suddenly came back",
    "；前面几小节的调唱偏了，到这里一下子回来了": "; the bars before had drifted off key, and here it suddenly came back",
    "橙色的 Hz：调突然变了的地方，同一个唱名前后各唱了多少 Hz。": "Orange Hz labels: where the key suddenly shifted, how many Hz the same note was sung at before and after.",
    "右边是频率（Hz），按真实高度标：越往上越密。": "On the right is frequency (Hz), placed at its true height, so the marks get closer together higher up.",
    "整体偏高 {x} 个半音": "{x} semitones high overall", "整体偏低 {x} 个半音": "{x} semitones low overall",
    "这一小节每个音实际唱的偏差取中间那个，和全曲的“1”比": "The middle value of how far each note in this bar was off, against the whole song's \"1\"",
    "曲线下面一排灰色小柱子：每小节整体唱高（往上）还是唱低（往下）了多少个半音，和全曲的“1”比。一整段都往上，就是那一段整体唱高了；柱子一下子从上面掉到下面，就是调突然掉了。":
        "The row of small grey bars under the curve: how many semitones each bar was sung high (up) or low (down) overall, against the whole song's \"1\". A whole stretch pointing up means that section was sung high; a sudden drop from up to down means the key suddenly dropped.",
    "曲线下面一排小柱子：每小节整体唱高（橙色，往上）还是唱低（蓝色，往下）了多少个半音，和全曲的“1”比；不到 0.30 个半音的颜色很淡。一整段都往上，就是那一段整体唱高了；柱子一下子从上面掉到下面，就是调突然掉了。":
        "The row of small bars under the curve: how many semitones each bar was sung high (orange, up) or low (blue, down) overall, against the whole song's \"1\"; under 0.30 semitones they are pale. A whole stretch pointing up means that section was sung high; a sudden drop from up to down means the key suddenly dropped.",
    "曲线下面一排小柱子：每小节整体唱高（橙色，往上）还是唱低（蓝色，往下）了多少个半音，和全曲的“1”比；不到 0.30 个半音的颜色很淡。":
        "The row of small bars under the curve: how many semitones each bar was sung high (orange, up) or low (blue, down) overall, against the whole song's \"1\"; under 0.30 semitones they are pale.",
    "← 左右拖动看整首 →": "← Drag sideways to see the whole song →",
    "曲线下面一排灰色小柱子：每小节整体唱高（往上）还是唱低（往下）了多少个半音，和全曲的“1”比。":
        "The row of small grey bars under the curve: how many semitones each bar was sung high (up) or low (down) overall, against the whole song's \"1\".",
    # 编辑器
    "第 {b} 小节": "Bar {b}", " 第 {n} 个音": ", note {n}", "（整小节）": " (whole bar)",
    "这一小节只剩这一个音了。要删的话，请删掉整个小节。": "This bar has only this note left. To remove it, delete the whole bar.",
    "谱子至少要有一个小节。": "The score needs at least one bar.",
    "确定删掉第 {b} 小节吗？": "Delete bar {b}?",
    "二房至少要留下小节开头的一个音": "The second ending must leave at least one note at the start of the bar",
    "有 {n} 个小节拍数不对（小节号是红色的）。确定就这样保存吗？": "{n} bars have the wrong number of beats (their numbers are red). Save anyway?",
    "正在保存……": "Saving…",
    "保存没有成功，请再试一次。": "Saving didn't work. Please try again.",
    "网络出了问题，没有保存成功，请再试一次。": "A network problem stopped it from saving. Please try again.",
    "曲名": "Title", "调号": "Key", "拍号": "Time signature",
    "女声": "Female voice", "男声（低一组）": "Male voice (an octave lower)",
    "按改好的谱子弹，从第 {b} 小节开始；听一听和原谱对不对。": "Plays the corrected score from bar {b}; listen to check it against the original.",
    "按改好的谱子弹，从头开始；听一听和原谱对不对。": "Plays the corrected score from the start; listen to check it against the original.",
    "拍数不对的小节（小节号是红色的）：": "Bars with the wrong number of beats (numbers in red): ",
    "第 {b} 小节 {n} 拍": "bar {b}: {n} beats",
    "音高": "Pitch", "高低音": "Octave", "低一组 ↓": "Octave down ↓", "中音": "Middle", "高音": "High", "低音": "Low", "高一组 ↑": "Octave up ↑",
    "♯ 升": "♯ Sharp", "♭ 降": "♭ Flat", "还原": "Natural", "时值": "Length", "音": "Note",
    "十六分": "16th", "八分": "8th", "附点八分": "Dotted 8th", "四分": "Quarter", "附点四分": "Dotted quarter", "二分": "Half",
    "在前面加一个音": "Add a note before", "在后面加一个音": "Add a note after", "删掉这个音": "Delete this note",
    "在后面加一小节": "Add a bar after", "删掉这一小节": "Delete this bar",
    "反复开始 ‖:": "Repeat start ‖:", "反复结束 :‖": "Repeat end :‖",
    "前奏、间奏、尾奏：谱上有但不唱，分析和示范都跳过": "Introduction, interlude or ending: in the score but not sung; skipped by the analysis and the demo",
    "不唱（前奏 / 间奏）": "Not sung (intro / interlude)",
    "分节歌的二房：从选中的这个音起到小节末尾，只在最后一遍唱（第一遍唱到前一个音就回头）": "Second ending of a strophic song: from the selected note to the end of the bar is sung only the last time (the first time goes back after the note before it)",
    "从这个音起只在最后一遍唱": "From this note on, last time only",
    "点谱子上的一个音（或小节号）开始修改。电脑上可以用键盘：0–7 改音高，← → 换音，↑ ↓ 高低音，Delete 删除，Ctrl+Z 撤销。":
        "Tap a note (or a bar number) in the score to start editing. On a computer you can use the keyboard: 0–7 set the pitch, ← → move between notes, ↑ ↓ change the octave, Delete removes, Ctrl+Z undoes.",
    "↶ 撤销": "↶ Undo", "取消": "Cancel", "保存并重新分析": "Save and analyse again", "只保存谱子": "Save the score only", "保存": "Save",
    "保存后，AI 示范会按改好的谱子（连歌词）重做；谱子也会存进谱库。": "After saving, the AI demos are remade from the corrected score (lyrics included); the score is also saved to the library.",
    "这次的录音已经删除（以前的结果分析完就删录音），所以保存后不会重新分析；改好的谱子（连歌词）会存进谱库。": "The recording for this try has been deleted (older results removed recordings after analysis), so saving won't analyse it again; the corrected score (lyrics included) is saved to the library.",
    "这次的录音已经删除（以前的结果分析完就删录音），改好的谱子会存进谱库，但不能重新分析。": "The recording for this try has been deleted (older results removed recordings after analysis). The corrected score will be saved to the library, but it can't be analysed again.",
    # 首页的小段脚本
    "这张图片是空的，没有选上。": "This picture is empty and wasn't selected.",
    "谱子小图": "Score preview",
    "这张图片读不出来，没有选上。": "This picture can't be read and wasn't selected.",
    "✓ {name}（{size}）": "✓ {name} ({size})",
    "<b>还没有选录音。</b>请先点上面的框，选好录音文件（框会变绿、显示文件名），再点按钮。在微信里选不到录音的话，点右上角 … 选“在浏览器打开”再传。":
        "<b>No recording chosen yet.</b> Tap the box above and choose a recording (the box turns green and shows the file name), then tap the button. If you can't choose a recording in WeChat, tap … at the top right, choose \"Open in browser\" and upload from there.",
    "还没有选到谱子图片。": "No score picture chosen yet.",
    "正在上传，请稍候…": "Uploading, please wait…",
    # 首页第 1 步"要做什么"、分离伴奏和人声（11-01）：上传、结果页、我的历史、管理员页
    "要做什么": "What to do",
    "分析我唱的": "Analyse my singing", "上传谱子和自己唱的录音，看唱得准不准": "Upload a score and your own recording to see how well you sing",
    "上传谱子（可以再加原唱录音），电脑按谱子唱给你听；有原声的，听原声时谱子跟着走，都可以下载":
        "Upload a score (and, if you like, an original recording); the computer sings it for you, and with a recording the score follows along as it plays. You can download everything",
    "分离伴奏和人声": "Split accompaniment and vocals", "只上传一首歌，把伴奏和人声分开，可以下载": "Upload only a song; it's split into accompaniment and vocals for download",
    "在下面上传谱子（或从谱库选一首），点“生成 AI 示范”，电脑按谱子唱给你听（普通 AI 声音、电子人声、钢琴），都可以下载。"
    "有原唱录音的话也可以一起传（开头有报幕、有伴奏、唱了几遍都可以）：示范页上能听原声，谱子上的竖线跟着走，原声也可以下载。不打分。":
        "Upload a score below (or choose one from the library) and tap \"Make the AI demo\". The computer sings it for you (standard AI voices, synth voice, piano), and you can download them all. "
        "If you have an original recording, you can upload it too (an announcement at the start, accompaniment, or several verses are all fine): "
        "the demo page plays the original with the line on the score following along, and you can download it. Nothing is scored.",
    # 示范带原声（11-09）
    "上传原唱录音（可选）": "Upload the original recording (optional)",
    "歌唱示范": "Singing demos", "先从示范库里找；库里没有就上传谱子（可以再加原唱录音），做成示范放进库里":
        "Look in the demo library first; if the song isn't there, upload its score (and an original recording if you have one) to make a demo for the library",
    "示范库里的歌，选了就能听：原声（谱子上的竖线跟着走）和 AI 示范，都可以下载，也能下载歌谱。"
    "库里没有的，在下面上传这首歌的谱子（可以再加原唱录音：开头有报幕、有伴奏、唱了几遍都可以），做好就放进示范库。不打分。":
        "Pick a song from the demo library to hear the original (the line on the score follows along) and the AI demo; you can download both, and the score too. "
        "If the song isn't there, upload its score below (and an original recording if you have one: an announcement at the start, accompaniment, or several verses are all fine); once it's ready it joins the demo library. Nothing is scored.",
    "从示范库里选": "Choose from the demo library", "库里没有？上传这首歌的谱子": "Not in the library? Upload the song's score",
    "上传，做成示范": "Upload and make the demo",
    "示范库里有 {n} 首，选了就打开。库里没有的歌，在下面上传。": "The demo library has {n} songs; choose one to open it. For a song that isn't there, upload it below.",
    "示范库里还没有歌，在下面上传第一首。": "The demo library is empty so far; upload the first song below.",
    "原唱的录音（mp3、m4a、wav 等，不超过 {mb} MB），不传就只有 AI 示范": "The original recording (mp3, m4a, wav, etc., up to {mb} MB); without it you get only the AI demo",
    "听已有的示范": "Listen to an existing demo", "{t}（有原声）": "{t} (with original)",
    "示范（谱子和原声）": "Demo (score and original)", "示范：{t}": "Demo: {t}", "谱子、原声和示范": "Score, original and demo",
    "下载原声": "Download the original",
    "原声录音": "Original recording", "还没有原声录音": "No original recording yet", "原声速度": "original speed", "原声的“1”": "the original's “1”",
    "原声的“1”（{hz} Hz，约 {note}）": "the original's “1” ({hz} Hz, about {note})",
    "“听原声”放的是上传的原唱录音（原样，有伴奏的连伴奏一起）。": "“Play original” plays the uploaded original recording as it is (with its accompaniment, if any). ", "下载歌谱": "Download the score", "_谱子": "_score", "原声没能和谱子对上：放原声时竖线不跟着走。": "The original couldn't be matched to the score, so the line won't follow it.",
    '上传了谱子和原声：点<b>“▶ 听原声”</b>听原唱，谱子上的竖线跟着走；选好声音点<b>“▶ 听示范”</b>听电脑按谱子唱的。'
    '原声和示范都可以下载。<br>以后在首页“歌唱示范”的示范库里、<a href="/me">"我的历史"</a>最下面都能找到，也可以收藏本页链接。':
        'You uploaded a score and an original recording: tap <b>“▶ Play original”</b> to hear it while the line on the score follows; choose a voice and tap <b>“▶ Play demo”</b> to hear the computer sing the score. '
        'You can download both.<br>You can find this later in the demo library under "Singing demos" on the home page or at the bottom of <a href="/me">"My history"</a>, or bookmark this page.',
    "正在播放：原声": "Playing: original", "正在播放：原声第 {b} 小节": "Playing: original, bar {b}", "▶ 听原声": "▶ Play original",
    "在下面上传一首歌（mp3、m4a、wav 等，{m} 分钟以内），点“开始分离”，网站把<b>伴奏</b>（去掉人声）和<b>人声</b>（去掉伴奏）分开，"
    "两个都可以听、可以下载。不用谱子，也不分析唱得准不准。":
        "Upload a song below (mp3, m4a, wav, etc., up to {m} minutes) and tap \"Start splitting\". The site splits it into the <b>accompaniment</b> (vocals removed) "
        "and the <b>vocals</b> (accompaniment removed); you can play and download both. No score is needed, and the singing is not analysed.",
    "<b>还没有选录音。</b>请先点上面的框选好自己唱的录音（框会变绿、显示文件名），再点“开始分析”。在微信里选不到录音的话，点右上角 … 选“在浏览器打开”再传。只想听电脑按谱子唱，请在第 1 步选“AI 示范”。":
        "<b>No recording chosen yet.</b> Tap the box above and choose your own recording (the box turns green and shows the file name), then tap \"Start analysis\". "
        "If you can't choose a recording in WeChat, tap … at the top right, choose \"Open in browser\" and upload from there. To just hear the computer sing the score, choose \"AI demo\" in step 1.",
    "还没有收到录音。要分析唱得准不准，请上传自己唱的录音；只想听电脑按谱子唱，请在第 1 步选“AI 示范”。":
        "No recording was received. To analyse your singing, please upload your own recording; to just hear the computer sing the score, choose \"AI demo\" in step 1.",
    "上传要分离的歌": "Upload the song to split",
    "mp3、m4a、wav 等 · 不超过 {mb} MB · {m} 分钟以内": "mp3, m4a, wav, etc. · up to {mb} MB · up to {m} minutes",
    "<b>还没有选要分离的歌。</b>请先点上面的框选好音频文件（框会变绿、显示文件名），再点“开始分离”。":
        "<b>No song chosen yet.</b> Tap the box above and choose an audio file (the box turns green and shows the file name), then tap \"Start splitting\".",
    "分离伴奏和人声的功能暂时没有开放": "Splitting accompaniment and vocals isn't available right now",
    "请先选择要分离的歌（音频文件）": "Please choose the song (audio file) to split first",
    "音频文件是空的，或者超过了 {mb} MB": "The audio file is empty or larger than {mb} MB",
    "这个文件里没有找到声音，请确认上传的是音频文件": "No sound was found in this file. Please make sure it's an audio file",
    "这段音频有 {m} 分钟，超过了 {n} 分钟。请剪短一些再传": "This audio is {m} minutes long, more than {n} minutes. Please trim it and upload again",
    "_伴奏": "_accompaniment", "_人声": "_vocals",
    "把伴奏和人声分开一般要半分钟到几分钟，完成后自动显示结果。": "Splitting accompaniment and vocals usually takes half a minute to a few minutes; the result appears automatically.",
    "这段音频 {m} 分 {s} 秒，把伴奏和人声分开{how}（前面有人在分的话要多等一会儿），完成后自动显示结果。":
        "This audio is {m}:{s} long. Splitting it takes {how} (a little longer if others are ahead in the queue); the result appears automatically.",
    "正在把伴奏和人声分开（{used}）": "Splitting accompaniment and vocals ({used})",
    "排队中，前面还有 {n} 段": ("In the queue, 1 ahead", "In the queue, {n} ahead"),
    "马上开始": "Starting now", "排队中": "In the queue",
    "伴奏和人声：{t}": "Accompaniment and vocals: {t}",
    "没能把伴奏和人声分开": "Couldn't split accompaniment and vocals",
    "可能是文件读不出来，或者服务器一时太忙。可以过几分钟再传一次。": "The file may be unreadable, or the server was too busy. Please try again in a few minutes.",
    "还要分离别的歌，或者分析自己唱的？": "Split another song, or analyse your own singing?",
    "首页选了“分离伴奏和人声”：下面是网站分开的<b>伴奏</b>和<b>人声</b>，都可以听、可以下载。想知道自己唱得准不准，回首页把谱子和<b>自己唱的录音</b>一起上传。":
        "You chose \"Split accompaniment and vocals\" on the home page: below are the <b>accompaniment</b> and the <b>vocals</b> the site separated; you can play and "
        "download both. To find out whether you sing in tune, go back to the home page and upload a score together with <b>your own recording</b>.",
    "<br>以后在<a href=\"/me\">“我的历史”</a>最下面的“伴奏分离”里能找到，也可以收藏本页链接。":
        "<br>You can find it later under \"Accompaniment separation\" at the bottom of <a href=\"/me\">My history</a>, or bookmark this page.",
    "伴奏那一路几乎没有声音（比人声轻 {n} dB）：这段音频可能本来就是清唱，没有伴奏。":
        "The accompaniment track is almost silent ({n} dB quieter than the vocals): this audio may be unaccompanied singing.",
    "人声那一路几乎没有声音（比伴奏轻 {n} dB）：这段音频可能是纯音乐，没有人唱。":
        "The vocal track is almost silent ({n} dB quieter than the accompaniment): this audio may be instrumental only.",
    "伴奏": "Accompaniment", "人声": "Vocals",
    "去掉了人声，只留下乐器，可以跟着唱。": "Vocals removed, only the instruments are left. You can sing along.",
    "去掉了伴奏，只留下歌声，可以单独听旋律。": "Accompaniment removed, only the singing is left. Good for hearing the melody on its own.",
    "下载伴奏": "Download accompaniment", "下载人声": "Download vocals",
    "伴奏，MP3，{k} kbps": "accompaniment, MP3, {k} kbps", "人声，MP3，{k} kbps": "vocals, MP3, {k} kbps",
    "原声": "Original",
    "只上传了谱子，没有录音": "score only, no recording", "只上传了音频，不是练习": "audio only, not practice",
    "删除勾选的伴奏分离": "Delete the ticked splits", "已勾选 {n} 个结果：": "{n} ticked: ",
    # 合唱谱：首页一首歌一个选项、选声部、电脑听录音判断声部（11-03）
    "{t}（{n} 个声部）": "{t} ({n} parts)", "你唱哪个声部？": "Which part do you sing?",
    "分析 {n}": "analysis {n}", "示范 {n}": "demo {n}", "分离 {n}": "split {n}", "（{parts}）": " ({parts})",   # 管理员页每个人上传了几次（11-03）
    "其他声部一起放": "Play other parts too", "这个示范对不齐": "Can't sync with this demo",   # 多声部示范（11-03 第三步，浏览器用）
    "不确定，让电脑听我的录音判断": "Not sure: let the computer listen to my recording",
    "先按第一个声部分析；听出来唱的是别的声部，会自动换过来": "It starts with the first part; if it hears you singing another part, it switches automatically",
    "上面一行，一般是主旋律": "top line, usually the melody", "下面一行，一般是和声": "lower line, usually the harmony", "最下面一行": "bottom line",
    "现在正在分析，请分析完再换": "The analysis is running; switch after it finishes", "这首歌没有这个声部": "This song has no such part",
    "电脑听你的录音，更像是在唱<b>{p}</b>（和{p}的旋律对得比{q}好）。如果唱的是{p}，可以换过来重新分析：":
        "Listening to your recording, it sounds more like <b>{p}</b> (it matches the melody of {p} better than {q}). If you sang {p}, switch and analyse again: ",
    "换成{p}重新分析": "Switch to {p} and analyse again",
    "这次按<b>{p}</b>分析（原来是{q}；电脑听录音、或者你点了换声部）。": "Analysed as <b>{p}</b> (originally {q}; switched after the computer listened, or by you).",
    "上传的原始音频，没有处理过，可以和下面分开的两路对照着听。": "The audio as uploaded, unprocessed. Compare it with the two separated tracks below.",
    "下载原声": "Download original", "原声（上传的原文件）": "the original (the uploaded file)",
    "分离是电脑做的：人声很轻的地方可能留在伴奏里，合唱、和声都算人声。请用于教会的练习和敬拜。":
        "The split is done by computer: very quiet singing may stay in the accompaniment, and choirs and harmonies all count as vocals. Please use it for church practice and worship.",
    "微信里不能下载文件：点右上角 … 选“在浏览器打开”，再点下载。": "Files can't be downloaded in WeChat: tap … at the top right, choose \"Open in browser\", then download.",
    "；另有 {n} 次伴奏分离": ("; plus 1 accompaniment split", "; plus {n} accompaniment splits"),
    "还没有上传过练习录音；伴奏分离（和 AI 示范）在下面。": "No practice recordings uploaded yet; accompaniment splits (and AI demos) are below.",
    "分好了": "Ready", "正在分离": "Splitting",
    "首页选了“分离伴奏和人声”的：伴奏和人声都可以听、可以下载。不是练习，不算进上面的记录。":
        "Songs split with \"Split accompaniment and vocals\" on the home page: play or download the accompaniment and vocals. These aren't practice, so they're not counted above.",
    "文件": "File",
}

# 名词解释（summary.GLOSSARY）、PDF 里音高曲线的说明（report_pdf.NOTE / NOTE_NEW）：整段对照
EN['<p><b>半音</b>：钢琴上相邻的两个键（包括黑键）差一个半音。偏差到 0.55 个半音以上算"偏了"（谱上标黄，1.10 以上标红）；一般人能听出 0.30–0.50 个半音的偏差。正文里的"高了一点"大约是一个键以内，"高了不少"是一个键以上。</p>'
   '<p><b>Hz（赫兹）</b>：声音每秒振动多少次，越高的音数字越大。唱的"1"是多少 Hz，就是你这次"1"起得多高。</p>'
   '<p><b>唱准和唱稳</b>：<b>唱准</b>看每个音唱对了没有——和前后的音比偏了多少，谱子上的黄色、红色就是它；<b>唱稳</b>看前后唱得一样不一样——同一个音每次唱得一样吗（谱上紫色的 ↑↓ 是扣分的那个音唱得最高、最低的两次），心里的“1”有没有慢慢跑或突然变（曲线下面每小节的小柱子、谱上的橙色括线）。</p>'
   '<p><b>长音唱满</b>：声音保持到谱上规定的长度。"只唱了7成"就是只保持了七成时间就停了。</p>'
   '<p><b>电脑做不到的</b>：太轻、太短的低音可能测不到；不评价音色、气息和感情；反复出现的问题才可靠，个别一个音可能是测量误差。</p>'] = (
    '<p><b>Semitone</b>: the distance between two neighbouring keys on a piano (including black keys). A note counts as "off" from 0.55 semitones (yellow in the score; red from 1.10); most people can hear a difference of 0.30–0.50. '
    'In the feedback, "a little high" means within about one key, and "quite a bit high" means more than one key.</p>'
    '<p><b>Hz (hertz)</b>: how many times per second a sound vibrates; higher notes have bigger numbers. The Hz of the "1" you sang is how high you pitched your "1" this time.</p>'
    '<p><b>In tune and steady key</b>: <b>in tune</b> asks whether each note was right — how far it was off against the notes around it; the yellow and red in the score show this. <b>Steady key</b> asks whether you sang the same way throughout — whether the same note came out the same each time (the purple ↑↓ in the score mark the highest and lowest times of the note that lost points), and whether your "1" slowly drifted or suddenly shifted (the small bars under the curve, the orange brackets in the score).</p>'
    '<p><b>Holding long notes</b>: keeping the sound going for the full written length. "Held only 70%" means the sound stopped after seven tenths of the time.</p>'
    '<p><b>What the computer can\'t do</b>: very soft or very short low notes may not be detected; it doesn\'t judge tone, breathing or expression; problems that repeat are reliable, while a single odd note may be measurement error.</p>')
EN['黑线：你唱的音高；灰色竖线：每小节开头；左边：简谱唱名。圆头条是谱子上该唱的音（按你唱的“1”的高度来画），'
   '颜色表示唱得准不准，和谱子上同一个标准：浅绿 唱准了，黄 偏了一点，红 偏得多，空心 没测到。'
   '黑线压在条上就是唱准了；一整段黑线都在条的上方（或下方），是那一段整体唱高（或唱低）了。'
   '3 和 4、7 和高1 之间是半音，其余相邻两个唱名之间是全音（每条浅色细线是一个半音）。'] = (
    'Black line: the pitch you sang; grey vertical lines: start of each bar; left: jianpu note names. The rounded bars are the notes in the score (drawn from the pitch of the "1" you sang); '
    'their colour shows accuracy, with the same standard as the score: light green in tune, yellow a little off, red far off, hollow not detected. '
    'The black line on a bar means in tune; a whole stretch above (or below) the bars means that section was sung high (or low) overall. '
    '3–4 and 7–high 1 are semitones; all other neighbouring notes are whole tones (each faint line is one semitone).')
EN['黑点：你唱的音高；红线：谱子上该唱的音高（按你唱的“1”的高度来画）；绿线：每小节开头；左边：简谱唱名。'
   '黑点压在红线上就是唱准了；一整段黑点都在红线上方（或下方），是那一段整体唱高（或唱低）了；只有个别地方离开红线，是那个音唱偏了。'] = (
    'Black dots: the pitch you sang; red lines: the pitch in the score (drawn from the pitch of the "1" you sang); green lines: start of each bar; left: jianpu note names. '
    'Dots on the red line mean in tune; a whole stretch of dots above (or below) the line means that section was sung high (or low) overall; a few dots off the line mean those notes were off.')

# "更多专业测量分析"里各节的标题（report_en.TITLES）
from report_en import TITLES as _TITLES      # noqa: E402
EN.update(_TITLES)
EN.update({"有没有跑调": "Did it drift off key?"})


# ---------------- 程序拼出来的句子（i18n.tr 用；正则整句匹配 → 英文）
def _sec(s):
    from report_en import section_name
    return section_name(s)


def _how(hl, amt):
    return ("a little " if amt == "一点" else "quite a bit ") + ("high" if hl == "高" else "low")


PATTERNS = [(re.compile(rx), f) for rx, f in [
    (r"(\d+) 个音里有 (\d+) 个唱准了", lambda m: f"{m[2]} of {m[1]} notes in tune"),
    (r"(\d+) 个音里有 (\d+) 个长短准", lambda m: f"{m[2]} of {m[1]} notes the right length"),
    (r"没有跑调，从头到尾调都很稳", lambda m: "No drifting: steady from start to finish"),
    (r"调突然变过：(.+)", lambda m: "Sudden pitch shift: " + _slips(m[1])),        # 10-27 analyze_singing.key_slips
    (r"(第 \d+[^；]*?一下子(?:比前(?:面|后|两小节)[高低]|[掉升])了约 [\d.]+ 个半音.*)", lambda m: _slips(m[1])),
    (r"有一段唱偏了：(.+?)整体唱(高|低)了(一点|不少)", lambda m: f"One section drifted: {_sec(m[1])} was {_how(m[2], m[3])} overall"),
    (r"(.+?)整体唱(高|低)了(一点|不少)", lambda m: f"{_sec(m[1])} was {_how(m[2], m[3])} overall"),
    (r"长短准确：(.+)", lambda m: "Note lengths accurate: " + _rest(m[1])),
    (r"长音偏短：(.+)", lambda m: "Long notes short: " + _rest(m[1])),
    (r"长短不太稳：(.+)", lambda m: "Note lengths uneven: " + _rest(m[1])),
    (r"长音也基本唱满了", lambda m: "long notes mostly held full length"),
    (r"平均只唱了(\d+)%的长度", lambda m: f"on average only {m[1]}% of the length was sung"),
    (r"长音平均只唱了(\d+)%的长度", lambda m: f"long notes held only {m[1]}% of their length on average"),
    (r"有的音唱长了、有的唱短了", lambda m: "some notes too long, some too short"),
    (r"(\d+) 个音里有 (\d+) 个长短准（(\d+)%）；?(.*)", lambda m: f"{m[2]} of {m[1]} notes the right length ({m[3]}%)" + (f"; {_rest(m[4])}" if m[4] else "")),
    (r"钢琴伴奏和你唱的是同一个音，人声分不出来，不算唱错也不算唱对", lambda m: "The piano played the same note you sang, so your voice can't be told apart; counted as neither right nor wrong"),
    (r"(\d+) 个", lambda m: m[1]),
    (r"(\d) 遍", lambda m: f"{m[1]} times"),                    # 整首唱了几遍（10-27）的指标框
    (r"第 (\d) 遍：(.*)", lambda m: f"Time {m[1]}: " + (m[2].replace("唱准 ", "in tune ").replace("唱稳 ", "steady key ").replace(" 分", " points")
                                                          .replace("长短准 ", "right length ").replace("、", ", ") if m[2] else "")),
    (r"速度：(\d+) 拍/分（谱上 ([\d.]+)）", lambda m: f"Tempo: {m[1]} BPM (score: {m[2]})"),
    (r"速度：(\d+) 拍/分", lambda m: f"Tempo: {m[1]} BPM"),
    (r"第 (\d+) 小节有不认识的音", lambda m: f"Bar {m[1]} has a note that can't be read"),
    # 音准扣分的明细（10-28，summary.pitch_points）
    (r"第 (\d+) 小节(?:（第(\d)遍）)?：((?:\S+ 唱[高低]了 [\d.]+ 个半音、?)+)",
     lambda m: f"{_bar(m[1], m[2])}: " + ", ".join(_off_note(x) for x in m[3].split("、"))),
    (r"(\d) 总是唱(高|低)，平均(?:高|低) ([\d.]+) 个半音",
     lambda m: f"{m[1]} always sung {'high' if m[2] == '高' else 'low'}: {m[3]} semitones on average"),
    (r"整首比伴奏(高|低) ([\d.]+) 个半音", lambda m: f"The whole song was {m[2]} semitones {'higher' if m[1] == '高' else 'lower'} than the accompaniment"),
    (r"调走了 ([\d.]+) 个半音：第 (\d+) 小节(?:（第(\d)遍）)?最高，第 (\d+) 小节(?:（第(\d)遍）)?最低",
     lambda m: f"Drifted {m[1]} semitones: highest at {_bar(m[2], m[3])}, lowest at {_bar(m[4], m[5])}"),
    (r"越唱越(高|低)：最后三分之一比开头(?:高|低)了 ([\d.]+) 个半音",                      # 唱稳按文献（11-04）
     lambda m: f"Drifted {'up' if m[1] == '高' else 'down'}: the last third was {m[2]} semitones {'higher' if m[1] == '高' else 'lower'} than the start"),
    (r"第 \d+ 小节.*?比平常唱的 \S+ [高低]了 [\d.]+ 个半音(?:；第 \d+ 小节.*?比平常唱的 \S+ [高低]了 [\d.]+ 个半音)*",   # 散开的一处（11-04）
     lambda m: "; ".join(_usual(x) for x in m[0].split("；"))),
    (r"同一个音每次唱得不一样：散开 ([\d.]+) 个半音；最散的是 (\S+?)：(.+)，(.+)",
     lambda m: f"The same note sung differently each time: spread {m[1]} semitones; the most spread was the {_note(m[2])}: {_side(m[3])}, {_side(m[4])}"),
    (r"第 (\d+) 小节(?:（第(\d)遍）)?", lambda m: _bar(m[1], m[2])),
    (r"(\d+) 分", lambda m: f"{m[1]} points"),                # 节奏框的大字（有音准扣分时用"分"，10-28）
    # 调突然变了的括线上那一句（10-28，summary.slip_label）
    (r"整体唱(高|低)了约 ([\d.]+)，第 (\d+) 小节起一下子比前两小节(低|高)了约 ([\d.]+)(，(?:掉|升)过了头|，回到了原来的调)?",
     lambda m: f"About {m[2]} semitones {'high' if m[1] == '高' else 'low'} overall, then from bar {m[3]} suddenly about {m[5]} "
               f"{'lower' if m[4] == '低' else 'higher'} than the two bars before"
               + (", overshooting" if m[6] and "过了头" in m[6] else ", back to the original key" if m[6] else "")),
    (r"整体唱(高|低)了约 ([\d.]+)，第 (\d+) 小节一下子(掉|升)了约 ([\d.]+)(，(?:掉|升)过了头|，回到了原来的调)?",   # 10-28 以前的写法
     lambda m: f"About {m[2]} semitones {'high' if m[1] == '高' else 'low'} overall, then at bar {m[3]} a sudden {'drop' if m[4] == '掉' else 'rise'} of about {m[5]}"
               + (", overshooting" if m[6] and "过了头" in m[6] else ", back to the original key" if m[6] else "")),
    (r"从这里起一下子比前面(高|低)了约 ([\d.]+)", lambda m: f"From here suddenly about {m[2]} semitones {'higher' if m[1] == '高' else 'lower'} than before"),
    (r"一下子比前后(高|低)了约 ([\d.]+)，第 (\d+) 小节又回来了",
     lambda m: f"Suddenly about {m[2]} semitones {'higher' if m[1] == '高' else 'lower'} than the bars around, back at bar {m[3]}"),
]]


def _bar(n, k=None):
    """"第 12 小节（第2遍）" → "bar 12 (time 2)"（和 report_en.slip_en 一样）"""
    return f"bar {n}" + (f" (time {k})" if k else "")


def _note(s):
    """谱上的音 → 英文："高1" → "high 1" """
    from report_en import note_label
    return note_label(s)


def _usual(s):
    """"第 46 小节的 2 比平常唱的 2 低了 1.01 个半音" → "the 2 in bar 46 was 1.01 semitones lower than you usually sing it"（散开的一处，11-04）"""
    m = re.fullmatch(r"第 (\d+) 小节(?:（第(\d)遍）)?的 (\S+?)(?:（(\d+) 次）| )比平常唱的 \S+ (高|低)了 ([\d.]+) 个半音", s)
    if not m:
        return s
    return (f"the {_note(m[3])} in {_bar(m[1], m[2])}" + (f" ({m[4]} times)" if m[4] else "")
            + f" was {m[6]} semitones {'higher' if m[5] == '高' else 'lower'} than you usually sing it")


def _side(s):
    """"第 15 小节高 1.00" → "1.00 high in bar 15"；"第 3 小节（第2遍）不偏" → "on pitch in bar 3 (time 2)"（唱稳的散开，11-04）"""
    m = re.fullmatch(r"第 (\d+) 小节(?:（第(\d)遍）)?(?:(高|低) ([\d.]+)|不偏)", s)
    if not m:
        return s
    return (f"{m[4]} {'high' if m[3] == '高' else 'low'}" if m[3] else "on pitch") + f" in {_bar(m[1], m[2])}"


def _off_note(s):
    """"高1 唱高了 1.2 个半音" → "the high 1 was 1.2 semitones high" """
    from report_en import note_label
    m = re.fullmatch(r"(\S+) 唱(高|低)了 ([\d.]+) 个半音", s)
    return f"the {note_label(m[1])} was {m[3]} semitones {'high' if m[2] == '高' else 'low'}" if m else s


def _slips(s):
    """"调突然变了"的一句或几句（用"；"连起来）"""
    from report_en import slip_en
    return "; ".join(slip_en(x) for x in s.split("；"))


def _rest(s):
    """"长短准确：……"冒号后面的那半句"""
    from i18n import tr
    return tr(s.strip()) if s else ""


# ---------------- AI 示范的声音名字、出处
NAMES = {"绮萱": "Qixuan", "挚彬": "Zhibin", "云野": "Yunye", "姜柯": "Jiangke", "波音リツ": "Namine Ritsu", "カノン": "Canon", "挚彬Club": "Zhibin Club"}
GENDER = {"女": "female", "男": "male", "男，偏高": "male, higher", "男，偏低": "male, lower", "女，唱 do re mi": "female, sings do re mi"}


def voice_en(s):
    if s in ("克隆我自己的 AI 声音", "克隆你自己的 AI 声音", "我自己的声音（AI 克隆）"):
        return "AI clone of my voice"
    m = re.fullmatch(r"普通 AI 声音 · (.+?)（(.+)）", s)
    if m:
        return f"AI voice · {NAMES.get(m[1], m[1])} ({GENDER.get(m[2], m[2])})"
    out = s.replace("用我的录音开头十几秒克隆", "cloned from the first 15 seconds or so of my recording") \
           .replace("用你的录音开头十几秒克隆", "cloned from the first 15 seconds or so of my recording") \
           .replace("AI 合成", "AI synthesis")
    for zh, en in sorted(NAMES.items(), key=lambda kv: -len(kv[0])):
        out = out.replace(zh, en)
    return out


# ---------------- 歌名后面程序加的附注
_PART_SUFFIX = {"女高音": "soprano", "女低音": "alto", "男高音": "tenor", "男低音": "bass", "第一声部": "part 1", "第二声部": "part 2", "第三声部": "part 3",
                "第一行": "part 1", "第二行": "part 2", "第三行": "part 3"}   # 后三个是 11-03 以前的叫法


# 有原来英文歌名的（谱子上印着的、查得到出处的）：英文页面用英文歌名；查不到的歌名本身不翻（10-26 你定的）
SONG_EN = {"盼望不熄": "Enduring Hope"}        # 谱子上印着 ENDURING HOPE（余远淳 词曲）


def title_en(t):
    for zh, en in SONG_EN.items():                     # 歌名可能带诗歌本编号、附注："387 主是我的诗歌（第1–5小节）"
        t = re.sub(rf"^(\d{{1,4}}\s*)?{re.escape(zh)}", lambda m: (m[1] or "") + en, t)
    t = re.sub(r"（第(\d+)[–-](\d+)小节）", lambda m: f" (bars {m[1]}–{m[2]})", t)
    t = t.replace("（唱了一遍，没唱反复）", " (sung once, without the repeat)")
    t = re.sub(r"（唱了 (\d) 遍）", lambda m: f" (sung {m[1]} times)", t)
    t = re.sub(r"（(" + "|".join(_PART_SUFFIX) + r")）", lambda m: f" ({_PART_SUFFIX[m[1]]})", t)
    return t


# ---------------- 发给浏览器的那部分（只在英文页面上发，约 15 KB）：浏览器脚本里用到的句子。
# 启动时从脚本里找 T('…') / T("…")（static/*.js 和 app.py 里嵌在页面上的小段脚本），再加上拼出来的钥匙（DYNAMIC_JS）
DYNAMIC_JS = ["男", "女", "四分之一拍", "半拍", "四分之三拍", "一拍", "一拍半", "两拍", "三拍", "四拍",
              "高了一点", "高了不少", "低了一点", "低了不少", "比该唱的高了一点", "比该唱的高了不少", "比该唱的低了一点", "比该唱的低了不少",
              "唱长了", "唱短了", "长短", "长", "短", "十六分", "八分", "附点八分", "四分", "附点四分", "二分", "，", "。"]


def _js_keys():
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    rx = re.compile(r"""\bT\(\s*(?:[^'"()]*\?\s*)?(['"])((?:(?!\1).)*?)\1(?:\s*:\s*(['"])((?:(?!\3).)*?)\3)?""")
    found = set(DYNAMIC_JS)
    files = [os.path.join(here, "static", f) for f in os.listdir(os.path.join(here, "static")) if f.endswith(".js")] + [os.path.join(here, "app.py")]
    for f in files:
        try:
            text = open(f, encoding="utf-8").read()
        except OSError:
            continue
        for m in rx.finditer(text):
            if f.endswith("app.py") and m.group(1) != "'":      # app.py：只要页面上小段脚本里的 T('…')（Python 的 T("…") 在服务器上就翻了）
                continue
            if f.endswith("app.py") and text[m.start() - 1:m.start()] == "{":   # f-string 里的 {T('…')} 是 Python，服务器上就翻了（11-09：首页隐私说明 726 字节被算进表里）
                continue
            found.update(k for k in (m.group(2), m.group(4)) if k)
    return found


JS_EN = {k: EN[k] for k in _js_keys() if isinstance(EN.get(k), (str, tuple))}   # 单复数的是一对（浏览器里的 T 也认，10-23）
