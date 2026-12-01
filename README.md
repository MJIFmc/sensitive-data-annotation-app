# 敏感数据标注（竖屏 Android · 离线神经翻译）

面向「阅读材料 + 判断题」式数据标注场景的竖屏 Android App：导入内容表 / 规则表 CSV，以问卷形式逐题作答，导出标准 CSV；内置**完全离线**的中英神经翻译（opus-mt int8 ONNX + ONNX Runtime）。

应用**零权限、不联网**，所有数据只保存在设备本机。

- **下载**：见 [Releases](https://github.com/MJIFmc/sensitive-data-annotation-app/releases/latest)（APK，约 258 MiB）
- **文档**：[需求契约 SPEC](SPEC.md) · [测试报告](docs/test-report.md) · [独立审计](docs/spec-audit.md)
- **许可**：代码 [Apache-2.0](LICENSE)；第三方组件见 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

## 功能

- **问卷式标注**：每道大题一页，三张阅读材料卡片（序号/标题/正文），小题数量由规则表首行列数动态决定（A 列占位，B 列起每列一个小题）；是/否作答（1/0，可留空）。
- **CSV 导入**：内容表（3 列：序号/标题/正文）与规则表（首行含小题，第二行起忽略）；支持 UTF-8 / UTF-16、BOM、RFC 4180 引号与换行；空物理行忽略。
- **CSV 导出**：行列数严格跟随导入的规则表（含 A 列占位），CRLF、无 BOM、无表头、序号原样；写入 SAF 目标后**回读逐字节校验**，失败明确提示。
- **自动保存 / 恢复**：作答与当前页实时原子落盘（JSON），重启回到上次页面。
- **导航**：上一题 / 下一题 / 题号页跳转；题号页状态色（蓝=已答完、绿=部分作答、红=未答）。
- **离线神经翻译（v2.0）**：中↔英自动判向，逐句翻译，进度弹窗可取消；模型不可用时自动回退词典直译。翻译全过程本地推理，不联网。
- **导入已标注数据（v1.1）**：严格校验行列数/序号/答案值后覆盖回填，失败不改动现有答案。
- **白平衡**：中性色板，截图 ΣR:ΣG:ΣB 偏差 ≤3%。

## 截图

| 问卷主页 | 题号页 | 神经翻译（进度） | 神经翻译（结果） |
|---|---|---|---|
| ![主页](docs/screenshots/02_main_page1.png) | ![题号](docs/screenshots/05_grid_states.png) | ![进度](docs/screenshots/24_nmt_page1_progress.png) | ![结果](docs/screenshots/25_nmt_page1_result.png) |

## 下载与安装

从 [Releases](https://github.com/MJIFmc/sensitive-data-annotation-app/releases/latest) 下载：

| 版本 | 文件 | 说明 |
|---|---|---|
| **v2.0（当前）** | `敏感数据标注-v2.0-release.apk` | 270,976,616 B（258.42 MiB）；sha256 `11591eda03f11bd81e2a1610e957673fc5b78ccf711efe8f1fb80cc4a3853e26`；含 arm64-v8a + x86_64 原生库 |
| v1.1 | `敏感数据标注-v1.1-release.apk` | 词典翻译版，纯 Java 无原生库 |
| v1.0 | `敏感数据标注-v1.0-release.apk` | 历史版本 |

要求：Android 8.0+（minSdk 26），竖屏；安装不需要任何权限。手机/模拟器直接用系统安装器打开 APK 即可（需允许「安装未知来源应用」）。

## 构建

环境：JDK 17、Android SDK（compileSdk 36 / build-tools 36.0.0）、Gradle 9.8（自带 wrapper）。

```bash
git clone https://github.com/MJIFmc/sensitive-data-annotation-app.git
cd sensitive-data-annotation-app

# 1) 下载离线 NMT 模型与 tokenizer（约 229MB，不进仓库；自动校验 SHA256）
python3 tools/fetch_nmt_models.py          # 校验已有文件可加 --check

# 2) 生成模型配套资产（vocab.bin / NMT-NOTICE）
python3 tools/build_nmt_assets.py

# 3) 生成词典回退资产（下载 CC-CEDICT 并转换）
python3 tools/build_translate_dict.py --download

# 4) 构建与单测
./gradlew :app:testDebugUnitTest :app:assembleDebug
```

可选：发布签名。复制 `keystore.properties.example` 为 `keystore.properties` 并填写自己的 keystore（该文件已被 `.gitignore` 忽略），然后 `./gradlew :app:assembleRelease`；未配置签名时 `assembleRelease` 产出未签名 APK（`app-release-unsigned.apk`）。

> 网络提示：若 `./gradlew` 首次下载 Gradle 发行包较慢，可自行安装 Gradle 9.8 后直接运行 `gradle :app:testDebugUnitTest`，或为 `gradle/wrapper/gradle-wrapper.properties` 配置可达镜像。

> 说明：本仓库不包含 ONNX 模型与生成资产（体积与许可原因），也不包含签名密钥；`local.properties` 需自行创建（`sdk.dir=<SDK 路径>`）。

## 测试

- **JVM 单元测试 102 个**（CSV 解析/导出逐字节、状态 JSON、CSV 异常、词典翻译、已标注校验、NMT 词表/分段器）：`./gradlew :app:testDebugUnitTest`
- **模拟器 E2E 47/47 步**：v2.0 翻译流程 8 步（进度/取消/中→英/英→中/长文/确定性/相似度/白平衡）+ APK 检查 + v1.0 全量回归 27 步 + v1.1 导入已标注 12 步。见 [测试报告](docs/test-report.md)；驱动工具在 `tools/`
- **独立审计**：[docs/spec-audit.md](docs/spec-audit.md)（v2.0 可交付，无阻断）

## 技术实现

- **NMT**：Helsinki-NLP opus-mt 中→英 / 英→中（MarianMT），int8 量化 ONNX，经 onnxruntime-android 1.20 在设备本地推理；merged-decoder KV cache（首步零长 past + `use_cache_branch=false`，后续固定首步 encoder KV）、贪心解码 + no-repeat-3gram、`max_new_tokens=min(256, max(16, srcTok*3+8))`；65001 词表 Unigram tokenizer 以紧凑二进制 `vocab.bin` 加载；长文本按段落/句子切分，逐句翻译后按方向拼接。
- **Android**：纯 Java + Framework（无 AndroidX/Kotlin），竖屏锁定；JSON 状态原子持久化（tmp+rename）；SAF 导入/导出；白平衡中性色板。
- **体积与内存**：APK 约 258MiB（模型 216MB + ORT 原生库）；已开启 `largeHeap`，双方向各缓存一套 ORT session（约 110MB/方向 native 内存）。

## 隐私与安全

- App **不申请任何权限、不联网**；标注数据与导出文件只经系统文件选择器在本机读写。
- 本仓库**不包含**签名密钥（`keystore/`、`keystore.properties` 均被忽略）、个人数据或访问令牌；构建日志与测试证据（`docs/artifacts/`）不入库。
- 示例 CSV 为需求文档文本与合成测试数据，不含真实敏感数据。
- 第三方模型不随仓库分发，由 `tools/fetch_nmt_models.py` 下载并校验 SHA256。

## 第三方与许可

代码以 **Apache-2.0** 许可发布。第三方组件：

| 组件 | 许可 | 说明 |
|---|---|---|
| [Helsinki-NLP/opus-mt-zh-en](https://huggingface.co/Helsinki-NLP/opus-mt-zh-en) | CC-BY-4.0 | 中→英模型（ONNX 量化版由 [Xenova](https://huggingface.co/Xenova/opus-mt-zh-en) 转换） |
| [Helsinki-NLP/opus-mt-en-zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh) | Apache-2.0 | 英→中模型（同上） |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | MIT | 本地推理运行库 |
| [CC-CEDICT](https://www.mdbg.net/chinese/dictionary?page=cc-cedict) | CC BY-SA 4.0 | 词典回退数据（构建时生成） |

详见 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) 与 `licenses/`。

## 已知限制

- **跨平台译文差异**：int8 量化模型在不同 CPU / ORT 内核下存在浮点末位差异，同一段文本在不同设备上的译文可能有措辞级差异，**不承诺逐字一致**（E2E 使用相似度阈值 + 同设备重复确定性验证）。
- **首次翻译加载**：第一次点「翻译」需加载模型（模拟器约 3–4s，低端真机可能更久）；双方向 session 常驻占用约 110MB/方向 native 内存。
- **真机 arm64 未实跑**：仅 x86_64 模拟器完整验证；APK 含 arm64-v8a 原生库。
- **翻译质量**：明显优于词典直译，但仍非完美；回退词典为逐词/短语级。
- 应用内暂未提供独立「开源许可」页面（许可文件随仓库与 APK assets 提供）。

## 版本历史

- **v2.0**（2026-12）：新增离线中英神经翻译（opus-mt int8 ONNX + ONNX Runtime），进度/取消、词典自动回退；APK 约 258MiB。
- **v1.1**（2026-11）：新增本地词典翻译（中英）与「导入已标注数据」。
- **v1.0**（2026-11）：问卷式标注、CSV 导入导出、自动保存、题号页、白平衡。

## 致谢

模型来自 [Helsinki-NLP](https://huggingface.co/Helsinki-NLP)（OPUS-MT），ONNX 量化版本来自 [Xenova](https://huggingface.co/Xenova)，推理运行库来自 [ONNX Runtime](https://github.com/microsoft/onnxruntime)，词典数据来自 CC-CEDICT。
