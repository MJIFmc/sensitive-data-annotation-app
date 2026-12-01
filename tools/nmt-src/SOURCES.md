# NMT 模型来源与许可见 `app/src/main/assets/translate/NMT-NOTICE.txt`

| 方向 | ONNX 来源（镜像） | 原始模型 | 许可 |
|---|---|---|---|
| 中→英 | https://hf-mirror.com/Xenova/opus-mt-zh-en （onnx/*_quantized.onnx，transformers.js 转换） | Helsinki-NLP/opus-mt-zh-en | CC-BY-4.0 |
| 英→中 | https://hf-mirror.com/Xenova/opus-mt-en-zh （onnx/*_quantized.onnx，transformers.js 转换） | Helsinki-NLP/opus-mt-en-zh | Apache-2.0 |

asset 文件 SHA256（与源文件一致）：
```
84d5e171b626bc8b6b220d022ac58696e9528c25deeacca62b5cbf4364547a99  assets/translate/nmt/zh_en/encoder.onnx
c6b7f04ff1ba0fbd1bf6852599b4c0cad6fe512d57cd887f44ef36cf705424cb  assets/translate/nmt/zh_en/decoder.onnx
d3b7912bf6a9bd27e4c074c2df91d4ff3d5b4bc5f7f6c8d7cc9c805c98fbafee  assets/translate/nmt/en_zh/encoder.onnx
023be4f841f4c47cd65fffcbaa81c0d99d7f7e0138f7ba0e03fa220a4e688aff  assets/translate/nmt/en_zh/decoder.onnx
```
`tokenizer.json` 保留用于从 `tools/build_nmt_assets.py` 重新生成 vocab.bin（65001 词表 Unigram + 预分词 Metaspace）。

## tokenizer.json（65001 词表 Unigram，构建时用于生成 vocab.bin）

仓库不直接包含 tokenizer.json（约 6.1MB/方向），由 `tools/fetch_nmt_models.py` 下载并校验：

```
b306d0301cf280bfd647d7067b5ade2a97b987e6d678df110703c002433643ff  tools/nmt-src/zh_en/tokenizer.json
d0c7da27056e8f42adce9e76d8e792e5daa64e15f5acd2e7aabf0121877dd4c1  tools/nmt-src/en_zh/tokenizer.json
```

注意：上游 tokenizer.json 的 `model.unk_id=2` 为转换瑕疵（id 2 是逗号），本项目实现与 fixtures 均按真实 `<unk>` id=1 处理。
