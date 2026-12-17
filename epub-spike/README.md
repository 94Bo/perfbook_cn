# perfbook EPUB 小样（探索性）

> 这些 EPUB 只用于验证工具链和暴露转换问题，**不是可发布的电子书**。
> 它们通过了 EPUBCheck，但代码清单、参考文献和部分图像仍有已知内容缺陷。

## 结论

- 在 Debian WSL 中以普通用户安装的 TinyTeX 能正常用 XeLaTeX 编译章节 PDF。
- **Pandoc 直接读当前图书源失败**：退出码 91，报 `Loop encountered in expanding macro nextitem`，未生成 EPUB。
- **tex4ebook/TeX4ht 对当前源码尚不能生成 EPUB**：在当前 TeX Live 2026 包组合下，加载旧版
  glossaries、处理标题/日期钩子以及 fvextra 代码清单时都出过兼容性问题。绕过前几类问题后，
  仍在代码清单部分产生大量错误，转换在 100 个错误处中止。
- **LaTeXML 路线可以走通到可校验的 EPUB**，但这是带降级处理的探索样本：
  需要去掉 XeTeX/ctex/tcolorbox/siunitx/fvextra 等依赖、加兼容宏、再修复 XHTML，
  转换期间仍有未解析宏/缺图和代码清单解析错误。EPUBCheck 通过只说明包装和 XHTML 合法，
  **不代表内容完整或排版可用**。

所以 EPUB 目标在技术上有路径，但不是直接加一个 `make epub` 规则就能完成的。若继续投入，
LaTeXML 是可优先深挖的路线，核心工作会集中在代码清单、图片、参考文献和宏语义，
而不是 ZIP/元数据打包。

## 环境

探测和安装时间为 2026-12-17，发行版为 Debian GNU/Linux forky/sid。没有使用 podman；
所有工具均为普通用户安装，没有改动系统包管理器数据库。

已验证的工具：

- XeTeX/TeX Live 2026：`~/.TinyTeX`（TinyTeX-1 v2026.12.04），含 `tex4ht`、`make4ht`、
  `tex4ebook`、`luaxml`、`newtx`、`libertine`、`lm` 和 LaTeX 常用集合。
- LaTeXML 0.8.8：`~/.local/opt/latexml-root`（Debian 包的普通用户解包，及其 Perl 依赖）。
- Pandoc 3.14：`~/.local/opt/pandoc-3.14`。
- EPUBCheck 5.4.0：`~/.local/opt/epubcheck-5.4.0`。本机使用 WSL 互操作调用 Windows
  OpenJDK；`~/.local/bin/epubcheck` 是包装脚本的符号链接。
- fontconfig 2.17.1 运行库与 `fc-*` 工具：`~/.local/opt/fontconfig`。
- 用户字体：Noto Serif/Sans/Mono CJK SC、TeX Gyre、Latin Modern、Linux Biolinum 等，
  安装到 `~/.local/share/fonts` 并已运行 `fc-cache`。
- Python 3.14 的 PyMuPDF 1.28.6 已装入用户环境，供后续 PDF/EPS 栅格化使用；
  当前样例脚本还没有用它生成图片。

`epub-spike/env.sh` 设置上述 PATH、库路径、fontconfig 与 Perl 模块路径。
它已由 `~/.bashrc` 在交互式 shell 中加载，也可手工执行：

```bash
source epub-spike/env.sh
```

安装期间的国际网络下载均在 `penv` 代理前缀下进行，例如 `penv curl ...`、
`penv tlmgr install ...`、`penv python3 -m pip install ...`；Debian 本地镜像的
`apt-get download` 用于取得用户级字体和 LaTeXML 依赖。

## 选章

| 名称 | 书中位置 | 为什么选它 |
|---|---|---|
| `defer` | 延迟处理 | 最难样本：12 个 TeX 文件、约 1.39 万行，含 34 个 figure、26 个 listing、5 个 table、大量 Quiz 和文献引用 |
| `memorder` | 高级同步：内存排序 | 第二类高难样本：约 1.12 万行，24 个 figure、60 个 listing、大量公式和 Quiz |
| `summary` | 回顾与展望 | 对照样本：454 行，几乎全是连续正文，只有 1 个 figure，无 listing/table/Quiz |

样章只取单章正文、其 Quick Quiz 答案章和参考文献命令，保留真实的书名、法律声明、
章节宏和导言区。因为其他章节不在样本里，跨章引用会得到 `???`；这是隔离样本的预期结果。
章节编号也会从 1 开始，而不是原书编号。

## 文件

- `make-samples.py`：从 `perfbook-lt.tex` 提取真实导言区并生成：
  - `generated/sample-*.tex`：普通 XeLaTeX PDF 探针；
  - `generated/sample-*-epub.tex`：TeX4ht 适配探针；
  - `generated/sample-*-latexml.tex`：LaTeXML 适配探针。
- `epub-glossary-stubs.tex`：为 TeX4ht/LaTeXML 绕过旧版 glossaries 加载问题而保留的缩写访问宏。
- `repair-latexml-epub.py`：小样专用修复，把包含块级子元素的 `span` 提升为 `div`，
  把位置不合法的 `figcaption` 移到 `:last-child`，删除 `src=""` 的图片节点。
- `build-samples.sh`：重建三个 LaTeXML EPUB、修复并调用 EPUBCheck。
- `out/*-latexml-probe.epub`：最终 EPUB 样本；对应 `.epubcheck.txt` 是校验报告。
- `build/latexml-*/run.stderr`：LaTeXML 原始诊断；`build/latexml-*/latexml.log` 是更完整的日志。
- `build/tex4ht-defer-*/`、`build/pandoc-defer/`：失败路线的保留证据。
- `build/defer-pdf/sample-defer.pdf`：同一 XeLaTeX 环境的 294 页 PDF 对照，证明 PDF 侧工具可用。

## LaTeXML 小样结果

运行：

```bash
source epub-spike/env.sh
./epub-spike/build-samples.sh
```

三份样本的结果：

| 章节 | 最终 EPUB 大小 | 正文文本字符数 | LaTeXML "Conversion complete" | 后处理错误 | XHTML 修复 | EPUBCheck |
|---|---:|---:|---|---:|---|---|
| `defer` | 311,338 B | 336,034 | 49 errors / 18 warnings | 34 errors | span 21、figcaption 2、空图 15 | 0 error / 1 warning |
| `memorder` | 886,588 B | 283,459 | 1 error / 10 warnings | 32 errors | span 32、figcaption 2、空图 7 | 0 error / 1 warning |
| `summary` | 22,067 B | 20,012 | 1 error / 10 warnings | 1 error | span 0、figcaption 0、空图 1 | 0 error / 1 warning |

`latexmlc` 在这些运行中即使报告转换错误仍返回退出码 0，不能只看退出码。
各 EPUB 都是一个 XHTML 内容文档，包含书名、法律声明、样章标题/小节和 Quick Quiz 文本。
`memorder` 输出中有 14 个 MathML 元素；`defer` 和 `summary` 没有识别到 MathML 元素。

## 已经暴露的质量缺口

这些是当前样本**不能直接交付**的原因，也是下一轮工作的输入：

1. **代码清单不可接受**。去掉 fvextra 后，代码不再作为可靠的语义代码输出（没有 `pre`），
   反斜杠命令、下划线等被当作普通 TeX 展开。例如输出中可见 `count ¿= R) – 54hazptr˙scan(); 55˝ 56˝`。
   这是最优先要解决的绑定/预处理问题。
2. **参考文献为空**。`alphapf` 是项目自定义 BibTeX 样式，LaTeXML 报未知样式；
   当前样本没有有效 `.bbl` 输入，所有引用都缺少目标，末尾只留下空的 Bibliography 标题。
3. **图像不完整**。LaTeXML/ImageMagick 对 EPS/SVG 有读取错误；小样修掉了 15/7/1 个空 `src` 图片节点，
   这只是让 XHTML 合法，并不代表图已补齐。应接入 Ghostscript/PyMuPDF 或预先把源图转成 PNG/SVG。
4. **部分可选包被降级为空实现**。`extdash`、`changepage`、`draftwatermark`、`fmtcount`、`splitidx`、
   `idxlayout`、`parnotes`、`verbatimbox`、`footnotebackref`、`nowidow` 等没有可用绑定；
   当前适配屏蔽了其中部分调用。PDF 中的索引、旁注、特殊间距和页面布局没有在 EPUB 中还原。
5. **跨章引用未解析**。输出中的 `???` 分别为 14、11、1 个；把全书放在同一输入中才可能解决。
6. **LaTeXML 后的修复是样章特例**。`repair-latexml-epub.py` 只修当前观察到的 XHTML 内容模型错误，
   不是通用 LaTeX 转换方案，也不能代替逐页视觉检查。
7. **没有验证阅读器渲染**。当前只验证 ZIP/OPF/XHTML 和 EPUBCheck；还需在 Calibre/Thorium、
   Apple Books 或 Kindle 转换链上检查中文、代码、表格、公式和目录。

## TeX4ht 失败证据

`build/tex4ht-defer-try/run.stdout` 与 `build/tex4ht-defer-try-build/sample-defer-epub.log`
保留了最后一轮原始错误。已尝试的绕行包括：

- 跳过会触发 `\@for` 加载错误的 glossaries 包，并保留缩写访问宏；
- 用不调用 `\date` 的 autodate 内容避免 TeX4ht 日期钩子递归；
- 去掉与屏幕页无关的 geometry/fancyhdr，并跳过多行标题页；
- 尝试恢复 fvextra 的空格/格式钩子。

仍有大量 `\FV@FVSpaceToken`/`\FV@Space`、`\lnlblbase` 未定义和
`Improper discretionary list` 错误；TeX 在 100 个错误后中止，因此没有生成可评估 EPUB。
这不等于 tex4ebook 永远不可用，可能是 TeX Live 2026 包版本与项目旧版宏包约定不一致；
继续这条路线应先固定一套与项目匹配的 TeX Live 版本，再做最小代码清单复现，而不是继续打补丁。

## Pandoc 失败证据

`build/pandoc-defer/run.stderr` 保留了原始日志：Pandoc 在读源码时遇到
`Loop encountered in expanding macro nextitem`，退出码 91。当前代码大量使用 TeX 条件宏、
自定义环境和生成的 `.fcv` 片段，超出 Pandoc LaTeX reader 的可靠处理范围。

## 建议的下一步

1. 在继续使用当前 TeX Live 前，先做一个**纯代码清单的最小样例**：只保留 `perfbook-lt.tex`
   中 VerbatimN/L/U 的定义、一个 `.fcv` 和 `qqz.sty`，分别用 TeX4ht 与 LaTeXML 验证。
2. 若追求 TeX 语义一致且愿意固定旧版本，优先排查 tex4ebook 的 fvextra 兼容性；
   若接受新转换层，优先给 LaTeXML 写 `VerbatimN/L/U`、索引和 bib 的自定义处理。
3. 用 PyMuPDF/Ghostscript 做批量图片转换，确认 EPUBCheck 中不再有缺失资源；
   再把 `.bbl` 作为 LaTeXML 输入并检查引用链接。
4. 只有上述项目在 `defer` 和 `memorder` 上都能做到：代码逐行等价、全部图存在、
   文献和跨章链接可解析、EPUBCheck 零错误、阅读器抽查通过，才把它接到正式
   `make epub` 和 CI。此前保持 `eb` 仅表示单栏 PDF，避免破坏现有 PDF 工作流。
