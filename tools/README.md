# tools/ — 测试工具（test-engineer 所有）

全部脚本只依赖 **Python 3 标准库**（`white_balance.py` / `e2e_driver.py` 在装有 Pillow 时用其加速
PNG 解码，否则自动退回内置解码器；`verify_apk.py` 调用 SDK 的 `aapt2`/`apksigner`/`adb`）。
脚本均可先跑 `--self-test` 做无设备自检。

| 文件 | 作用 | 自检命令 |
|---|---|---|
| `build_translate_dict.py` | 词典资产生成/校验（dev-data 维护；测试侧只跑 `--self-test`/`--check`，不生成）。 | `python3 tools/build_translate_dict.py --self-test` |
| `build_nmt_assets.py` | v2.0 NMT 资产生成/校验（dev-data 维护）：`vocab.bin`/`NMT-NOTICE.txt`/fixtures/vocab；`--check` 逐字节；`--fixtures` 需 `/tmp/nmt-venv` 的 tokenizers。测试侧只跑 `--check`。 | `python3 tools/build_nmt_assets.py --check` |
| `gen_expected.py` | **独立 Python 参考实现**：按 SPEC §5 解析内容表/规则表、按答案 JSON 生成导出 CSV；`--verify` 逐字节比对实际导出文件并打印首个差异。是单测与 E2E 的 oracle。 | `python3 tools/gen_expected.py --self-test` |
| `gen_fixtures.py` | 用 `gen_expected.py` 从 `tools/testdata/` 生成 `app/src/test/resources/testdata/` 固定期望（28×3 字段 JSON、规则首记录 JSON、导出期望字节、manifest）。`--check` 校验期望文件未漂移。 | `python3 tools/gen_fixtures.py --check` |
| `ui.py` | adb + `uiautomator dump` 的最小 UI 驱动：按文本/contentDescription/resource-id 查找、点击、输入、滚动、截图。 | `python3 tools/ui.py --self-test` |
| `e2e_driver.py` | SPEC §7 端到端：SAF 导入两份 CSV（真实系统文件选择器）→ 卡片原文 → 答题/跳题/状态色 → 长文滚动 → force-stop 恢复 → SAF 导出并 `adb pull` 逐字节比对 → 动态列数 → 异常导入 → 旋转/边界 → 白平衡；v1.1 新增 `translate`（词典翻译弹窗/复制/关闭/中→英/英→中/长文）与 `import_annotated`（导入已标注：回填/重启保持/4 类错误答案不变/取消）；v2.0 新增 `translate_nmt`（神经翻译进度框/阶段耗时、译文与 `tools/nmt-fixtures/expected` 逐字一致、第 27 页长文、取消、英→中；APK 检查走 `verify_apk.py --expect-nmt`）。产出 `docs/artifacts/e2e_results*.json`。 | `python3 tools/e2e_driver.py --self-test` |
| `white_balance.py` | 截图 ΣR:ΣG:ΣB 归一化与 1:1:1 的通道偏差（阈值默认 3%），支持裁剪区域；纯标准库 PNG 解码（8-bit RGB/RGBA/grey）。 | `python3 tools/white_balance.py --self-test` |
| `verify_apk.py` | APK 交付检查：默认（v1.x）zip 内无 `lib/`/`*.so`、badging 无 native-code；`--expect-nmt`（v2.0）改为 lib 仅 `arm64-v8a`+`x86_64` 的 ORT 原生库、badging native-code 同为这两个 ABI、NMT 资产（4 个 int8 onnx 以 ZIP_STORED 未压缩存储、vocab.bin、NMT-NOTICE）与词典回退词表；`apksigner verify`、Manifest 零权限、`dumpsys` 设备端权限；可断言 versionCode/versionName/APK 体积。 | `python3 tools/verify_apk.py --self-test` |

## 常用命令

```bash
# 1) 由用户样例+固定答案生成期望导出（stdout 为 CSV 字节）
python3 tools/gen_expected.py --content tools/testdata/content_input_sample.csv \
    --rule tools/testdata/rule_input_sample.csv \
    --answers /path/answers.json -o /tmp/expected.csv

# 2) 与 APP 实际导出的文件逐字节比对（exit 0=相同，1=不同并打印首个差异字节）
python3 tools/gen_expected.py --content c.csv --rule r.csv \
    --answers a.json --verify /tmp/pulled_from_device.csv

# 3) APK 交付检查
#    v1.x（纯 Java 语义）
python3 tools/verify_apk.py --apk dist/敏感数据标注-v1.1-release.apk     --json docs/artifacts/verify_apk_v11.json
#    v2.0（NMT/ORT 语义：ABI + NMT 资产 + 体积 + 版本）
python3 tools/verify_apk.py --apk app/build/outputs/apk/release/app-release.apk \
    --device --expect-nmt --expect-version-code 3 --expect-version-name 2.0 \
    --expect-size-mb 250,270 --json docs/artifacts/verify_apk.json

# 4) 全量回归（v2.0：v1.0 四 flow + v1.1 导入已标注 + v2.0 神经翻译）
python3 tools/e2e_driver.py --flows apk,primary,dynamic,invalid,import_annotated,translate_nmt \
    --apk app/build/outputs/apk/release/app-release.apk \
    --json docs/artifacts/e2e_results_v20.json
# 只跑 v2.0 神经翻译 flow（依赖 tools/nmt-fixtures/expected/ 参考译文）
python3 tools/e2e_driver.py --flows translate_nmt \
    --apk app/build/outputs/apk/release/app-release.apk \
    --json docs/artifacts/e2e_results_translate_nmt.json

# 5) 白平衡（对 E2E 产出的截图独立复核）
python3 tools/white_balance.py docs/screenshots/*.png --json /tmp/wb.json
```

## answers JSON 格式（gen_expected / e2e 判定答案）

`1`=是、`0`=否、`null`=未答；支持三种写法：

```json
{"rows": [[1, 0, null], [null, null, 1]]}      // 按行（推荐，E2E 使用）
{"NO-1003": [1, 0, null], "NO-1004": [null, 1, 0]}   // 按内容表 A 列 seq
{"1": [1, 0, null], "2": [0, 1, null]}          // 按 1 起始行号
```

注意：导出列数 = 规则表首行总列数（A 列占位 + N 个小题 → N+1 列），**不硬编码 3/5**。
`tools/testdata/content_output_sample.csv` 是 5 列模拟数据，仅作格式示意（用户已确认）。
