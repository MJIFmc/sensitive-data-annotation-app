package com.mjif.datannotation.data;

import java.util.List;

/**
 * 输出 CSV 构造器（纯 Java，不依赖 Android）。
 * 行数 = content.size()；列数 = 1 + questions.size()；列 A 为序号，其余为 1/0/空。
 * 行尾 CRLF（含最后一行）；UTF-8 无 BOM；无表头；字段按需加双引号转义。
 */
public final class CsvExporter {

    private CsvExporter() {
    }

    /**
     * @param content   内容输入表格全部行（顺序即输出行顺序）
     * @param questions 规则输入表首行除 A 列外的全部小题（顺序即输出列顺序，仅用于确定列数）
     * @param answers   与 content 等长的列表；每项与 questions 等长，元素为 1 / 0 / null(未答)
     * @return 完整 CSV 文本（每条记录以 CRLF 结束，含最后一条；0 行内容返回空字符串）
     */
    public static String build(List<ContentRow> content,
                               List<String> questions,
                               List<List<Integer>> answers) {
        if (content == null) {
            throw new IllegalArgumentException("内容行列表不能为空");
        }
        if (questions == null) {
            throw new IllegalArgumentException("小题列表不能为空");
        }
        if (answers == null) {
            throw new IllegalArgumentException("答案列表不能为空");
        }
        if (answers.size() != content.size()) {
            throw new IllegalArgumentException(
                    "答案行数为 " + answers.size() + "，与内容行数 " + content.size() + " 不一致");
        }
        final int questionCount = questions.size();
        StringBuilder sb = new StringBuilder(64 + content.size() * (12 + questionCount * 2));
        for (int rowIndex = 0; rowIndex < content.size(); rowIndex++) {
            ContentRow row = content.get(rowIndex);
            if (row == null) {
                throw new IllegalArgumentException("内容第 " + (rowIndex + 1) + " 行为空");
            }
            List<Integer> rowAnswers = answers.get(rowIndex);
            if (rowAnswers == null) {
                throw new IllegalArgumentException("第 " + (rowIndex + 1) + " 行答案为空");
            }
            if (rowAnswers.size() != questionCount) {
                throw new IllegalArgumentException(
                        "第 " + (rowIndex + 1) + " 行有 " + rowAnswers.size()
                                + " 个答案，应为 " + questionCount + " 个");
            }
            appendField(sb, row.seq);
            for (int q = 0; q < questionCount; q++) {
                sb.append(',');
                Integer value = rowAnswers.get(q);
                if (value == null) {
                    // 未答：对应栏位留空
                } else if (value.intValue() == 1) {
                    sb.append('1');
                } else if (value.intValue() == 0) {
                    sb.append('0');
                } else {
                    throw new IllegalArgumentException(
                            "第 " + (rowIndex + 1) + " 行第 " + (q + 1)
                                    + " 个答案只能为 1、0 或空（未答）");
                }
            }
            sb.append("\r\n");
        }
        return sb.toString();
    }

    /** RFC 4180 最小化引号：仅当字段含 , " CR LF 时用双引号包裹，内部 " 写成 ""。 */
    private static void appendField(StringBuilder sb, String value) {
        String text = value == null ? "" : value;
        boolean needsQuoting = false;
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c == ',' || c == '"' || c == '\r' || c == '\n') {
                needsQuoting = true;
                break;
            }
        }
        if (!needsQuoting) {
            sb.append(text);
            return;
        }
        sb.append('"');
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c == '"') {
                sb.append("\"\"");
            } else {
                sb.append(c);
            }
        }
        sb.append('"');
    }
}
