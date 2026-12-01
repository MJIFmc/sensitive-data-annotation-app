# 敏感数据标注 APP — 需求与开发契约（SPEC）

> 本文件由 Lead 编写，是团队开发的唯一权威契约。`tools/testdata/` 下三份 CSV 是用户提供的原始样例（只读副本）。
> 用户在 2026-11-29 已确认两个决策：
> 1. **导出列数按导入的规则表动态决定**（样例规则表 4 列 → 导出 4 列：序号 + 3 个答案）。样例输出文件每行 5 个字段是模拟数据，**不参与运行**，不作为硬编码格式依据。
> 2. **导出使用系统文件选择器 SAF（ACTION_CREATE_DOCUMENT）**，用户自选目录，应用不申请存储权限。

---

## 1. 背景与任务

为「敏感数据标注」编写一个**竖屏 Android APP 标注程序**。所有提示词都写在用户提供的三个 CSV 里（模拟数据，非真实敏感数据）：

| 文件 | 作用 |
|---|---|
| `tools/testdata/content_input_sample.csv` | **内容输入表格**：28 行 × 3 列（A=序号原样、B=标题、C=正文）。**没有忽略的行和列**——注意第 1/2/3/5 行等看起来像说明文字的单元格也全部是真实数据，必须原样显示与导出。 |
| `tools/testdata/rule_input_sample.csv` | **规则输入表格**：A 列占位忽略；**只有第一行有效**，第 1 行 B、C、D… 每列是一个小题；第 2 行及以后全部忽略。 |
| `tools/testdata/content_output_sample.csv` | 输出格式样例（模拟数据）：序号 + 答案列，`1`=是、`0`=否、空=未答，无表头，CRLF。**列数按规则表动态，不硬编码**。 |

## 2. 需求清单（来自 CSV 原文，必须逐条满足）

- **R1** 竖屏 Android 标注 APP；首次启动要求导入两个 CSV（内容输入表格、规则输入表格）。
- **R2** 导入后以问卷方式呈现：**每大题一页**；每大题 = 内容表的一行；该行 3 列各作为一张卡片，共 3 张，按 A→B→C 顺序从上到下显示，作为阅读材料。显示时不区分/不标注「序号、标题、正文」类型，同款卡片按序显示即可。
- **R3** 每大题下的小题数 = 规则表**首行总列数 − 1**（A 列除外）；每列对应一个小题，所有大题共用同一组小题。规则表可任意列数（≥2 列）。
- **R4** 内容表固定 3 列，可任意多行；导出 CSV 行数 = 内容表行数，列数 = 规则表列数（含 A 列占位）。
- **R5** 答案只能为 是/否；`是` 导 1、`否` 导 0；**允许不填**，不填时导出对应栏位留空。
- **R6** 规则表解析：A 列忽略；只保留第一行；第二行及以后忽略（不解析、不显示）。
- **R7** 序号（内容表 A 列）必须**忠实**抄到导出结果对应行 A 列（任意字符：逗号、引号、换行均需正确 CSV 转义）。
- **R8** 导出为 CSV，精确对应所填数据；导出到用户指定目录（SAF）；**导出失败必须明确显示失败**，不允许「总是显示成功/不汇报状态」。成功后应做回读校验再报成功。
- **R9** 所有数据自动保存；每次打开 APP 跳转到上次所在页；支持上一题、下一题、选择题号。
- **R10** 题号选择页：已答完=蓝，答了但未答完=绿，完全未答=红。
- **R11** APP 配色白平衡：所有像素 R/G/B 总和配比大致接近 1:1:1（避免视觉疲劳）。
- **R12** 正文可能很长、含大量换行；换行必须正确显示；内容超屏必须可滚动。
- **R13** 测试可用本机 QEMU 或成熟软件模拟；成品应支持 aarch64，不得交付仅 x86 的 APK。
- **R14** 完成后做详尽测试：权限、导入导出、数据保存、格式正确性、显示正确性及一切必要之处。测试数据不足以覆盖时自行构造。
- **R15** 有不清楚处要问，不要猜。

## 3. 环境（本机事实）

- 项目根目录：`~/annotation-app`
- JDK：`/usr/lib/jvm/java-17-openjdk-amd64`（`export JAVA_HOME=...`）
- Android SDK：`$ANDROID_HOME`（`local.properties` 已配置）；`ANDROID_HOME=$ANDROID_HOME`
- Gradle 可执行：`./gradlew`
- AGP 9.5.3 + Gradle 9.8 + compileSdk 36 / minSdk 26 / targetSdk 34，Java 17，**纯 Java + Android Framework（不使用 AndroidX/Kotlin）**。
- **纪律**：为避免 Gradle 锁/模拟器冲突，**只有 Lead 执行 `gradle` 构建**；只有 Lead 管理模拟器与 AVD。teammate 需要语法自检时可用 `javac -proc:none -d /tmp/javac-check -cp $ANDROID_HOME/platforms/android-36/android.jar` 编译不引用 `R` 的纯 Java 文件；引用 R 的文件交由 Lead 构建验证。需要构建/跑测时给 Lead 发消息。

## 4. 文件所有权（写作用域，互不重叠）

| 所有者 | 写作用域 | 说明 |
|---|---|---|
| Lead | `settings.gradle` `build.gradle` `gradle.properties` `local.properties` `app/build.gradle` `app/src/main/AndroidManifest.xml` `app/src/main/java/com/mjif/datannotation/MainActivity.java` `app/src/main/res/values/colors.xml` `app/src/main/res/values/strings.xml` `app/src/main/res/values/themes.xml` `app/src/main/res/drawable/ic_launcher_foreground.xml` `app/src/main/res/mipmap-anydpi-v26/ic_launcher.xml` `SPEC.md` `docs/*.md`（测试报告除外） | 集成与交付 |
| dev-data | `app/src/main/java/com/mjif/datannotation/data/**` `app/src/test/java/**/data/**`（若与 test-engineer 冲突以 test-engineer 为准） | 数据层实现 |
| dev-ui-main | `app/src/main/java/com/mjif/datannotation/ui/QuestionItemView.java` `app/src/main/res/layout/activity_main.xml` `app/src/main/res/layout/item_question.xml`（可选）`app/src/main/res/values/strings_main.xml` `app/src/main/res/values/themes.xml`（可改）`app/src/main/res/values/styles_main.xml` `app/src/main/res/drawable/main_*.xml` `app/src/main/res/mipmap-anydpi-v26/ic_launcher.xml` `app/src/main/res/drawable/ic_launcher_foreground.xml` | 问卷主页面 UI 与主题 |
| dev-ui-aux | `app/src/main/java/com/mjif/datannotation/ui/ImportActivity.java` `.../ui/QuestionGridActivity.java` `.../ui/QuestionGridAdapter.java`（可加）`app/src/main/res/layout/activity_import.xml` `app/src/main/res/layout/activity_question_list.xml` `app/src/main/res/layout/item_question_cell.xml` `app/src/main/res/values/strings_aux.xml` `app/src/main/res/drawable/aux_*.xml` | 导入页 + 题号选择页 |
| test-engineer | `app/src/test/java/**`（data 层单测按下方约定）`tools/*.py` `docs/test-report.md` `docs/screenshots/**` `docs/artifacts/**` | 测试 |
| spec-auditor（后期） | `docs/spec-audit.md` | 独立审计，不改代码 |

**注意**：`colors.xml`、`strings.xml` 中 `app_name`、Manifest 由 Lead 所有，其他人不要改；需要新颜色/字符串请加到自己的 `values/*_main.xml` / `values/*_aux.xml`，命名加前缀。不要动别人的文件；需要对方修改时发消息或告知 Lead。

## 5. 数据层契约（dev-data 实现）

现有骨架文件：`data/ContentRow.java` `data/PageStatus.java` `data/ImportException.java` `data/CsvFormatException.java` `data/CsvParser.java` `data/CsvExporter.java` `data/Repository.java`（方法签名已在骨架中钉死，不要改公共签名；可增加包内/公共辅助类）。

### 5.1 CSV 解析（纯 Java，无 Android 依赖）

- `CsvParser.decode(byte[])`：UTF-8 BOM 去除；支持 UTF-16LE(`FF FE`)/UTF-16BE(`FE FF`) BOM；默认 UTF-8。非法编码 → `CsvFormatException("文件不是有效的 UTF-8/UTF-16 文本")`。
- `CsvParser.parseAll(String)`：RFC4180：逗号分隔；字段以 `"` 开头则进入引号模式，内部 `""`→`"`，可含逗号/CR/LF；记录以未引用的 LF/CRLF 结束。**完全空的物理行忽略**；文件末尾换行不产生多余记录；空文本 → 空列表。引号未闭合、闭合引号后紧跟非分隔符 → `CsvFormatException`（带 1 起始物理行号，中文消息）。
- `CsvParser.parseFirstRecord(String)`：只解析第一条记录即停止（规则表第二行起可能含任意内容，不得因此报错）。空文本 → 空列表。
- `csv.reader` 参照：`content_input_sample.csv` → 28 条记录，每条 3 字段；`rule_input_sample.csv` 首记录 4 字段。

### 5.2 导出（纯 Java）

`CsvExporter.build(List<ContentRow> content, List<String> questions, List<List<Integer>> answers)`：
- 行数 = `content.size()`；每行字段数 = `1 + questions.size()`；首字段 = `contentRow.seq` **原样**。
- 第 j 个答案：null → 空字段；1 → `1`；0 → `0`。其它值 → `IllegalArgumentException`。
- 分隔符 `,`；行尾 `\r\n`（**最后一行也有**）；UTF-8、无 BOM、无表头。
- 字段转义（RFC4180 最小化）：仅当字段含 `,` `"` `\r` `\n` 时用 `"` 包裹，内部 `"`→`""`。
- 参数尺寸不符（answers 行数≠content 行数、每行答案数≠questions 数）→ `IllegalArgumentException`。

### 5.3 Repository（Android 依赖）

- 单例 `get(Context)`；持久化文件：`getFilesDir()/annotation_state.json`，**原子写**（先写 `.tmp` 再 rename），JSON 含版本号。读失败/损坏视为无数据（不崩溃）。
- `importContent(InputStream)`：读全部字节 → decode → parseAll → 校验每条记录**恰好 3 字段**且有 ≥1 行；否则 `ImportException("内容输入表格第 N 行列数为 X，应为 3 列")`；空文件 → `ImportException("内容输入表格为空")`。成功后暂存于内存（pending）。
- `importRule(InputStream)`：读全部字节 → decode → parseFirstRecord → 要求 ≥2 字段；`questions = fields[1..]` 原样（允许空字符串）；否则 `ImportException("规则输入表格首行至少需要 2 列（A 列占位 + 至少一个小题）")`；空文件 → `ImportException("规则输入表格为空")`。**不解析第二行及以后**。
- `hasPendingContent/hasPendingRule/pendingContentRows/pendingRuleQuestions/pendingRuleColumns`：供导入界面展示。
- `startAnnotation()`：两份暂存都必需；构造 answers（全 null）与 currentPage=0，持久化，清空暂存；缺失 → `ImportException("请先导入两份表格")`。
- 标注阶段：`pageCount()=content.size()`、`questionCount()=questions.size()`、`currentPage()`、`setCurrentPage(int)`（按范围夹取并立即持久化）、`contentRow(int)`、`questions()`（不可变）、`answer(int,int)`（1/0/null）、`setAnswer(int,int,Integer)`（立即持久化）、`pageStatus(int)`、`exportCsv()`（无数据抛 IllegalStateException）。
- `pageStatus`：全部小题已答 → COMPLETE；一个都没答 → NONE；否则 PARTIAL。
- 必须提供 `StateCodec`（纯 Java，org.json）用于 JSON 编解码以便 JVM 单测：`static String encode(AnnotationData)` / `static AnnotationData decode(String)`，JSON schema 自定但需版本字段。`AnnotationData` 为纯 Java 值对象（content 列表、questions 列表、answers、currentPage），放在 data 包。
- 线程安全：公开方法 `synchronized`（简单可靠即可）。

## 6. UI 契约

### 6.1 主题与配色（Lead 已钉 `colors.xml`，任何人不得改色值）

大面积区域必须中性：背景 `colorBackground=#F5F5F5`、卡片 `colorSurface=#FFFFFF`、文字 `colorTextPrimary=#212121`/`colorTextSecondary=#616161`、分隔线 `colorDivider=#E0E0E0`、按钮底 `colorButton=#EEEEEE`、描边 `colorButtonBorder=#BDBDBD`、选中 `colorSelected=#424242`（白字）。状态色（小面积使用）：蓝 `statusComplete=#1E88E5`/浅底 `statusCompleteFill=#E3F2FD`；绿 `statusPartial=#2E7D32`/浅底 `#E8F5E9`；红 `statusNone=#C62828`/浅底 `#FFEBEE`。主题 `Theme.Annotation`（已建，dev-ui-main 可细化，保持白平衡与 NoActionBar）。

### 6.2 ImportActivity（dev-ui-aux）

- 布局 `activity_import.xml`，固定 ID：`btn_pick_content`（按钮「导入内容输入表格」）、`tv_content_status`、`btn_pick_rule`（「导入规则输入表格」）、`tv_rule_status`、`tv_import_error`（默认 `GONE`，红字，显示错误原因）、`btn_start`（「开始标注」，两份都成功前 `enabled=false`）。
- 选文件：`ACTION_OPEN_DOCUMENT`，`setType("*/*")`，`EXTRA_MIME_TYPES = {"text/csv","text/comma-separated-values","text/plain","application/csv","application/octet-stream"}`；两个不同 requestCode。`openInputStream(uri)` → `Repository.importContent/importRule`。
- 成功后 `tv_*_status` 显示 `文件名 + "：已导入 28 行"` / `"...：已导入 3 个小题（4 列）"`。失败：`ImportException.getMessage()` 显示在 `tv_import_error`（同时重置该槽为未导入、`btn_start` 禁用）；`IOException` 显示「读取文件失败：…」。
- `btn_start` 点击：`repository.startAnnotation()` → 启动 `MainActivity` 并 `finish()`；异常则显示错误。
- 说明文字：首次使用需导入两份 CSV；数据仅保存在本机。
- 若已有数据误入此页（正常不会），直接跳转 MainActivity。

### 6.3 MainActivity（Lead 实现，dev-ui-main 提供布局/QuestionItemView）

- 启动逻辑：`Repository.get(this).hasAnnotationData()` 为 false → 启动 ImportActivity 并 `finish()`；否则绑定界面。
- 布局 `activity_main.xml` 固定 ID：`tv_page_indicator`（如「第 3 / 28 题」）、`btn_jump`（「题号」）、`btn_export`（「导出」）、`scroll_content`（ScrollView）、`card_seq`、`card_title`、`card_body`（3 个 TextView，卡片内）、`questions_container`（LinearLayout，动态加入小题）、`btn_prev`（「上一题」）、`btn_next`（「下一题」）、`tv_answered_progress`（可选，显示「已答 2/3」之类）。
- 每页：3 张同款卡片按 A→B→C 顺序显示该行三列原文（保留换行）；其下逐条显示规则表小题及作答控件；整页可纵向滚动（长正文）。
- 答案控件 `QuestionItemView`（dev-ui-main）：`bind(int questionIndex, String questionText, Integer value, OnAnswerChangedListener listener)`；显示小题文本与「是」「否」两个选项；点选 = 1/0，**再次点已选项 = 取消为 null**（未答）；必须设置 `contentDescription`：`"小题N 答案:是"` / `"小题N 答案:否"` / `"小题N 答案:未答"` 便于自动化测试与无障碍；可选显示小题序号。
- 导航：上一题/下一题（首/末页禁用）；题号按钮 → `startActivityForResult(QuestionGridActivity)`；答案变更/翻页后立即 `repository.setAnswer/setCurrentPage`（自动保存）并刷新指示器。
- 导出按钮：`ACTION_CREATE_DOCUMENT`（`text/csv`，建议名 `标注输出.csv`）→ 取得 URI 后写 `repository.exportCsv()` 的 UTF-8 字节；`openOutputStream(uri, "wt")`；写完 flush/close 后**回读该 URI 比对字节**；一致才显示「导出成功：<显示名>」；任何异常或比对不一致显示「导出失败：<原因>」。用 AlertDialog 显示结果（明确、不可错过）。导出失败不得报成功。
- 进度/状态：题号页所需状态由 `PageStatus.ordinal()` 数组传递（COMPLETE=0, PARTIAL=1, NONE=2）。

### 6.4 QuestionGridActivity（dev-ui-aux）

- 常量（骨架已定义，勿改名）：`EXTRA_PAGE_COUNT`、`EXTRA_STATUSES`（int[]，PageStatus.ordinal）、`EXTRA_CURRENT_PAGE`、`EXTRA_RESULT_PAGE`。
- 布局 `activity_question_list.xml`：标题「题号选择」、图例（蓝=已答完、绿=答了未答完、红=未答）、`GridView`（ID `grid_questions`，5 列，可滚动）。单元格 `item_question_cell.xml`：显示 1 起始题号；背景/描边/文字按状态用对应颜色（浅底 + 同色描边文字，保持白平衡）；当前页加明显标记（如加粗描边）。
- 点击格子：`setResult(RESULT_OK, Intent().putExtra(EXTRA_RESULT_PAGE, index))` 后 `finish()`；返回键 `RESULT_CANCELED`。
- 每个格子 `contentDescription`：`"第N题 已答完"` / `"第N题 答了未答完"` / `"第N题 未答"`。

### 6.5 其他 UI 要求

- 所有 Activity `screenOrientation="portrait"`（Manifest 已设）；状态栏/导航栏与背景同色，深色内容用 light bar（主题已设）。
- 中文界面；无网络；无危险权限（Manifest 不申请任何 permission）。
- 所有可点击控件都要有清晰反馈；不要依赖长按/隐藏手势实现必需功能。

## 7. 测试与验收（test-engineer 执行，Lead 复核）

单测（JVM，`gradle :app:testDebugUnitTest`）：
1. parseAll(sample content) = 28 行×3；逐字段与 Python csv 解析结果一致（用固定期望值/哈希）；第 27 行正文含 8 个换行且含连续空行。
2. parseAll 边界：CRLF/LF、BOM、UTF-16LE BOM、引号内逗号/换行/`""`、空行忽略、未闭合引号报错、非法 UTF-8 报错。
3. parseFirstRecord(sample rule) = 4 字段（B/C/D 即 3 题）；构造带 10 行垃圾后续行的文件仍需成功。
4. CsvExporter 精确文本：用 `content_input_sample.csv` + 规则样例 + 手工 answers 生成，逐字节断言（含 28 行、4 列、CRLF 结尾、未答留空）。
5. CsvExporter 转义：seq 含 `,` `"` 换行/空字符串；尺寸不符抛 IllegalArgumentException。
6. StateCodec encode→decode 往返等价（含 null 答案、长文本、多页）。

模拟器 E2E（x86_64 API 36，Python+adb 驱动；Lead 提供已安装 APK/环境）：
1. 首启 → 导入两份样例 → 开始标注成功。
2. 第 1 页三张卡片按序显示 **完整原文**（注意第 1 行自身就是说明长文，必须原样显示）。
3. 作答交互：是/否/再点取消；翻页、跳题；题号页三种颜色状态正确（截图取色 + contentDescription/dump 双重验证）。
4. 自动保存/恢复：答题后 `am force-stop` 再启动 → 回到同一页且答案在。
5. 长文页（第 27 行，374 字 8 换行）完整显示、换行正确、可滚动到底。
6. 导出：按本页答案用独立 Python 生成期望 CSV → 导出的文件（adb pull）逐字节相等（28 行、4 列、CRLF）。
7. 动态列数：合成「内容 3 行 + 规则 6 列」数据 → 小题=5、导出 6 列；再测合成「内容 5 行 + 规则 2 列」→ 小题=1、导出 2 列。
8. 异常导入：内容表 2 列/空文件/规则表 1 列 → 明确中文错误、不崩溃、不影响已导入槽位。
9. 白平衡：导入页/主页长文页/题号页截图，分别计算 ΣR:ΣG:ΣB，与 1:1:1 偏差 ≤3%（记录数值；超限报 Lead 调色）。
10. 权限：`adb shell dumpsys package` 确认无危险权限；SAF 导入导出全程无权限弹窗。
11. APK：`unzip -l` 无 `lib/`（纯 Java，架构无关）；`aapt2 dump badging` 无 native-code → 可在 aarch64 设备运行；用 `apkanalyzer`/`aapt2` 确认签名有效、minSdk/targetSdk 正确。
12. 旋转（应固定竖屏）、进程重启、页面跳转边界（第 1 页禁用上一题、最后页禁用下一题）、导出取消不报错等常规检查。

交付物：源码工程 + 已签名 release APK（universal/aarch64 兼容）+ 测试报告（含截图、白平衡数据、逐字节比对证据）+ README（构建方法）。

## 8. 已知陷阱（务必注意）

- 内容表前几行是**说明文字**但属于数据，不得过滤；`NO-` 开头不是判定条件。
- 规则表**第二行及以后必须忽略**，不能按键值对/校验整张表；构造的规则表第二行可能是任意垃圾内容。
- 导出列数 = 规则表列数（含 A），小题数 = 列数−1；不要写死 3 或 5。
- 样例输出文件与样例规则表列数不一致（5 vs 4），**样例输出仅作格式示意**，用户已确认按规则表动态导出。
- 换行显示：TextView 必须 `setText` 原文，不能用 HTML/markdown 转换；确保 `android:inputType` 等不影响。
- 白平衡：不要把大面积背景/按钮做成彩色；状态色小面积使用。
- 自动保存要原子写，避免进程被杀导致 JSON 半截损坏。
- SAF URI 写入用 `"wt"` 模式截断，写完必须回读校验。
- 首次导入是两阶段：两份都成功后才能开始；一份失败不影响另一份已成功状态。

---
# v1.1 增补契约（2026-11-30，用户新增需求）

> 用户原话：「加个本地翻译按钮和导入已标注数据功能,翻译只做中英翻译就行」
> 用户 2026-11-30 已确认的三项决策：
> 1. **翻译引擎 = 离线词典直译**（CC-CEDICT 词库 + 最长匹配分词，纯 Java，APK 仅 +约 6~10MB、瞬时、零权限、无 native 库；质量是逐词/短语直译，长句不流畅，仅供辅助理解）。不做网络翻译、不做神经模型。
> 2. **翻译交互 = 顶栏「翻译」按钮 + 弹窗**，自动识别方向（中文→英文 / 英文→中文），弹窗显示译文、可复制。
> 3. **导入已标注数据 = 主界面入口 + 严格校验后回填**：导入之前导出的输出格式 CSV，按行序回填；校验行数/列数/序号/取值；成功后覆盖当前答案、自动保存、可继续标注。

## v1.1-R16：本地词典翻译（中英互译，离线）

### 资产（`app/src/main/assets/translate/`）
- `zh_en.tsv.gz`：gzip 压缩 UTF-8 TSV，每行 `简体词条<TAB>英文释义`；释义 = 该词条前 1~3 条英文短义，以 `; ` 连接；按词条升序、去重、确定性生成（同一输入字节稳定）。
- `en_zh.tsv.gz`：每行 `英文词条（小写）<TAB>简体中文释义`；释义 = 最多 3 个中文义项，以 `；` 连接；由 CC-CEDICT 的英文 def 反向索引生成（整条 def 去 `to ` 前缀；另可含 1~3 词短语）；按词条升序、去重、确定性。
- `NOTICE.txt`：CC-CEDICT 来源（MDBG、镜像仓库）、许可 CC BY-SA 4.0、生成脚本与生成日期、两个词表条目数。
- 体积目标：两个 gz 合计 ≤ 8MB（实际约 3~6MB）；APK 增量 ≤ 12MB。

### 词库生成脚本 `tools/build_translate_dict.py`
- 输入：`tools/dict-src/cedict_raw.txt`（CC-CEDICT 原始 txt；缺失时支持 `--download` 从 `https://raw.githubusercontent.com/rhcarvalho/cedict/main/cedict_1_0_ts_utf-8_mdbg.txt` 或 codeload tarball 获取）。
- 输出：上述两个 `.tsv.gz` + `assets/translate/NOTICE.txt`。
- 支持 `--self-test`（解析/确定性/样例翻译查询自检）与 `--check`（重新生成并与现有 assets 逐字节比对，确认未漂移）。
- 脚本只用 Python 标准库；不把 10MB 原始词典打进 APK（原始文件保留在 `tools/dict-src/`，gitignore）。

### 运行期纯 Java 逻辑（data/translate 包，无 Android 依赖的部分必须可 JVM 单测）
- `DictionaryTranslator`：
  - `public static final int DIR_ZH_EN = 1; public static final int DIR_EN_ZH = 2;`
  - `public DictionaryTranslator(Map<String,String> zhEn, Map<String,String> enZh)`
  - `public static int detectDirection(String text)`：统计 CJK 字符数 c 与 ASCII 字母数 l；二者皆 0 → `IllegalArgumentException("没有可翻译的文本")`；c >= l → ZH_EN，否则 EN_ZH（c>0,l>0 时按数量比较；相等归 ZH_EN）。
  - `public static String directionLabel(int dir)` → `"中 → 英"` / `"英 → 中"`。
  - `public String translate(String text)`：空白输入抛 `IllegalArgumentException("没有可翻译的文本")`。
    - **中→英**：按行保留段落；每段用正向最大匹配（词典键长度 1..8 个字符；最长优先；词典未命中则单字符原样保留）得到 token 序列；命中 token 输出其英文释义（首位释义优先，`; ` 连接的释义整体输出），未命中中文 token 原样；token 之间以空格连接；随后整理标点空格（` , . ; : ! ? ) ]` 前不加空格、`( [` 后不加空格），连续空格折叠；保留原文换行/空行结构。
    - **英→中**：按行保留段落；用正则 `[A-Za-z][A-Za-z'’-]*` 提取英文词、其余为分隔；对连续英文词尝试 4→1 词短语（小写、去尾部标点）匹配 en_zh 词典（最长优先），命中输出中文释义，未命中保留原词；英文标点 `, . ; : ! ?` 转 `，。；：！？`（其余标点原样）；拼接规则：中文与中文之间无空格，中文与英文/数字之间 1 空格，英文单词之间 1 空格。
  - 结果确定性：同一输入、同一词典 → 同一输出。
- `TranslateDictionaryLoader`（Android 依赖）：`static DictionaryTranslator load(Context ctx) throws IOException`：从 assets 读两个 gz TSV 构建 Map；进程内缓存；缺失/损坏抛 IOException（UI 显示「本地词典加载失败：…」）。
- 词库加载/翻译必须在**后台线程**执行，主线程只更新 UI。

### UI 契约
- `res/layout/activity_main.xml` 顶栏新增固定 ID：
  - `btn_translate`（文本「翻译」）
  - `btn_more`（文本「⋯」或「更多」，打开 PopupMenu，含菜单项「导入已标注数据」）
  - 顶栏按钮顺序建议：`翻译`、`题号`、`导出`、`⋯`；1080px 宽需放得下（按钮高度仍 48dp，风格与既有工具按钮一致，中性色）。
- 新增 `res/layout/dialog_translate.xml`：固定 ID `tv_translate_title`、`sv_translate`（ScrollView）、`tv_translate_result`（TextView，可选文本、可滚动，保留换行）。弹窗为中性浅色、白底、无彩色大面积。
- 点击「翻译」：取当前页三张卡片文本（seq/title/body），跳过全空卡片，按 `\n\n` 连接；全空 → Toast「当前页没有可翻译的文本」；自动检测方向；后台加载词典并翻译；翻译期间按钮禁用；完成后 AlertDialog（custom view）：
  - 标题 `本地翻译 · <方向>（词典直译）`，例如「本地翻译 · 中 → 英（词典直译）」；
  - 正文 = 译文；附注「离线词库直译，仅供辅助理解」；
  - 按钮：`关闭`、`复制译文`（复制到剪贴板并 Toast「译文已复制」）。
  - 翻译失败/加载失败 → AlertDialog「翻译失败：<原因>」。
- 不加任何权限、不联网；弹窗/按钮保持白平衡（与既有页面一致）。

## v1.1-R17：导入已标注数据

### 入口与流程
- MainActivity 顶栏 `btn_more` → PopupMenu → `action_import_answers`「导入已标注数据」。
- 若当前已有任一答案：先弹确认「将用所选 CSV 覆盖当前全部答案（已答 X 个），继续？」，取消则不做任何事。
- 文件选择：`ACTION_OPEN_DOCUMENT`，MIME 同导入页（`*/*` + EXTRA_MIME_TYPES 五种）。
- 后台线程读取 → 解析 → 校验 → `Repository.applyImportedAnswers(...)` → 主线程刷新界面并弹结果。
- 成功弹窗：「导入成功：28 行答案，其中未答 6 个」；失败弹窗：「导入已标注数据失败：<中文原因>」，且**当前答案保持不变**。

### 校验规则（全部通过才写入，任一失败整体拒绝）
1. 行数 == 当前内容表行数：否则 `已标注数据行数为 N，与当前内容表 M 行不一致`。
2. 每行字段数 == 1 + 小题数：否则 `第 N 行列数为 X，应为 Y 列`。
3. 第 1 个字段（序号）与内容表第 N 行 `ContentRow.seq` **完全相等（原样字符串）**：否则 `第 N 行序号与内容表不一致`。
4. 其余字段仅允许 `1` / `0` / 空字符串：否则 `第 N 行第 M 个答案只能为 1、0 或空，实际为「X」`。
5. 文件为空/编码错误/CSV 结构错误：沿用既有中文错误文案（`已标注数据为空`、`文件不是有效的 UTF-8/UTF-16 文本`、`第 N 行：字段引号未闭合` 等）。

### 数据层
- 新增纯 Java 可单测类 `data/AnnotatedAnswersImporter`：
  `public static List<List<Integer>> parseAndValidate(List<List<String>> records, List<ContentRow> content, int questionCount) throws ImportException`
- `Repository` 新增：`public synchronized void applyImportedAnswers(List<List<Integer>> answers) throws ImportException`（尺寸/取值再校验；原子替换并立即持久化；失败抛 ImportException 且不改内存状态）。成功后 `pageStatus`/`exportCsv` 立即反映新答案。

## v1.1 验证要求（在既有 27 步回归之外新增）
- 单测：
  - `DictionaryTranslator`：方向检测（纯中/纯英/混排/空）、中→英最长匹配与词典未命中保留、英文释义拼接、英→中单词/短语/未命中、标点转换、段落/空行保留、确定性、空白输入异常。
  - `AnnotatedAnswersImporter`：合法导入；行数不符/列数不符/序号不符/非法取值（2、空格、中文）四类错误文案与行号；空记录表。
  - `build_translate_dict.py --self-test` / `--check` 通过；词表条目数与 notice 一致。
- E2E：
  1. 样例中文数据：第 1 页点「翻译」→ 弹窗标题含「中 → 英」、译文非空且含拉丁字母、可滚动、复制按钮可用（剪贴板校验可选）、关闭正常；长文第 27 页翻译同样不崩。
  2. 合成英文数据（如 2 行英文内容 + 2 列规则）：点「翻译」→ 标题含「英 → 中」、译文含 CJK。
  3. 导入已标注：导出当前 CSV（若干答案）→ 改动答案/清空 → 菜单「导入已标注数据」→ 选该 CSV → 成功弹窗、答案/进度/题号页状态恢复、force-stop 重启后仍在。
  4. 错误场景：行数不符、列数不符、非法值（如 `2`）、序号被篡改 → 均弹明确错误且答案不变。
  5. 取消（返回键/取消选择）→ 无提示、无变化。
  6. 回归：v1.0 的 27 步 E2E 全部继续 PASS；导出逐字节格式不变。
  7. APK：仍无任何 permission、无 native 库、signature 有效、minSdk 26/targetSdk 34；新增翻译弹窗/菜单截图白平衡 ≤3%。
- 交付：versionCode=2 / versionName="1.1"；APK 更新到 `dist/敏感数据标注-v1.1-release.apk`；README/测试报告/追溯矩阵更新（R16/R17）；CC-CEDICT 许可与来源注明。

---
# v2.0 增补契约（2026-12-01：神经网络翻译版本）

> 用户原话：「好的,做一个神经网络翻译的版本」；2026-12-01 已确认两项决策：
> 1. **A. 双向神经网络翻译**（中→英 + 英→中，离线，零权限；APK 约 250MB）；v1.1 词典版 APK 保留在 dist 对照。
> 2. **保留词典引擎作为自动回退**：NMT 不可用/加载失败时自动回退词典直译并明确提示。
>
> 目标：把 v1.1「词典直译」升级为 **离线神经机器翻译（opus-mt int8 ONNX + onnxruntime-android，纯本地推理）**，其余功能（问卷、导出、导入已标注、白平衡、零权限）不变。

## v2.0-R18：离线神经网络翻译

### 模型与资产（已由 Lead 落盘，勿改动）
- `app/src/main/assets/translate/nmt/{zh_en,en_zh}/encoder.onnx`、`decoder.onnx`：opus-mt 量化 int8 ONNX（编码器 52,899,742 B + 合并解码器 60,212,804 B / 方向；sha256 见 `tools/nmt-src/SOURCES.md`）。**必须配置 `noCompress ['onnx']`**，APK 内以未压缩 asset 存储。
- `app/src/main/assets/translate/nmt/{zh_en,en_zh}/vocab.bin`：由 `tools/build_nmt_assets.py` 从 `tools/nmt-src/<dir>/tokenizer.json`（65001 词表 Unigram）生成；二进制格式：
  ```
  magic "NMTV"(4B) + version=int32=1
  int32 vocabSize(65001), int32 eosId(0), int32 unkId(1), int32 padId(65000),
  int32 decoderStartId(65000), int32 numLayers(6), int32 numHeads(8), int32 headDim(64),
  int32 hiddenSize(512), int32 maxPieceLen
  then vocabSize × { int32 byteLen, byte[byteLen] utf8 piece, float32 score }   （按 id 升序）
  ```
  小端；确定性生成；`--check` 逐字节校验。
- `app/src/main/assets/translate/NMT-NOTICE.txt`：来源/许可（中→英 CC-BY-4.0；英→中 Apache-2.0；原始模型 Helsinki-NLP，ONNX 转换镜像 Xenova/opus-mt-*）+ sha256 + tokenizer 说明。
- v1.1 词典 assets（`translate/*.tsv.gz`）**保留**用于回退。

### 纯 Java tokenizer（`data/translate/tokenizer/`，无 Android 依赖）
- `NmtVocab`：`static NmtVocab load(InputStream) throws IOException`；`encode(String) -> int[]`（**身份归一化**，与 HF tokenizers 该 tokenizer.json 的 `normalizer=null` 等价；按空白切分后每词前加 `▁`；Unigram Viterbi（按 Unicode code point，未覆盖字符用 unk=1，score=minScore-10）；**末尾追加 eos(0)**）；`decode(int[]) -> String`（跳过 0/1/65000；`▁`→空格；trim）；暴露 `size/eosId/unkId/padId/decoderStartId`。
- `TextSegmenter`：`splitParagraphs(String) -> List<String>`（按 `\n`，丢弃纯空白段）；`splitSentences(String) -> List<String>`（按 `。！？!?；;` **及 ASCII 句点 `.`** 句末切分且保留标点/收尾引号括号；单句 >300 字符再按 `，,、` 或硬切，保证单元 ≤300 字符；小数点也会被切分，可接受）；`joinSentences(List<String>, boolean zhToEn)`（zhToEn: 单空格连接；否则直接拼接）。
- Python 参考实现 `tools/nmt_reference.py`：用 `onnxruntime` + `tokenizers` 复刻同样的分词/分段/解码（greedy + no-repeat-3），用于生成 fixture 与 E2E 期望译文；`tools/build_nmt_assets.py` 负责 vocab.bin 与 fixture 生成、`--check`。
- tokenizer 必须通过 fixture 验证：对 `tools/nmt-fixtures/` 中所有字符串，Java encode 的 id 数组与 Python **完全一致**（含样例长文/全角标点/中英混排/emoji/空白）。

### 推理引擎（`data/translate/nmt/`，Android）
- `NmtTranslator`：`NmtTranslator(Context)`；`translate(String text, int direction, ProgressListener) throws TranslationException`；`ProgressListener { void onProgress(String stage, int done, int total); boolean isCancelled(); }`；线程不安全（调用方保证后台线程 + 串行）。
- 模型加载：从 assets 读 encoder/decoder 为 byte[] → `OrtEnvironment`/`OrtSession`（`OrtSession.SessionOptions`：`setOptimizationLevel(ALL_OPT)`、`setIntraOpNumThreads(min(4, availableProcessors))`）；**按方向懒加载并缓存 session**；加载失败抛 `TranslationException("离线翻译模型加载失败：…")`。
- 推理（已验证的 Python 参考参数，必须照此实现）：
  - encoder 输入：`input_ids` int64[1,L]、`attention_mask` int64[1,L]（全 1）；输出 `last_hidden_state` float32[1,L,512]。
  - decoder（`decoder_model_merged`）：输入 `encoder_attention_mask` int64[1,L]、`input_ids` int64[1,1]、`encoder_hidden_states` float32[1,L,512]、`past_key_values.{0..5}.{decoder,encoder}.{key,value}` float32、`use_cache_branch` bool[1]。
  - 第 1 步：所有 past 为 **零长 [1,8,0,64]**、`use_cache_branch=false`；后续：past decoder 取上一步 `present.*`，**past encoder 固定为第 1 步输出的 present encoder KV（pinned，勿被后续步骤覆盖）**，`use_cache_branch=true`。
  - 贪心解码：logits[0,0,:] argmax；**no-repeat-3-gram 屏蔽**（若生成的最后 2 个 token 与之前某相邻 2 token 相同，则屏蔽其后继 token 的 logits）；遇到 eos(0) 停止；`maxNewTokens = min(256, max(16, srcTokenCount*3+8))`。
  - 段级翻译：先 `splitParagraphs`→`splitSentences`，逐句 translate，按方向 join；句间进度回调（done/total）；取消时在每次 token 步进/句间检查并抛 `TranslationException` 或返回取消（定义：取消抛 `TranslationException("已取消")`，由 UI 识别特殊处理，不弹失败框）。资源：每步及时 close OnnxValue；encoder KV 保持到句末。
- 预期性能（本机 x86_64 参考）：短句 ~0.1–0.5s；样例第 1 页三卡片 ~1–3s；第 27 页长文（约 5 个句单元）~6–15s（模拟器）；首次额外模型加载数秒。以实测为准。
- 失败/回退：NMT 任何异常 → MainActivity 自动回退词典直译（`TranslateDictionaryLoader`），并明确提示「神经网络翻译不可用，已回退词典直译」。

### UI（MainActivity + dev-ui-main 布局）
- `res/layout/dialog_translate_progress.xml`：固定 ID `pb_translate_progress`（水平 ProgressBar）、`tv_translate_progress`、`btn_translate_cancel`（取消）；中性浅色、白平衡。
- 翻译流程：点「翻译」→ 空文本 Toast → 检测方向 → **进度对话框**（不可取消返回键，可点「取消」按钮）→ 后台 NMT → 回调更新 `tv_translate_progress`（「正在加载离线翻译模型（首次约需数秒）…」/「正在翻译…（i/n 句）」）→ 完成关闭进度框，弹结果对话框（复用 `dialog_translate.xml`）：
  - 标题 `本地神经翻译 · <方向>`；附注 `离线神经网络翻译（opus-mt），不联网，仅供辅助理解`；按钮「复制译文/关闭」。
  - 取消：关闭进度框 + Toast「已取消翻译」。
  - NMT 失败回退词典（仅捕获 `TranslationException`：模型加载/推理失败）：标题沿用 `本地翻译 · <方向>（词典直译）`，弹窗附注与 Toast 明确显示「神经网络翻译不可用，已回退词典直译」；词典也失败或发生 OOM 等非受检错误 → 「翻译失败：…」（不崩溃）。
- 新增/修改 strings（dev-ui-main）：`main_translate_nmt_title`（本地神经翻译 · %1$s）、`main_translate_nmt_note`、`main_translate_dict_title`（本地翻译 · %1$s（词典直译））、`main_translate_dict_note`、`main_translate_fallback_note`、`main_translate_model_loading`、`main_translate_progress`（…（%1$d / %2$d 句））、`main_translate_cancel`、`main_translate_cancelled`、`main_translate_toast_fallback`。
- 其他 UI 不变（顶栏/结果弹窗/复制/关闭/自动判向）。

### 构建与 Manifest
- `app/build.gradle`：`implementation 'com.microsoft.onnxruntime:onnxruntime-android:1.20.0'`；`defaultConfig.ndk.abiFilters = ['arm64-v8a','x86_64']`；`androidResources.noCompress += ['onnx']`；`versionCode=3`、`versionName="2.0"`。
- `AndroidManifest.xml`：`android:largeHeap="true"`。
- 仍**零 uses-permission、不联网**；APK 从纯 dex 变为含 ORT 原生库（arm64-v8a + x86_64），**aarch64 支持不变**（arm64 原生库 + 纯 Java 逻辑）。
- 交付：`dist/敏感数据标注-v2.0-release.apk`（约 258.42 MiB = 270.98 MB 十进制；E2E 体积断言按 MiB 区间 [250,270]）；v1.0/v1.1 APK 保留。

### 验证要求（v2.0）
- 单测（新增）：NmtVocab encode/decode 与 Python fixture 全等；TextSegmenter 分段/切句/长度上限/join；总计 ≥ v1.1 的 76 + 新增 ≥ 20。
- E2E：
  1. 首次点翻译：进度框出现（含加载/翻译阶段文案），完成后结果对话框标题「本地神经翻译 · 中 → 英」；译文与 `tools/nmt_reference.py`（ORT 1.20.0 固定版本）生成的期望做**高质量比对**；示例第 1 页。
     > **跨平台数值差异说明（实测）**：int8 量化模型在 Android x86_64 ORT 1.20 与桌面 linux-x64 ORT 1.20 上存在 ULP 级浮点差异，个别 near-tie 步会翻转 greedy token，导致**同一个 Java 引擎在模拟器与桌面参考译文的措辞级差异**（不是分词/分段/KV 错误：ids 与分段完全一致）。因此 E2E 对 zh→en 长文本断言采用「字符级相似度阈值 + 结构断言 + 同设备重复确定性」，而不是逐字相等：样例第 1 页相似度 ≥0.78（最终 ORT1.20 expected 下实测 0.9193）、第 27 页 ≥0.85（实测 0.9564）；英→中短文本在本模拟器上可逐字一致（实测 1.0），断言相似度 ≥0.95 并记录 exact。真机 arm64 亦可能有措辞级差异，跨设备不承诺逐字一致。
  2. 第 27 页长文：进度可见、最终译文达到相似度阈值（≥0.85）、可关闭（超时放宽，记录耗时）。
  3. 取消：翻译中立即点取消 → 进度框关闭、Toast「已取消翻译」、无结果框、页面不变。
  4. 英→中：合成英文数据 → 标题「英 → 中」、译文相似度 ≥0.95（本模拟器实测逐字一致 1.0）。
  5. 词典回退：代码审查 + （可选）调试注入；报告如实标注覆盖方式。
  6. 回归：v1.0 27 步 + v1.1 导入已标注 12 步必须 PASS；导出逐字节不变。
  7. APK：`unzip -l` 有 `lib/{arm64-v8a,x86_64}/libonnxruntime.so`（无其他 ABI）、仍无权限、签名有效、versionCode=3/versionName=2.0、size 约 250–270MB；白平衡全部截图 ≤3%（新增进度框也测）。
  8. 性能记录：首次模型加载耗时、第 1 页/第 27 页翻译耗时（模拟器）。
- 报告：更新 `docs/test-report.md`（v2.0 章节）；`docs/spec-audit.md` 由独立审计复核；README/追溯矩阵更新 R18。
