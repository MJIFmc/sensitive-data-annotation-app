package com.mjif.datannotation.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;
import java.util.List;

/**
 * SPEC.md v1.1-R17 单元测试：导入已标注数据的纯 Java 校验器
 * {@link AnnotatedAnswersImporter#parseAndValidate(List, List, int)}。
 *
 * <p>校验规则（SPEC v1.1「校验规则（全部通过才写入，任一失败整体拒绝）」）：
 * <ol>
 *   <li>行数 == 内容表行数，否则「已标注数据行数为 N，与当前内容表 M 行不一致」；</li>
 *   <li>每行字段数 == 1 + 小题数，否则「第 N 行列数为 X，应为 Y 列」；</li>
 *   <li>首个字段与内容表第 N 行 seq 完全相等，否则「第 N 行序号与内容表不一致」；</li>
 *   <li>其余字段只能是 {@code "1"} / {@code "0"} / {@code ""}，否则
 *       「第 N 行第 M 个答案只能为 1、0 或空，实际为「X」」；</li>
 *   <li>空记录表 →「已标注数据为空」。</li>
 * </ol>
 * 行号/答案序号均从 1 开始。合法时返回与内容表等长、每行与小题数等长的 List，空字符串 → null。
 */
public class AnnotatedAnswersImporterTest {

    private static final int QUESTIONS = 2;

    private static List<ContentRow> content3() {
        return Arrays.asList(
                new ContentRow("A-1", "标题1", "正文1"),
                new ContentRow("A,2", "标题2", "正文2"),
                new ContentRow("A-3", "标题3", "正文3"));
    }

    private static List<List<String>> legalRecords() {
        return Arrays.asList(
                Arrays.asList("A-1", "1", "0"),
                Arrays.asList("A,2", "", "1"),
                Arrays.asList("A-3", "0", ""));
    }

    private static List<List<Integer>> parse(List<List<String>> records,
                                            List<ContentRow> content, int questions)
            throws ImportException {
        return AnnotatedAnswersImporter.parseAndValidate(records, content, questions);
    }

    private static String errorMessage(RunnableWithException action) {
        try {
            action.run();
            fail("应抛 ImportException");
            return null; // unreachable
        } catch (ImportException e) {
            return e.getMessage();
        }
    }

    private interface RunnableWithException {
        void run() throws ImportException;
    }

    // ------------------------------------------------------------------
    // 合法路径
    // ------------------------------------------------------------------

    @Test
    public void legalRecordsMapToAnswersWithNullForEmpty() throws Exception {
        List<List<Integer>> answers = parse(legalRecords(), content3(), QUESTIONS);
        assertEquals(3, answers.size());
        assertEquals(Arrays.asList(1, 0), answers.get(0));
        assertEquals(Arrays.asList(null, 1), answers.get(1));
        assertEquals(Arrays.asList(0, null), answers.get(2));
        assertNull(answers.get(1).get(0));
    }

    @Test
    public void legalAllEmptyAnswers() throws Exception {
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", "", ""),
                Arrays.asList("A,2", "", ""),
                Arrays.asList("A-3", "", ""));
        List<List<Integer>> answers = parse(records, content3(), QUESTIONS);
        for (List<Integer> row : answers) {
            assertEquals(2, row.size());
            assertNull(row.get(0));
            assertNull(row.get(1));
        }
    }

    @Test
    public void legalSampleContent28RowsAllUnanswered() throws Exception {
        // 真实样例内容表 28 行（A 列第 1/2/5 行含逗号、第 27 行正文含换行），全部留空
        List<ContentRow> content = Fixtures.contentRows();
        assertEquals(28, content.size());
        List<List<String>> records = new java.util.ArrayList<>();
        for (ContentRow row : content) {
            records.add(Arrays.asList(row.seq, "", "", ""));
        }
        List<List<Integer>> answers = parse(records, content, 3);
        assertEquals(28, answers.size());
        for (List<Integer> row : answers) {
            assertEquals(3, row.size());
            for (Integer value : row) {
                assertNull(value);
            }
        }
    }

    // ------------------------------------------------------------------
    // 行数不符 / 列数不符 / 序号不符
    // ------------------------------------------------------------------

    @Test
    public void rowCountMismatchRejected() {
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", "1", "0"),
                Arrays.asList("A,2", "", "1"));
        String msg = errorMessage(() -> parse(records, content3(), QUESTIONS));
        assertEquals("已标注数据行数为 2，与当前内容表 3 行不一致", msg);
    }

    @Test
    public void extraRowRejected() {
        List<List<String>> records = new java.util.ArrayList<>(legalRecords());
        records.add(Arrays.asList("A-4", "", ""));
        String msg = errorMessage(() -> parse(records, content3(), QUESTIONS));
        assertEquals("已标注数据行数为 4，与当前内容表 3 行不一致", msg);
    }

    @Test
    public void columnCountMismatchRejectedWithRowNumber() {
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", "1", "0"),
                Arrays.asList("A,2", "1"),          // 只有 2 列，应为 3 列
                Arrays.asList("A-3", "0", ""));
        String msg = errorMessage(() -> parse(records, content3(), QUESTIONS));
        assertEquals("第 2 行列数为 2，应为 3 列", msg);
    }

    @Test
    public void seqMismatchRejectedWithRowNumber() {
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", "1", "0"),
                Arrays.asList("TAMPERED", "", "1"),
                Arrays.asList("A-3", "0", ""));
        String msg = errorMessage(() -> parse(records, content3(), QUESTIONS));
        assertEquals("第 2 行序号与内容表不一致", msg);
    }

    @Test
    public void seqMustMatchVerbatimIncludingCommas() {
        // 内容表第 2 行 seq 为 "A,2"：去掉逗号应视为不一致（原样字符串比较）
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", "", ""),
                Arrays.asList("A2", "", ""),
                Arrays.asList("A-3", "", ""));
        String msg = errorMessage(() -> parse(records, content3(), QUESTIONS));
        assertEquals("第 2 行序号与内容表不一致", msg);
    }

    // ------------------------------------------------------------------
    // 非法取值（2 / 含空格 / 中文）
    // ------------------------------------------------------------------

    @Test
    public void invalidValue2RejectedWithRowAndAnswerNumber() {
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", "2", "0"),
                Arrays.asList("A,2", "", "1"),
                Arrays.asList("A-3", "0", ""));
        String msg = errorMessage(() -> parse(records, content3(), QUESTIONS));
        assertEquals("第 1 行第 1 个答案只能为 1、0 或空，实际为「2」", msg);
    }

    @Test
    public void invalidValueSpaceRejected() {
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", " ", "0"),
                Arrays.asList("A,2", "", "1"),
                Arrays.asList("A-3", "0", ""));
        String msg = errorMessage(() -> parse(records, content3(), QUESTIONS));
        assertEquals("第 1 行第 1 个答案只能为 1、0 或空，实际为「 」", msg);
    }

    @Test
    public void invalidValueChineseRejected() {
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", "1", "0"),
                Arrays.asList("A,2", "", "是"),
                Arrays.asList("A-3", "0", ""));
        String msg = errorMessage(() -> parse(records, content3(), QUESTIONS));
        assertEquals("第 2 行第 2 个答案只能为 1、0 或空，实际为「是」", msg);
    }

    @Test
    public void invalidValueInThirdRowSecondAnswerRejected() {
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", "1", "0"),
                Arrays.asList("A,2", "", "1"),
                Arrays.asList("A-3", "0", "01"));
        String msg = errorMessage(() -> parse(records, content3(), 2));
        assertEquals("第 3 行第 2 个答案只能为 1、0 或空，实际为「01」", msg);
    }

    @Test
    public void firstFailureReportedDeterministically() {
        // 第 1 行取值非法、第 2 行序号也非法：任一先报都是可接受的，
        // 但必须是这两条明确错误之一（不得崩溃/返回值/含糊消息）
        List<List<String>> records = Arrays.asList(
                Arrays.asList("A-1", "x", "0"),
                Arrays.asList("TAMPERED", "", "1"),
                Arrays.asList("A-3", "0", ""));
        String msg = errorMessage(() -> parse(records, content3(), QUESTIONS));
        assertTrue("错误消息应明确指向该行问题: " + msg,
                msg.equals("第 1 行第 1 个答案只能为 1、0 或空，实际为「x」")
                        || msg.equals("第 2 行序号与内容表不一致")
                        || msg.equals("第 1 行第 1 个答案只能为 1、0 或空，实际为「x」"));
    }

    // ------------------------------------------------------------------
    // 空记录表
    // ------------------------------------------------------------------

    @Test
    public void emptyRecordsRejected() {
        String msg = errorMessage(() -> parse(Collections.<List<String>>emptyList(),
                content3(), QUESTIONS));
        assertEquals("已标注数据为空", msg);
    }

    @Test
    public void emptyContentWithEmptyRecordsAlsoReportsEmptyData() {
        String msg = errorMessage(() -> parse(Collections.<List<String>>emptyList(),
                Collections.<ContentRow>emptyList(), 0));
        assertEquals("已标注数据为空", msg);
    }

    // ------------------------------------------------------------------
    // 不同小题数时列数校验仍正确
    // ------------------------------------------------------------------

    @Test
    public void columnCheckFollowsQuestionCount() throws Exception {
        List<ContentRow> content = Arrays.asList(new ContentRow("S-1", "t", "b"));
        List<List<Integer>> answers = parse(
                Collections.singletonList(Arrays.asList("S-1", "1")), content, 1);
        assertEquals(Collections.singletonList(1), answers.get(0));

        String msg = errorMessage(() -> parse(
                Collections.singletonList(Arrays.asList("S-1", "1", "0")), content, 1));
        assertEquals("第 1 行列数为 3，应为 2 列", msg);
    }
}
