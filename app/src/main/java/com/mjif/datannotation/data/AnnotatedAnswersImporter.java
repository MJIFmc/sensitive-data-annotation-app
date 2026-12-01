package com.mjif.datannotation.data;

import java.util.ArrayList;
import java.util.List;

/**
 * 已标注数据（完整输出格式 CSV 的解析结果）校验器（纯 Java，无 Android 依赖）。
 *
 * <p>输入为 {@link CsvParser#parseAll(String)} 的结果（每行字段原样，含序号列），
 * 按 SPEC.md §v1.1-R17 五条规则严格校验，全部通过才返回答案列表：</p>
 * <ol>
 *   <li>行数 == 当前内容表行数；</li>
 *   <li>每行字段数 == 1 + 小题数；</li>
 *   <li>第 1 个字段与内容表对应行 {@code ContentRow.seq} 完全相等（原样字符串）；</li>
 *   <li>其余字段仅允许 {@code "1"}/{@code "0"}/空字符串；</li>
 *   <li>空表 → {@code 已标注数据为空}（编码/CSV 结构错误由 CsvParser 报出）。</li>
 * </ol>
 *
 * <p>返回值为与内容表等长的列表，元素为 1/0/null（null = 未答）。不修改任何入参。</p>
 */
public final class AnnotatedAnswersImporter {

    private AnnotatedAnswersImporter() {
    }

    /**
     * 校验并转换已标注数据。
     *
     * @param records       CSV 解析结果（每行字段列表；可为空列表）
     * @param content       当前内容表（用于行数/序号比对）
     * @param questionCount 当前小题数（每行答案列数）
     * @return 与 content 等长的答案列表（行内元素 1/0/null）
     * @throws ImportException 任一校验失败（中文消息可直接展示）
     */
    public static List<List<Integer>> parseAndValidate(List<List<String>> records,
                                                       List<ContentRow> content,
                                                       int questionCount) throws ImportException {
        if (content == null) {
            throw new IllegalArgumentException("内容表不能为空");
        }
        if (questionCount < 0) {
            throw new IllegalArgumentException("小题数不能为负数");
        }
        if (records == null || records.isEmpty()) {
            throw new ImportException("已标注数据为空");
        }
        int expectedRows = content.size();
        if (records.size() != expectedRows) {
            throw new ImportException(
                    "已标注数据行数为 " + records.size() + "，与当前内容表 " + expectedRows + " 行不一致");
        }
        int expectedColumns = 1 + questionCount;
        List<List<Integer>> answers = new ArrayList<>(records.size());
        for (int rowIndex = 0; rowIndex < records.size(); rowIndex++) {
            int rowNumber = rowIndex + 1;
            List<String> record = records.get(rowIndex);
            if (record == null) {
                throw new ImportException("已标注数据第 " + rowNumber + " 行缺失");
            }
            if (record.size() != expectedColumns) {
                throw new ImportException(
                        "第 " + rowNumber + " 行列数为 " + record.size() + "，应为 " + expectedColumns + " 列");
            }
            ContentRow contentRow = content.get(rowIndex);
            String expectedSeq = contentRow == null || contentRow.seq == null ? "" : contentRow.seq;
            String actualSeq = record.get(0) == null ? "" : record.get(0);
            if (!actualSeq.equals(expectedSeq)) {
                throw new ImportException("第 " + rowNumber + " 行序号与内容表不一致");
            }
            List<Integer> rowAnswers = new ArrayList<>(questionCount);
            for (int questionIndex = 0; questionIndex < questionCount; questionIndex++) {
                String field = record.get(questionIndex + 1);
                if (field == null) {
                    field = "";
                }
                if (field.isEmpty()) {
                    rowAnswers.add(null);
                } else if ("1".equals(field)) {
                    rowAnswers.add(1);
                } else if ("0".equals(field)) {
                    rowAnswers.add(0);
                } else {
                    throw new ImportException(
                            "第 " + rowNumber + " 行第 " + (questionIndex + 1)
                                    + " 个答案只能为 1、0 或空，实际为「" + field + "」");
                }
            }
            answers.add(rowAnswers);
        }
        return answers;
    }
}
