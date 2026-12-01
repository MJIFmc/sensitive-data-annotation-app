# CC-CEDICT 词库原始数据（离线词典翻译的输入）

- 文件：`cedict_raw.txt`（UTF-8，CC-CEDICT 格式：`traditional simplified [pinyin] /def1/def2/.../`）
- 条目数：约 125,492 条（含注释行共 125,521 行）
- 来源：CC-CEDICT（https://www.mdbg.net/chinese/dictionary?page=cc-cedict），
  本副本取自 https://github.com/rhcarvalho/cedict 的同步镜像
  （`cedict_1_0_ts_utf-8_mdbg.txt`，生成时间以 `meta.csv` 的 release 日期为准）。
- 许可：CC-CEDICT 采用 **CC BY-SA 4.0**；上游镜像仓库代码为 Apache-2.0。
  本工程仅在 APK 中派生出压缩词表资产（`app/src/main/assets/translate/*.tsv.gz`），
  并在应用内 `assets/translate/NOTICE.txt` 与 README 中保留署名与许可说明；
  如再分发本工程/APK，须继续遵守 CC BY-SA 4.0。
- 该原始文件体积约 10MB，仅为重建词表资产所需；日常构建**不需要**它。
- 重新获取（如文件缺失）：
  ```bash
  curl -fSL -o tools/dict-src/cedict_raw.txt \
    'https://raw.githubusercontent.com/rhcarvalho/cedict/main/cedict_1_0_ts_utf-8_mdbg.txt'
  # 若 raw 403，可用：curl -fSL -o repo.tar.gz 'https://codeload.github.com/rhcarvalho/cedict/tar.gz/refs/heads/main'
  ```
