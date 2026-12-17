# perfbook EPUB 探索详细实践记录

注意，本文件已经被手动添加到临时的git版本追踪里。在最终整理并生成完善epub相关功能commit时，需要删除。

> 这是本地、被 `epub-spike/.gitignore` 忽略的实践笔记，供后续任务延续使用。
> 记录时间为 2026-12-17。这里的命令都在这台 Debian WSL 的当前
> `/home/bo/soueces/perfbook` 检出上实际执行过；版本升级、工作树清理或更换用户后，
> 需要重新验证路径和假设。
>
> 结论先行：**得到的是通过 EPUBCheck 的 LaTeXML 降级样本，不是可发布 EPUB，也没有正式 Makefile 目标。**

## 1. 当前产物和状态

- 工作树 HEAD：`ca68dcf9`，当前检出在 `master`，当时是“中英双语合入 master”的版本。
- 样本目录：`epub-spike/`。
- 最终样本：
  - `epub-spike/out/defer-latexml-probe.epub`（延迟处理，最难样本）
  - `epub-spike/out/memorder-latexml-probe.epub`（高级同步：内存排序，公式密集）
  - `epub-spike/out/summary-latexml-probe.epub`（回顾与展望，纯散文对照）
- 三个文件都通过 `epubcheck`：0 fatal / 0 error / 1 warning。警告是法律声明中
  `git://git.kernel.org/...` 链接的未注册 URI scheme（`HTM-025`）。
- `defer` 约 311 KB、`memorder` 约 887 KB、`summary` 约 22 KB。
- 现有 PDF 流程没有被修改，`eb` 仍然只表示单栏 PDF。
- 这次没有新增正式 `make epub` 目标，也没有修改 Makefile。
- `README.md` 是面向人类的概要报告；本文件重点记录踩坑、命令、适配层和后续集成所需的细节。

## 2. 环境是如何安装的

环境全部是普通用户级别安装。没有使用 podman，也没有用 `sudo` 安装系统包。
国际网络下载由 `penv` 设置代理后再执行命令；本地 Debian 镜像的 `apt-get download`
不需要 root，也没有经过 `penv`。

### 2.1 目录和路径

| 路径 | 内容 |
|---|---|
| `~/.TinyTeX` | TinyTeX-1 v2026.12.04；XeLaTeX、TeX4ht、tex4ebook、LaTeX 宏包 |
| `~/.local/opt/fontconfig` | fontconfig 2.17.1 运行库、`fc-*` 工具和配置文件 |
| `~/.local/opt/ziptools` | Debian `zip`/`unzip` 的用户级解包 |
| `~/.local/opt/latexml-root` | LaTeXML 0.8.8 及其 Perl/共享库/ImageMagick 依赖 |
| `~/.local/opt/pandoc-3.14` | 官方静态 Pandoc 3.14 |
| `~/.local/opt/epubcheck-5.4.0` | EPUBCheck 5.4.0 解包目录 |
| `~/.local/share/fonts` | 用户字体，包含 Noto CJK、TeX Gyre、Latin Modern、Biolinum 等 |
| `~/.local/lib/python3.14/site-packages` | 用户 Python 包，包含 PyMuPDF 1.28.6 |
| `~/.cache/epub-spike` | 下载缓存：TinyTeX 压缩包、Debian `.deb`、Pandoc 等 |
| `~/.local/bin/epubcheck` | 指向仓库内包装脚本的符号链接 |

`epub-spike/env.sh` 是入口：

```bash
source epub-spike/env.sh
```

它设置：

- `PATH`：TinyTeX bin、fontconfig bin、zip/unzip、Pandoc、LaTeXML bin
- `LD_LIBRARY_PATH`：本地 fontconfig 和 LaTeXML 的共享库
- `FONTCONFIG_FILE`、`FONTCONFIG_PATH`
- `XDG_DATA_HOME=$HOME/.local/share`、`XDG_CACHE_HOME=$HOME/.cache`
- `PERL5LIB`：`~/.local/opt/latexml-root/usr/share/perl5` 和
  `~/.local/opt/latexml-root/usr/lib/x86_64-linux-gnu/perl5/5.44`

**重要：** 非交互式 `bash -c` 不保证自动执行 `.bashrc`。自动化脚本或 DSH 的 bash
工具里要显式先 `source epub-spike/env.sh`。交互 shell 已在 `~/.bashrc` 末尾加载它。
当前 `.bashrc` 里写的是绝对仓库路径 `/home/bo/soueces/perfbook/epub-spike/env.sh`；
仓库迁移或在另一台机器复现时要改这一行。

### 2.2 TinyTeX 和 TeX 包

- 下载 TinyTeX-1 v2026.12.04 的 `TinyTeX-1-linux-x86_64-v2026.12.04.tar.xz`，
  解压到 `~/.TinyTeX`。
- 当时系统没有 `xz` 命令，tar 不能直接解压 `.tar.xz`；实际使用 Python
  `tarfile.open(..., "r:xz")` 解包。如果重新安装，这是可重复的替代办法。
- 初始 XeLaTeX 因缺 `libfontconfig.so.1`、`libfreetype.so.6` 不能启动；安装
  用户级 fontconfig/FreeType 后才可用，所以 `env.sh` 的 `LD_LIBRARY_PATH` 不是装饰。
- 安装的关键包/集合：
  - `tex4ebook make4ht tex4ht luaxml`
  - `collection-latexextra`
  - `collection-langchinese`
  - `collection-xetex`
  - `collection-mathscience`
  - `collection-fontsrecommended`
  - `collection-pictures`
  - 单独安装 `lm`、`newtx`、`libertine`
- 命令形态是 `source epub-spike/env.sh && penv tlmgr install ...`。
- 当时 `collection-genericrecommended` 在所用仓库不存在，`tlmgr` 报错但其余包安装成功。
  不要把这个错误误认为整个安装失败，也不要在脚本里不加判断地依赖它。
- `make4ht` 最初报缺少 Lua 模块 `luaxml-domobject`；安装 TeX Live `luaxml` 包后解决。
  只安装 `tex4ebook`/`make4ht` 不够。
- 当前 toolchain 实际版本：XeTeX 3.141592653-2.6-0.999998 / TeX Live 2026；
  tex4ebook v0.4d；LaTeXML 0.8.8；Pandoc 3.14；EPUBCheck 5.4.0。

### 2.3 字体

系统当时没有 `fc-list`，`fc-list | grep ...` 的 Makefile 检查实际上看不到任何字体。
fontconfig 是从 Debian `.deb` 解包到 `~/.local/opt/fontconfig` 的，配置文件为
`~/.local/opt/fontconfig/etc/fonts/fonts.conf`。只设置 `LD_LIBRARY_PATH` 还不够，
还要设置 `FONTCONFIG_FILE`。字体必须放进 fontconfig 能扫描的用户目录，或者复制到
`~/.local/share/fonts`，再执行 `fc-cache -f`。

实际安装/确认的字体：

- Noto CJK：`fonts-noto-cjk` 解包的 `NotoSerifCJK-*.ttc`、`NotoSansCJK-*.ttc`。
  提供 `Noto Serif CJK SC`、`Noto Sans CJK SC`、`Noto Sans Mono CJK SC`。
- TeX Gyre：`fonts-texgyre` 解包得到 `TeX Gyre Termes`、`TeX Gyre Heros` 等。
- Latin Modern：`tlmgr install lm` 后，将 TinyTeX 的
  `texmf-dist/fonts/opentype/public/lm` 复制到 `~/.local/share/fonts/texlive-lm`，
  否则 XeLaTeX 仍报 `Latin Modern Mono cannot be found`。
- Linux Biolinum：`tlmgr install libertine` 后，将 `opentype/public/libertine`
  复制到 `~/.local/share/fonts/texlive-libertine`，否则
  `\newfontfamily\biolinum{Linux Biolinum O}` 报错。
- `fonts/steel-city-comic.regular.ttf` 来自仓库并复制到用户字体目录。
- `fonts-noto-cjk-extra` 下载过但最终没有拿来安装；基础包已经包含所需 Sans/
  Serif/Mono CJK SC。

### 2.4 LaTeXML 用户级安装

Debian 的 `latexml` 是 0.8.8。为了避免 root，实际做法是：

1. 用 `apt-cache depends --recurse ... latexml` 得到依赖闭包。
2. 过滤掉系统已经安装的包；当时缺 133 个包，下载全部 `.deb` 到缓存。
3. 逐个 `dpkg-deb -x foo.deb ~/.local/opt/latexml-root`。
4. 从 `env.sh` 设置 `PATH`、`LD_LIBRARY_PATH`、`PERL5LIB` 后运行。

依赖中包含许多 ImageMagick/字体包；这解释了目录约 356 MB。`PERL5LIB` 的架构路径
包含 Perl 5.44；升级系统 Perl 后这里需要调整，`find ~/.local/opt/latexml-root/usr/lib -type d -path '*perl5*'`
可以重新查找。

`latexmlc --VERSION` 可以打印版本，`latexmlc --version` 当时报未知选项。

### 2.5 EPUBCheck、zip 和 Pandoc

- TeX 发行版不带适合调用的 `zip`；从 Debian `zip`/`unzip` 包解包到
  `~/.local/opt/ziptools`，让 TeX4ht 能调用外部 zip。
- EPUBCheck 5.4.0 是 GitHub release zip。Linux 侧没有 `java`，实际通过 WSL
  互操作调用
  `/mnt/c/Users/Bo/scoop/apps/openjdk/current/bin/java.exe`。
  因为 Windows Java 不认 WSL 路径，`epub-spike/epubcheck` 包装脚本会用
  `wslpath -w` 转换文件参数和 jar 路径；普通用户直接运行
  `epub-spike/epubcheck foo.epub` 即可。若提供 Linux `java`，包装器会优先使用它。
- Pandoc 是 GitHub 官方 Linux amd64 静态包 3.14，解压到
  `~/.local/opt/pandoc-3.14`。
- Python 的 `venv`/`ensurepip` 当时不可用。通过 `get-pip.py --user
  --break-system-packages` 安装了用户 pip，再用 `penv python3 -m pip install
  --user --break-system-packages pymupdf` 安装 PyMuPDF 1.28.6。`import fitz` 会输出
  FutureWarning，建议未来改用 `import pymupdf`。**当前最终构建脚本没有使用 PyMuPDF**，
  它是留给后续图片转换的可用依赖。

## 3. 样章设计：为什么这是有代表性的探针

`summary` 是专门加入的对照组，避免把“转换器对整本书都坏了”和“高密度代码/公式本身难”
混为一谈。

| 样章 | 源码规模（粗略 grep） | 选择理由 |
|---|---|---|
| `defer` | 12 个 `.tex`、约 13,906 行；34 figure、26 listing、5 table；QuickQuiz 命中 276；cite 364 | 最难综合样本：代码、图、表、Quiz、引用都有 |
| `memorder` | 1 个 `.tex`、约 11,241 行；24 figure、60 listing；QuickQuiz 命中 179；cite 118 | 大量公式和代码，测试 MathML/代码解析 |
| `summary` | 454 行；1 figure；无 listing/table/Quiz | 纯正文对照，验证基本章节能被转换 |

`make-samples.py` 的真实做法：

- 读取 `perfbook-lt.tex`，在 `\begin{document}` 处切出导言，在
  `\frontmatter` 到 `\mainmatter` 间保留真实书名页、法律声明和目录命令。
- 再把原来的 18 个 `\input` 替换为单个目标章节的 `\input`。
- 在末尾放 `\backmatter`、`\bibliographystyle{alphapf}` 和原来完整的
  `\bibliography{bib/...}` 列表。
- 将布尔值设为 `twocolumn=false`、`ebooksize=true`，模仿现有 `eb` PDF 变体。
- 生成的普通 PDF 驱动 `sample-*.tex` 不改导言，因而可以用 XeLaTeX 真实编译。

样本不是“抽取章节成一个独立文档”的干净重建：它带原书导言、字体、印刷宏和宏包。
这是为了测试真实的兼容性边界，也意味着转换器失败很可能来自导言区。

必须注意：

- 单章样本只有目标章和它的 Quick Quiz 答案；其他章不在输入里，因此跨章引用变成
  `???`。最终 EPUB 中数量是 `defer` 14 个、`memorder` 11 个、`summary` 1 个。
- 章节编号从 1 开始，原文中它是第 N 章；样章的目录编号没有原书含义。
- 样本保留书的 `\title`，所以 EPUB 的 dc:title 来自原书，而不是某章名。
- 样本没有在正文末尾真正生成索引；不要拿它当索引转换已经完成的证据。

### 3.1 PDF 侧基线

先做 PDF 基线是值得保留的做法：它区分“字体/缺失宏包/TeX 环境问题”与“TeX4ht 或
LaTeXML 问题”。样本第一次通过真实 XeLaTeX 编译的情况：

1. 先解决 Latin Modern、newtx、Biolinum 字体/包缺失。
2. `xelatex` 第一遍成功产出 260 页；
3. `bibtex ep.../sample-defer.aux` 解析参考文献；
4. 再运行两遍 `xelatex`，最终 `defer` 样本 PDF 为 294 页、约 1.6 MB。
5. 仍会有跨章目标未定义警告，这是隔离单章导致的。

保留的 PDF 对照：`epub-spike/build/defer-pdf/sample-defer.pdf`。
它说明 XeLaTeX、XeCJK、字体和核心宏包可工作；EPUB 路线失败不是 PDF 工具链安装不全。

**依赖提醒：** 生成脚本假定原工作树里已有过去构建产生的
`autodate.tex`、`qqzdefer.tex`、`qqzmemorder.tex`、`CodeSamples/**/*.fcv`
以及 PDF/图形文件。如果从头克隆，先执行项目现有的 PDF/片段生成流程，或者单独保证
这些生成物存在。`make-samples.py` 本身不会生成全部这些文件。当前环境依赖根工作树
里先前留下的生成物。

## 4. TeX4ht / tex4ebook 路线：试过什么，哪里失败

使用的命令形态：

```bash
source epub-spike/env.sh
tex4ebook -x -f epub3 -m draft -a warning \
  -d epub-spike/build/tex4ht-defer-try \
  -B epub-spike/build/tex4ht-defer-try-build \
  -j sample-defer-epub \
  epub-spike/generated/sample-defer-epub.tex
```

- `-x` 用 XeLaTeX，`-f epub3` 是目标格式；`-d` 是最终目录，`-B` 是构建目录。
- 输出原始日志：`build/tex4ht-defer-try/run.stdout`；
  TeX 日志：`build/tex4ht-defer-try-build/sample-defer-epub.log`。
- 当前最终 TeX4ht 样本仍然在编译阶段中止，**没有任何可用的 TeX4ht EPUB**。
- 最终日志里能看到约 715 次 `Undefined control sequence`、216 次
  `Improper discretionary list`，并在 100 个错误处停止。

按时间顺序的真实障碍（重要，不要重复无效路线）：

1. **`tex4ebook` 自身缺 `luaxml-domobject`。**
   报 `module 'luaxml-domobject' not found`。`tlmgr install luaxml` 解决。
2. **pinned glossaries 包在 XeTeX+TeX4ht 下加载失败。**
   最初日志是 `Improper alphabetic constant`、`File ended while scanning use of
   \@for`，指向 glossaries/glossaries-extra。去掉版本钉住也没解决。
   做法是给 `generate_epub_driver` 删除 `mfirstuc`、`glossaries`、
   `glossaries-extra`、`glossaries-extra-stylemods` 的 `\usepackage`，
   加载最小缩写存根再 `\input{glsdict}`。
3. **缩写存根要小心参数个数。**
   `\newabbreviationstyle` 在实际包中是 **3 个参数**（不是 2 个），
   `\setabbreviationstyle` 是可选参数+必选参数。最初写错会留下未定义命令。
   复数形式也不能写成 `\epub@acrshort pl` 这类拆分方式；必须显式定义独立的
   `\epub@acrshortpl` 宏，否则 `\glspl{foo}` 会把 `p` 当缩写键，报
   `Unknown EPUB acronym p`。
4. **autodate 的 `\date{...}` 与 TeX4ht 日期钩子递归。**
   报错位置在 `\tf@orig@date` 展开。生成 HTML 驱动时，把
   `\input{autodate}` 替换为 `autodate.tex` 内容并删除其中的 `\date{...}` 行。
5. **geometry 驱动与当前 geometry 的键值解析冲突。**
   报 `Unknown option papersize={...}`、`\@for` 等。HTML 不需要页尺寸，
   删除所有 `\usepackage[...]{geometry}`，注入 no-op 的
   `\geometry`、`\newgeometry`、`\restoregeometry`。
6. **fancyhdr 5.2 与 TeX4ht 的 `\@tfor` 不兼容。**
   报 `Paragraph ended before \@tfor was complete`。去掉 `fancyhdr`，给
   `\fancypagestyle`、`\fancyhf`、`\rhead` no-op（页眉页脚对可重排电子书无意义）。
7. **`\title`/`\author` 钩子即使改成简单 ASCII 标题仍递归。**
   当前环境里的 TeX4ht 标题钩子与 pfb 导言交互异常。探针最终去掉了
   title/author/maketitle，改为以后在 TeX4ht 配置/元数据层设置。
8. **fvextra 代码清单是最后没解决的硬点。**
   去掉 title 后仍报：
   - `<argument> \lnlblbase:` 未定义（fcvlabel 在 TeX4ht verbatim 组里的状态失效）
   - `\FV@FVSpaceToken ->\FV@Space` 未定义
   - `Improper discretionary list`
   尝试过在 `\AtBeginDocument` 定义 `\FV@Space`、把 `\FV@DefFVSpace`
   重定义为 `\def\FV@Space{\space}`，仍然有同样的 715/216 类错误。
   不要假设“定义一下 `\FV@Space`”就能解决；失败发生在分组/verbatim 生命周期里。
9. **TeX Live 2026 的包组合可能是部分原因。**
   项目导言明确钉住 2022-10-01 的 glossaries 等旧 API，而新 TL 的依赖行为已变化。
   继续这条路线应优先固定一个与项目兼容的 TeX Live 版本，或者做最小 fvextra
   verbatim 文档复现，再决定是否值得打 TeX4ht 补丁。

结论：TeX4ht 理论上仍可能是最贴近 TeX 语义的路线，但在当前新 TeX Live 上没有产出可
评估成品。不要把它记录成“已验证可用”。

## 5. LaTeXML 路线：实际适配和为什么能到 EPUB

LaTeXML 不执行完整 TeX 宏包，不能直接喂带 XeLaTeX 导言的原文件；第一次直接转换
会进入 `fontspec`/`ctex` 加载的 expl3，耗时很长并报大量解析错误。因此
`make-samples.py::make_latexml_driver()` 做了这些改动（全部只用于 `*-latexml.tex`）：

1. **把文档类从 `pfbook` 换成 `book`。** LaTeXML 没有 `pfbook` 绑定，会用 OmniBus；
   自定义类主要只是双栏标题缩进修正，对样本无意义。后来在 driver 目录同时放入
   `qqz.sty` 和 `origpub.sty`。
2. **删除 XeTeX/字体宏包和设置：**
   - 删除 `fontspec`、`xeCJK`、`ctex` 的 `\usepackage`；
   - 删除 `\setmainfont`、`\setsansfont`、`\setmonofont`、`\setCJK...font`；
   - `\newfontfamily\biolinum` 换成 `\providecommand{\biolinum}{\rmfamily}`。
3. **删除会加载原始 expl3 或挂死的宏包：**
   `mfirstuc`、`glossaries`、`glossaries-extra`、`glossaries-extra-stylemods`、
   `tcolorbox`、`siunitx`、`fvextra`、`noindentafter`。
   **重要发现：**
   - LaTeXML 对 tcolorbox/siunitx 的绑定会 `RequirePackage('expl3')`；
   - `noindentafter.sty` 会拉 `xpatch.sty`，间接进入 expl3；
   - `zref-clever.sty` 在 `--includestyles` 下也拉 expl3；
   - 一旦进入原始 expl3-code，大目录解析极慢/报错，不应让它走这条路。
4. **删除 `\usepackage` 时同时删除尾随可选参数。**
   项目里有 `\usepackage{mfirstuc}[=2022-10-01]`、`\usepackage{glossaries}[=...]`
   这种“可选参数在包名后”的写法。只匹配 `\usepackage[...]{pkg}` 会把
   `[=2022-10-01]` 留在正文，输出里真的能看到这些字符串。最终正则要同时吞掉
   `\usepackage(?:\[[^\]]*\])?\{pkg\}(?:\[[^\]]*\])?`。
5. **轻量替代宏：**
   - `\tcbset`、`\tcbsetforeverylayer` no-op；`tcolorbox` 环境定义为空的
     `\newenvironment{tcolorbox}[1][]{}{}`，Quick Quiz 的正文仍被保留。
   - `adjustwidth` 环境 no-op；`\newpagestyle` no-op；
     `\NoIndentAfterCmd`、`\MakeLinkTarget`、`\makefirstuc`、
     `\newindex`、`\sindex`、水印相关命令 no-op。
   - 原 `siunitx` 代码经过 `\unit{\percent}` → `\pct`。需要提供
     `\si`、`\SI`、`\num`、`\percent` 的最小替代，否则 `\pct` 未定义。
   - `\commitid` 先给空值：水印命令运行在 `\input{autodate}` 之前，LaTeXML 会
     把前向引用当未定义。
6. **自定义 `qqz.sty`/`origpub.sty` 不用 `\usepackage`，改用 `\input`。**
   在当时的 LaTeXML 设置里，即使给 `--path` 或 `TEXINPUTS`，原始 `.sty` 也没被
   搜到（日志 `missing_file:qqz`）。把这些文件复制到 `generated/` 并在 driver 中
   `\input{qqz.sty}`、`\input{origpub.sty}` 后，`\QuickQuiz...` 和
   `\OriginallyPublished` 才被定义。`build-samples.sh` 调用的
   `make-samples.py` 每次复制这两个样式。
7. **glossary 缩写存根仍需要，但只覆盖当前用到的访问宏。**
   `epub@acrshort/long` 存到 csname，`\acr`/`\gls` 等读出来，复数显式追加 `s`；
   `\glsuseri`/`ii`/`iii`、`\makeglossaries`、`\glsunsetall` 为 no-op。
   这是降级：术语表的索引字段、首次使用/后续使用差异都不完整。

### 5.1 为什么没有加载原始 fvextra

LaTeXML 的普通 `fancyvrb` 绑定可用，但 `fvextra` 原始宏包会加载 expl3；去掉
`fvextra` 后，标题/节结构能转换，但自定义的 `VerbatimL/N/U/T` 和 `.fcv` 中的
`\lnlbl`、`\lnref`、高亮宏就退化成普通 TeX。当前输出：

- 没有语义 `<pre>` 元素；
- 代码清单中下划线等进入数学模式，报
  `Script _ can only appear in math mode`；
- 代码里出现 `¿`、`–`、`˙` 等替代字符，有的行丢失；
- 例如输出中能搜到 `count ¿= R) – 54hazptr˙scan(); 55˝ 56˝`。

这是一项**内容缺陷**，不是 EPUBCheck 能检查出来的。后续要么实现 LaTeXML 的
自定义 verbatim 绑定，要么在转换前把 `.fcv` 和章节里的 Verbatim 环境转成
LaTeXML 能可靠处理的表示，不能只把包删掉了事。

### 5.2 当前 LaTeXML 的输出统计

2026-12-17 最后一次干净重建（不是旧后台任务留下的数据）：

| 样本 | 大小 | 正文字符数 | Conversion complete | Post-processing | 修复数 |
|---|---:|---:|---|---|---|
| `defer` | 311,338 B | 336,034 | 49 errors / 18 warnings | 34 errors / 37 warnings | span 21、figcaption 2、空图 15 |
| `memorder` | 886,588 B | 283,459 | 1 error / 10 warnings | 32 errors / 35 warnings | span 32、figcaption 2、空图 7 |
| `summary` | 22,067 B | 20,012 | 1 error / 10 warnings | 1 error / 4 warnings | span 0、figcaption 0、空图 1 |

- 三者都输出单个 XHTML 内容文档；`memorder` 有 14 个 MathML 元素；
  `defer` 和 `summary` 没有 MathML 元素（注意 `defer` 主要不是公式章）。
- 三个文件都有“Bibliography”标题，但后面没有条目。日志中 `alphapf` 是
  `Unknown bibstyle`，且当前 LaTeXML 调用没有成功走 BibTeX，因此**参考文献是空的**。
- LaTeXML 在 UTF-8 中文上基本能保留文字；样本里能搜到“延迟处理”“高级同步：内存排序”
  “快速测验”等，但不能因此推断代码或公式正确。

### 5.3 一个很重要的控制流陷阱

`latexmlc` **即使有转换错误也会返回退出码 0**，只在 stderr 写
`Status:conversion:2`、`Conversion complete: ... errors` 和
`Post-processing complete: ... errors`。所以：

- 不能把 `$? == 0` 当作成功；
- 构建脚本必须检查/记录 stderr 的汇总；
- 如果想做硬门禁，需要把“Conversion complete 中的 errors 为 0”、
  “Post-processing errors 为 0”、EPUBCheck 0 error、缺图和引用检查一起作为条件。

`epubcheck` 在这三个样本上退出码 0，因为只剩 warning；EPUBCheck 0 errors 不等于
LaTeXML 0 errors，也不等于内容完整。

## 6. XHTML 修复脚本做了什么，为什么不能当正式转换

`epub-spike/repair-latexml-epub.py` 是为当前 LaTeXML 0.8.8 输出写的一次性规范化，
用标准库 `xml.etree.ElementTree`：

1. 若一个 `<span>` 的直接子元素含有块级元素（`p`、`table`、`div`、`figure` 等），
   把该 `span` 提升为 `div`。LaTeXML 当前 XSL 会生成
   `<span class="ltx_inline-block"><p>...</p></span>` 或 span 包 table，
   EPUBCheck 的 `RSC-005` 会报 `element "p"/"table" not allowed here`。
2. 对每个 `<figure>`，如果 `figcaption` 不是首/末子元素，把它移到末尾。
   `memorder` 有 2 个表图把 caption 夹在两个 block 之间，不移动会在提升之后变成
   `element "div" not allowed here`（HTML 规定 figcaption 只能 first/last child）。
3. 删除 `src=""` 的 `<img>`。这些是图资源不能用时产生的空引用，删掉只是让 XHTML
   合法；图中内容没有恢复。当前分别是 15、7、1 个。
4. 写出时注册 XHTML/MathML/SVG/EPUB 等命名空间，保留 `mimetype` 为 ZIP 首项、
   `ZIP_STORED`；其他条目用 deflate。

**注意事项：**

- 这个脚本不修代码、不补引用、不补图、不改 CSS；
- 只覆盖已经观察到的 ElementTree 内容模型错误，别假设未来宏变化后依然够用；
- `src=""` 删除会损失 figcaption 对应内容；
- `git://` 链接的 `HTM-025` warning 未处理。若需要零 warning，可以把法律声明/URL
  中的 `git://` 改为 `https://`，但那会改变文档内容，需要单独决定；
- 其他阅读器（Calibre、Thorium、Apple Books、Kindle 转换）没有做过人工验收。

## 7. 校验和复现命令

全流程：

```bash
cd /home/bo/soueces/perfbook
source epub-spike/env.sh
./epub-spike/build-samples.sh
```

它会：

1. 运行 `make-samples.py`，重写 `generated/sample-*` 三个类型；
2. 复制 `qqz.sty`、`origpub.sty` 到 `generated/`；
3. 对 `defer`、`memorder`、`summary` 分别清理
   `build/latexml-$name`，运行 `latexmlc`；
4. 把根目录生成的 `sample-$name-latexml.latexml.log` 搬进对应 build 目录；
5. 用 `repair-latexml-epub.py` 生成 `out/$name-latexml-probe.epub`；
6. 调用 `epub-spike/epubcheck`，报告写到
   `out/$name-latexml-probe.epubcheck.txt`。

注意：`build-samples.sh` 只重建 LaTeXML 三个样本，不重建 TeX4ht 失败日志、
Pandoc 失败日志或 PDF 对照。它使用 `set -e`，但实际上 `latexmlc` 的错误通常不表现
为退出码非零；所以日志里的 `Conversion complete` 仍要看。

快速检查：

```bash
source epub-spike/env.sh
epubcheck epub-spike/out/defer-latexml-probe.epub
grep -E 'Conversion complete:|Post-processing complete:|Status:' \
  epub-spike/build/latexml-defer/run.stderr
python3 - <<'PY'
import zipfile
for p in ["epub-spike/out/defer-latexml-probe.epub"]:
    with zipfile.ZipFile(p) as z:
        assert z.testzip() is None
        assert z.infolist()[0].filename == "mimetype"
        assert z.infolist()[0].compress_type == zipfile.ZIP_STORED
PY
```

`zipfile.testzip()`、mimetype 首项/无压缩检查，以及读取 XHTML 统计正文/标题/元素，
都比只看 EPUBCheck 输出更能暴露“校验通过但内容丢了”的情况。

**并发教训：** 探索期间有一个早期 LaTeXML 后台任务长时间未结束，后来又把产物写进了
`build/latexml-defer/`，与最终重建目录相同。最终处理办法是确认所有 job 结束后再执行
一次 `build-samples.sh`，并用文件时间戳/输出大小核对。后续不要并发重建同一
`build/latexml-*`；在 DSH 里要收集或终止旧 job，然后再跑最终构建。

## 8. 已确认失败路线

### 8.1 TeX4ht

见第 4 节。最终失败日志路径：

- `epub-spike/build/tex4ht-defer-try/run.stdout`
- `epub-spike/build/tex4ht-defer-try-build/sample-defer-epub.log`

### 8.2 Pandoc 直接读 LaTeX

```bash
pandoc -f latex -t epub3 --verbose ... \
  -o epub-spike/build/pandoc-defer/sample-defer.epub \
  epub-spike/generated/sample-defer.tex
```

退出码 91，stderr 末尾是 `Loop encountered in expanding macro nextitem`；没有生成可用
EPUB。日志保留在 `epub-spike/build/pandoc-defer/run.stderr`。
这不是说 Pandoc 不能打包 HTML；只是不能直接读当前充满自定义条件宏和环境的整书源。

### 8.3 Calibre PDF→EPUB

没有完成安装，也没有把 PDF 转 EPUB 的产物算作本任务结果。曾尝试官方便携 tarball，
但在所用 `penv` 代理下下载速度只有几十 KB/s，时间不可接受，已取消。Calibre 更适合
作为将来的阅读器/转换对照或 HTML→EPUB 打包器，而不是 PDF 重排质量的依据。

## 9. 后续集成的优先级建议

### P0：先解决代码清单语义

必须先在最小输入上证明一种方案，而不是对全书反复跑：

- 保留 `perfbook-lt.tex` 中 `VerbatimN/L/U/T` 的定义、一个 `.fcv` 和 `qqz.sty`；
- 用 LaTeXML 或固定版本的 TeX4ht 验证：
  - 每一行代码文本在 XHTML 中逐字符等价；
  - `<pre>`/`<code>` 是语义代码而不是 `<span>`/段落；
  - 行标和 `\lnref`/`\clnref` 至少不产生乱码；
- 这一步不通过，不要开始全书 EPUB 目标。当前样本的代码损失比包大小或 PDF 版本问题
  更严重。

可选技术方向（按调研价值排序）：

1. 为 LaTeXML 写 `.ltxml` 绑定/预处理，识别 `VerbatimL/N/U` 的自定义语义，
   或先将生成的 `.fcv` 转成带 `<pre>` 语义的中间 HTML/文本；
2. 固定与项目兼容的旧 TeX Live（项目导言钉住 2022-10-01 glossaries），用
   `tex4ebook -x` 重新做最小 fvextra 复现；当前 TeX Live 2026 下的失败不应直接外推
   到所有 TeX4ht；
3. 不建议用 Pandoc LaTeX reader 去解析原始整书；若要使用 Pandoc，应先有经过
   自身语义解析的 HTML5，再让它只做 EPUB 打包。

### P1：图片

现在 `repair` 只删除空 `<img>`；LaTeXML 日志里有
`NoDecodeDelegateForThisImageFormat`（SVG/EPS）和缺图警告。可用既有 PyMuPDF
（需检查其 SVG/EPS 覆盖）或用户级 Ghostscript 做源→PNG/SVG，并把生成物接入
LaTeXML 图像路径或转换后的 XHTML。必须验证每个图在 EPUB 的 OPF 清单和 XHTML
引用中存在，并抽查显示、大小、替代文本。不要把“删除空 src”当成修复图。

### P2：参考文献和交叉引用

- 生成一个真实 `.bbl`，让 LaTeXML 解析 `thebibliography` 或把 `.bbl` 作为输入；
  当前 `alphapf` 是自定义 BibTeX 样式，不保证 LaTeXML 的 BibTeX 集成认识它。
- 跨章引用只能在包含全书的输入或合并后的引用数据库中解决；单章 `???` 是隔离产物。
- Quiz 的 `\label`/`\hyperref` 和答案互链需要独立检查，不要只看标题。

### P3：索引、术语表和布局

- `\IX`/`\sindex`/`splitidx` 依赖页码索引，在可重排 EPUB 中没有直接等价物；
  需要改成章节/段落锚点或 EPUB 导航，不能只把 PDF 索引渲染出来。
- `glossaries` 的缩写存根目前牺牲了首用全称/后续简称、索引和术语表；
  未来要恢复或明确放弃这些语义。
- 印刷版版面命令（`\newgeometry`、`minipage`、`fancyhdr`、水印等）在 EPUB 中不应
  按原样保留；当前采取去样式化/no-op，是样章策略，不是最终产品编辑决策。

### P4：正式目标和 CI

只有当上述 P0–P3 在一个难章和对照章上满足验收标准时，才建议：

- 在 Makefile 增加独立 `epub` 目标，不要改 `eb` 的 PDF 含义；
- 生成 EPUB 专用 `.tex` 变体或条件分支，保留原 PDF 依赖图；
- 把 LaTeXML 适配、XHTML 修复和后处理脚本分开，不要把样本修复偷偷放进 PDF 流程；
- CI 单独安装工具链（固定版本），显式检查：
  - LaTeXML conversion errors、post-processing errors（不能只看退出码）；
  - EPUBCheck 0 errors；
  - 无 `???`、无缺失资源、代码文本与源清单对照；
  - 至少一种桌面和一种移动阅读器的人工/自动化抽查；
- 保留 `out` 与构建日志作为 artifact，而不要把大二进制纳入源码仓库。

## 10. 对当前工作树和脚本的维护提示

- `epub-spike/.gitignore` 忽略：
  - `/build/`
  - `/generated/`
  - `/out/`
  - `/detail.md`
  - `__pycache__/`
- 因 `detail.md` 被忽略，`git status` 不显示它；编辑后可用
  `git check-ignore -v epub-spike/detail.md` 确认规则，用 `ls -l`/`read` 查看。
- 需要保留进版本控制的只有：
  `README.md`、`env.sh`、`make-samples.py`、`epub-glossary-stubs.tex`、
  `repair-latexml-epub.py`、`build-samples.sh`、`epubcheck` 和 `.gitignore`。
  当前这些还是未跟踪工作树文件；本次没有提交 commit。
- 可执行位：`build-samples.sh`、`make-samples.py`、`repair-latexml-epub.py`、
  `epubcheck` 应为可执行文件。用 `apply_patch` 改脚本后若丢失 `+x`，重新
  `chmod +x` 并检查。
- `make-samples.py` 生成四个类型/三个章节的文件；只重建某个章节时仍会整体重写
  `generated/`，不要在同目录并行执行它。
- 根目录不应该留下 `sample-*-latexml.latexml.log`；`build-samples.sh` 会移动进
  `build/latexml-*/latexml.log`。如果发现根目录有它，说明是手工 `latexmlc` 运行
  或并发旧 job 留下的。
- `~/.bashrc`、`~/.local/**`、`~/.TinyTeX`、字体目录都是环境状态，不会随仓库克隆。
  新机器需要按 README/本文件重建，或者把这些安装步骤整理成独立安装脚本；当前没有
  全自动的安装脚本。
- 退出码和日志优先级：`latexmlc` 成功退出但 `Status:conversion:2`；`epubcheck`
  警告时退出 0；别用“退出码 0”替代内容与校验检查。

## 11. 给后续任务的最短操作清单

1. `cd` 到仓库根，`source epub-spike/env.sh`，先跑
   `./epub-spike/build-samples.sh` 建立当前基线；查看三个
   `out/*.epubcheck.txt` 和 `build/latexml-*/run.stderr`。
2. 阅读本文件第 4–6 节，不要直接重复 TeX4ht 的全书重试；先做最小代码清单复现。
3. 每次只改一个转换层（源适配/绑定/修复/图片），保存修改前后日志和内容统计：
   `Conversion complete`、`post-processing`、EPUBCheck、正文长度、`pre`/`math`/
   `img` 数、`???` 数。比较这些指标而不是只看产物大小。
4. 在最终判断前检查没有旧 LaTeXML 后台任务仍在写同一个 build 目录。
5. 如果准备进入正式 workflow，把验证脚本/依赖版本/安装说明补齐；当前 `epub-spike`
   是探索目录，不是可发布的构建目标。
