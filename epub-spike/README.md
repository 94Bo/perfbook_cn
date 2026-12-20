# perfbook EPUB 构建

本目录提供将整本《并行编程难吗？如果是的话，你能做些什么？》转换为 EPUB 3 的
构建与校验流程。入口是 `perfbook-lt.tex`，经 LaTeXML 转换为整书 EPUB，输出到
`out/perfbook.epub`。该流程独立于项目原有的 Makefile 与 PDF 构建目标。

生成的 EPUB 3 包含 18 章、附录 A–F、术语表、致谢、快速测验答案与参考文献。
正文中的交叉引用、代码清单行号引用以及快速测验的问答链接均指向 EPUB 内的
对应位置。

## 快速开始

```bash
source epub-spike/env.sh
./epub-spike/build-epub.sh
```

需要先按下文“依赖”一节安装工具链。`env.sh` 只将实际存在的用户级目录加入
`PATH`、`LD_LIBRARY_PATH` 等变量，因此同一套构建命令既适用于用户级安装
（`~/.local/opt`、`~/.TinyTeX`），也适用于只安装系统软件包的 CI 环境。
完整构建约需 12–15 分钟，其中 LaTeXML 转换约占 10 分钟。

### 构建步骤

1. `prepare-inputs.sh`：生成未被版本库跟踪的输入，包括
   `CodeSamples/**/*.fcv`、`autodate.tex`、`perfbook_flat.tex`、`qqz.tex`、
   `origpub.tex`、`contrib.tex` 以及四张 PSTricks 图的 EPS。
2. `make-book.py`：生成 XeLaTeX 驱动 `generated/book.tex` 并运行 XeLaTeX 与
   BibTeX，得到参考文献 `.bbl` 与章号；随后生成 LaTeXML 驱动
   `generated/book-latexml.tex` 和覆盖源码树 `generated/src-book/`。在覆盖树中，
   可达的 `.tex` 输入被改写（代码清单替换为占位符并记录到
   `generated/listings-book.json`），`.fig`/`.dot` 图转换为 EPS。
3. `latexmlc --format=epub`：转换整书。调用参数包含 `--timeout=5400`，输出到
   `build/latexml-book/perfbook.epub`。
4. `repair-latexml-epub.py`：生成代码清单的 `<pre>` 结构、行号锚点与引用、
   快速测验框、题注、图片和样式，输出 `build/latexml-book/repaired.epub`。
5. `split-epub.py`：按章/附录拆分 XHTML，重建 OPF manifest 与 spine，输出
   `out/perfbook.epub`。
6. `check-epub-listings.py`、`check-epub-links.py` 与 EPUBCheck：校验代码清单、
   行号引用、本地链接和 EPUB 规范，EPUBCheck 报告写入
   `out/perfbook.epub.epubcheck.txt`。任一步骤失败时 `build-epub.sh` 以非零
   状态退出。

### 产物与中间文件

| 路径 | 说明 |
|---|---|
| `epub-spike/out/perfbook.epub` | 整书 EPUB 3 成品 |
| `epub-spike/out/perfbook.epub.epubcheck.txt` | EPUBCheck 报告 |
| `epub-spike/build/latexml-book/perfbook.epub` | LaTeXML 的原始输出（中间产物） |
| `epub-spike/build/latexml-book/repaired.epub` | 拆分前的修复产物（中间产物） |
| `epub-spike/build/latexml-book/run.stderr` | LaTeXML 日志，含转换与后处理摘要 |
| `epub-spike/generated/book.tex` | 供 XeLaTeX 生成 `.aux`/`.bbl` 的驱动 |
| `epub-spike/generated/book-latexml.tex` | LaTeXML 驱动 |
| `epub-spike/generated/src-book/` | LaTeXML 使用的覆盖源码树 |
| `epub-spike/generated/listings-book.json` | 代码清单、行号标签与引用键的侧车数据 |

`build/`、`generated/` 与 `out/` 由 `.gitignore` 忽略，可安全删除后重新生成。

## 依赖

### 程序与宏包

| 依赖 | 用途 |
|---|---|
| TeX Live（XeLaTeX、latex、dvips、BibTeX、latexpand） | 生成 `.aux`/`.bbl`、抽出的代码片段、Quick Quiz 答案与 PSTricks 图 |
| TeX 宏包 | `tcolorbox`、`fancyvrb`/`fvextra`、`pstricks`、`pst-node`、`pst-eps`、`pst-tools`、`multido`、`lm`、`newtx`、`libertine`、`tex-gyre`、`ctex`、中文字体支持以及 `collection-latexextra`、`collection-langchinese`、`collection-xetex`、`collection-mathscience`、`collection-fontsrecommended`、`collection-pictures` |
| LaTeXML 0.8.8 | LaTeX → EPUB 转换 |
| Ghostscript、ImageMagick（`magick` 或 `convert`） | EPS 栅格化、位图裁边 |
| `rsvg-convert`（librsvg2-bin）、fig2dev、Graphviz `dot` | 图形的转换 |
| Java 21、EPUBCheck 5.4.0 | EPUB 规范校验 |
| Python 3.10 及以上 | 构建脚本，仅使用标准库 |
| 字体 | Noto Serif/Sans CJK SC；Latin Modern 系列；TeX Gyre、Linux Libertine、DejaVu、Liberation 等回退字体 |

`env.sh` 负责配置以下环境变量：`PATH`、`LD_LIBRARY_PATH`、`PERL5LIB`、
`FONTCONFIG_FILE`、`FONTCONFIG_PATH`、`GS_LIB`、`MAGICK_CODER_MODULE_PATH`、
`MAGICK_CONFIGURE_PATH` 与 `GVBINDIR`。其中 ImageMagick 的两个变量是 LaTeXML
识别图片尺寸所必需的；路径的排列顺序也有要求（TinyTeX 必须领先于用户级的
latexml-root，以保证 `kpsewhich` 找到正确的 `texmf.cnf`）。

### 两项必需的适配

1. **Ghostscript 包装脚本** `gs-epub.sh`

   仓库中部分 gnuplot EPS 的头部是 `%!PS-Adobe-2.0`，缺少 EPSF 标识，
   Ghostscript 会将其按整张纸渲染，导致图中内容很小且周围留白很大。
   该包装脚本检测带 `BoundingBox` 但没有 EPSF 头的 PostScript 输入，为其补上
   EPSF 头并启用 `-dEPSCrop`。安装方式：

   ```bash
   mkdir -p "$HOME/.local/bin"
   chmod +x epub-spike/gs-epub.sh
   ln -sf "$PWD/epub-spike/gs-epub.sh" "$HOME/.local/bin/gs"
   ```

   `env.sh` 将 `~/.local/bin` 放在 `PATH` 最前。真实 Ghostscript 的路径可用
   `EPUB_GS_REAL` 指定。

2. **LaTeXML 资源复制补丁** `patch-latexml.py`

   LaTeXML 0.8.8 的 `Post::CrossRef::copy_resources` 会把 `\path{CodeSamples}`
   这类目录路径当作文件复制，导致后续资源复制时报 `File exists`。补丁使该函数
   只复制普通文件，并将目标已存在的情况按要求处理。脚本幂等，会保留
   `CrossRef.pm.orig` 备份：

   ```bash
   source epub-spike/env.sh
   python3 epub-spike/patch-latexml.py
   # 系统级 LaTeXML 需要写权限：
   # sudo env "PATH=$PATH" python3 epub-spike/patch-latexml.py
   ```

### 在 Ubuntu 24.04 上安装

以下步骤与 `.github/workflows/build-epub.yml` 中的配置一致。

```bash
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  make zip unzip xz-utils gawk ghostscript librsvg2-bin librsvg2-common \
  fig2dev graphviz poppler-utils latexml libimage-magick-perl imagemagick \
  fonts-noto-cjk fonts-lmodern fonts-linuxlibertine fonts-texgyre \
  fonts-dejavu-core fonts-liberation fonts-freefont-ttf
```

安装 Java 21（CI 使用 `actions/setup-java@v4`，Temurin 发行版）。LaTeXML 与
TeX Live 可任选发行版软件包或用户级安装；用户级安装可以按以下步骤进行：

```bash
wget -qO- "https://yihui.org/tinytex/install-bin-unix.sh" | sh
export PATH="$HOME/.TinyTeX/bin/x86_64-linux:$PATH"
tlmgr install tcolorbox collection-latexextra collection-langchinese \
  collection-xetex collection-mathscience collection-fontsrecommended \
  collection-pictures lm newtx libertine tex-gyre latexpand \
  pstricks pst-node pst-eps pst-tools multido
for f in lm libertine tex-gyre; do
  mkdir -p "$HOME/.local/share/fonts/texlive"
  cp -r "$HOME/.TinyTeX/texmf-dist/fonts/opentype/public/$f" \
    "$HOME/.local/share/fonts/texlive/" 2>/dev/null || true
done
fc-cache -f
```

安装 EPUBCheck 5.4.0：

```bash
mkdir -p "$HOME/.local/opt/epubcheck-5.4.0"
curl -fsSL -o /tmp/epubcheck-5.4.0.zip \
  https://github.com/w3c/epubcheck/releases/download/v5.4.0/epubcheck-5.4.0.zip
unzip -q -o /tmp/epubcheck-5.4.0.zip -d "$HOME/.local/opt/epubcheck-5.4.0"
```

`epubcheck` 包装脚本默认使用上述位置的 jar 与 `PATH` 中的 `java`；也可通过
`EPUBCHECK_JAR` 指定其他位置。最后按上一节安装 `gs` 符号链接并应用
`patch-latexml.py`。

## 输出结构

- **XHTML 文件**：按章、附录和参考文献拆分，共 44 个 XHTML。标题页、法律声明
  与 EPUB 3 导航文档（`<nav epub:type="toc">`）位于 `perfbook.xhtml`。
  超过 500 KiB 的章文件再按节边界拆分（阈值可用环境变量
  `EPUB_SPLIT_MAX_BYTES` 调整），首块保留章标题，后续块以节标题开头。所有
  内部 `href` 均改写为指向目标文件的相对路径，OPF manifest、spine 以及
  `mathml`/`svg`/`nav` 属性随拆分后的文件重建。
- **代码清单**：按原 LaTeX 环境还原印刷版的 fancyvrb 样式。`VerbatimL`/`LL`
  无边框，行号位于左侧；`VerbatimN`/`U`/`T` 使用 0.5pt 细线单框；
  `VerbatimT` 的行号使用小号衬线字体。带题注的 `listing` 浮动采用 `ruled`
  样式：题注在清单上方，下方与底部各有细线。代码字体优先使用 Latin Modern
  Mono，缺少时依次回退到 CMU Typewriter、Courier New、Liberation Mono 等。
  行内 `\co{}` 与 `\verb` 使用同一字体栈。长行保持不折行，可在清单内横向
  滚动；空行与只含空白的行保持显示。
- **图片**：位图（PNG）会裁掉均匀的外围留白，并以自然像素宽度显示，最大不超过
  正文列宽；SVG 保留矢量形式及原有的 viewBox。缺少源文件的图片会被移除。
- **链接**：行内交叉引用和行号引用使用正文颜色且无下划线；悬停和键盘聚焦时
  显示下划线，按下时有浅色背景。外部 URL 使用区分度较低的蓝灰色。
- **快速测验**：提问与答案分别编号为 `epub-qq-x-y` 与 `epub-qa-x-y`，共
  1,096 个问答框；标题与正文引用均直接链接到对应的框。每题末尾的黑色方块
  答案链接已移除。
- **行号引用**：`\lnlbl` 标签成为行元素的 id，`\lnref`/`\clnref` 等引用成为
  指向该行的链接；清单文本、行号、锚点与链接显示的数字由校验脚本逐项核对。

## 验证

`build-epub.sh` 在输出后自动执行以下检查，任一失败都会返回非零状态：

- `check-epub-listings.py`：将渲染的清单代码文本、行号、标签锚点与引用数字同
  `listings-book.json` 对照；当前流程渲染 419 个清单、核对 7,862 行代码和
  4,266 个行号链接。
- `check-epub-links.py`：检查全部本地 `href`/`src` 的目标文件与片段是否存在，
  并报告 XHTML 文件数量与大小。当前输出为 44 个 XHTML，14,286 个片段链接
  （其中 7,721 个跨文件）与 225 个图像引用全部有效。
- EPUBCheck 5.4.0：对 `out/perfbook.epub` 做完整规范校验，报告保留在输出目录。
  当前构建结果为 0 个致命错误、0 个错误，3 个 `HTM-025` 警告（来自许可文本中
  的 `git://` URI）。

也可以单独运行这些检查：

```bash
source epub-spike/env.sh
python3 epub-spike/check-epub-listings.py epub-spike/out/perfbook.epub \
  epub-spike/generated/listings-book.json
python3 epub-spike/check-epub-links.py epub-spike/out/perfbook.epub
./epub-spike/epubcheck epub-spike/out/perfbook.epub
```

## GitHub Actions

- `.github/workflows/build.yml`：在 `master` 的推送、拉取请求和手动触发时构建
  六个中文双语 PDF 变体，并调用 `build-epub.yml` 构建 EPUB；`master` 上的
  推送和手动运行还会用一次 `latest` 发布替换旧发布，发布资产包含各个 PDF
  和 `perfbook.epub`。
- `.github/workflows/build-epub.yml`：单独构建整书 EPUB，可通过
  `workflow_dispatch` 手动运行，也作为可复用工作流由 `build.yml` 调用。
  上传 `perfbook-epub` artifact（`perfbook.epub` 与 EPUBCheck 报告）和
  `perfbook-epub-logs` artifact（LaTeXML 日志）。

## 已知限制

1. 源文件中 17 个含引号或特殊字符的 LaTeX label 不被 LaTeXML 完整解析，正文中会有
   少量 `LABEL:...` 文本。例如 `chp:FormalVerification`、
   `sec:defer:Phased_StateChange` 以及包含转义引号的标签。
2. 可重排 EPUB 不生成印刷版的索引：构建驱动将 `indexon` 设为 `false`，
   `\printindex` 与术语表的相应部分被跳过；术语表章节本身仍然保留。
3. `epub-glossary-stubs.tex` 以近似方式实现术语表的缩写宏（首次出现、复数及
   大小写变体），不等同于 glossaries 宏包的完整语义。`\parnote` 被映射为
   脚注，`\parnotes` 为空。
4. 宽表在 `.epub-scroll` 容器内横向滚动；不支持该 CSS 的阅读系统可能裁切
   超宽内容。SVG 的 `foreignObject` 中的旋转标签保留原有变换。
5. PNG 图片经过留白裁切和自然宽度重排；SVG 图片未做裁切。仓库中缺失的
   `CodeSamples/formal/data/RCU-test-ratio-crop.pdf` 在干净检出中会被移除，
   该文件可由完整 PDF 构建生成。
6. LaTeXML 的转换会产生 1554 条警告（其中 10 条为缺少可选宏包
   `verbatimbox`、`fmtcount`、`parnotes`、`idxlayout`、`extdash`、
   `draftwatermark`、`changepage`、`splitidx`、`footnotebackref`、`nowidow`），
   但转换与后处理均为 0 个错误。缺少的宏包多为历史宏包，对应特性已由驱动或
   后处理替代。
7. 代码清单中的超长行在窄屏上需要横向滚动，不会显示 PDF 中的断行续行符；
   带边框的 `VerbatimN`/`U`/`T` 将行号画在框内（印刷版中位于框外）。
8. 未在所有阅读系统（Calibre、Thorium、Apple Books、Kindle 等）上逐一验收。
   现有验证覆盖 EPUBCheck、两项自定义检查以及 Chromium/Edge 中的排版检查。

## 脚本索引

| 文件 | 作用 |
|---|---|
| `build-epub.sh` | 构建入口 |
| `prepare-inputs.sh` | 生成未跟踪的构建输入 |
| `make-book.py` | 生成驱动、参考文献、覆盖源码树与清单侧车数据 |
| `epub_listings.py` | 代码清单识别、改写与数据收集 |
| `repair-latexml-epub.py` | LaTeXML 输出的后处理（清单、题注、图片、测验、CSS） |
| `split-epub.py` | XHTML、OPF manifest 与 spine 的拆分 |
| `check-epub-listings.py` | 清单与行号引用校验 |
| `check-epub-links.py` | 本地引用校验 |
| `env.sh` | 工具链环境设置 |
| `gs-epub.sh` | Ghostscript EPS 裁切包装 |
| `patch-latexml.py` | LaTeXML 0.8.8 资源复制补丁 |
| `epub.css` | EPUB 样式表 |
| `epub-glossary-stubs.tex` | 术语表宏的替代定义 |
| `epubcheck` | 调用 EPUBCheck 的包装脚本 |

本书文字与代码的许可遵循仓库根目录的 `COPYING` 以及各源文件中的声明。
