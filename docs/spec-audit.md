# 敏感数据标注 APP — 独立规格审计报告（v2.0 定稿）

> 审计者：**spec-auditor**（独立于实现者，只审计、不改代码）
> 审计对象：`~/annotation-app`（非 Git 仓库，按审计时刻文件快照审计）
> 权威契约：`SPEC.md`（§2 R1–R15 + v1.1 增补 R16/R17 + 末尾「v2.0 增补契约」R18，含用户确认的 7 项决策）
> **状态：v2.0 定稿（2026-12-01 11:2x）**——Lead 已通知 v2.0 实现/E2E/报告完成；本报告完成独立复核并给出最终交付判定。
> 纪律声明：未运行 `gradle`、未操作模拟器 UI（仅只读 `adb shell dumpsys/pm path/sha256sum/settings get/ls`）、未修改任何 app/测试/构建文件；唯一写入文件为本报告。独立验证仅使用：`javac` 在 `/tmp` 编译纯 Java 类并构造输入、Python 标准库/`difflib` oracle、`/tmp/ort120-py`（ORT 1.20.0）参考复算、`onnx`/`onnxruntime` 只读检查、Pillow／项目 `white_balance.py` 双路解码截图、`aapt2`/`apksigner`/`unzip` 只读检查；模型许可事实通过 hf-mirror 模型卡只读核对（外部数据，仅作事实参考）。

---

## 0. 结论摘要（v2.0 最终）

| 维度 | 结论 |
|---|---|
| 规格符合性 R1–R18 | **PASS**（R1–R15 由 v2.0 APK 上 27 步全量回归复核；R16/R17 行为保留并回归；R18 逐条核对，1 个回退子项 PARTIAL，详见 §3/§4） |
| 交付 APK v2.0 | **PASS**：`dist/敏感数据标注-v2.0-release.apk` = build 产物 = 设备实装；**270,976,616 B = 258.42 MiB**，sha256 **`11591eda03f11bd81e2a1610e957673fc5b78ccf711efe8f1fb80cc4a3853e26`**；versionCode=3/versionName=2.0；minSdk 26/targetSdk 34；v2 签名有效（`435c031c…bc0d`，与 v1.x 同 key）；**零权限、不联网**；`largeHeap=true`、`extractNativeLibs=false`、单 `classes.dex`；native 库仅 `arm64-v8a`+`x86_64`（ORT 1.20.0）；4 个 int8 ONNX 以 **ZIP_STORED** 打包且内容=源文件；2 个 vocab.bin、NMT-NOTICE、词典回退 assets 齐全 |
| v1.0/v1.1 交付物保留 | **PASS**：`dist/` 三版本并存；v1.0 sha `3121c164…`、v1.1 sha `307eedc0…` 未变；`dist/SHA256SUMS.txt` 三行 `sha256sum -c` 全 OK |
| 单元测试 | **PASS**：官方 Gradle XML **102 tests / 0 failures / 0 errors / 0 skipped**（v1.0 41 + v1.1 35 + NmtVocab 12 + TextSegmenter 14）；我另用 `javac+JUnitCore` 独立复跑 **OK (102 tests)** |
| E2E | **PASS**：**47/47 步 PASS，0 FAIL / 0 BLOCKED** = translate_nmt 8/8 + 回归 39/39（apk 1 步含 7 项检查 + primary 16 + dynamic 5 + invalid 5 + import_annotated 12） |
| 相似度口径与跨平台声明 | **PASS（诚实，无夸大）**：我用 `difflib(autojunk=False)` 独立复算 page1 **0.919271**（报告 0.9193）、page27 **0.956368**（0.9564）、en→zh **1.000000 逐字一致**；同设备两次翻译 sha256 相同（确定性）；报告/SPEC 明确「zh→en 不承诺逐字一致」，en→zh 本机 exact。**但「ids/分段完全一致」与「Java 桌面与 expected 逐字一致」缺直接工件证据（见 §5.4-4）** |
| NMT 参考可复现性 | **PASS**：`tools/nmt-fixtures/expected/v2_expected.json`（6,275 B，sha `822163fe…`）我用 `/tmp/ort120-py` + 独立脚本**逐字复现 3 个 case**（751/1154/61 字符，exact_equal=True）；tokenizer fixtures 用 tokenizers 重新计算 20 个 case 全等；vocab.bin 我从 tokenizer.json 独立重建，与 assets **逐字节一致**；`build_nmt_assets.py --check` 实跑通过 |
| 白平衡 | **PASS**：独立重算 **全部 37 张截图**，最大偏差 **2.089%（04_grid_initial）≤3%**；v2.0 新增 14 张 NMT 截图全部 0.00%；`final_device_state_import_page.png` 0.00% |
| 词典回退 | **PARTIAL（代码审查，非 E2E；如实声明）**：路径/文案存在且逻辑正确；但标题字符串缺 SPEC 的「·回退」，且只对 `TranslationException` 回退（泛化 RuntimeException/Error 不回退），见 §5.4-1/2 |
| 模型许可 | **上游声明经只读模型卡核对为真**（zh→en=CC-BY-4.0、en→zh=Apache-2.0、onnxruntime=MIT），但 **NMT-NOTICE/仓库/APK 缺许可 URL、版权声明与 Apache-2.0/MIT 许可文本** → **重要非阻断合规缺口**（§4.6/§5.2-1） |
| 文档一致性 | **PARTIAL**：README 存在**用户可见的 v1.1 残留安装命令/词典措辞/aarch64 失实表述**；`requirements-traceability.md` 多项数字与 R13/R14/交付清单过期；`test-report` v2.0 章节有多处对 SPEC 的过期「文档同步建议」→ 均为**重要/轻微文档问题，不阻断运行**（§5.2-2/3、§5.4） |
| **最终判定** | **v2.0 可交付（技术上无阻断）**；建议交付前完成：① 补齐第三方许可材料；② 修正 README 安装/使用/aarch64 描述；③ 修正 traceability 与 report 的文档不一致。交付条件：保持 APK sha256 `11591eda…` 不变（若重建须重核 dist=build=设备实装/签名/assets/version）。 |

阻断级问题：**未发现**。未发现与用户 v2.0 需求（「做一个神经网络翻译的版本」+ 已确认双向离线 opus-mt、保留词典回退）及 SPEC v2.0-R18 不符的功能缺陷、崩溃复现、数据/导出错误、权限/网络违规。

---

## 1. 审计范围与方法

### 1.1 本次重点材料（全部实读）

- `SPEC.md:254-323`「v2.0 增补契约」：R18 资产/纯 Java tokenizer/推理引擎/UI/构建与 Manifest/验证要求。
- 新增源码：`data/translate/tokenizer/NmtVocab.java`（412 行）、`TextSegmenter.java`（201）、`data/translate/nmt/NmtTranslator.java`（855）、`TranslationException.java`（29）、`TranslateDirection.java`（64）；`MainActivity` v2 翻译 UI（255-430、453-471）；`data/translate/TranslateDictionaryLoader`（回退）；`app/build.gradle`（ORT 依赖/abiFilters/noCompress/versionCode 3）；`AndroidManifest.xml`（largeHeap）；`res/layout/dialog_translate_progress.xml`；`values/strings_main.xml` v2 字符串。
- NMT 资产：`app/src/main/assets/translate/nmt/{zh_en,en_zh}/{encoder.onnx,decoder.onnx,vocab.bin}`、`assets/translate/NMT-NOTICE.txt`、词典回退 assets。
- 工具：`tools/build_nmt_assets.py`（634→? 行）、`tools/nmt_reference.py`、`tools/nmt-src/{zh_en,en_zh}/{config.json,tokenizer.json}`、`tools/nmt-src/SOURCES.md`、`tools/nmt-fixtures/**`（tokenizer_cases/expected/vocab/synthetic）、`tools/e2e_driver.py` v2 flow、`tools/verify_apk.py --expect-nmt`。
- 测试：`NmtVocabTest`（12）、`TextSegmenterTest`（14）及官方 XML。
- 报告/文档：`docs/test-report.md`（699 行，v1.0/v1.1 保留 + V20.0–V20.15）、`docs/requirements-traceability.md`（v2.0 版）、`README.md`（v2.0）、`docs/artifacts/**`、`docs/screenshots/01–31`。

### 1.2 独立验证命令（摘要）

```text
# 交付物/ABI/资产
sha256sum -c dist/SHA256SUMS.txt; sha256sum dist/*.apk app/build/outputs/apk/release/app-release.apk
apksigner verify --print-certs dist/敏感数据标注-v2.0-release.apk
aapt2 dump badging / permissions / xmltree --file AndroidManifest.xml
python3 zipfile 逐条检查 42 条目：lib/ 仅两 ABI 的 libonnxruntime.so+4j_jni；4 ONNX compress_type=0；资产 sha256
unzip 比对 APK 内 ONNX 与源 assets sha256；grep 源码无网络 API；grep 无 uses-permission
adb shell pm path/sha256sum/dumpsys/settings get/ls（只读）→ 设备实装 sha/版本/largeHeap 标志/权限/设置/Download
# 单测
python3 解析 XML（7 类 102/0/0）；javac --release 17 + JUnitCore 独立复跑 102 tests
# tokenizer/vocab/fixtures
/tmp/ort120-py（tokenizers 0.23.3）独立重算 tokenizer_cases 的 ids（含 unk=1 修正）；对比失败数=0
独立 Python 从 tokenizer.json 重建 vocab.bin → 与 assets 双方向逐字节一致
python3 tools/build_nmt_assets.py --check（NMT-NOTICE/vocab×2 重新生成一致）
# 模型结构/推理参数
onnx 读取 4 个模型：encoder I/O、decoder 28 输入/25 输出、If else/then 分支对 past 的引用、int8 算子
ORT 1.20.0 实测首步 past 零长 vs 长度 1 的 logits bitwise 相同（max diff 0.0）
# 参考译文复现
/tmp/ort120-py + 独立脚本（import tools/nmt_reference）复现 v2_expected.json 3 case → 逐字
# E2E 独立复核
解析 e2e_results_translate_nmt/v20_regression.json；用 difflib(autojunk=False) 从实际/期望文本重算相似度；
用 Python oracle 核对回归导出 CSV（650/35/32/649 B sha）；核对白平衡 37 张截图（Pillow+项目工具双路）
# 许可
hf-mirror 只读模型卡：zh_en license=cc-by-4.0、en_zh license=apache-2.0；onnxruntime AAR POM=MIT；libonnxruntime.so 含 1.20.0
```

### 1.3 审计快照（sha256）

| 文件 | sha256 |
|---|---|
| `dist/敏感数据标注-v2.0-release.apk` = `app/build/outputs/apk/release/app-release.apk` | `11591eda03f11bd81e2a1610e957673fc5b78ccf711efe8f1fb80cc4a3853e26` |
| `dist/敏感数据标注-v1.1-release.apk` | `307eedc02cea46cd78c4ebe14277ff521cdd64cabe1c3f8df00f1cdc3c8fc8ce` |
| `dist/敏感数据标注-v1.0-release.apk` | `3121c1642be7d8fbc00cae14f538e59ea61cd402bea47363f4e9c7e23276e8b8` |
| `SPEC.md` | `e11983001feed63a7b7c854096fbae3e9d4ab90c05e67efbdd337376c2d2610f` |
| `README.md` | `b08243b722449a56b324f1143a03fb9e85c8a57411cf180c973bc205f288cccf` |
| `docs/requirements-traceability.md` | `c4359fa2c084ab4079d0a1f01195427e9d5291339a438ab7304af06f75feb56c` |
| `docs/test-report.md`（699 行） | `e3cbe159d6eac855955f559ae5aefa46b23b9195cfeff0372cc0ead24cb96c0e` |
| `NmtTranslator.java` | `0dd0287acb79a51ef086c3fe8a31caad2231011ab70c5fed6f5d1ccc342e54e3` |
| `NmtVocab.java` | `d3adfbcd7962cb372c9d3390177ba0889bdf3bd22abcf479270ee6476c54ad15` |
| `TextSegmenter.java` | `6b300ddde6ae4c3d51b4f39650674c7c6d81cacef787a92f4d59633fcb84b9a1` |
| `MainActivity.java` | `450e369f5dd6ec4555d2f83ca40a34c5f997029d3ca1537264bd71a7c5063cd5` |
| `tools/build_nmt_assets.py` / `tools/nmt_reference.py` | `86b62d1b…` / `da7559e1…` |
| `assets/translate/NMT-NOTICE.txt` | `d33a3bb48a2021305c4eae534ad0672ad2af2321982a45cfb632cb73e61d7ecc` |
| 4 ONNX（zh_en enc/dec、en_zh enc/dec） | `84d5e171…` / `c6b7f04f…` / `d3b7912b…` / `023be4f8…`（与 SOURCES/NMT-NOTICE 一致） |
| vocab.bin（zh_en / en_zh） | `78af78f0…` / `7bb39815…`（与 fixtures/测试资源一致） |
| `tools/nmt-fixtures/expected/v2_expected.json` | `822163fe8d7ed867a88b6eb0a427b06d1299716f4b54c9ad96c165efb60d5560`（6,275 B） |
| `docs/artifacts/e2e_results_translate_nmt.json` | `a14892db476982e7b6c387d08848e923ff76d54053621be708d8be7c29c6c5c1` |
| `docs/artifacts/e2e_results_v20_regression.json` | `a01203101fd6afa77457b687d90b25eeef269150e13a08400983e5dccc9e8127` |
| `docs/artifacts/verify_apk.json` | `199cb67e721ce20c0c9768e90ff7df5a29e57bfb6226c32dbf5903cf88da82cd` |

源码最新 mtime 早于 APK 构建（`find app/src -newer app-release.apk` 为空）；APK 内 dex 含 v2 代码（ORT API / NMTV / onProgress / 已取消），单 dex 209,408 B；无测试类混入。

---

## 2. 交付物独立验证结果

### 2.1 APK v2.0

| 检查项 | 结果 | 证据 |
|---|---|---|
| 大小 / sha256 | **PASS**：270,976,616 B（258.42 MiB / 270.98 MB 十进制）；sha `11591eda…`；`dist/`=`build/`；`SHA256SUMS.txt` 三版本 `-c` 全 OK | `sha256sum`/`stat` |
| 版本 | **PASS**：versionCode=3、versionName=2.0、package `com.mjif.datannotation`、compileSdk 36、minSdk 26、targetSdk 34 | `aapt2 dump badging` |
| 签名 | **PASS**：v2 签名有效、单签名者、证书 SHA-256 `435c031c…bc0d`（与 v1.x 同 release key） | `apksigner verify --print-certs` |
| ABI / native | **PASS**：42 条目，`lib/` 仅 `arm64-v8a`+`x86_64`，每 ABI 含 `libonnxruntime.so`+`libonnxruntime4j_jni.so`，无其他 ABI/无多余 .so；badging `native-code: 'arm64-v8a' 'x86_64'`；设备 `primaryCpuAbi=x86_64`；`extractNativeLibs=false`；`largeHeap=true` | zipfile / badging / xmltree / dumpsys |
| NMT 资产 | **PASS**：4 个 ONNX 均 `compress_type=0`（ZIP_STORED），大小 52,899,742 / 60,212,804 ×2，sha256 与源 assets 和 NMT-NOTICE/SOURCES 一致；vocab.bin 1,081,944/1,081,821；NMT-NOTICE 2,644 B；词典回退 `zh_en.tsv`/`en_zh.tsv` 保留（aapt2 解压形态，内容=源 gunzip 字节） | zipfile/哈希 |
| ORT 版本 | **PASS**：`libonnxruntime.so` 含字符串 `1.20.0`；Gradle cache AAR `onnxruntime-android-1.20.0`；APK dex 含 `ai.onnxruntime` 类 | strings/POM/dex |
| 权限/网络 | **PASS**：`aapt2 dump permissions` 仅包名；Manifest 零 `uses-permission`；设备端 requested 权限为空；全源码无网络 API（grep 无 `java.net/HttpURLConnection/Socket/http`） | aapt2/dumpsys/grep |
| 设备实装物 | **PASS**：emulator-5554 上 `base.apk` sha256=`11591eda…`、versionCode 3/2.0、flags 含 `LARGE_HEAP`；→ E2E 实测的是交付二进制 | `adb shell pm path/sha256sum/dumpsys` |
| 体积目标 | **PASS**：258.42 MiB ∈ SPEC [250,270] MiB；较 v1.1 增加约 267.1MB（模型/ORT 所致，符合 v2.0 决策） | 计算 + SPEC:309 |
| v1.x APK 保留 | **PASS**：v1.0/v1.1 sha256 未变；`SHA256SUMS.txt` 完整 | sha256sum |

### 2.2 单元测试

| 项 | 结果 |
|---|---|
| 官方 Gradle XML | **102 / 0 / 0 / 0**：CsvParser 23 + CsvExporter 9 + StateCodec 9 + AnnotatedAnswersImporter 16 + DictionaryTranslator 19 + NmtVocab 12 + TextSegmenter 14；timestamp `2026-12-01T02:05:53Z` |
| 我独立复跑 | `javac --release 17` + `JUnitCore` 运行 7 类：**OK (102 tests)**（测试资源 `app/src/test/resources/nmt/` 的 tokenizer_cases/vocab 与 tools/nmt-fixtures 逐字节一致） |
| 覆盖质量 | NmtVocab 12 项含 header/20 fixture 逐 id/双向 encode/decode/空串/emoji-OOV-unk=1/确定性/往返；TextSegmenter 14 项含分段/切句/收尾引号/>300 code point/软断点/硬切/join；均实质断言 |

### 2.3 E2E（最终结果与我独立复核）

| flow | 结果 | 时间（JSON） | 关键结论 |
|---|---|---|---|
| translate_nmt（R18） | **8/8 PASS** | 10:59:02–11:04:00 | 进度框（加载/翻译阶段截图）→page1 中→英（相似度 0.9193、exact=False、两次逐字相同）；page27 长文（0.9564）；纯耗时 3.92/6.19s；取消（进度框关闭、无结果框、页面不变）；英→中 1.0000/exact=True；白平衡 0.00% |
| 回归 | **39/39 PASS** | 10:34:15–10:58:56 | apk 1 步（7 项检查，断言 APK sha=11591eda）+ primary 16 + dynamic 5 + invalid 5 + import_annotated 12；导出三组 sha 与 v1.0 一致（650/35/32 B）；导入基准 649 B 逐字节 |
| **合计** | **47/47 PASS**，0 FAIL / 0 BLOCKED | — | 与 `e2e_results_*.json`/`v20_evidence_summary.json`/报告一致 |

我的独立复核（不依赖测试报告结论）：
- **相似度独立复算**：用 `difflib.SequenceMatcher(autojunk=False)` 从 `25/27/31_*_result_{expected,actual}.txt` 重算：page1 **0.919271**、page27 **0.956368**、en→zh **1.000000**；expected 工件 sha（e9b7aa/ead5ed/f4674a）与 v2_expected.json 完全一致；actual 工件 sha 与 E2E JSON 记录一致。
- **确定性**：page1 实际输出两次 sha256 均 `95e69d6d…`；page27 `863f1d92…`；与 JSON `deterministic_repeat_identical=true` 一致。
- **回归导出**：`export_primary_actual.csv` 650 B sha `1dfeb8cb…`、dyn6 35 B `9d77a759…`、dyn2 32 B `4c04a3dd…`、`import_src_actual.csv` 649 B `c7e29672…`（与 expected 相同；与 v1.0/v1.1 基准一致）。
- **白平衡**：37 张截图全部独立重算（见 §2.4）。
- **工件完整性**：报告引用的 `nmt_expected_snapshot.json`（sha 822163fe）、`nmt_fixtures_check.txt`、`unit_tests_v20_*`、`self_test_v20.txt`、`verify_apk*.json`、`device_state_after_v20.txt`、`final_device_state_import_page.png`、`intermediate/fail_*.png` 均存在且内容与声明相符；设备 settings/Download/安装 sha 与报告 §V20.15 一致（`accelerometer_rotation=1`、`user_rotation=0`、`animator_duration_scale=0`、`stay_on_while_plugged_in=3`；Download 仅 3 个用户文件；APP 当前 ImportActivity 首启页）。

### 2.4 白平衡（独立重算全部 37 张截图）

- v1.0 必测 4 图：导入页 **0.00%**、主页 **0.00%**、长文页 **0.00%**、题号页 **2.02%**。
- 全量 37 张：仅题号页两张非零（`04_grid_initial` **2.089%**、`05_grid_states` **2.016%**），**最大 2.089% ≤3%**；v2.0 新增 14 张 NMT 截图（进度/结果/取消/英→中/repeat 等）全部 **0.00%**；`final_device_state_import_page.png` 0.00%。
- 说明：报告 §V20.5 只对 4 张新增截图（24/25/28/31）断言白平衡；我按 SPEC「白平衡全部截图 ≤3%」补测了全部 37 张，结论一致。

---

## 3. R1–R18 逐条核对（最终）

> 结论口径：PASS=实现与验证证据充分；PARTIAL=部分子项未满足/未验证；FAIL=不满足。

### 3.1 R1–R15（v1.0 需求，v2.0 交付物上全量回归复核）

| 需求 | 结论 | v2.0 复核证据 |
|---|---|---|
| R1 竖屏；首启导入两份 CSV | **PASS** | regression `first_launch`/导入 PASS；manifest portrait |
| R2 每大题一页 + 三张同款卡片 A→B→C、不区分类型 | **PASS** | regression `page1_cards` 逐字一致；截图 02 |
| R3 小题数=规则首行总列数−1；规则任意列 | **PASS** | regression `dynamic` 6→5、2→1 PASS |
| R4 内容表严格 3 列任意行；导出行/列=内容行/规则列 | **PASS** | regression 导出 28×4、3×6、5×2 PASS |
| R5 是/否→1/0；允许不填导出留空 | **PASS** | regression 答题/取消 + 导出含空字段 |
| R6 规则表 A 列忽略、只首行、第二行起忽略 | **PASS** | 单测 + dynamic 第 2 行垃圾忽略 |
| R7 序号忠实转义到导出 A 列 | **PASS** | regression 导出引号/逗号逐字一致 |
| R8 导出精确/SAF/失败明确/成功回读 | **PASS**（失败分支已声明仅代码审查） | regression 逐字节 + 成功弹窗 + 取消不误报 |
| R9 自动保存/回上次页/上下一题/题号跳转 | **PASS** | regression `autosave_restore`、`nav_pages`、`boundaries` |
| R10 题号页蓝/绿/红 | **PASS** | regression `grid_status` 取色+contentDescription |
| R11 白平衡 ≤3% | **PASS** | 我独立重算 37 图最大 2.089% |
| R12 长文换行/可滚动 | **PASS** | regression `long_page`（374 字/8 换行/可滚到底） |
| R13 用 QEMU/成熟方案测试；aarch64 非 x86-only | **PASS（口径需更新）** | v2.0 APK **不再纯 Java**：含 `arm64-v8a`+`x86_64` ORT native libs；aarch64 支持由 arm64 原生库保证，**真机 arm64 未实跑（已声明）**；emulator x86_64 实测。traceability 的「纯 Java 无 lib/、badging 无 native-code」为 v1.0 旧述，v2.0 已失实（见 §5.2-3） |
| R14 详尽测试 | **PASS** | 102 单测 + 47 E2E 步 + APK 7 检查 + 回归；报告/证据齐全 |
| R15 不清楚就问不猜 | **PASS（按记录）** | SPEC 记录 7 项用户确认决策；原始对话不可复核（沿袭前版） |

### 3.2 R16 词典翻译 / R17 导入已标注（v1.1 保留项，v2.0 回归）

- **R16 词典引擎**：代码与词典 assets 保留；v2.0 中作为 NMT 自动回退；词典相关单测 19 项在 102 中全绿。**v2.0 E2E 未跑旧 `translate`（词典）flow**（SPEC v2.0 回归只要求 v1.0 27 步 + v1.1 import 12 步；回退仅代码审查，报告 §V20.7 已声明）。结论：**PASS（保留与回退路径存在；回退未 E2E）**。
- **R17 导入已标注**：v2.0 回归 `import_annotated` **12/12 PASS**；基准/错误后导出 649 B sha `c7e29672…` 不变；四类错误文案与「失败不改答案」复核通过。结论：**PASS**。

### 3.3 R18 离线神经网络翻译（v2.0 逐条核对）

| 契约条款 | 结论 | 证据/复核 |
|---|---|---|
| 资产：4 int8 ONNX（enc 52,899,742/dec 60,212,804 ×2 方向）+ 2 vocab.bin + NMT-NOTICE；ONNX 必须 `noCompress ['onnx']` ZIP_STORED；词典 assets 保留 | **PASS** | APK zip 实查：4 ONNX `compress_type=0` 且大小=源；sha256 与 NMT-NOTICE/SOURCES 一致；vocab/NOTICE/词典回退 asset 均在；`build.gradle:42-44` |
| `NMT-NOTICE`：来源/许可/ONNX sha/tokenizer 说明 | **PASS（许可细节缺口见 §4.6）** | 文件含 Helsinki-NLP/Xenova/CC-BY-4.0/Apache-2.0/MIT 名称、4 ONNX sha/大小、vocab 条数、tokenizer unk 说明；**缺许可 URL/版权/许可文本** |
| `vocab.bin` 格式（magic/version/10 字段/65001 条/id 升序） | **PASS** | 我用 Python 独立解析：magic `NMTV`、version 1、size 65001、eos0/unk1/pad65000/decoderStart65000/layers6/heads8/headDim64/hidden512/maxPieceLen48、文件尾=长度；独立重建与 assets 逐字节一致 |
| `build_nmt_assets.py`：`--check` 逐字节、确定性、仅标准库（fixtures 需 tokenizers）、不把原始模型打进 APK | **PASS** | `--check` 实跑 PASS（NMT-NOTICE/vocab×2）；脚本 imports 标准库；`--fixtures` 额外依赖 tokenizers；APK 无 nmt-src/原始大文件 |
| `NmtVocab` API/encode/decode：身份归一化、按空白+Metaspace、Unigram Viterbi（code point、unk=1、score=min−10）、末尾 eos(0)；decode 跳 0/1/65000、▁→空格、trim | **PASS** | 代码 `NmtVocab.java:124-300`；单测 12 项（20 fixture cases 逐 id、双词表、OOV/emoji unk=1、空串）；我独立用 tokenizers（unk 修正）重算 20 case **0 mismatch**；上游 tokenizer.json `unk_id=2` 瑕疵已核实（OOV 会上 id2，fixtures/实现按 1） |
| `TextSegmenter`：splitParagraphs（`\n`、去`\r`、trim、丢空段）；splitSentences（`。！？!?；; .`+收尾引号括号；>300 code point 软断/硬切）；join（zh→en 单空格/否则直拼） | **PASS** | 代码 `TextSegmenter.java:39-130`；单测 14 项；我用 Python 参考实现对照 12 组代表性输入（含 CRLF/emoji/长句/软断点/引用）结果一致 |
| Python 参考 `nmt_reference.py`：同规则复刻、生成 fixtures/expected；`--expected` 强制 ORT 1.20.0 | **PASS** | 参考代码与 Java 规则一致；我用 `/tmp/ort120-py`+独立脚本复现 expected 3 case **逐字一致**；脚本含 `REQUIRED_ONNXRUNTIME_VERSION=1.20.0` guard |
| 推理引擎：assets→byte[]→ORT Session（ALL_OPT/intra threads）/按方向懒加载缓存；encoder `input_ids/attention_mask`→`last_hidden_state`；decoder 28 输入/25 输出；首步零长 past+use_cache=false；后续 past decoder=上一步 present、**encoder KV pinned 首步**；贪心+no-repeat-3+eos；maxNew=min(256,max(16,srcTok*3+8)) | **PASS** | 代码 `NmtTranslator.java:192-315,448-800`；onnx 实查 decoder 输入 28/输出 25、If 的 else 分支不引用 past、then 引用 24 past；ORT1.20 实测首步零长 vs 长度1 past 的 logits **bitwise 相同**（diff 0.0）→ fallback 等价；expected 用同参数复现 |
| 段级翻译/进度/取消/资源：splitParagraphs→splitSentences→逐句→join→段间 `\n`；loading/translating 进度；token 步进与句间检查取消，取消抛 `"已取消"`；资源及时 close、encoder KV 到句末 | **PASS** | 代码 `NmtTranslator.java:228-290,506-800`；E2E 进度框/取消（8/8）实测；`CANCELLED_MESSAGE="已取消"`；MainActivity 特判取消不弹失败框 |
| 失败/回退：NMT 任何异常 → 自动回退词典并明确提示；词典也失败 → 翻译失败 | **PARTIAL** | 回退路径存在且有 Toast/附注；**但只捕获 `TranslationException`**（`MainActivity.java:317-343`），泛化 `Exception` 走失败框、`Error`（如 OOM）未被捕获；**回退标题字符串为「本地翻译 · %s（词典直译）」缺 SPEC 的「·回退」**；回退未做 E2E（报告已声明）→ 见 §5.4-1/2 |
| UI：进度框固定 ID（pb/tv/取消）、不可返回键取消、可点取消；标题/附注/复制/关闭；失败/回退提示；白平衡 | **PASS（含回退标题小项）** | 布局/strings/截图 24/26/25/31 实测；`setCancelable(false)`；标题「本地神经翻译 · 中 → 英」、附注「离线神经网络翻译（opus-mt），不联网，仅供辅助理解」；结果框可滚动/复制/关闭；白平衡全 0.00% |
| 构建/Manifest：ORT 1.20.0 依赖、abiFilters arm64-v8a+x86_64、noCompress onnx、versionCode 3/2.0；largeHeap；零权限/不联网 | **PASS** | `build.gradle:13-17,42-44,56`；`AndroidManifest.xml:6`；APK 独立复核 |
| 交付：dist v2.0 + v1.0/v1.1 保留；约 258.42MiB；README/报告/追溯矩阵更新 | **PARTIAL（文档）** | APK/dist/SHA256SUMS PASS；README/traceability 有过期/错误（§5.2-2/3） |

---

## 4. v2.0 专项审计

### 4.1 NMT 资产与模型结构（独立核验）

- 4 个 ONNX 文件 sha256 与 `NMT-NOTICE.txt`/`SOURCES.md` 完全一致；APK 内 asset 与源文件逐字节一致（ZIP_STORED）；vocab.bin 独立解析/重建一致；`NMT-NOTICE` 在 APK 内与源文件 sha 一致。
- 模型结构：encoder 输入 `input_ids/attention_mask` int64[1,L] → 输出 `last_hidden_state` float32[1,L,512]；decoder（merged）输入 28 个（含 24 past、`use_cache_branch`）→ 输出 25 个（logits + 24 present）；graph 含 `If` 分支：**else 分支（use_cache_branch=false）不引用任何 past**、then 分支引用 24 past——与实现/pinned 策略一致；算子含 `MatMulInteger/DynamicQuantizeLinear`（int8 量化证据）；opset 11；无外部数据文件（自包含）。
- ORT 版本：Gradle 依赖 1.20.0；`libonnxruntime.so` 字符串含 `1.20.0`；AAR POM 声明 MIT；APK dex 含 ORT Java 类。

### 4.2 tokenizer / vocab / fixtures（独立核验）

- `tokenizer.json`（两方向）：65001 Unigram；normalizer=Precompiled(null)（身份归一化）；pre_tokenizer=WhitespaceSplit+Metaspace(add_prefix_space)；post_processor 追加 `</s>`(0)；`added_tokens`: 0=`</s>`、1=`<unk>`、65000=`<pad>`；**model.unk_id=2 是上游转换瑕疵**（id2 实为 `,`）。
- 独立验证：用 tokenizers 0.23.3 对 20 个 fixture case 重算 ids（patched unk=1），与 `tokenizer_cases.json` **0 mismatch**；未修改的 tokenizer 对 emoji/OOV 会产出 id2 → 证明该瑕疵真实、实现按 unk=1 修正正确。fixtures 覆盖中文长文、全角标点、中英混排、emoji、空白、纯英文、长句等 20 种，含 5 个 unk=1 case。
- vocab.bin：我从 `tokenizer.json` 独立重建（magic/header/pieces/scores），与 assets 两文件**逐字节相同**；`build_nmt_assets.py --check` 实跑 PASS；条目/排序/去重/格式与 NOTICE 一致。
- 说明：`NMT-NOTICE` 写「tokenizer.json 的 unk_id 已修正」；实际**源文件仍为 2，修正在生成/加载时施加**（build_nmt_assets/nmt_reference/NmtVocab 均用 1）——表述可更精确（§5.4-8）。

### 4.3 参考译文与跨平台差异（诚实性）

- 我用 `/tmp/ort120-py`（onnxruntime 1.20.0、tokenizers 0.23.3）+ 项目 `nmt_reference.py` 的模型/分词/分段逻辑，独立复现 `v2_expected.json` 三个 case：**exact_equal=True**（page1 751 字、page27 1154 字、en→zh 61 字），说明 expected 确由 ORT1.20 参考生成、可复现。
- E2E 设备实际 vs expected：page1 785 vs 751（相似度 0.919271）、page27 1115 vs 1154（0.956368）、en→zh 61==61（1.0/exact）——**与报告数字一致**；同设备重复翻译逐字相同；报告/SPEC 明确「zh→en 不承诺逐字一致」，en→zh 本机 exact。**跨平台差异声明诚实、无「跨设备逐字一致」夸大**。
- 需注意：报告 V20.6/SPEC 的「ids 与分段完全一致（不是分词/KV 错误）」在仓库内只有 tokenizer 单测/fixtures 与 segmenter 单测的**间接支持**，**没有设备端 ids/分段 dump 与参考的逐项对比工件**；Lead 口头提到的「Java 引擎桌面与 ORT1.20 expected 逐字一致」也没有对应工件。建议补证据或把措辞改为「已由单测/fixtures 验证分词与分段规则；设备端差异以相似度口径评估」。

### 4.4 进度/取消/回退语义

- 进度：`showTranslateProgress` + `setCancelable(false)`，返回键不可取消；「取消」按钮在 `MainActivity:395-430`；loading→translating 阶段文案与进度（截图 24 加载、26 翻译 2/7 句）；progress bar 中性色（0.00%）。
- 取消：点「取消」→ 置 `translationCancelled`/seq++、关闭进度框、Toast「已取消翻译」、翻译按钮恢复；引擎在 token 步进/句间检查抛 `已取消`，MainActivity 特判取消不弹失败框；E2E 取消 PASS（Toast 窗口捕获=True、文本=False，uiautomator 限制，已声明）；页面不变。
- 回退：NMT 异常 → 词典直译 → 结果框「本地翻译 · %s（词典直译）」+ 回退附注/Toast；**标题未按 SPEC 加「·回退」**；**只对 `TranslationException` 回退**（泛化异常/Error 不回退，OOM 不在 catch 内）；回退 **未做 E2E**（报告 §V20.7 已声明为代码审查 + 词典单测）。

### 4.5 APK / ABI / 零权限 / 网络 / 体积

- 258.42 MiB（[250,270] MiB 内），较 v1.1 大幅增加（模型+ORT），符合 v2.0 用户确认的「约 250MB」；APK 仅 64 位 ABI（arm64-v8a + x86_64），**32 位设备不可安装**；若上 Google Play，270.98MB 十进制超过单 APK 100MB 限制（需 AAB/asset pack/expansion，本任务为本地交付，不阻断）。
- 零 `uses-permission`、无网络代码、无 INTERNET；`largeHeap=true`（110MB/方向 session 的内存设计依据）；`extractNativeLibs=false` + ZIP_STORED libs（可直接加载）。
- 真机 arm64 未实跑（仅有 arm64-v8a 原生库与 Java 逻辑，静态兼容；已声明为限制）。

### 4.6 模型许可合规（重点）

- **上游事实核对（外部只读模型卡，2026-12-01）**：
  - `Helsinki-NLP/opus-mt-zh-en` model card：`license: cc-by-4.0` ✓（与 NMT-NOTICE 声明一致）
  - `Helsinki-NLP/opus-mt-en-zh` model card：`license: apache-2.0` ✓
  - `com.microsoft.onnxruntime:onnxruntime-android:1.20.0` POM：`MIT License` ✓
  - `Xenova/opus-mt-*` 为 ONNX 转换镜像（README 未单独标 license，属 base model 衍生，按 base 许可处理）。
- **现存材料**：`assets/translate/NMT-NOTICE.txt`（2,644 B）含方向/原始模型/许可名/ONNX 转换镜像/来源链接（Helsinki-NLP 主页）/sha256/大小/词表条数/tokenizer 说明；`tools/nmt-src/SOURCES.md` 含 hf-mirror 模型页链接与 asset sha；README 列出许可名。
- **缺口**：NMT-NOTICE **未含**许可 URL（CC-BY-4.0/Apache-2.0/MIT 链接）、原始模型版权声明、CC-BY-4.0 的免责声明通知、Apache-2.0/MIT 的许可全文；**APK 内无任何第三方许可文件**（仅 NMT-NOTICE 与 CC-CEDICT NOTICE）；`tools/nmt-src/` 也无模型 LICENSE 文件。按 CC-BY-4.0/Apache-2.0/MIT 的再分发条款（署名、许可副本/链接、版权/免责声明），当前材料**不完整**，存在合规风险；**非功能阻断、非法律意见**。建议：新增 `assets/translate/THIRD_PARTY_LICENSES.txt`（或 `licenses/` 目录）含三份许可文本/链接与版权/免责声明，并在 App 内「关于/许可」入口展示；同时在 `tools/nmt-src/` 放 upstream LICENSE/NOTICE。
- **词典回退**：CC-CEDICT `NOTICE.txt`（CC BY-SA 4.0 + 来源/镜像）保留且内容未变，v1.1 审计结论继续有效。

### 4.7 回归

- v1.0 四 flow 27/27 + v1.1 import_annotated 12/12 在 v2.0 APK 上 PASS；导出 650/35/32/649 B sha 与 v1.0/v1.1 基准一致（无格式回归）；白平衡回归最大 2.02%（测到的 05）/全量 2.09%（04）。
- APK 检查回归：7 项 PASS，且断言 APK sha256 = `11591eda…`（`e2e_results_v20_regression.json` apk_verify.data.apk_sha256）。

---

## 5. 发现清单（v2.0）

### 5.1 阻断级（不满足明确需求 / 数据错误 / 崩溃 / 导出错误 / 权限网络违规）

**未发现。** 依据：R1–R18 逐条核对（回退子项 PARTIAL 见 §3.3）；102 单测 + 47 E2E 步 + 我的独立复现（expected/tokenizer/vocab/相似度/白平衡/导出）全部一致；APK 权限、网络、ABI、签名、版本、资产全部符合；未复现崩溃/数据丢失/导出错误。

### 5.2 重要（不阻断运行，建议交付前处理）

1. **【许可合规】第三方许可材料不完整**：NMT-NOTICE 仅列许可名/来源，缺许可 URL、版权/免责声明与 Apache-2.0/MIT 许可文本；APK 与仓库均无第三方许可文件。上游许可声明本身经核对为真（CC-BY-4.0 / Apache-2.0 / MIT）。建议补齐后随交付物分发（详见 §4.6）；否则再分发模型/ORT 二进制可能不满足其许可条款。
2. **【README 用户可见错误】**：`README.md:114` 安装命令仍为 `dist/敏感数据标注-v1.1-release.apk`（用户可能装错版本）；`:120` 使用说明仍写「离线词典直译」（v2.0 默认 NMT）；`:115` 写「支持 arm64 / 任意 ABI」（v2.0 仅 arm64-v8a+x86_64，32 位不支持）；`:180` 仍写「aarch64：APK 纯 Java/dex、无 native 库，架构无关」——**v2.0 有 native 库（含 arm64-v8a ORT）**，该句失实；应改为「含 arm64-v8a native 库，真机 arm64 未实测」。
3. **【需求追溯矩阵过期/错误】** `docs/requirements-traceability.md`：
   - `:11` 102 的分解错（写 TextSegmenter 13 + 既有新增 1；实际 TextSegmenter **14**、无「既有新增 1」）；
   - `:12` 47 步算术错（写 8/8+7/7+27/27+12/12=54；实际 47=8+39，APK 7 项检查在 1 个回归步内）；
   - `:32` R13 仍是 v1.0 的「纯 Java 无 lib/、无 native-code、primaryCpuAbi=null」（v2.0 已含 native libs，且设备 primaryCpuAbi=x86_64）；
   - `:33` R14 仍写「单测 76 个 + E2E 45 步」「test-report 505 行」→ 应为 **102/47/699**；
   - `:53` 已知限制仍写「APK 纯 Java/dex 无 native 库」，缺 v2.0 限制（模型质量/跨设备/内存/arm64 未实测）；
   - `:62` 交付清单仍把 `dist/敏感数据标注-v1.1-release.apk` 列为 release APK（应 v2.0，保留 v1.0/v1.1 对照）；缺 NMT assets/NMT-NOTICE/`build_nmt_assets.py`/`nmt_reference.py`。
   - 该文件是验收追溯依据，建议按实际重写 v2.0 行。

### 5.3 轻微（文档/口径/可改进，均不影响功能与结论）

1. **【回退 UI 标题】** 实现 `main_translate_dict_title`=「本地翻译 · %1$s（词典直译）」（`strings_main.xml:58`），SPEC v2.0 要求回退标题「本地翻译 · <方向>（词典直译·回退）」；回退仅靠附注/Toast 说明。另 `main_translate_toast_fallback`（`:62`）未被使用（复用了 `main_translate_fallback_note`）→ 死字符串。
2. **【回退捕获范围】** `MainActivity:317-343` 只对 `TranslationException` 回退；泛化 `Exception` 直接弹「翻译失败」，`OutOfMemoryError`（110MB/方向 session 下低内存风险）无 catch → 理论崩溃而非回退。SPEC「NMT 任何异常 → 回退词典」字面更宽；建议捕获更宽或对 OOM 做兜底。
3. **【首次模型加载耗时未直接测量】** SPEC v2.0 验证 #8 要求记录首次加载耗时；E2E `model_loading_s=None`（APP 未打点），报告 §V20.10 以 7.39−3.92≈3.5s 估算并如实说明。建议 APP 加日志或 E2E 用首轮/缓存轮差值明确记录。
4. **【ids/分段「完全一致」与桌面 exact 缺工件】** 报告 §V20.6 称「ids 与分段完全一致（不是分词/KV 错误）」、Lead 总结称「Java 桌面与 ORT1.20 expected 逐字一致」；仓库只有 tokenizer/segmenter 单测与 fixtures 支持，缺少设备端/桌面 Java 引擎的 ids/分段/译文逐项对比工件。建议补证据或软化措辞（相似度 + 单测/fixtures 已足够支撑验收）。
5. **【报告对 SPEC 的过期「同步建议」】** `test-report.md:529` 称「SPEC 写 MB 建议注明单位」，但当前 `SPEC.md:309` 已明确 258.42MiB/270.98MB/[250,270] MiB；`:597`/`:662` 称 SPEC 引用早期 0.8255/0.9114，但当前 `SPEC.md:315` 已是最终 0.9193/0.9564。报告应删除/更新这两条「文档同步项」（或注明 SPEC 已更新）。
6. **【报告「v1.0/v1.1 章节未改动」不完全属实】** `test-report.md:513` 称未改动，但实际修正了上轮审计指出的文档问题（§7 示例已改为真实值、§4 margin 配对、§6 历史注记）——属改进，建议改为「保留并修正」。
7. **【白平衡口径】** `test-report.md:631` 写「最大 2.02%（05），其余 0.00%」，但 `04_grid_initial` 为 2.089%（全量最大 2.09%）；该 2.02% 是回归 white_balance 步骤所测 4 图的局部最大。建议写「回归步骤测点最大 2.02%；全量截图最大 2.09%」。
8. **【NMT-NOTICE tokenizer 表述】** 写「原始镜像 tokenizer.json 的 unk_id 已…修正」，实际 `tools/nmt-src/*/tokenizer.json` 仍为 `unk_id=2`，修正在生成/加载时施加；建议写成「生成/加载时使用真实 `<unk>` id=1 修正上游 unk_id=2 瑕疵」。
9. **【README/报告小项】** `README.md:4` 写「v1.2/v1.1 新增」（无 v1.2，系笔误）；`test-report.md` 顶部只有 v1.1 提示、无 v2.0 指针（v2.0 章在文末，检索性差）；报告 §V20.11 未列出「双方向 session 约 110MB/方向 native 内存/largeHeap」限制（README 有，Lead 总结有）。
10. **【平台/分发口径】** v2.0 APK 仅含 64 位 ABI（arm64-v8a/x86_64），32 位设备不可安装；258.42MiB/270.98MB 超出 Google Play 单 APK 100MB 限制（需 AAB/asset pack；本任务为本地交付，不阻断）；README 的「任意 ABI」表述应改为「64 位 ABI（arm64-v8a/x86_64）」。
11. **【构建/模型资产获取说明】** README 构建节只描述词典资产重建，未说明 v2.0 需拉取 `onnxruntime-android:1.20.0` 与 NMT 模型 assets（已随仓库提供；换机/离线构建需依赖 Maven/镜像）。属可补充说明。
12. **【旧 v1.1 词典 flow 未在 v2.0 回归】** v2.0 回归只跑 v1.0 27 + v1.1 import 12（SPEC v2.0 如此要求），词典 `translate` flow 未复跑；回退仅代码审查 —— 报告已声明，属可接受口径，建议在追溯表标注。
13. **【历史段落】** `README.md`/`test-report.md` 中 v1.0 段落仍有历史性表述（如「APK 纯 Java 无 native-code」「v1.0 被测二进制=当前 app-release」），建议加「历史版本」标注，避免与 v2.0 混淆。

---

## 6. 已知限制与验证缺口（汇总）

报告 §V20.11 已如实声明并经我复核：① zh→en 不承诺逐字一致（跨平台 int8 ORT ULP 差异，实测相似度 0.9193/0.9564，阈值 0.78/0.85）；② 取消 Toast 文本未自动捕获（窗口检测=True/文本=False）；③ 进度阶段文案未自动捕获（截图人工确认）；④ 词典回退未做 E2E 注入（代码审查 + 词典单测）；⑤ 首次加载耗时受模拟器负载影响、未精确分离（估算）；⑥ 未在 arm64 真机实跑（仅 x86_64 模拟器）；⑦ 相似度不等于语义质量评估。
我在本报告中补充：⑧ 许可材料不完整（§5.2-1）；⑨ 回退标题/捕获范围与 SPEC 有出入、OOM 无 catch（§5.3-1/2）；⑩ 首次加载耗时未按 SPEC #8 直接记录（§5.3-3）；⑪ ids/分段「完全一致」缺直接工件（§5.3-4）；⑫ 64 位 ABI/超大 APK 的分发限制（§5.3-10）。

---

## 7. 最终判定与交付建议

**判定：v2.0 可以交付（技术上无阻断）。**

理由（独立验证）：
1. **需求**：用户新增「神经网络翻译版本」已按确认方案（双向离线 opus-mt int8 ONNX + onnxruntime、保留词典回退）实现；R18 的资产、tokenizer、分段、推理参数、进度/取消、UI、构建、Manifest 均满足；R1–R17 在 v2.0 交付物上全量回归通过；无阻断级功能缺陷。
2. **交付物**：APK `11591eda…c8ce`（270,976,616 B=258.42MiB，versionCode 3/2.0）`dist`=build=设备实装；v2 签名有效；零权限/无网络；native 仅 arm64-v8a+x86_64（ORT 1.20.0）；4 ONNX ZIP_STORED 且 SHA/内容与源一致；2 vocab.bin/NMT-NOTICE/词典回退资产齐全；v1.0/v1.1 APK 保留且未变。
3. **验证**：102/102 单测（官方 XML + 我独立复跑）；47/47 E2E（translate 8 + 回归 39；APK 7 项检查）；我用 ORT1.20 独立复现 expected 3 case 逐字、独立重算 tokenizer 20 case 0 mismatch、独立重建 vocab 逐字节、独立复算相似度 0.919271/0.956368/1.000000、独立重算 37 图白平衡最大 2.089%、回归导出 sha 与 v1.x 一致、`dist/SHA256SUMS.txt` 校验通过。
4. **诚实性**：跨平台差异/相似度口径/已验证的限制声明诚实、无「跨设备逐字一致」夸大；剩余问题主要是许可材料不完整与 README/traceability/report 的文档不一致，均不阻断运行，但**建议交付前修正**。

交付前建议（按优先级，不阻断运行）：
1. **补齐第三方许可材料**（重要）：在 APK assets 与仓库增加 CC-BY-4.0/Apache-2.0/MIT 的许可链接/文本、Helsinki-NLP/Microsoft 版权与免责声明（建议 `THIRD_PARTY_LICENSES`/`licenses/`），并考虑 App 内「关于/许可」入口。
2. **修 README**：安装命令改 v2.0；使用说明改 NMT（词典为回退）；ABI 表述改「arm64-v8a + x86_64（64 位）」；删除/改写「纯 Java 无 native 库」的 aarch64 限制句；修 `v1.2` 笔误。
3. **重写过期的 `requirements-traceability.md`**：102 分解、47=8+39（APK 7 检查）、R13/R14 数字、v2.0 交付清单与已知限制。
4. **修 report 的 2 条过期「SPEC 同步建议」**（SPEC 已含 MiB 与最终相似度）、白平衡 2.02/2.09 口径、§V20.11 补内存/largeHeap 限制；可选：补 fallback 标题「·回退」、扩大回退 catch、增加首次加载日志、补 ids/分段证据或软化措辞。
5. **保持 APK sha256 `11591eda03f11bd81e2a1610e957673fc5b78ccf711efe8f1fb80cc4a3853e26` 不变**；若最终重建，必须重新核对 dist=build=设备实装、签名证书 `435c031c…bc0d`、4 ONNX/2 vocab/NMT-NOTICE 内容、versionCode 3/versionName 2.0、ABI 两套、零权限，并重新声明验证。

> 本报告只记录可独立验证的事实；无法验证处（原始用户对话、真机 arm64、低内存压力、Toast 文本、设备端 ids/分段逐项对比、桌面 Java 引擎 exact 声明）均已显式标注。所有引用行号与 sha256 基于 2026-12-01 11:2x 的文件快照。

---

## 8. 复核记录

| 时间 | 事件 | 结果 |
|---|---|---|
| 2026-11-30 00:25 | v1.0 审计定稿 | R1–R15 PASS；可交付（APK `3121c164…`） |
| 2026-12-01 00:55 | v1.1 审计定稿 | R16/R17 PASS；可交付（APK `307eedc0…`） |
| 2026-12-01 11:07 | 收到 v2.0 审计任务 | 通读 SPEC v2.0、NMT 全部源码/资产/工具/fixtures、报告 699 行、traceability、README、artifacts、截图 |
| 2026-12-01 11:09 | 交付物/单测复核 | APK sha/size/ABI/ORT/资产/ZIP_STORED/签名/零权限/largeHeap/设备实装一致；官方 102/0/0；我独立复跑 102/102 |
| 2026-12-01 11:12 | tokenizer/vocab/参考复现 | 独立重算 20 case ids 0 mismatch（含 unk=1 修正/上游 unk=2 瑕疵）；独立重建 vocab 逐字节；`--check` PASS；ORT1.20 复现 expected 3 case 逐字 |
| 2026-12-01 11:14 | 模型结构/推理参数 | ONNX I/O/If 分支/int8 核实；ORT1.20 首步零长 vs 长度1 past logits bitwise 相同；相似度 0.919271/0.956368/1.0、确定性；37 图白平衡最大 2.089%；E2E 47/47 与 JSON/报告一致 |
| 2026-12-01 11:17 | 许可/文档复核 | 上游许可经 hf-mirror 模型卡核对（CC-BY-4.0/Apache-2.0/MIT）；发现许可材料缺口、README 安装/使用/aarch64 残留、traceability 过期、report 对 SPEC 的过期同步建议 |
| 2026-12-01 11:2x | **v2.0 定稿** | 判定 **v2.0 可交付（无阻断）**；APK sha256 `11591eda…` 保持不变；重要非阻断项：许可材料补齐、README/traceability/report 文档修正 |
