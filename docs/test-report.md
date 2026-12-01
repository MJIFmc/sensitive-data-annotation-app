# 敏感数据标注 APP — 测试报告（定稿）

> 执行者：**test-engineer**（独立测试，未修改任何 app 源码/res/构建文件）
> 权威契约：`SPEC.md` §2 需求清单 / §5 数据层契约 / §6 UI 契约 / §7 测试与验收 / §8 陷阱
> 被测二进制：`app/build/outputs/apk/release/app-release.apk`（= `dist/敏感数据标注-v1.0-release.apk`）
> 测试时间：2026-11-29 23:26 – 2026-11-30 00:16（Asia/Shanghai）
> 结论：**全部测试项 PASS（JUnit 41/41、E2E 27 步/27 PASS、APK 5/5、白平衡最大偏差 2.09% ≤3%）；未发现 APP 缺陷。** 验证缺口见 §11（如实标注）。
>
> **v1.1 增补（2026-12-01）**：新增 R16 本地词典翻译 / R17 导入已标注数据两项功能。**v1.0 以上全部章节与原结论保留**；
> v1.1 结论摘要见 §0b，完整增补测试报告见文末「**v1.1 增补测试报告**」。
> v1.1 被测二进制：`app-release.apk` = `dist/敏感数据标注-v1.1-release.apk`，3,818,641 B，sha256 `307eedc0…`（versionCode=2 / versionName=1.1）。

---

## 0. 结论摘要 — v1.0（保留原结论）

| 验证维度 | 结论 | 关键数字 | 证据 |
|---|---|---|---|
| 单元测试（SPEC §7.1–7.6，官方 Gradle） | **PASS** | **41 tests / 0 failures / 0 errors / 0 skipped**（CsvParser 23 + CsvExporter 9 + StateCodec 9） | `app/build/test-results/testDebugUnitTest/*.xml`、`app/build/reports/tests/testDebugUnitTest/index.html` |
| E2E 主流程（§7.1–7.6、7.9、7.12） | **PASS** | 16/16 步 PASS | `docs/artifacts/e2e_results_primary.json` |
| E2E 动态列数（§7.7） | **PASS** | 5/5 步 PASS；两种合成数据集导出逐字节一致 | `docs/artifacts/e2e_results_dynamic.json` |
| E2E 异常导入（§7.8） | **PASS** | 5/5 步 PASS；3 种异常的中文错误文案原文 | `docs/artifacts/e2e_results_invalid.json` |
| APK 交付（§7.10–7.11） | **PASS** | 5/5 检查 PASS；51,952 B、单 `classes.dex`、无 `lib/`、零权限、release 自签名有效 | `docs/artifacts/verify_apk_release.json`、`e2e_results_apk.json` |
| 白平衡（R11 / §7.9） | **PASS** | ΣRGB 最大通道偏差：导入页 0.00%、主页 0.00%、长文页 0.00%、题号页 2.02%（阈值 3%） | `docs/screenshots/01,02,05,06*.png`、§6 |
| 导出逐字节（§7.6） | **PASS** | 主流程 650 B sha256 `1dfeb8cb…`；dyn6 35 B `9d77a759…`；dyn2 32 B `4c04a3dd…`（期望=实际） | §7 |
| 合计 E2E | **PASS** | 4 flow / 27 步 / 0 FAIL / 0 BLOCKED | `docs/artifacts/e2e_results_*.json` |
| **APP 缺陷** | **0 个**（测试脚本缺陷 4 个已修复，见 §12） | — | — |

---

## 0b. v1.1 结论摘要

| 验证维度 | 结论 | 关键数字 | 证据 |
|---|---|---|---|
| 单测（v1.1 新增 35 + v1.0 41，官方 Gradle） | **PASS** | **76 tests / 0 failures / 0 errors**（CsvParser 23 + AnnotatedAnswersImporter 16 + CsvExporter 9 + StateCodec 9 + DictionaryTranslator 19） | `app/build/test-results/testDebugUnitTest/*.xml`、`docs/artifacts/unit_tests_v11_prelim_javac.txt` |
| 词库资产/生成脚本只读校验 | **PASS** | `--self-test` 33 项 PASS；`--check` 3 个文件逐字节一致；zh_en 121,454 条 / en_zh 79,997 条；合计 3,748,022 B = 3.57 MiB ≤ 8MB | `docs/artifacts/translate_dict_check.txt` |
| E2E 翻译 R16（`translate` flow） | **PASS** | **6/6 步**；中→英（第 1 页 7003 字 / 第 27 页长文 13,542 字，标题含「中 → 英」、含拉丁字母、可滚动、复制/关闭正常）；英→中（合成英文数据，标题含「英 → 中」、含 CJK） | `docs/artifacts/e2e_results_translate.json`、截图 `13–15` |
| E2E 导入已标注 R17（`import_annotated` flow） | **PASS** | **12/12 步**；导出基准 649 B → 改/清 3 处答案 → 导入成功弹窗「已导入 28 行答案，其中未答 81 个」→ 答案/进度/题号页恢复 → 重启保持；4 类错误文案精确且答案不变；取消无提示无变化 | `docs/artifacts/e2e_results_import_annotated.json`、截图 `16–23` |
| v1.0 全量回归 | **PASS** | **27/27 步**（apk 1 + primary 16 + dynamic 5 + invalid 5），导出逐字节格式与 v1.0 相同（主流程 650 B `1dfeb8cb…`、dyn6 35 B `9d77a759…`、dyn2 32 B `4c04a3dd…`） | `docs/artifacts/e2e_results_v11_regression.json` |
| 白平衡（v1.1 新增截图） | **PASS** | 翻译弹窗 13/14/15 = **0.00%**；导入菜单/弹窗 16–22 = **0.00%**；v1.0 回归题号页仍 2.02% ≤3% | `docs/screenshots/13–23*.png`、`e2e_summary_v11.md` |
| APK v1.1 交付（§7.10/7.11 与 R16 体积/许可） | **PASS** | 3,818,641 B、sha256 `307eedc02cea46cd78c4ebe14277ff521cdd64cabe1c3f8df00f1cdc3c8fc8ce`，**build = dist = 设备实装**；versionCode=2/versionName=1.1；单 `classes.dex`、无 `lib/*.so`、零权限、release 自签名有效；词库 assets 3 项已打包；较 v1.0 **+3,766,689 B = 3.59 MiB ≤12MB** | `docs/artifacts/verify_apk.json`、`apk_v11_v2_readonly_check.txt` |
| 合计 E2E（v1.1 新增 + v1.0 回归） | **PASS** | **45/45 步，0 FAIL / 0 BLOCKED**（translate 6 + import_annotated 12 + regression 27） | `docs/artifacts/e2e_summary_v11.md` |
| **APP 缺陷（v1.1）** | **0 个**；构建期 assets `.gz` 打包问题在交付前发现并修复（首版未交付）；测试脚本自身 2 个新问题已修复复测（见 §V7） | — | — |

---

## 1. 测试环境与交付物

| 项 | 值 |
|---|---|
| 项目根 | `~/annotation-app` |
| 模拟器 | `emulator-5554`，x86_64，**API 36 / Android 16**，`sdk_gphone64_x86_64`，1080×2400 @420dpi，en-US，动画关闭、常亮（Lead 配置） |
| adb | `$ANDROID_HOME/platform-tools/adb`（ANDROID_HOME=`$ANDROID_HOME`） |
| aapt2 / apksigner | build-tools **36.0.0** |
| JDK（构建/单测） | `/usr/lib/jvm/java-17-openjdk-amd64`（官方 Gradle）；测试工具自检用 `javac --release 17` |
| Python（测试工具） | Python 3.14.4（全部工具仅标准库；Pillow 12.1.1 仅作 PNG 解码快速路径，缺失时自动退回内置解码器） |
| 交付 APK | `app/build/outputs/apk/release/app-release.apk`，**51,952 B**，sha256 `3121c1642be7d8fbc00cae14f538e59ea61cd402bea47363f4e9c7e23276e8b8` |
| 交付副本 | `dist/敏感数据标注-v1.0-release.apk`，sha256 同上（逐字节一致） |
| 设备实际安装物 | `/data/app/…/base.apk`，sha256 `3121c164…e8b8` **与交付 APK 完全一致** → E2E 实测的就是交付二进制 |
| 包名 | `com.mjif.datannotation`，versionCode 1 / versionName 1.0 |

---

## 2. 单元测试（SPEC §7.1–7.6，官方 Gradle 报告）

执行：Lead 统一执行 `gradle :app:testDebugUnitTest`（避免 Gradle 锁冲突），结果 **BUILD SUCCESSFUL**。
报告：`app/build/test-results/testDebugUnitTest/*.xml`、`app/build/reports/tests/testDebugUnitTest/index.html`。

| 测试类 | 测试数 | Failures | Errors | 覆盖内容 |
|---|---|---|---|---|
| `CsvParserTest` | **23** | 0 | 0 | 样例内容表 28 行×3 列**逐字段**与 Python `csv` 结果一致；第 1/2/3/5 行说明文字保留；第 27 行 374 字符/8 换行/连续空行；BOM/UTF-16LE/UTF-16BE/非法编码；引号内逗号·CRLF·`""`；空行忽略；未闭合引号带 1 起始物理行号报错；`parseFirstRecord` 首记录 4 字段、后续 10 行垃圾（含未闭合引号）忽略；fixture manifest 校验 |
| `CsvExporterTest` | **9** | 0 | 0 | 样例内容+规则+固定答案导出与独立 Python oracle **逐字节相等**（28 行×4 列、CRLF 含末行、无 BOM/表头、未答空字段、seq 含逗号行加引号）；`"`→`""`、换行/CR/空串转义；动态 6 列与 2 列；尺寸不符/非法答案抛 `IllegalArgumentException`；空 content→空串 |
| `StateCodecTest` | **9** | 0 | 0 | `AnnotationData`↔JSON 往返：28 行×3 题、null 答案保真、8 换行长文本保真、多页 currentPage(0/1/13/27)、version 字段、损坏/版本不符 JSON 抛 `IllegalArgumentException`、构造尺寸校验、currentPage 夹取 |
| **合计** | **41** | **0** | **0** | — |

测试数据独立性：`app/src/test/resources/testdata/` 内固定夹具由 `tools/gen_fixtures.py` 从用户三份原始 CSV 生成；`python3 tools/gen_fixtures.py --check` 复核 8 个夹具未漂移；`export_expected.csv`(700 B, sha256 `33ae605d…`) 与独立 Python 参考实现逐字节一致。
（阶段 A 曾用 `javac + JUnitCore` 对 dev-data 实现做预验证，记录于 `docs/artifacts/unit_tests_prelim_javac.txt`；期间修正 2 处**测试期望笔误**，非实现缺陷；官方数字以本节为准。）

---

## 3. E2E 方法与独立 oracle

- **驱动**：`tools/ui.py` = adb + `uiautomator dump`（纯 shell 输入），无 instrumentation、无白盒注入；`tools/e2e_driver.py` 执行 4 个 flow。API 36 的 `uiautomator dump` **只含视口内节点**，驱动对“小题数/答案状态”采用**滚动采集并集**（`collect_question_states`/`locate_question`），卡片长文本断言不受影响（TextView 文本完整）。
- **真实 SAF**：导入走系统选择器 `ACTION_OPEN_DOCUMENT`（点击真实文件），导出走 `ACTION_CREATE_DOCUMENT` 写入 `/sdcard/Download/`，**未绕过 SAF、未直接写 app 私有目录**。DocumentsUI 为 en-US（`com.google.android.documentsui`），驱动按英文/中文文案双白名单 + 控件类别定位。
- **答案记录**：E2E 每次点选后从 UI 重新读取 `contentDescription` 校验并记录答案矩阵；导出前用该矩阵生成期望文件（答案 JSON 同时落盘，见 `docs/artifacts/export_*_answers.json`）。
- **独立 oracle**：`tools/gen_expected.py` 用 Python 标准库 `csv` 独立重实现 SPEC §5 解析/导出（不 import 任何 app 代码），支持 `--verify` 逐字节 diff；E2E 还额外用 Python `csv` 回读实际导出做行数/列数/seq 校验。
- 失败自动保留证据：截图 + UI dump + traceback；每一步记录耗时、断言数据、证据路径。

---

## 4. SPEC §7 逐项验收结果

| # | SPEC §7 验收项 | 结果 | 关键证据/输出 |
|---|---|---|---|
| 1 | 首启 → 导入两份样例 → 开始标注成功 | **PASS** | 首启进入导入页「导入内容输入表格/开始标注(禁用)」；SAF 导入内容表后状态 `content_input_sample.csv：已导入 28 行`；导入规则表后 `rule_input_sample.csv：已导入 3 个小题（4 列）`；开始标注启用 → 第 1 页。截图 `docs/screenshots/01_import_page.png`、`02_main_page1.png`；dump `docs/artifacts/01_import_page.xml` |
| 2 | 第 1 页三张卡片按序显示**完整原文**（含第 1 行说明长文） | **PASS** | `card_seq/card_title/card_body` 文本与内容表第 1 行 A/B/C **逐字相等**；三卡 y 坐标递增（seq<title<body）；第 1 行 A 列 69 字说明长文原样、B/C 列说明文字原样。`docs/artifacts/02_main_page1.xml` |
| 3 | 是/否/再点取消；翻页、跳题；题号页三色状态 | **PASS** | 小题1：是→1、再点是→未答、否→0、再点否→未答、再点是→1；第 1 页最终 {1:是,2:否,3:是}；上一题/下一题与第 2 页原文；题号页 contentDescription：`第1题 已答完`、`第2题 未答`、`第3题 答了未答完`，截图取色分类 margin 12.0/14.4/13.1/16.0（依次为 04 蓝=已答完 / 04 红=未答 / 05 绿=答了未答完 / 05 蓝当前页加粗）。`docs/screenshots/03_main_page1_answered.png`、`04_grid_initial.png`、`05_grid_states.png`；dump `04/05_grid*.xml` |
| 4 | force-stop 后恢复同页且答案在 | **PASS** | 第 27 页 `am force-stop` → 重启后仍 `第 27 / 28 题`；第 1 页答案 {1:是,2:否,3:是} 恢复；第 3 题仍「答了未答完」 |
| 5 | 第 27 行 374 字/8 换行完整显示、换行正确、可滚动 | **PASS** | `card_body` 文本与原文**逐字相等**（374 字符、8 个换行、含连续空行）；期望/实际文本工件均 1044 B 且 `cmp` 相同；滚动后正文节点 y 716→299（滚出视口），三个小题滚动后全部可达。`docs/screenshots/06_long_page_top.png`、`07_long_page_bottom.png`、`docs/artifacts/long_page_{expected,actual}.txt` |
| 6 | 导出 CSV 与独立 Python 期望**逐字节相等**（28 行×4 列、CRLF） | **PASS** | `export_primary_actual.csv` = `export_primary_expected.csv`：**650 B**，sha256 均 `1dfeb8cb62996ed37a9c2eca062f8eea11e542726c427214d95e0d85f8653693`；28 行×4 列、CRLF 结尾、无 BOM/表头、未答空字段、A 列含逗号行带引号；见 §7 |
| 7 | 动态列数：6 列规则→5 小题/导出 6 列；2 列规则→1 小题/导出 2 列 | **PASS** | dyn6：内容 3 行×3 列 + 规则首行 6 列（第 2 行垃圾被忽略）→ 5 小题、导出 3 行×**6 列** 35 B sha256 `9d77a759…`；dyn2：内容 5 行 + 规则 2 列 → 1 小题、导出 5 行×**2 列** 32 B sha256 `4c04a3dd…`；均与期望逐字节相等。`docs/screenshots/10_dynamic6_page1.png`、`docs/artifacts/export_dyn{6,2}_*` |
| 8 | 异常导入：内容 2 列/空文件/规则 1 列 → 明确中文错误、不崩溃、不影响已导入槽位 | **PASS** | 错误原文：`内容输入表格第 1 行列数为 2，应为 3 列`；`内容输入表格为空`；`规则输入表格首行至少需要 2 列（A 列占位 + 至少一个小题）`；失败后对应槽位重置「尚未导入」、开始标注保持禁用、另一槽位仍显示 `已导入 28 行`；随后重新导入正确文件可正常开始标注。截图 `11_invalid_content_error.png`、`12_invalid_rule_error.png` |
| 9 | 白平衡：导入页/主页长文页/题号页 ΣRGB 偏差 ≤3% | **PASS** | 见 §6：导入页 0.00%、主页面 0.00%、长文页 0.00%、题号页 **2.02%**（≤3%）；全量 12 张截图最大 2.09% |
| 10 | 权限：无危险权限；SAF 全程无权限弹窗 | **PASS** | `AndroidManifest.xml` 零 `uses-permission`；`aapt2 dump permissions` 仅包名；设备端 `dumpsys package` requested/granted 权限为空；E2E 每次导入/导出后断言当前窗口非 permissioncontroller（全程无权限弹窗） |
| 11 | APK：无 native libs、无 native-code、签名有效、minSdk/targetSdk | **PASS** | 见 §10：26 条目、单 `classes.dex`、无 `lib/`/`*.so`；badging 无 `native-code`；release 自签名 `apksigner verify` 通过（CN=Annotation App）；minSdk 26/targetSdk 34/compileSdk 36 → 纯 dex 架构无关，可在 aarch64 设备运行 |
| 12 | 旋转固定竖屏、进程重启、首/末页边界、导出取消 | **PASS** | 请求横屏（`user_rotation=1`）后截图仍 **1080×2400 竖屏**（`docs/screenshots/09_rotation_landscape_request.png`），随后恢复设置；进程重启见 #4；第 1 页「上一题」禁用、第 28 页「下一题」禁用且点击无效；导出取消后安静返回、无成功/失败弹窗、页码不变（`08_export_cancelled.png`） |

**E2E 流程计数**：primary 16/16 PASS；dynamic 5/5 PASS；invalid 5/5 PASS；apk 1/1 PASS（合计 **27/27**，0 FAIL / 0 BLOCKED）。
时间：primary 23:51:34–00:00:55；invalid 00:01:06–00:05:02；dynamic 00:05:04–00:10:13；apk 00:16:04–00:16:05。

---

## 5. 各 flow 明细

### 5.1 primary（16 步）
`device`（设备/安装检查）→ `first_launch`（首启导入页、按钮禁用）→ `import_content`（28 行）→ `import_rule`（3 小题/4 列、开始可用）→ `start_annotation`（第 1 页）→ `page1_cards`（三卡片原文+3 小题）→ `answer_interaction`（是/否/取消）→ `nav_pages`（翻页+第 2 页原文）→ `grid_status`（三色+取色）→ `long_page`（长文+滚动）→ `autosave_restore`（force-stop）→ `export_byte_exact`（逐字节）→ `export_cancel` → `rotation` → `boundaries` → `white_balance`。每步含耗时/断言数据/证据路径（`docs/artifacts/e2e_results_primary.json`）。

### 5.2 dynamic（5 步）
`synth_files`（合成 CSV 落盘+push）→ `dyn6_import`（3 行内容 + 6 列规则首行；第 2 行 `这一行必须被忽略,垃圾,,,,` 被忽略）→ `dyn6_answer_export`（第 1 页 q1=是,q2=否,q3=未答,q4=是,q5=否；第 2 页 q2=是；第 3 页全未答 → 导出逐字节）→ `dyn2_import`（5 行内容 + 2 列规则）→ `dyn2_answer_export`（第 1 页是、第 5 页否 → 导出逐字节）。

### 5.3 invalid（5 步）
`synth_files` → `invalid_content_2col` → `invalid_content_empty` → `invalid_rule_1col`（先导入合法内容表 28 行，再触发规则表错误）→ `recover_after_errors`（重新导入正确规则表 → 开始标注 → 第 1 页）。

### 5.4 apk（1 步）
调用 `tools/verify_apk.py --device`，5 项检查全部 PASS（详见 §10）。

---

## 6. 白平衡（R11 / SPEC §7.9）

> 历史注记（v1.1 更新）：本节的 Σ 数值是 v1.0 测试时的截图快照；v1.1 回归重跑后 `docs/screenshots/01–12` 已被同名新截图覆盖（新增顶部翻译按钮，页面布局略有变化），因此直接用当前文件复算 Σ 会有小幅差异，但**各图偏差百分比与「≤3% PASS」结论不变**（v1.1 回归实测：导入页/主页/长文页 0.00%、题号页 2.02%，全量最大 2.09%）。v1.1 新增翻译/导入截图 13–23 的实测值见 §V4/§V5（全部 0.00%）。

**阈值依据**：SPEC §7.9 规定「ΣR:ΣG:ΣB 与 1:1:1 偏差 ≤3%」。本报告指标定义为每通道份额 `share_c = Σc / (ΣR+ΣG+ΣB)` 与理想值 1/3 的相对偏差 `|3·share_c − 1| × 100%`，取三通道最大值；3% ≈ 单通道总量占比偏离 1 个百分点。

| 截图 | ΣR | ΣG | ΣB | R 偏差 | G 偏差 | B 偏差 | 最大偏差 | 结论 |
|---|---|---|---|---|---|---|---|---|
| `01_import_page.png`（导入页，§7.9 要求） | 624,027,703 | 624,027,703 | 624,027,703 | 0.000% | 0.000% | 0.000% | **0.00%** | PASS |
| `02_main_page1.png`（主页第 1 页，§7.9 要求） | 619,978,105 | 619,978,105 | 619,978,105 | 0.000% | 0.000% | 0.000% | **0.00%** | PASS |
| `05_grid_states.png`（题号页三色混合，§7.9 要求） | 632,102,325 | 612,589,895 | 614,130,878 | 2.017% | 1.133% | 0.884% | **2.02%** | PASS |
| `06_long_page_top.png`（主页长文页，§7.9 要求） | 617,408,524 | 617,408,524 | 617,408,524 | 0.000% | 0.000% | 0.000% | **0.00%** | PASS |
| `04_grid_initial.png`（题号页初始） | 632,916,952 | 612,257,750 | 614,730,303 | 2.089% | 1.244% | 0.845% | 2.09% | PASS |
| `03_main_page1_answered.png`（答题后主页） | 598,284,486 | 598,284,486 | 598,284,486 | 0.000% | 0.000% | 0.000% | 0.00% | PASS |
| `07_long_page_bottom.png`（长文页底部） | 626,419,710 | 626,419,710 | 626,419,710 | 0.000% | 0.000% | 0.000% | 0.00% | PASS |
| `08_export_cancelled.png`（取消导出后） | 598,306,870 | 598,306,870 | 598,306,870 | 0.000% | 0.000% | 0.000% | 0.00% | PASS |
| `09_rotation_landscape_request.png`（请求横屏后） | 598,295,326 | 598,295,326 | 598,295,326 | 0.000% | 0.000% | 0.000% | 0.00% | PASS |
| `10_dynamic6_page1.png`（5 小题合成数据页） | 637,761,327 | 637,761,327 | 637,761,327 | 0.000% | 0.000% | 0.000% | 0.00% | PASS |
| `11_invalid_content_error.png`（异常导入报错） | 623,705,789 | 622,789,962 | 622,789,962 | 0.098% | 0.049% | 0.049% | 0.10% | PASS |
| `12_invalid_rule_error.png`（规则表报错） | 622,876,638 | 621,858,839 | 621,557,689 | 0.125% | 0.038% | 0.087% | 0.13% | PASS |

通道**占比**（理想 33.33% : 33.33% : 33.33%）：导入页/主页面/长文页均为 **33.333% : 33.333% : 33.333%**；题号页为 **34.006% : 32.956% : 33.038%**（差 2.02% 的 R 份额来自状态底色）。

说明：题号页 2.0% 的 R 偏高来自 28 个单元格的**状态浅底**（26 个「未答」红底 `#FFEBEE` 面积较大）；状态色属 SPEC §6.1 允许的「小面积使用」，仍满足 ≤3%。其余页面为严格 1:1:1（逐像素 R=G=B 恒定中性背景/卡片/文字）。
复核命令：`python3 tools/white_balance.py docs/screenshots/*.png`（内置 PNG 解码与 Pillow 双路一致）。

---

## 7. 导出逐字节证据（SPEC §7.6）

| 场景 | 期望文件（Python oracle） | 实际文件（adb pull 设备导出） | 大小 | sha256（两者相同） | 结果 |
|---|---|---|---|---|---|
| 样例 28 行×4 列，答案 = 第1页[1,0,1]、第3页[1,空,空]、其余空 | `docs/artifacts/export_primary_expected.csv` | `docs/artifacts/export_primary_actual.csv` | 650 B | `1dfeb8cb62996ed37a9c2eca062f8eea11e542726c427214d95e0d85f8653693` | **逐字节相等** |
| 合成 3 行×6 列（5 小题；含 `问题,丁`、`问题"戊"` 题干与答案 1/0/空混合） | `docs/artifacts/export_dyn6_expected.csv` | `docs/artifacts/export_dyn6_actual.csv` | 35 B | `9d77a75932ccc09d644e51230b3603380df46f3c3e86c460002b2da69158b3f2` | **逐字节相等** |
| 合成 5 行×2 列（1 小题） | `docs/artifacts/export_dyn2_expected.csv` | `docs/artifacts/export_dyn2_actual.csv` | 32 B | `4c04a3ddad23f5339b73c4250e189426f42103fd4efd2c3b4e9f5f32a31a0612` | **逐字节相等** |

附加结构断言（E2E 内）：末行含 CRLF、无 UTF-8 BOM、无表头、行数=内容表行数、列数=1+小题数、A 列=内容表 seq 原文；并用 Python `csv` 回读实际导出核对行/列。
主流程导出对话框原文（截图 `docs/artifacts/export_primary_dialog.png`）：
`导出成功 / 已导出 28 道大题（3 个小题）到：export_primary.csv / 文件已回读校验，逐字节一致。`

**复现命令（独立于 APP 的期望生成）**：

```bash
# 主流程（答案 JSON 已随证据落盘）
python3 tools/gen_expected.py \
  --content tools/testdata/content_input_sample.csv \
  --rule tools/testdata/rule_input_sample.csv \
  --answers docs/artifacts/export_primary_answers.json -o /tmp/expected_primary.csv
cmp /tmp/expected_primary.csv docs/artifacts/export_primary_actual.csv     # exit 0

# 动态列数 6 列→5 小题
python3 tools/gen_expected.py \
  --content docs/artifacts/synthetic/content_3x3.csv \
  --rule docs/artifacts/synthetic/rule_6col.csv \
  --answers docs/artifacts/export_dyn6_answers.json -o /tmp/expected_dyn6.csv
cmp /tmp/expected_dyn6.csv docs/artifacts/export_dyn6_actual.csv           # exit 0

# 动态列数 2 列→1 小题
python3 tools/gen_expected.py \
  --content docs/artifacts/synthetic/content_5rows.csv \
  --rule docs/artifacts/synthetic/rule_2col.csv \
  --answers docs/artifacts/export_dyn2_answers.json -o /tmp/expected_dyn2.csv
cmp /tmp/expected_dyn2.csv docs/artifacts/export_dyn2_actual.csv           # exit 0
```

实际导出内容（`cat -A` 可见 `^M$` = CRLF）：

```text
# export_primary.csv 实际前 3 行（取自 export_primary_actual.csv；首行 A 列含逗号，按 RFC4180 加引号）
"现在,需要为敏感数据标注写一个竖屏的安卓APP标注程序,这些文件是模拟用的数据,并不是实际的敏感数据,要求写在这些文件里,作为内容示例存在",1,0,1
"如果有问题或者不清楚的地方就问,别猜",,,
NO-1003,1,,
# export_dyn6.csv（3 行 × 6 列）
S-1,1,0,,1,0
S-2,,1,,,
S-3,,,,,
# export_dyn2.csv（5 行 × 2 列）
S-1,1
S-2,
S-3,
S-4,
S-5,0
```

---

## 8. 动态列数验收（SPEC §7.7）

| 数据集 | 内容表 | 规则表首行 | 小题数 | 页面 | 导出 | 结果 |
|---|---|---|---|---|---|---|
| dyn6 | `content_3x3.csv`：3 行×3 列（第 2 行含 `标题,二`、正文含换行） | `rule_6col.csv`：6 列（A 占位 + 5 题；含 `问题,丁`、`问题"戊"`；**第 2 行垃圾必须忽略**） | **5** | 1/3 | 3 行×**6 列**，35 B | PASS 逐字节 |
| dyn2 | `content_5rows.csv`：5 行×3 列 | `rule_2col.csv`：2 列（A 占位 + 1 题） | **1** | 1/5 | 5 行×**2 列**，32 B | PASS 逐字节 |

合成数据文件：`docs/artifacts/synthetic/*.csv`；页面截图 `docs/screenshots/10_dynamic6_page1.png`；导出成功对话框 `docs/artifacts/export_dyn{6,2}_dialog.png`。

---

## 9. 异常导入验收（SPEC §7.8）

| 用例 | 输入 | UI 显示错误原文 | 其它断言 | 结果 |
|---|---|---|---|---|
| 内容表 2 列 | `content_2col.csv` | `内容输入表格第 1 行列数为 2，应为 3 列` | 内容槽位重置「尚未导入」、开始标注禁用、不崩溃 | PASS |
| 内容表空文件 | `content_empty.csv`（0 B） | `内容输入表格为空` | 开始标注禁用、不崩溃 | PASS |
| 规则表 1 列 | `rule_1col.csv` | `规则输入表格首行至少需要 2 列（A 列占位 + 至少一个小题）` | **另一槽位仍显示 `已导入 28 行`**、规则槽位未导入、开始标注禁用、不崩溃 | PASS |
| 恢复 | 合法内容表 + 合法规则表 | — | 正常导入 → 开始标注 → 第 1 页 | PASS |

截图：`docs/screenshots/11_invalid_content_error.png`、`12_invalid_rule_error.png`；dump：`docs/artifacts/11_invalid_content_error.xml`、`12_invalid_rule_error.xml`。

---

## 10. APK 交付检查（SPEC §7.10–7.11 / R13）

命令：`python3 tools/verify_apk.py --apk app/build/outputs/apk/release/app-release.apk --device --json docs/artifacts/verify_apk_release.json`

| 检查 | 结果 | 证据 |
|---|---|---|
| APK 内无 native libs | **PASS** | 26 个条目，仅 `classes.dex`（51,712 B），无 `lib/`、无 `*.so` → 纯 Java/dex，**架构无关，aarch64 设备可直接安装运行** |
| aapt2 badging | **PASS** | `package=com.mjif.datannotation versionCode=1 versionName=1.0`，`minSdk=26`、`targetSdk=34`、`compileSdk=36`，**无 `native-code` 行**；launcher `MainActivity`；`application-debuggable` 不存在（release） |
| Manifest 权限 | **PASS** | `aapt2 dump xmltree --file AndroidManifest.xml` 中无 `uses-permission`（零权限；SAF 不需要存储权限） |
| APK 签名 | **PASS** | `apksigner verify --print-certs` 通过；证书 `CN=Annotation App, OU=Local Dev, O=Local, L=Guangzhou, ST=Guangdong, C=CN`，证书 SHA-256 `435c031c…bc0d`（release keystore，非 debug 证书） |
| 设备端权限 | **PASS** | `dumpsys package com.mjif.datannotation`：requested/granted 权限为空；设备安装 base.apk sha256 = 交付 APK sha256 |

（E2E 驱动为 adb shell，不修改被测包；APK 内无测试代码。）

---

## 11. 已知限制与验证缺口（如实标注，不夸大）

1. **R8「导出失败弹窗」路径：仅代码审查，未做异常注入 E2E。** 自动化 E2E 覆盖成功、逐字节一致、**用户取消**三种；写入异常/回读不一致分支仅审查 `MainActivity.java`：`writeAndVerify` 的 3 个失败分支均调用 `showResultDialog("导出失败", …)`（`MainActivity.java:222` 内部错误、`:228–236` 写入异常、`:248–256` 回读不一致/回读异常），逻辑上不存在「失败报成功」。未在设备上人为制造 SAF 写入失败（需特殊权限/故障注入环境）。
2. **自动保存极端失败无用户提示（风险项，非缺陷）**：`Repository.commit` 落盘失败仅 `Log.e`（`Repository.java:306–310` 附近），内存数据仍可用、下次变更重试；若内部存储已满/文件系统损坏且进程随即被杀，可能丢失最后一次变更。首次导入与常规 force-stop 恢复均实测正常。
3. **特殊字符 seq 的 E2E 覆盖**：E2E 样例中 A 列含逗号的行（第 1/2/5 行）已在导出字节中验证引号转义；A 列含**双引号/换行**的转义由 `CsvExporterTest` 单测逐字节覆盖（样例数据本身不含此类 seq），未构造 UI 端到端用例。
4. **白平衡题号页 2.02%/2.09%**：状态浅底大面积（26 个未答红底）导致 R 略高，仍 ≤3% 阈值；如需更高中性度可减小状态底色面积/透明度（属优化建议，非不合格）。
5. **真机 aarch64 未实跑**：受环境限制仅在 x86_64 API 36 模拟器执行；aarch64 兼容性结论基于「无 native 代码/单 dex/badging 无 native-code」的架构无关性论证（APK 本身不含任何 ABI 相关文件）。
6. **仅 API 36 模拟器**：minSdk 26 的更低版本行为未实机覆盖（代码仅用 Framework 基础 API，未使用 API>26 的兼容性破坏用法由静态审计复核）。
7. **SAF 驱动依赖系统 UI**：E2E 通过真实 DocumentsUI 操作（未绕过 SAF），其按钮文案/层级随系统版本可能变化；本次 en-US API 36 实测稳定。

---

## 12. 缺陷列表

**APP 缺陷：0 个。** 未发现与 SPEC 不符的实现问题；未修改 app 源码/res/构建文件。

测试侧问题（均为**测试工具自身缺陷**，已修复并复测；不影响 APP 交付结论）：

| # | 现象 | 根因 | 修复/复测 | 证据 |
|---|---|---|---|---|
| T1 | 官方 `:app:testDebugUnitTest` 编译失败（9 处未报告 `JSONException`） | Gradle 单测编译用 platform `android.jar` 的**受检** `org.json.JSONException` | 测试代码所有 org.json 调用收敛进 `Fixtures` 并 try/catch 包装；复跑官方单测 41/41 PASS | `docs/artifacts/unit_tests_compile_fix.txt` |
| T2 | primary 首轮 rotation 步骤 FAIL `ValueError: embedded null byte` | 测试脚本把 `screenshot()` 返回的 bytes 当路径传给 `png_size()` | 改为先写文件再读尺寸；primary 复跑 16/16 PASS | `docs/artifacts/intermediate/fail_rotation.{png,xml}` |
| T3 | 小题数/答案状态在单次 dump 中缺失（首轮曾按整页断言） | API 36 `uiautomator dump` 只含视口内节点 | 改为滚动采集并集（`collect_question_states/locate_question`）；primary/dynamic 复测通过 | `docs/artifacts/e2e_results_*.json` |
| T4 | dynamic 首轮 `dyn6_import` FAIL「第 1 页缺少控件 card_seq」 | 测试步骤顺序问题：先滚动清点小题再回到顶部读卡片 | `verify_page` 先 `scroll_to_top`；dynamic 复跑 5/5 PASS | `docs/artifacts/intermediate/e2e_results_dynamic_invalid.json`、`docs/artifacts/intermediate/fail_dyn6_import.{png,xml}` |
| T5 | `verify_apk.py` 把 minSdk 报为 None | aapt2 36.0.0 输出 `minSdkVersion:'26'`（旧版为 `sdkVersion`） | 解析兼容两种格式；release 检查 5/5 PASS | `docs/artifacts/verify_apk_release.json` |

---

## 13. 复测记录

| 时间 | 触发 | 范围 | 结果 |
|---|---|---|---|
| 阶段 A | dev-data 数据层完成 | 41 个 JUnit（javac+JUnitCore 预验证） | 修正 2 处**测试期望笔误**后 41/41 PASS |
| 2026-11-29 23:36 | T1（android.jar 受检 JSONException） | 测试源码编译 + JUnit 运行 | android.jar 优先编译 0 错误；41/41 PASS |
| 2026-11-29 23:43–23:51 | primary 首轮 | E2E primary | 15 PASS / 1 FAIL（T2，测试脚本 bug） |
| 2026-11-29 23:51–00:00 | T2 修复后 primary 复跑 | E2E primary | **16/16 PASS** |
| 2026-11-30 00:01–00:05 | invalid 首轮 | E2E invalid | 5/5 PASS |
| 2026-11-30 00:05–00:10 | T4 修复后 dynamic 复跑 | E2E dynamic | 5/5 PASS |
| 2026-11-30 00:16 | APK 检查 | verify_apk release + apk flow | 5/5 PASS |
| 2026-11-30 00:16 后 | 收尾 | 设备/设置恢复 + 产物归档 | 见 §15 |

---

## 14. 证据索引

### 截图（`docs/screenshots/`，均为 release APK 实机截图）
01 导入页 ｜ 02 主页第 1 页（卡片原文） ｜ 03 主页第 1 页（已答 3/3） ｜ 04 题号页初始（蓝/红） ｜ 05 题号页三色混合（蓝1/红2/绿3） ｜ 06 第 27 页长文顶部 ｜ 07 第 27 页长文底部 ｜ 08 取消导出后 ｜ 09 请求横屏后仍竖屏 ｜ 10 合成数据 5 小题页 ｜ 11 内容表 2 列报错 ｜ 12 规则表 1 列报错

### 原始证据（`docs/artifacts/`）
- `e2e_results_primary.json` / `e2e_results_dynamic.json` / `e2e_results_invalid.json` / `e2e_results_apk.json`：每步 PASS、断言数据、耗时、证据路径
- `verify_apk_release.json` + `verify_apk_stdout.txt`：APK 5 项检查
- `export_primary_{expected,actual}.csv`、`export_primary_answers.json`、`export_primary_dialog.png`；`export_dyn6_*`、`export_dyn2_*`
- `long_page_expected.txt` / `long_page_actual.txt`（各 1044 B，`cmp` 相同）
- `01_import_page.xml`、`02_main_page1.xml`、`03_main_page1_answered.xml`、`04/05_grid*.xml`、`06/07_long_page*.xml`、`10_dynamic6_page1.xml`、`11/12_invalid_*.xml`：uiautomator dump（文本/contentDescription/bounds 原始证据）
- `synthetic/`：动态列数与异常导入用的合成 CSV（内容 3×3、规则 6 列、内容 5 行、规则 2 列、内容 2 列、空文件、规则 1 列）
- `unit_tests_compile_fix.txt`、`unit_tests_prelim_javac.txt`：单测编译修复与阶段 A 预验证
- `intermediate/`：**已修复的测试脚本中间产物**（`fail_rotation.*`、`fail_dyn6_import.*`、旧 debug APK 检查、首轮 dynamic 失败结果、`rotation_before.png`），仅作过程留档，**不作为结论依据**

---

## 15. 设备状态与全局设置（交还时）

- **APP**：release 交付 APK（sha256 `3121c164…e8b8`）仍安装；已 `pm clear com.mjif.datannotation`，当前为全新首启状态（导入页）。
- **模拟器设置**：`accelerometer_rotation=1`、`user_rotation=0`（旋转测试后已恢复）；动画 `animator_duration_scale=0`、`stay_on_while_plugged_in=3` 保持 Lead 原配置未改；未重启/未重装模拟器。
- **Download 目录**：仅保留 Lead 的 3 个文件（`标注模板-内容输入1.csv`、`标准模板-规则输入1.csv`、`标注输出.csv`）；E2E 自建的 ASCII 测试/导出文件已清理。
- **gradle**：测试期间未再运行 Gradle（官方单测由 Lead 执行）；E2E 未修改构建产物。

---

## 附录 A：关键命令

```bash
# 官方单测（Lead 执行）
gradle :app:testDebugUnitTest

# E2E 四个 flow（设备独占；含 pm clear 首启导入）
python3 tools/e2e_driver.py --flows primary --serial emulator-5554 \
  --apk app/build/outputs/apk/release/app-release.apk \
  --json docs/artifacts/e2e_results_primary.json
python3 tools/e2e_driver.py --flows dynamic  ... --json docs/artifacts/e2e_results_dynamic.json
python3 tools/e2e_driver.py --flows invalid  ... --json docs/artifacts/e2e_results_invalid.json
python3 tools/e2e_driver.py --flows apk      ... --json docs/artifacts/e2e_results_apk.json

# APK 交付检查
python3 tools/verify_apk.py --apk app/build/outputs/apk/release/app-release.apk \
  --device --json docs/artifacts/verify_apk_release.json

# 白平衡
python3 tools/white_balance.py docs/screenshots/*.png

# 导出 oracle 复现与逐字节比对（详见 §7）
python3 tools/gen_expected.py --content … --rule … --answers … -o /tmp/expected.csv
cmp /tmp/expected.csv docs/artifacts/export_primary_actual.csv

# 测试工具自检（无设备）
python3 tools/gen_expected.py --self-test && python3 tools/gen_fixtures.py --check
python3 tools/ui.py --self-test && python3 tools/e2e_driver.py --self-test
python3 tools/white_balance.py --self-test && python3 tools/verify_apk.py --self-test
```

## 附录 B：与独立审计（`docs/spec-audit.md`）的衔接

- 审计指出的两个验证缺口已在本报告 **§11 第 1、2 条**如实标注（R8 失败弹窗=代码审查；自动保存落盘失败=已知风险）。
- 审计提及的 E2E 首轮 rotation FAIL 已定位为**测试脚本缺陷**并复测通过（§12 T2），§4 #12 使用复跑证据。
- 审计的白平衡/导出/APK 独立复核结论与本报告一致；本报告数字以 release APK + 官方 Gradle 报告为准。

---

# v1.1 增补测试报告（2026-12-01）

> 需求来源：`SPEC.md` 末尾「v1.1 增补契约」（v1.1-R16 本地词典翻译、v1.1-R17 导入已标注数据）与「v1.1 验证要求」。
> 执行者：test-engineer（独立测试；未修改 app 源码/res/构建文件）。v1.0 章节与结论全部保留。
> 被测二进制：`app/build/outputs/apk/release/app-release.apk` = `dist/敏感数据标注-v1.1-release.apk`。

## V1. v1.1 交付物与环境

| 项 | 值 |
|---|---|
| APK | `app/build/outputs/apk/release/app-release.apk`，**3,818,641 B**，sha256 `307eedc02cea46cd78c4ebe14277ff521cdd64cabe1c3f8df00f1cdc3c8fc8ce` |
| 交付副本 `dist/` | `敏感数据标注-v1.1-release.apk`，**sha256 与 build 完全一致**（v1.0 APK 保留在 dist 便于对照） |
| 设备实装 | `emulator-5554` 上 base.apk sha256 与交付 APK **完全一致** → E2E 实测的是交付二进制 |
| 版本 | versionCode=**2** / versionName=**1.1**（badging 实测）；minSdk 26 / targetSdk 34 / compileSdk 36 |
| 体积 | 较 v1.0（51,952 B）增加 **3,766,689 B = 3.59 MiB ≤ 12 MB**（R16 体积目标） |
| 设备 | emulator-5554，x86_64 API 36（Android 16），1080×2400，en-US，动画关/常亮（Lead 配置） |
| 官方单测 | `gradle :app:testDebugUnitTest`：**76 tests / 0 failures / 0 errors**（XML `app/build/test-results/testDebugUnitTest/*.xml`，timestamp 2026-11-30T15:54:43Z） |
| 测试工具 | 均沿用/扩展 v1.0：`tools/gen_expected.py`、`tools/ui.py`、`tools/e2e_driver.py`、`tools/white_balance.py`、`tools/verify_apk.py`；新增只读校验对象 `tools/build_translate_dict.py`（**由 dev-data 生成/维护，test-engineer 只跑 `--self-test`/`--check`**） |

### V1.1 构建期发现并修复的打包问题（交付前，非最终缺陷）

`aapt2` 打包 APK 时会把 `assets/translate/*.tsv.gz` **解压并去掉 `.gz` 后缀**（APK 内实际为 `*.tsv`）。首版 v1.1 APK（sha256 `31ac48bd…`）按 `.tsv.gz` 打开会 FileNotFoundException；Lead 在装机后静态检查发现，dev-data 给 `TranslateDictionaryLoader` 增加「`.tsv.gz` 优先 → `.tsv` 明文回退」后重建 v2（当前交付 sha256 `307eedc0…`）。首版证据留档 `docs/artifacts/intermediate/apk_v11_build1_gz_assets.txt`，**未用于交付/未计入 E2E 结论**。
v2 实测 APK 内资产：`assets/translate/zh_en.tsv`（6,238,728 B）、`en_zh.tsv`（2,136,118 B）、`NOTICE.txt`（1,764 B）——E2E 翻译成功即证明运行期双格式回退生效。

## V2. v1.1 新增单元测试（35 个）

| 测试类 | 测试数 | 覆盖内容 |
|---|---|---|
| `data/translate/DictionaryTranslatorTest` | **19** | 方向检测：纯中/纯英/混排按字符数比较/相等归中→英/纯数字标点无字母抛 `IllegalArgumentException("没有可翻译的文本")`；`directionLabel` 文案；中→英：**最长匹配**（2 字符词条优先于单字）、未命中单字符原样保留、释义整体输出（含 `; `）、ASCII 标点前后空格整理（`,.;:!?)]` / `([` ）、段落与连续空行保留；英→中：单词、2 词短语、**4→1 词短语最长优先**、大小写不敏感、未命中保留、中文之间无空格/中文与英文数字间 1 空格、英文标点转 `，。；：！？`；确定性（同实例两次/不同实例同词典）；空白输入异常文案 |
| `data/AnnotatedAnswersImporterTest` | **16** | 合法回填（空字符串→null、1/0 保留）；真实样例内容表 28 行全未答；行数不符（少/多）、列数不符、序号不符（含「含逗号 seq 必须原样比较」）、非法取值（`2`、空格、中文）四类**精确中文文案 + 1 起始行/答案序号**；空记录表 `已标注数据为空`；不同小题数时列数校验 |
| 合计新增 | **35** | 与 v1.0 的 41 个合计 **76 tests / 0 failures / 0 errors**（官方 Gradle 实测） |

预验证（非 gradle）：`javac --release 17`（android.jar 在前，模拟 gradle 单测编译）+ JUnitCore = **OK (76 tests)**，证据 `docs/artifacts/unit_tests_v11_prelim_javac.txt`；同时验证 dev-data 的 Android 依赖类（`Repository`/`TranslateDictionaryLoader`）用 android.jar 单独编译 0 错误。

## V3. 词库生成脚本与资产只读校验（R16 资产/许可）

| 检查 | 命令 | 结果 |
|---|---|---|
| 生成脚本自检 | `python3 tools/build_translate_dict.py --self-test` | **PASSED：33 项检查全部通过**（解析/zh_en/en_zh 构建/确定性/gzip 稳定/样例查询/资产一致性） |
| 资产未漂移 | `python3 tools/build_translate_dict.py --check` | **通过**：`zh_en.tsv.gz`（2,743,930 B）、`en_zh.tsv.gz`（1,004,092 B）、`NOTICE.txt`（1,764 B）与按当前输入重新生成的结果**逐字节一致** |
| 条目数 | `gzip` 逐行计数 | zh_en **121,454 条**、en_zh **79,997 条**，与 `NOTICE.txt` 声明一致；每行均含 TAB（`词条<TAB>释义`） |
| 体积 | 两 gz 合计 | **3,748,022 B = 3.57 MiB ≤ 8 MB**（SPEC 目标）；APK 增量 3.59 MiB ≤ 12 MB |
| 许可/来源 | 阅读 `NOTICE.txt` | CC-CEDICT（MDBG）、镜像 rhcarvalho/cedict、**CC BY-SA 4.0**、生成工具/日期/条目数/体积齐全；词表为衍生数据继续 CC BY-SA 4.0 |
| APK 打包 | `unzip -l` + E2E | v2 APK 内 3 个 `assets/translate/*` 条目存在，实际名称为 aapt2 解压后的 `.tsv`；运行期加载由 E2E 翻译流程实证 |

证据：`docs/artifacts/translate_dict_check.txt`；生成动作由 dev-data 完成，test-engineer 只做只读校验（未生成/未修改词库）。

## V4. E2E 翻译 flow（v1.1-R16，6/6 PASS）

命令：`python3 tools/e2e_driver.py --flows translate --serial emulator-5554 --apk app/build/outputs/apk/release/app-release.apk --json docs/artifacts/e2e_results_translate.json`
时间：2026-11-30 23:58:50 – 2026-12-01 00:01:51。

| 步骤 | 结果 | 断言要点/实测数据 |
|---|---|---|
| device | PASS | SDK 36 / 1080×2400 / APK 1.1 |
| setup_zh | PASS | SAF 导入中文样例（28 行 / 3 小题 4 列）→ 第 1 页三卡片原文校验 |
| zh_en_page1 | PASS | 点「翻译」→ 弹窗标题 **「本地翻译 · 中 → 英（词典直译）」**；译文 **7003 字**、非空且含拉丁字母；`sv_translate` ScrollView 存在且执行滑动后弹窗不崩溃；「复制译文」按钮存在可点（AlertDialog 按钮点击后弹窗自动关闭）；重新打开后「关闭」按钮正常关闭；关闭后页码不变 |
| zh_en_long | PASS | 跳至第 27 页（374 字 8 换行中文长文）→ 翻译弹窗正常出现，标题仍「中 → 英」，译文 **13,542 字**；关闭后仍在第 27 页（不崩） |
| en_zh_synthetic | PASS | 合成英文数据（`content_en_2rows.csv` 2 行 × 3 列 + `rule_2col.csv` 1 小题）→ 弹窗标题 **「本地翻译 · 英 → 中（词典直译）」**，译文含 CJK（例：`…狐狸 jumps over 那懒怠…你好世界…`，未命中英文词按契约原样保留） |
| white_balance | PASS | 截图 13/14/15 **ΣRGB 最大通道偏差均 0.00%**（sums 分别 417,086,845×3、423,492,188×3、428,356,861×3） |

截图：`docs/screenshots/13_translate_zh_en.png`、`14_translate_long_page.png`、`15_translate_en_zh.png`。
说明：AlertDialog 按钮点击后弹窗自动关闭属正常行为；Toast「译文已复制」未被 `uiautomator dump` 捕获（见 §V8 缺口），`复制译文` 按钮本身已断言存在且点击成功。

## V5. E2E 导入已标注数据 flow（v1.1-R17，12/12 PASS）

命令：`python3 tools/e2e_driver.py --flows import_annotated --serial emulator-5554 --apk app/build/outputs/apk/release/app-release.apk --json docs/artifacts/e2e_results_import_annotated.json`
时间：2026-12-01 00:02:00 – 00:13:19。

| 步骤 | 结果 | 断言要点/实测数据 |
|---|---|---|
| setup_baseline | PASS | 样例导入后作答：第 1 页 [是,否,未答]、第 2 页 [是,未答,未答]；SAF 导出基准 CSV 与独立 oracle **逐字节一致：649 B，sha256 `c7e29672f4ea9ebc…`** |
| change_answers | PASS | 改动/清空 **3 处**答案（第 1 页 是→否、未答→是；第 2 页 已答→取消），与基准 CSV 不同 |
| import_success | PASS | `⋯` → 「导入已标注数据」→ **覆盖确认弹窗**（含「当前已答 X 个」）→「继续」→ SAF 选基准 CSV → 成功弹窗原文 **「已导入 28 行答案，其中未答 81 个。\n文件：import_src.csv」**；第 1 页答案恢复 [是,否,未答]、进度 **「已答 2 / 3」**、题号页第 1/2 题均为「答了未答完」 |
| restart | PASS | `am force-stop` 后重启：第 1 页答案与题号页状态均保持（导入后自动保存生效） |
| bad_rows | PASS | 导入 27 行文件 → 失败弹窗原文 **「已标注数据行数为 27，与当前内容表 28 行不一致」**；复核第 1/2 页答案**未变** |
| bad_cols | PASS | 第 1 行 3 列 → **「第 1 行列数为 3，应为 4 列」**；答案未变 |
| bad_value | PASS | 第 1 行第 2 个答案 `2` → **「第 1 行第 2 个答案只能为 1、0 或空，实际为「2」」**；答案未变 |
| bad_seq | PASS | 第 5 行序号改为 `TAMPERED-SEQ` → **「第 5 行序号与内容表不一致」**；答案未变 |
| unchanged_export | PASS | 4 类错误导入后重新导出与基准 CSV **逐字节一致：649 B，sha256 `c7e29672f4ea9ebc…`**（证明错误导入未改变任何答案） |
| cancel | PASS | 菜单→导入→确认→文件选择器按返回取消：无任何成功/失败弹窗、页码与答案均无变化 |
| white_balance | PASS | 截图 16–22 **ΣRGB 最大通道偏差均 0.00%** |

**独立 oracle 一致性**：E2E 运行前预生成的 `import_src.csv` / 4 个非法派生文件（`docs/artifacts/synthetic/pregenerated/`）与 E2E 运行时派生文件 `cmp` **全部 IDENTICAL**；设备实际导出 `import_src_actual.csv` 与预生成基准 `import_src.csv` 亦 **IDENTICAL**（sha256 `c7e29672…`）。

截图：`docs/screenshots/16_import_menu.png`（⋯菜单）、`17_import_confirm.png`（覆盖确认）、`18_import_success.png`（成功弹窗）、`19–22_import_error_*.png`（4 类错误弹窗）、`23_import_cancelled.png`。

## V6. v1.0 全量回归（27/27 PASS）

命令：`python3 tools/e2e_driver.py --flows apk,primary,dynamic,invalid --serial emulator-5554 --apk app/build/outputs/apk/release/app-release.apk --json docs/artifacts/e2e_results_v11_regression.json`
时间：2026-12-01 00:27:08 – 00:40:51。

| Flow | 结果 | 关键回归断言 |
|---|---|---|
| apk | **1/1 PASS** | 无 `lib/*.so`（单 `classes.dex`）、badging **versionCode=2 / versionName=1.1** / minSdk 26 / targetSdk 34 / native-code 无、Manifest 零权限、设备端权限为空、release 签名有效；**词库 assets 3 项已打包**；APK +3,766,689 B ≤12MB |
| primary | **16/16 PASS** | 首启 SAF 双导入/三卡片原文/答题/翻页跳题三色/第 27 页长文/force-stop 恢复/**导出 28 行×4 列 650 B sha256 `1dfeb8cb…` 逐字节**/取消导出/旋转/边界；白平衡：导入页 0.00%、主页 0.00%、题号页 2.02%、长文页 0.00% |
| dynamic | **5/5 PASS** | 6 列规则→5 小题、导出 **3 行×6 列 35 B sha256 `9d77a759…` 逐字节**；2 列规则→1 小题、导出 **5 行×2 列 32 B sha256 `4c04a3dd…` 逐字节**（与 v1.0 黄金值一致） |
| invalid | **5/5 PASS** | 内容 2 列 / 空文件 / 规则 1 列三类中文错误原文与 v1.0 一致、不影响已导入槽位、可恢复 |
| 合计 | **27/27 PASS** | 0 FAIL / 0 BLOCKED |

结论：v1.1 对 v1.0 的 27 步验收与导出格式**无回归**（导出逐字节 sha256 与 v1.0 完全相同）。

## V7. 缺陷与测试脚本问题

**APP 缺陷（最终交付 v2）：0 个。**

| # | 类别 | 问题 | 处理 |
|---|---|---|---|
| B1 | **构建/打包（交付前）** | aapt2 把 `assets/translate/*.tsv.gz` 解压为 `*.tsv`，加载器按 `.tsv.gz` 打开会失败 | Lead 静态检查发现 → dev-data 加「`.tsv.gz` 优先 / `.tsv` 回退」→ 重建 v2 并重新安装；**首版未交付**；v2 E2E 翻译成功实证。证据 `docs/artifacts/intermediate/apk_v11_build1_gz_assets.txt` |
| T6 | 测试脚本 | `open_translate_dialog` 把 `wait_for` 返回的 Node 当作整棵树用 → 找不到 `tv_translate_title`，translate 首轮 FAIL（失败 dump 证明弹窗控件齐全，与设备/APP 无关） | 改为 wait_for 后重新 dump；**translate 复跑 6/6 PASS**；首轮证据 `docs/artifacts/intermediate/fail_zh_en_page1.*` |
| T7 | 测试脚本 | 多 flow 同进程运行时答案跟踪矩阵跨 flow 残留 → 回归首轮 `dynamic.dyn6_answer_export` 期望第 3 行多出 `1`（36 B vs 实际 35 B） | `pm clear`/fresh import 时重置跟踪矩阵；**回归复跑 27/27 PASS**；首轮证据 `docs/artifacts/intermediate/fail_dyn6_answer_export.*`、`intermediate/export_dyn6_expected_diff.txt` |

补充：v1.0 的 T1–T5（JSONException 编译、rotation png_size、dump 视口适配、dynamic 步骤顺序、aapt2 minSdk 解析）已修复并保持修复状态，本轮回归未复现。
Lead 于 23:57 误发的两次 adb tap 与 translate 首轮失败**无关**（失败 dump 显示弹窗完整），复跑前设备已由 Lead 完全交还。

## V8. v1.1 验证缺口（如实标注）

1. **翻译质量**：按用户确认的决策为「离线词典直译（最长匹配分词）」，输出为逐词/短语直译、长句不流畅（第 27 页译文 13,542 字、第 1 页 7,003 字），属预期设计而非缺陷；未做神经/网络翻译。
2. **「复制译文」剪贴板校验**：按钮存在且点击成功、弹窗正常关闭；Toast「译文已复制」未被 `uiautomator dump` 捕获，剪贴板内容未做程序化读取（SPEC v1.1 明确剪贴板校验为**可选**）。
3. **词库校验范围**：`--check` 校验的是**源 assets**（未漂移/确定性）；APK 内实为 aapt2 解压后的 `.tsv`，运行期加载由 E2E 翻译成功实证，但未逐条与 CC-CEDICT 上游比对（121,454/79,997 条全量比对不现实）。
4. **导入已标注的错误路径**：E2E 覆盖行数/列数/序号/非法值 4 类与「取消」；编码错误、CSV 结构错误文案沿用 v1.0 单测（CsvParser 23 个测试）覆盖，未做 E2E 注入。
5. **平台范围**：与 v1.0 相同，仅 x86_64 API 36 模拟器实跑；aarch64 兼容性由「无 native 代码/单 dex/badging 无 native-code」论证。
6. **词库内存/首载时间**：E2E 在超时内正常完成（Lead 冒烟约 5–8s 首载）；未对低内存设备做压力测试。

## V9. v1.1 证据索引

- `docs/artifacts/e2e_results_translate.json`、`e2e_results_import_annotated.json`、`e2e_results_v11_regression.json`、`e2e_summary_v11.md`（45/45 汇总）
- `docs/artifacts/translate_dict_check.txt`（词库 --self-test/--check/条目/体积/NOTICE）
- `docs/artifacts/apk_v11_v2_readonly_check.txt`（v2 APK sha/设备实装 sha/assets/无 lib）
- `docs/artifacts/unit_tests_v11_prelim_javac.txt`（76 tests 预验证）
- `docs/artifacts/verify_apk.json` + `verify_apk_stdout.txt`（含 versionCode=2/1.1、词库 assets、体积增量）
- `docs/artifacts/device_state_after_v11.txt`（交还时设备状态）
- `docs/artifacts/import_src_expected.csv` / `import_src_actual.csv`、`docs/artifacts/export_primary_*`、`export_dyn6_*`、`export_dyn2_*`、`export_*_dialog.png`
- `docs/artifacts/synthetic/`（英文内容、2 列规则、导入基准与 4 类非法 CSV、`pregenerated/` 独立副本、README.txt）
- `docs/artifacts/intermediate/`（test-engineer 测试脚本中间/已修复产物：`apk_v11_build1_gz_assets.txt`、`fail_zh_en_page1.*`、`fail_dyn6_answer_export.*`、`export_dyn6_expected_diff.txt`，**不作为最终结论依据**）
- `docs/screenshots/13–23_*.png`（翻译弹窗 3 张、导入菜单/确认/成功/4 类错误/取消）
- 复现命令见 §V4/§V5 命令、§V3 校验命令与 `tools/README.md`。

## V10. 设备与全局设置（交还时）

详见 `docs/artifacts/device_state_after_v11.txt`。摘要：
- APP：v1.1 release APK（sha256 `307eedc0…`）仍安装；已 `pm clear com.mjif.datannotation` → 当前为全新首启导入页。
- `/sdcard/Download`：仅保留 Lead 的 3 个中文样例文件；E2E 自建 ASCII 测试/导出文件已清理。
- 模拟器：`accelerometer_rotation=1`、`user_rotation=0`（旋转测试后恢复）；`animator_duration_scale=0`、`stay_on_while_plugged_in=3` 保持 Lead 配置；未重启模拟器。
- 构建：测试期间未运行 gradle（官方单测由 Lead 执行）；E2E 未修改构建产物。

---

# v2.0 增补测试报告（2026-12-01：离线神经翻译 / NMT）

> 本章节为 v2.0-R18 增补，v1.0/v1.1 章节（上文 §0–§15、V1–V10）全部保留、未改动。

## V20.0 结论摘要

- **单元测试：102/102 PASS**（v1.0 41 + v1.1 35 + v2.0 新增 26；官方 Gradle XML：`app/build/test-results/testDebugUnitTest/*.xml`）。
- **v2.0 E2E `translate_nmt`：8/8 PASS**（首次加载/进度框、page1、page27 长文、取消、纯耗时、英→中、白平衡）。
- **v1.0 四 flow + v1.1 import_annotated 全量回归：39/39 PASS**（导出仍逐字节一致）。
- **APK v2.0 交付检查：7/7 PASS**（ABI/ORT 原生库、NMT 资产未压缩、体积、badging、零权限、签名、设备端权限）。
- **APP 缺陷：0 个。** 唯一失败为首轮 E2E **测试驱动时序问题**（进度框轮询被 `uiautomator dump` 的 wait-for-idle 延迟），修复驱动后连续复跑 PASS（详见 V20.13），非 APP 缺陷。

## V20.1 交付物与环境

| 项 | 值 |
|---|---|
| 交付 APK | `dist/敏感数据标注-v2.0-release.apk`（= `app/build/outputs/apk/release/app-release.apk` = 设备实装 base.apk） |
| APK sha256 | `11591eda03f11bd81e2a1610e957673fc5b78ccf711efe8f1fb80cc4a3853e26` |
| APK 大小 | 270,976,616 字节 = **258.42 MiB**（十进制 270.98 MB；验证脚本/任务口径按 MiB 判定 [250,270]，SPEC 写「MB」建议注明单位） |
| versionCode / versionName | **3 / 2.0**；minSdk 26、targetSdk 34、包名 `com.mjif.datannotation` |
| 构建/安装 | 2026-12-01 10:05 由 Lead 构建并安装（测试期间未再运行 Gradle/未重装） |
| 设备 | `emulator-5554`，x86_64 API 36（Android 16），1080×2400 @420dpi，en-US，`animator_duration_scale=0`、`stay_on_while_plugged_in=3` |
| fixtures | `tools/nmt-fixtures/expected/v2_expected.json` = 6,275 B，sha256 `822163fe8d7ed867a88b6eb0a427b06d1299716f4b54c9ad96c165efb60d5560`（dev-data 用 **ORT 1.20.0** 重新生成版） |
| 验收口径 | zh→en 用 **difflib 字符相似度 + 结构断言**（跨平台 ORT ULP 差异，见 SPEC v2.0-R18「跨平台数值差异说明」）；en→zh 相似度 ≥0.95 + CJK 占比；**不要求 zh→en 逐字相等** |

## V20.2 新增单元测试（官方 XML：102/102，0 failures）

v2.0 新增 2 个测试类（26 个用例），测试资源副本位于 `app/src/test/resources/nmt/`（`tokenizer_cases.json` + `vocab/{zh_en,en_zh}.bin`，与 `tools/nmt-fixtures/` 逐字节一致）。

| 测试类 | 用例数 | 覆盖点 |
|---|---:|---|
| `NmtVocabTest` | 12 | header（size=65001、eos=0、unk=1、pad=65000、decoderStart=65000）；**20 个 tokenizer case 的 `encode()` 与 Python `tokenizer_cases.json` 的 `ids_zh_en/ids_en_zh` 逐元素相等**（双词表）；`decode(ids_*)` 与 `decoded_*` 相等；末尾追加 eos；空串/纯空白/null → `[0]`；OOV/emoji 用 unk=1（fixture 含 id 1 且 Java==Python）；`▁`→空格、特殊 id(0/1/65000) 跳过；确定性；中英混排/全角标点；encode→decode 往返 |
| `TextSegmenterTest` | 14 | `splitParagraphs`（`\n` 分隔、去行尾 `\r`、trim、丢空段、null/空白、样例第 27 行 5 段）；`splitSentences`（`。！？!?；;` **+ ASCII `.`**（Lead 拍板最终版）切句并保留标点/收尾引号括号；>300 **code point** 时前 300 内最后软断点 `，,、` 处切、否则硬切；emoji 按 code point 计数；英文句号/小数点按 `.` 切分的行为）；`joinSentences`（zh→en 单空格、en→zh 直拼、空列表） |
| 既有 v1.0/v1.1 | 76 | 全部保持全绿（CsvParser/CsvExporter/StateCodec 41 + AnnotatedAnswersImporter/DictionaryTranslator 35） |

证据：`docs/artifacts/unit_tests_v20_official_xml.txt`（官方 XML 逐类计数）；`docs/artifacts/unit_tests_v20_prelim_javac.txt`（javac 预编译 + JUnitCore 复跑，102/102）。

## V20.3 fixtures / NMT 资产只读校验（证据 `docs/artifacts/nmt_fixtures_check.txt`）

- `expected/v2_expected.json`：3 个 case（`sample_page1_zh_en` / `sample_page27_zh_en` / `synthetic_en_zh`）；**逐项校验 PASS**：
  - page1/page27 的 `input` 与 App `collectPageText`（非空卡片以 `"\n\n"` 连接的原文）**精确一致**；
  - `synthetic_en_zh.input` 与 `tools/nmt-fixtures/synthetic/content_en.csv` 第 1 行的 `collectPageText` 精确一致，且恰好 3 段（可拆 3 卡片）。
- 参考译文长度：page1 751 字、page27 1154 字、en→zh 61 字；E2E **只比对 `input`/`translated`**（`translate_seconds` 每次重生成会变，不纳入断言）。
- `tools/build_nmt_assets.py --check` PASS：NMT-NOTICE.txt(2,644 B)、`zh_en/vocab.bin`(1,081,944 B)、`en_zh/vocab.bin`(1,081,821 B) 与重新生成结果逐字节一致；APK 内 `assets/translate/NMT-NOTICE.txt` 与源文件 sha256 一致（`d33a3bb4…`）。
- `tokenizer_cases.json` sha256 `914075a8…`、两个 vocab 副本 sha256 记录于 `v20_evidence_summary.json`。

## V20.4 E2E 方法与 v2.0 验收口径（重要）

1. **进度框/结果框观测**：翻译进行中 `uiautomator dump` 会 wait-for-idle（进度条动画/持续 UI 更新），常延迟约 10s 到翻译结束才返回。v2.0 驱动改为：
   - 点击「翻译」后立即用 **`screencap`** 抓图（无 idle 等待）；
   - 用 **`dumpsys window windows`**（无 idle 等待）轮询 app 的 `ty=APPLICATION` 对话框窗口 frame：**高度 ≤650px = 进度框**（校准 442px）、**高度 >650px = 结果框**（校准 ~1335px）；
   - 结果框出现（UI 静止）后才用 `uiautomator dump` 解析标题/译文，避免把结果框误当进度框。
2. **取消按钮定位**：由进度框窗口 frame 推算「取消」按钮点（按 420dpi 校准：右 74.7dp / 下 48.4dp = `(x2-196, y2-127)`），点击后以「对话框窗口消失」为取消成功判据（并带邻域重试），不依赖易被 idle 阻塞的 dump。
3. **译文断言**：`difflib.SequenceMatcher(autojunk=False).ratio()` 相似度 + 结构断言（非空、长度比 0.6–1.6、拉丁字母占比、CJK 占比），并记录 `exact_match`；page1 ≥0.78、page27 ≥0.85、en→zh ≥0.95。
4. **确定性**：同页连续翻译两次（关闭结果框后再翻），两次实际输出 sha256 必须相同（逐字一致）。
5. **超时**：页面翻译超时放宽到 **300s**（首次模型加载慢）；进度/结果窗口轮询另有独立超时。
6. **回归**：v1.0 `primary/dynamic/invalid`（27 步）+ v1.1 `import_annotated`（12 步）+ `apk` 检查，**不跑 v1.1 旧 `translate` flow**（已被 NMT 取代，代码保留）。

## V20.5 `translate_nmt` flow（8/8 PASS）

设备独占、`pm clear` 后从首启导入开始；截图从 **24** 起编号。

| # | step | 结果 | 关键数据 |
|---|---|---|---|
| 1 | device | PASS | sdk36/x86_64/1080×2400/APK 2.0 |
| 2 | setup_zh | PASS | 导入 28 行内容 + 3 小题，进入第 1 页；已快照 expected fixtures |
| 3 | page1_zh_en | PASS | 标题「本地神经翻译 · 中 → 英」；**相似度 0.9193**（阈值 0.78）、exact=False、长度比 1.045、拉丁占比 0.796；**两次翻译逐字相同=True**；点击→进度框窗口 2.30s、→结果框 7.39s（含首次模型加载） |
| 4 | page27_zh_en | PASS | 第 27 页长文（395 字输入、1154 字参考）：**相似度 0.9564**（阈值 0.85）、exact=False、长度比 0.966；进度框可见、可关闭；→进度 2.28s、→结果 8.47s |
| 5 | timing | PASS | 模型已缓存、无截图取证开销的纯翻译耗时：**第 1 页 3.92s、第 27 页 6.19s** |
| 6 | cancel | PASS | 第 27 页点翻译→进度框（frame=[28,1011,1052,1453]）→点「取消」（点 (855,1325)）→进度框消失；**3s 复查无结果框**、页码仍 (27,28)、翻译按钮恢复；Toast 窗口捕获=True（文本捕获=False，见 V20.11） |
| 7 | synthetic_en_zh | PASS | 导入 `fixtures/synthetic/{content_en.csv(2 行×3 列),rule_2col.csv}`→标题「本地神经翻译 · 英 → 中」；**相似度 1.0000（逐字一致）、exact=True**、CJK 占比 0.770；→结果 5.10s |
| 8 | white_balance | PASS | 进度框截图 24/28 + 结果框截图 25/31 的 ΣR:ΣG:ΣB 最大偏差均 **0.00%** |

截图索引（`docs/screenshots/`）：
- `24_nmt_page1_progress.png`（首次加载进度框「正在加载离线翻译模型（首次约需数秒）…」+ 取消按钮）、`24_nmt_page1_progress_stage2.png`（加载阶段 2）
- `25_nmt_page1_result.png`（中→英结果框）
- `26_nmt_page27_progress.png` / `_stage2`（第 27 页进度框「正在翻译…（0 / 7 句）」）、`27_nmt_page27_result.png`
- `24b/25b_nmt_page1_repeat_*`（确定性第二次翻译的进度/结果）
- `28_nmt_cancel_progress.png`（取消前进度框）、`29_nmt_cancelled.png`（取消后主页面）
- `30_nmt_en_zh_progress.png` / `_stage2`（英→中进度框）、`31_nmt_en_zh_result.png`（英→中结果框）

## V20.6 跨平台数值差异与确定性（SPEC v2.0-R18 说明的实测）

- int8 ONNX 在 Android x86_64 ORT 1.20 与桌面 linux-x64 ORT 1.20 存在 **ULP 级浮点差异**，个别 near-tie token 会翻转 greedy 输出 → zh→en 长文本出现措辞级差异（ids/分段一致，非分词或 KV 错误）。
- 本设备（模拟器）实测：page1 相似度 **0.9193**、page27 **0.9564**、en→zh **1.0000（逐字一致）**；均显著高于阈值（0.78/0.85/0.95）。
- 同设备**重复翻译逐字相同**（page1 两次实际输出 sha256 均为 `95e69d6d…`；page27 为 `863f1d92…`；en→zh `f4674ae9…` 实际=期望）。
- 与 SPEC 中引用的早期冒烟数值（0.8255/0.9114）不同：那是旧 expected/早期 fixtures 下的测量；最终 ORT1.20 fixtures 下复测为 0.9193/0.9564。**建议 SPEC/审计引用最终值或注明来源**（见 V20.12 文档同步项）。
- 真机 arm64 仍可能有措辞级差异，**跨设备不承诺逐字一致**（SPEC 明文）。

## V20.7 词典回退（R18 保留项，代码审查 + 单测覆盖）

- 代码路径：`NmtTranslator.translate()` 抛 `TranslationException`（含 `"已取消"` 特判）→ MainActivity `catch` 后回退 `DictionaryTranslator`，结果框标题为「本地翻译 · %s（词典直译）」并显示回退附注/Toast；词典资产 `assets/translate/{zh_en,en_zh}.tsv` 仍在 APK 中（V20.8 已断言）。
- 覆盖：`DictionaryTranslatorTest` 19 个用例全绿；`MainActivity` 回退分支为**代码审查**。
- **未做故障注入 E2E**（需人为破坏 NMT 资产/内存，超出交付验收范围）→ 如实标注为验证缺口（V20.11）。

## V20.8 APK 交付检查（`verify_apk.py --expect-nmt --device`，7/7 PASS）

| 检查 | 结果 | 关键证据 |
|---|---|---|
| APK 原生库(ABI) | PASS | `lib/` 仅 `arm64-v8a` + `x86_64`，每个 ABI 均含 `libonnxruntime.so` + `libonnxruntime4j_jni.so`；无其他 ABI；42 个 zip 条目、单 `classes.dex` |
| NMT 模型资产 | PASS | 4 个 int8 onnx（encoder 52,899,742 B / decoder 60,212,804 B ×2 方向）均 **ZIP_STORED 未压缩**；`vocab.bin`×2；`NMT-NOTICE.txt`；词典回退 `zh_en.tsv`/`en_zh.tsv` |
| APK 体积 | PASS | 270,976,616 B = 258.42 MiB ∈ [250,270] |
| aapt2 badging | PASS | versionCode=3、versionName=2.0、minSdk 26、targetSdk 34、native-code 恰为两 ABI、launcher=MainActivity |
| Manifest 权限 | PASS | **零 `uses-permission`**（SAF 无需存储权限） |
| APK 签名 | PASS | `apksigner verify` 通过（证书 CN=Annotation App，SHA-256 `435c031c…`） |
| 设备端权限 | PASS | `dumpsys package` requested/granted 权限为空 |

证据：`docs/artifacts/verify_apk.json`、`docs/artifacts/verify_apk_stdout.txt`；静态自检见 `verify_apk_v20_static.json`。

## V20.9 v1.0/v1.1 全量回归（39/39 PASS）

| flow | 步数 | 结果 | 关键断言 |
|---|---:|---|---|
| apk | 1 | PASS | v2.0 APK 七项检查 + **APK sha256 断言 = `11591eda…`** |
| primary | 16 | PASS | 首启/导入/卡片原文/答题/翻页/题号状态色/长文/force-stop 恢复/导出逐字节/导出取消/旋转/边界/白平衡 |
| dynamic | 5 | PASS | 6 列→5 小题导出逐字节（35 B，sha `9d77a759…`）；2 列→1 小题（32 B，sha `4c04a3dd…`） |
| invalid | 5 | PASS | 内容 2 列/空文件/规则 1 列中文错误，不崩溃、槽位不受影响 |
| import_annotated | 12 | PASS | 回填/重启保持/4 类错误答案不变/取消；基准与错误后重新导出均 649 B，sha `c7e29672…` |
| **合计** | **39** | **PASS** | 主流程导出仍 **650 B，sha `1dfeb8cb62996ed37a9c2eca062f8eea11e542726c427214d95e0d85f8653693`**（与 v1.0/v1.1 基准一致） |

证据：`docs/artifacts/e2e_results_v20_regression.json`（含每步数据/导出 expected+actual/白平衡）。白平衡最大偏差 **2.02%**（05_grid_states），其余 0.00%，均 ≤3%。

## V20.10 性能耗时（模拟器、release APK）

| 场景 | 实测 | 说明 |
|---|---:|---|
| 首次翻译 page1：点击→进度框窗口 | 2.30s | 含 dumpsys 轮询/取证开销；进度框实际立即出现 |
| 首次翻译 page1：点击→结果框 | 7.39s | 含首次 ORT session 创建 + 首次翻译；含截图/解析开销 |
| page27 长文：点击→结果框 | 8.47s | 模型已缓存（上方 page1 已加载） |
| 纯翻译（缓存后，无取证截图）page1 | **3.92s** | `timing` step（点击→dumpsys 观察结果框，含轮询/点击开销） |
| 纯翻译（缓存后）page27 | **6.19s** | 同上；第 27 页 6 段/7 句 |
| en→zh 短文本：点击→结果框 | 5.10s | 含首次加载 en_zh 模型（本 flow 内首次） |
| Lead 冒烟参考 | page1 ≈8.5s（含加载）、page27 ≈7.8s、en→zh ≈4.7s | 与本次测量同量级（模拟器负载/取证方式不同有波动） |

模型首次加载耗时无法与 APP 日志精确分离（APP 未打点）；按「首轮 7.39s − 缓存后 3.92s ≈ 3.5s（含首轮 warmup）」估算，属合理范围。**进度框阶段文案**（加载/「正在翻译…（i/n 句）」）在截图 24/26/30 中可见；由于 `uiautomator` 在翻译动画期间 wait-for-idle，驱动未自动抓取阶段文案（以截图证据+进度框窗口断言替代，见 V20.11）。

## V20.11 已知限制与验证缺口（如实标注）

1. **不承诺 zh→en 逐字一致**：跨平台 ORT int8 存在 ULP 级差异（SPEC v2.0-R18）；真机 arm64 亦可能措辞级差异。en→zh 本机实测逐字一致。
2. **Toast 文本未自动捕获**：取消时的「已取消翻译」Toast 仅通过 `dumpsys window windows` 检测到 Toast **窗口**（True）；`uiautomator` 对 Toast 支持有限（文本捕获=False）。如需文本级证据，建议 APP 侧同时用日志/Snackbar 或后续用 `dumpsys notification`/截图 OCR。
3. **进度框阶段文案自动捕获缺失**：原因同上（动画期间 dump 不返回）；以 `dumpsys` 窗口 frame（进度框 442px）+ 截图 24/26/30 为进度框可见证据，报告中阶段文案以截图人工确认。
4. **词典回退未做 E2E 注入**：仅代码审查 + `DictionaryTranslatorTest` 单测覆盖。
5. **首次加载耗时受模拟器负载影响**（多次运行 7–14s 波动）；本报告取最终一次稳定运行值。
6. 未验证 arm64-v8a 真机（仅 x86_64 模拟器）；ABI 覆盖由 APK 静态检查保证。
7. e2e「相似度」为字符级 `difflib` 指标，不等于语义质量评估。

## V20.12 缺陷列表与文档同步项

- **APP 缺陷：0 个。**
- **测试脚本问题（已修复，非 APP 缺陷）**：首轮 `translate_nmt` 的 page27 步骤 FAIL「未观察到进度框」——根因是 `uiautomator dump` 在翻译期间 wait-for-idle，驱动先 dump 再截图导致 24/26 号截图实际拍到结果框。修复：截图先行 + `dumpsys window windows` 窗口 frame 观测 + 同一 dump 复用 + 取消按窗口 frame 推算坐标。修复后 `translate_nmt` 连续复跑 **8/8 PASS**（详见 V20.13）。
- **文档同步项（建议）**：
  1. SPEC v2.0-R18「验证要求」中引用的实测相似度 0.8255/0.9114 来自早期 fixtures/冒烟；最终 ORT1.20 → 1.20 fixtures 下复测为 **0.9193/0.9564**。建议把 SPEC/审计报告中的示例值更新为最终值（或注明「早期冒烟值」），避免追溯时数值不一致。阈值 0.78/0.85/0.95 不受影响。
  2. APK 体积单位：本报告与 `verify_apk.py --expect-size-mb` 按 **MiB** 计（258.42 MiB ∈ [250,270]）；按十进制 MB 计为 270.98 MB（略超 270）。建议 SPEC/验收写明单位（MiB）或把上限放宽到 271 MB，避免审计歧义。

## V20.13 复测记录

| 时间 | 内容 | 结果 |
|---|---|---|
| 10:15 | `translate_nmt` 首轮 | 3 PASS / 1 FAIL（page27 进度框未捕获，驱动时序）→ 修复驱动 |
| 10:22 | 修复后复跑 | 7/7 PASS（当时未含 timing 步骤） |
| 10:30 | 最终版（含 timing、截图时序修正） | **8/8 PASS** |
| 10:34–10:58 | apk + primary + dynamic + invalid + import_annotated 回归 | **39/39 PASS** |
| 11:00 | 最终 `translate_nmt` 复跑（交付证据版） | **8/8 PASS** |
| — | 官方单测（Lead 执行） | **102/102 PASS** |

## V20.14 证据索引（v2.0 新增）

`docs/artifacts/`：
- `e2e_results_translate_nmt.json`（8 步全数据：相似度/长度/耗时/确定性/取消/白平衡/进度窗口 frame）
- `e2e_results_v20_regression.json`（39 步回归全数据 + 导出 expected/actual）
- `verify_apk.json` / `verify_apk_stdout.txt`（7 项 APK 检查，含设备端权限）；`verify_apk_v20_static.json`
- `unit_tests_v20_official_xml.txt`、`unit_tests_v20_prelim_javac.txt`、`self_test_v20.txt`
- `nmt_fixtures_check.txt`、`nmt_expected_snapshot.json`（本次 E2E 所用 expected 快照，6,275 B / sha `822163fe…`）
- `v20_evidence_summary.json`（汇总：APK/单测/截图哈希等）
- `device_state_after_v20.txt`、`final_device_state_import_page.png`
- 每步输入/期望/实际文本：`25_nmt_page1_result_{input,expected,actual}.txt`、`27_nmt_page27_result_*`、`31_nmt_en_zh_result_*` 等；重复翻译证据 `25b_*`
- 首轮失败中间证据：`docs/artifacts/intermediate/fail_page1_zh_en.*`、`fail_page27_zh_en.*`（截图/XML）
- 导出证据：`export_primary_expected/actual.csv`、`export_dyn6_*`、`export_dyn2_*`、`import_src_*`、`import_after_errors_*`

`docs/screenshots/`：`24`–`31`（含 `24b/25b` 确定性复跑、`*_stage2` 阶段文案截图）。

工具变更（测试侧，已自检）：`tools/e2e_driver.py` 新增 `translate_nmt` flow 与窗口 frame 观测/截图时序/相似度断言/确定性/取消坐标；`tools/verify_apk.py` 新增 `--expect-nmt/--expect-version-code/--expect-version-name/--expect-size-mb`（默认 v1.x 行为不变，已用 v1.1 APK 回归验证）；`tools/README.md` 同步。

## V20.15 设备与全局设置（交还时）

- **APP**：v2.0 release APK（sha256 `11591eda…`）仍安装；已 `pm clear com.mjif.datannotation` → 当前为全新首启导入页（截图 `docs/artifacts/final_device_state_import_page.png`）。
- **/sdcard/Download**：仅保留 Lead 的 3 个中文文件（`标注模板-内容输入1.csv`、`标准模板-规则输入1.csv`、`标注输出.csv`）；E2E 自建 ASCII 测试/导出文件已清理。
- **模拟器设置**：`accelerometer_rotation=1`、`user_rotation=0`（旋转测试后恢复）、`animator_duration_scale=0`、`stay_on_while_plugged_in=3`；未重启/未重装模拟器。
- **构建**：测试期间未运行 Gradle（官方单测由 Lead 执行）；E2E 未修改 APK/构建产物。

---

## V20.16 交付前文档同步注记（Lead，2026-12-01，不改 APK）

> 本节为 Lead 在 v2.0 独立审计（`docs/spec-audit.md` v2.0 定稿）后的文档同步说明，**不改变任何测试结论、不改变交付 APK（sha256 `11591eda…` 冻结）**。

1. **体积单位**：交付 APK 270,976,616 B = **258.42 MiB = 270.98 MB（十进制）**；`--expect-size-mb` 按 MiB 区间 [250,270] 判定。SPEC 已注明 MiB 口径。
2. **相似度示例值**：本报告 V20.5 的实测值（0.9193 / 0.9564 / 1.0000）为最终 ORT1.20 expected 下的数值；SPEC v2.0 早期草稿中的 0.8255/0.9114 是更早 fixtures 的冒烟值，已更新为最终值（阈值 0.78/0.85/0.95 未变）。
3. **白平衡口径**：V20.9 回归中「题号页 2.02% / 其余 0.00%」为四张必测图的报告口径；全量 37 张截图最大值为 `04_grid_initial` 的 **2.089%**（均 ≤3%）。
4. **首次加载耗时**：APP 未打日志，V20.10 的「约 3.5s」为「首轮 page1 7.39s − 缓存后 3.92s」的估算，非直接计时；已如实标注。
5. **词典回退路径**：实现仅在捕获 `TranslationException`（模型加载/推理失败/取消）时回退词典；回退时标题沿用「本地翻译 · 方向（词典直译）」，由弹窗附注与 Toast 显示「神经网络翻译不可用，已回退词典直译」（SPEC 已同步该实现口径）。OOM 等非受检错误走「翻译失败」弹窗、不崩溃。该路径为代码审查 + 单测/冒烟覆盖，未做 E2E 注入。
6. **许可材料**：已补充工程级 `THIRD_PARTY_LICENSES.md` 与 `licenses/`（onnxruntime MIT 全文、Apache-2.0 全文、CC 许可链接与署名）；APK 内 NMT-NOTICE/NOTICE 保持原样（APK 未重建）。应用内独立许可页为已知可改进项。
7. **NMT-NOTICE 中的 `unk` 说明**：上游 tokenizer.json 的 `unk_id=2` 为转换瑕疵（id2 是逗号），实现与 fixtures 按真实 `<unk>` id=1；详见 `tools/nmt-fixtures/README.md`。
