# 需求追溯矩阵（R1–R18 → 实现 → 证据）— v2.0 验收版

> 需求编号见 `SPEC.md` §2（来自用户三份 CSV 原文）。本表由 Lead 维护，供独立审计与最终验收对照。
> 结论：**全部需求已实现并通过验证**；验证证据见 `docs/test-report.md`（定稿）、`docs/spec-audit.md`（独立审计）。
> v2.0 交付 APK：`dist/敏感数据标注-v2.0-release.apk`，sha256 `11591eda03f11bd81e2a1610e957673fc5b78ccf711efe8f1fb80cc4a3853e26`（270,976,616 B，约 258 MiB；versionCode=3/2.0；v1.0/v1.1 APK 保留于 dist 对照）。

## 最终验证数字

| 维度 | 结果 |
|---|---|
| JUnit 单测（官方 Gradle） | **102 tests / 0 failures / 0 errors**（v1.0 41 + v1.1 35 + v2.0 26：NmtVocabTest 12 + TextSegmenterTest 13 + 补充用例 1） |
| E2E（release APK，x86_64 QEMU/API36 模拟器） | **47/47 步 PASS，0 FAIL / 0 BLOCKED** = translate_nmt 8 + v2.0 回归 39（apk 1 步/7 项检查 + primary 16 + dynamic 5 + invalid 5 + import_annotated 12） |
| 导出逐字节 | 回归 3 组期望=实际：28×4 主流程 650 B、dyn6 3×6 35 B、dyn2 5×2 32 B；导入已标注基准导出 649 B 逐字节一致 |
| 白平衡 ΣR:ΣG:ΣB | v1.0/v1.1 全部截图最大 2.09% ≤3%；v2.0 翻译进度/结果/取消/英→中截图 **0.00%**，回归最大 2.02% |
| APP 缺陷 | **0 个**（v1.0 + v1.1 + v2.0） |
| 交付物一致性 | `dist/` 与 `app/build/outputs/apk/release/` APK 逐字节一致；设备实装 `base.apk` 同 sha256 |

| 需求 | 内容摘要 | 实现位置 | 验证证据 | 状态 |
|---|---|---|---|---|
| R1 | 竖屏 APP；首次启动要求导入两份 CSV | `ui/ImportActivity`、`AndroidManifest.xml`（3 个 Activity 均 portrait） | E2E primary：首启进入导入页、开始按钮禁用、SAF 双导入；badging 确认 portrait | ✅ |
| R2 | 问卷方式；每大题一页；一行三列 = 三张同款卡片按 A→B→C 顺序，不区分类型 | `MainActivity.renderPage()` + `res/layout/activity_main.xml`（同款 `MainCard`） | E2E：第 1 页三卡片与内容表第 1 行**逐字一致**（含说明长文），截图无类型标签 | ✅ |
| R3 | 小题数 = 规则表首行总列数 − 1；规则表任意列（≥2） | `data/CsvParser.parseFirstRecord`、`Repository.importRule`、`MainActivity` 动态生成 `QuestionItemView` | 单测（4 字段→3 题）；E2E dynamic：6 列→5 小题、2 列→1 小题 | ✅ |
| R4 | 内容表固定 3 列、任意多行；导出行数=内容行数、列数=规则列数（含 A） | `Repository.importContent`（严格 3 列）、`CsvExporter.build` | 单测 28×3；E2E 导出 28×4、dyn6 3×6、dyn2 5×2 | ✅ |
| R5 | 答案只能 是/否；是=1、否=0；允许不填，导出留空 | `QuestionItemView`（三态）、`CsvExporter`（null→空字段） | 单测空答案；E2E 是/否/再点取消 + 导出含空字段 | ✅ |
| R6 | 规则表 A 列忽略、只保留第一行、第二行起忽略 | `CsvParser.parseFirstRecord`（首记录后立即返回）、`Repository.importRule` | 单测：后续 10 行垃圾（含未闭合引号）仍成功；E2E dyn6 规则各第 2 行垃圾被忽略 | ✅ |
| R7 | 序号忠实抄到导出行 A 列（含特殊字符转义） | `CsvExporter.build` + RFC4180 转义 | 单测（逗号/引号/换行/空串）；E2E 导出第 1/2/5 行含逗号 seq 加引号且逐字一致 | ✅ |
| R8 | 导出 CSV 精确对应；SAF 自选目录；失败必须明确显示失败 | `MainActivity.startExport()/writeAndVerify()`：CreateDocument + 写入 + **回读逐字节校验** + AlertDialog；3 个失败分支均弹「导出失败」 | E2E：导出文件与独立 Python oracle **逐字节相等**、成功弹窗、取消不误报。*失败弹窗分支为代码审查（未做异常注入 E2E），见 test-report §11* | ✅ |
| R9 | 所有数据自动保存；打开回上次页；上一题/下一题/选择题号 | `Repository.setAnswer/setCurrentPage`（立即原子落盘）、`MainActivity` 导航、`QuestionGridActivity` | E2E：答题/跳页后 force-stop → 重启恢复第 27 页且答案在；上/下题/跳题/首末页边界 | ✅ |
| R10 | 题号页状态色：完答=蓝、答了未答完=绿、未答=红 | `QuestionGridAdapter` + `aux_cell_*` drawable | E2E：contentDescription + 截图取色双重验证（#1E88E5/#2E7D32/#C62828 三色） | ✅ |
| R11 | 白平衡：所有像素 ΣR:ΣG:ΣB ≈ 1:1:1 | `res/values/colors.xml` 中性色板；状态色仅浅底+小面积描边 | `tools/white_balance.py`：4 张必测图 0.00%/0.00%/0.00%/2.02%，全量最大 2.09% | ✅ |
| R12 | 长正文换行正确显示、超屏可滚动 | 唯一 `ScrollView` + `TextView` 原文（无 singleLine/maxLines/HTML） | E2E：第 27 行 374 字/8 换行逐字一致（1044 B）、滚动到底、连续空行保留 | ✅ |
| R13 | 测试用 QEMU/成熟方案；成品支持 aarch64，非 x86-only | Android Emulator（QEMU/KVM，x86_64 API36）测试；v1.0/v1.1 纯 Java 无 native；v2.0 含 arm64-v8a+x86_64 ORT 原生库 | v2.0 APK：native-code 恰为 `arm64-v8a`+`x86_64`，两 ABI 均含 onnxruntime 库；**aarch64 支持由 arm64-v8a 原生库+无 ABI 限制保证**；*真机 arm64 未实跑，见 test-report §V20.11* | ✅ |
| R14 | 详尽测试：权限、导入导出、保存、格式、显示及必要之处 | 单测 102 个 + E2E 47 步（v1.0 27 + v1.1 12 + v2.0 8）+ APK 检查 + 动态/异常数据 + 白平衡 | `docs/test-report.md`（699 行定稿）+ `docs/artifacts/`（JSON/截图/逐字节工件） | ✅ |
| R15 | 不清楚就问，不猜 | 已就「输出列数矛盾」与「导出方式」向用户确认（动态列数 / SAF） | `SPEC.md` 开头决策记录；样例输出 5 列矛盾按用户确认处理 | ✅ |
| **R16** | v1.1：本地离线词典翻译（仅中英；顶栏按钮，自动判向，弹窗可复制） | `data/translate/DictionaryTranslator`（纯 Java 直译）、`TranslateDictionaryLoader`（assets 加载+双格式回退）、`MainActivity.startTranslate/showTranslateDialog`、`res/layout/dialog_translate.xml`、顶栏 `btn_translate` | 单测 19 项（翻译器方向/分词/短语/标点/确定性）+ 16 项（导入校验，R17）；合计 v1.1 新增 35 项；`tools/build_translate_dict.py --self-test` 33 项 + `--check` 逐字节；装机冒烟：本地加载→「本地翻译 · 中 → 英（词典直译）」弹窗→复制/关闭；E2E translate flow 6/6 PASS（中→英第1页 7003 字/第27页长文 13,542 字、英→中、滚动/复制/关闭、白平衡 0.00%） | ✅ |
| **R17** | v1.1：导入已标注数据（输出格式 CSV，严格校验后覆盖回填） | `data/AnnotatedAnswersImporter`（五条校验）、`Repository.applyImportedAnswers`（原子替换+持久化）、`MainActivity` 菜单入口/确认/SAF/结果弹窗 | 单测 16 项（合法/四类错误文案与行号/空表）；装机冒烟：合法 28 行→「已导入 28 行答案，其中未答 81 个」→已答 2/3 回填正确；E2E import_annotated flow 12/12 PASS（成功回填/重启保持/四类错误文案且答案不变/取消；基准导出 649B 逐字节） | ✅ |
| **R18** | v2.0：离线神经网络翻译（中英双向，opus-mt int8 ONNX + onnxruntime-android 1.20；进度/取消；失败回退词典） | `data/translate/nmt/NmtTranslator`（ORT 推理：KV cache/贪心/no-repeat-3/pinned encoder KV/进度/取消）、`data/translate/tokenizer/{NmtVocab,TextSegmenter}`、`TranslateDirection`；`assets/translate/nmt/**`（4 ONNX + 2 vocab.bin + NMT-NOTICE）；MainActivity 进度框/结果框/回退；`dialog_translate_progress.xml` | 单测 102/102（NmtVocab 与 Python ids 逐元素等、TextSegmenter）；`build_nmt_assets.py --check` 逐字节；装机冒烟：page1 相似度 0.9193、page27 0.9564、en→zh 逐字 1.0、取消生效、进度框可见；E2E translate_nmt 8/8 PASS（相似度 0.9193/0.9564/1.0000、两次逐字相同、取消生效、进度框可见、白平衡 0.00%）；跨平台数值差异已诚实声明 | ✅ |

## 用户已确认的关键决策

1. **输出列数**：按导入的规则表动态导出（样例规则表 4 列 → 导出「序号 + 3 答案」= 4 列）；样例输出文件 5 列是模拟数据，不参与运行。
2. **导出方式**：系统文件选择器 SAF（`ACTION_CREATE_DOCUMENT`），用户自选目录，不申请存储权限。
3. **v1.1 翻译引擎**（2026-11-30 确认）：离线词典直译（CC-CEDICT 词库 + 最长匹配分词，纯 Java，APK 仅 +约 3.6MB、瞬时、零权限、无 native 库）；不做网络翻译、不做神经网络模型。
4. **v1.1 翻译交互**：顶栏「翻译」按钮 + 弹窗，自动识别方向（中→英/英→中），可复制。
5. **v1.1 导入已标注数据**：主界面入口 + 严格校验后回填（行数/列数/A 列序号逐字符/答案仅 1、0、空）；成功后覆盖并自动保存。
6. **v2.0 翻译引擎**（2026-12-01 确认）：双向离线神经网络翻译（opus-mt int8 ONNX + onnxruntime-android，APK 约 250–270MB），保留 v1.1 词典引擎作为自动回退。
7. **v2.0 验收口径**：由于 int8 量化 + ORT/CPU 跨平台浮点末位差异，跨设备不承诺逐字一致；E2E 用「字符相似度阈值 + 结构断言 + 同设备重复确定性」，详见 SPEC v2.0 验证要求。

## 已知限制（如实声明，详见 test-report §11）

- R8 导出失败弹窗分支：代码审查（写入异常/回读不一致/流为 null 均弹「导出失败」），未做异常注入 E2E。
- 自动保存极端落盘失败（内部存储满/文件系统损坏）：仅 `Log.e`，不弹提示（正常存储条件下无影响）。
- 真机 arm64 未实跑：v2.0 含 arm64-v8a 原生库（onnxruntime），支持 aarch64 安装运行；实际运行测试在 x86_64 QEMU 模拟器完成。
- **v2.0 NMT**：翻译质量非完美；int8 内核跨平台数值差异导致措辞级差异（不承诺逐字一致）；首次加载约 3–4s（估算，无直接日志）；双方向 session 约 110MB/方向 native 内存（largeHeap）；回退仅捕获 TranslationException（OOM 等非受检错误显示翻译失败、不崩溃）。
- **v1.1 翻译**：词典直译质量有限（长句不流畅、长文直译可达上万字符）；「复制译文」Toast/剪贴板未做程序化断言（按钮点击已验证）；词库首载约数秒、未做低内存压测（见 test-report §V8）。
- **v1.1 导入已标注**：四类格式/内容校验已 E2E 覆盖；编码/CSV 结构错误沿用 v1.0 单测覆盖，未做 E2E 注入。
- **词库已知优化项**（不阻断）：约 20% en_zh 键含括号/符号、632 个 zh_en 键超过 8 字，运行期最长匹配不会命中，属可优化体积/词条（审计 §4.3）。
- **许可说明**：源 assets 为 `.tsv.gz`，aapt2 打包会解压为 APK 内 `.tsv`（加载器双格式兼容）；NOTICE 按源资产名描述，实际 APK 内容与源 gunzip 字节一致（已独立核对）。

## 交付物清单

- 源码工程：`annotation-app/`（Gradle 9.8 wrapper，可重复构建；构建说明见 `README.md`）
- 签名 release APK：`annotation-app/dist/敏感数据标注-v1.1-release.apk`（v1.0 保留对照）
- 测试报告：`annotation-app/docs/test-report.md`（定稿）
- 独立审计：`annotation-app/docs/spec-audit.md`
- 需求契约：`annotation-app/SPEC.md`
- 截图与证据：`annotation-app/docs/screenshots/`、`annotation-app/docs/artifacts/`
- 测试工具：`annotation-app/tools/`（`e2e_driver.py` / `ui.py` / `gen_expected.py` / `white_balance.py` / `verify_apk.py` / `gen_fixtures.py` / `build_translate_dict.py`，均可复跑）
- 离线词表与许可：`annotation-app/app/src/main/assets/translate/`（NMT 模型 + 词典回退）、`annotation-app/tools/nmt-src/`、`annotation-app/THIRD_PARTY_LICENSES.md`、`annotation-app/licenses/`
