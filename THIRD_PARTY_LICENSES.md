# 第三方组件与许可（敏感数据标注 APP v2.0）

本工程/APK 包含或派生自以下第三方作品。分发本工程或 APK 时请保留相应署名与许可说明。
（本文件为工程级汇总；APK 内对应 assets 中也内嵌了 NMT-NOTICE.txt 与 NOTICE.txt。）

## 1. 离线神经网络翻译模型（v2.0）

| 组件 | 版权/来源 | 许可 | 链接 |
|---|---|---|---|
| opus-mt 中→英（`assets/translate/nmt/zh_en/*`，int8 ONNX 派生） | Helsinki-NLP（MarianMT / OPUS-MT project） | **CC-BY-4.0** | 模型：https://huggingface.co/Helsinki-NLP/opus-mt-zh-en ；许可：https://creativecommons.org/licenses/by/4.0/ |
| opus-mt 英→中（`assets/translate/nmt/en_zh/*`，int8 ONNX 派生） | Helsinki-NLP（MarianMT / OPUS-MT project） | **Apache-2.0** | 模型：https://huggingface.co/Helsinki-NLP/opus-mt-en-zh ；许可：https://www.apache.org/licenses/LICENSE-2.0 |
| ONNX 量化/格式转换版本 | Xenova（transformers.js 模型转换） | 原始模型许可同上；转换文件按原许可再分发 | https://huggingface.co/Xenova/opus-mt-zh-en ；https://huggingface.co/Xenova/opus-mt-en-zh |
| tokenizer 词表（65001 词表，`vocab.bin` 派生） | 随上述模型发布（tokenizer.json） | 同上 | 见 `tools/nmt-src/<dir>/tokenizer.json` |

> 修改说明：本项目使用上述模型的 **int8 动态量化 ONNX 版本**（由 Xenova 发布），并从中提取 tokenizer 词表生成紧凑二进制 `vocab.bin`；模型文件本身未再训练/微调，仅做格式与词表提取。模型 SHA256 见 `tools/nmt-src/SOURCES.md` 与 APK 内 `assets/translate/NMT-NOTICE.txt`。

## 2. 推理运行库

| 组件 | 版权 | 许可 | 链接 |
|---|---|---|---|
| ONNX Runtime（`onnxruntime-android` 1.20.0，Java+原生库） | Microsoft Corporation | **MIT**（文本见 `licenses/MIT-onnxruntime.txt`） | https://github.com/microsoft/onnxruntime |

## 3. 离线词典（v1.1 保留，v2.0 作为回退）

| 组件 | 版权/来源 | 许可 | 链接 |
|---|---|---|---|
| CC-CEDICT（汉英词典）及其派生压缩词表（`assets/translate/zh_en.tsv.gz`、`en_zh.tsv.gz`） | CC-CEDICT contributors / MDBG | **CC BY-SA 4.0** | 词典：https://www.mdbg.net/chinese/dictionary?page=cc-cedict ；许可：https://creativecommons.org/licenses/by-sa/4.0/ ；镜像：https://github.com/rhcarvalho/cedict |

> CC-CEDICT 派生词表（`*.tsv.gz`）作为 CC BY-SA 4.0 衍生数据继续适用该许可；修改方式为筛选/清洗/压缩（详见 `tools/build_translate_dict.py`）。

## 4. 其他

- Android Framework / Gradle / AGP 等构建工具不在本工程再分发范围内。
- 本应用**不申请任何权限、不联网**；翻译与标注均在设备本地完成。

## 免责声明（非法律意见）

本工程为本地演示/工具性质项目。上述许可信息按上游公开信息整理，如需对外分发请自行核对上游最新许可文本并履行署名/同许可等义务（尤其 CC-BY-4.0、CC BY-SA 4.0 的署名与相同方式共享要求，以及 Apache-2.0 的 NOTICE 要求）。应用内暂未设置独立「开源许可」页面，属于已知可改进项。
