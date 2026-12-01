package com.mjif.datannotation.data;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * SPEC.md §7 第 4–5 项：CsvExporter 契约 —— 逐字节断言 + RFC4180 最小转义 + 尺寸校验。
 *
 * <p>期望字节由独立的 Python 参考实现生成（{@code tools/gen_expected.py}），
 * 本测试不重复实现导出逻辑，只用固定的 Python 产物做 oracle。</p>
 */
public class CsvExporterTest {

    // Python oracle 的 sha256（gen_fixtures.py 写入 fixtures_manifest.json，可再生成）
    private static final String EXPORT_EXPECTED_SHA256 =
            "33ae605deda88935c811a21de2fc0faaef28cfa4b541653ce0a0197a56a340dc";

    // ------------------------------------------------------------------
    // §7.4 样例内容表 + 样例规则表 + 固定答案 => 逐字节相等
    // ------------------------------------------------------------------

    @Test
    public void sampleExportMatchesPythonOracleByteForByte() {
        List<ContentRow> content = Fixtures.contentRows();
        List<String> questions = Fixtures.questions();
        List<List<Integer>> answers = Fixtures.answersExpected();

        byte[] expected = Fixtures.bytes(Fixtures.EXPORT_EXPECTED_CSV);
        // 先确认期望文件本身没被误改（Python 生成时记录在 manifest 里的 sha256）
        assertEquals("期望导出文件应与 Python oracle 一致", EXPORT_EXPECTED_SHA256,
                Fixtures.sha256Hex(expected));

        byte[] actual = CsvExporter.build(content, questions, answers)
                .getBytes(StandardCharsets.UTF_8);
        assertArrayEquals("导出结果必须与独立 Python 参考实现逐字节相等",
                expected, actual);
    }

    @Test
    public void sampleExportStructureIs28Rows4ColumnsCrlfNoBomNoHeader() {
        List<ContentRow> content = Fixtures.contentRows();
        List<String> questions = Fixtures.questions();
        List<List<Integer>> answers = Fixtures.answersExpected();
        byte[] actual = CsvExporter.build(content, questions, answers)
                .getBytes(StandardCharsets.UTF_8);

        assertEquals("导出应无 BOM", false,
                actual.length >= 3 && actual[0] == (byte) 0xEF
                        && actual[1] == (byte) 0xBB && actual[2] == (byte) 0xBF);

        String text = new String(actual, StandardCharsets.UTF_8);
        int crlf = countOccurrences(text, "\r\n");
        assertEquals("每行（含最后一行）都应以 CRLF 结尾：28 条记录", 28, crlf);
        assertTrue("最后一行必须也有 CRLF", text.endsWith("\r\n"));
        assertEquals("除 CRLF 外不应出现裸 LF", 0,
                text.replace("\r\n", "").length()
                        - text.replace("\r\n", "").replace("\n", "").length());
        assertEquals("除 CRLF 外不应出现裸 CR", 0,
                text.replace("\r\n", "").length()
                        - text.replace("\r\n", "").replace("\r", "").length());

        // 逐行回读：28 行、4 字段/行（seq + 3 答案），seq 与内容表 A 列一致
        String[] lines = text.split("\r\n", -1);
        assertEquals("尾部 CRLF 拆分后应有 29 段（28 行 + 空尾段）", 29, lines.length);
        assertEquals("", lines[28]);
        for (int i = 0; i < 28; i++) {
            List<String> fields = parseSimple(lines[i]);
            assertEquals("第 " + (i + 1) + " 行字段数", 4, fields.size());
            assertEquals("第 " + (i + 1) + " 行 A 列应为内容表 seq 原文",
                    content.get(i).seq, fields.get(0));
            for (int j = 0; j < 3; j++) {
                Integer answer = answers.get(i).get(j);
                String want = answer == null ? "" : String.valueOf(answer);
                assertEquals("第 " + (i + 1) + " 行第 " + (j + 2) + " 列答案",
                        want, fields.get(j + 1));
            }
        }
    }

    @Test
    public void sampleExportQuotesSeqFieldsThatContainCommas() {
        String text = new String(
                CsvExporter.build(Fixtures.contentRows(), Fixtures.questions(),
                        Fixtures.answersExpected()).getBytes(StandardCharsets.UTF_8),
                StandardCharsets.UTF_8);
        String[] lines = text.split("\r\n", -1);
        // 内容表第 1/2/5 行 A 列含逗号，按 RFC4180 必须加引号；其余行原样
        assertTrue("第 1 行 seq 含逗号，必须加引号: " + head(lines[0], 40),
                lines[0].startsWith("\"现在,需要为敏感数据标注"));
        assertTrue("第 2 行 seq 含逗号，必须加引号: " + head(lines[1], 40),
                lines[1].startsWith("\"如果有问题或者不清楚的地方就问,别猜\","));
        assertEquals("第 3 行 seq 无逗号，不得加引号", "NO-1003", parseSimple(lines[2]).get(0));
        assertTrue("第 5 行 seq 含逗号，必须加引号: " + head(lines[4], 40),
                lines[4].startsWith("\"本列(A列)全部为序号"));
        // 第 9 行答案全空 -> 形如 "NO-1009,,,"
        assertEquals("第 9 行应全部未答（空字段）", "NO-1009,,,", lines[8]);
        // 第 27 行记录含长正文，但导出只有 seq+答案，不含 B/C 列
        assertEquals("第 27 行 seq 原样", "NO-1027", parseSimple(lines[26]).get(0));
    }

    // ------------------------------------------------------------------
    // §7.5 转义 + 尺寸/取值异常
    // ------------------------------------------------------------------

    @Test
    public void escapingMatchesRfc4180MinimalQuoting() {
        List<ContentRow> content = Arrays.asList(
                new ContentRow("a,b", "", ""),                 // 逗号
                new ContentRow("he said \"hi\"", "", ""),      // 双引号 -> ""
                new ContentRow("l1\nl2", "", ""),              // LF
                new ContentRow("", "", ""),                    // 空串不加引号
                new ContentRow("x\ry", "", ""));               // CR
        List<String> questions = Arrays.asList("q1", "q2");
        List<List<Integer>> answers = Arrays.asList(
                Arrays.asList(1, 0),
                Arrays.asList(null, 1),
                Arrays.asList(0, null),
                Arrays.asList(null, null),
                Arrays.asList(1, 1));

        String expected = "\"a,b\",1,0\r\n"
                + "\"he said \"\"hi\"\"\",,1\r\n"
                + "\"l1\nl2\",0,\r\n"
                + ",,\r\n"
                + "\"x\ry\",1,1\r\n";
        assertEquals(expected,
                CsvExporter.build(content, questions, answers));
    }

    @Test
    public void fieldsWithoutSpecialCharactersAreNotQuoted() {
        List<ContentRow> content = Arrays.asList(new ContentRow("NO-1", "t", "b"));
        List<String> questions = Arrays.asList("q1");
        List<List<Integer>> answers = Arrays.asList(Arrays.asList(1));
        assertEquals("NO-1,1\r\n", CsvExporter.build(content, questions, answers));
        // UTF-8 中文无特殊字符也不加引号，且输出为 UTF-8
        byte[] utf8 = CsvExporter.build(
                Arrays.asList(new ContentRow("序号甲", "", "")),
                Arrays.asList("q1"), Arrays.asList(Arrays.asList(0)))
                .getBytes(StandardCharsets.UTF_8);
        assertEquals("序号甲,0\r\n", new String(utf8, StandardCharsets.UTF_8));
        assertFalse("不得有 BOM", utf8.length >= 3 && utf8[0] == (byte) 0xEF);
    }

    @Test
    public void dynamicColumnCountFollowsRuleTable() {
        List<ContentRow> content = Arrays.asList(
                new ContentRow("A-1", "", ""),
                new ContentRow("A-2", "", ""),
                new ContentRow("A-3", "", ""));

        // 规则表 6 列 -> 5 个小题 -> 导出 6 列
        List<String> fiveQuestions = Arrays.asList("q1", "q2", "q3", "q4", "q5");
        List<List<Integer>> fiveAnswers = Arrays.asList(
                Arrays.asList(1, 0, 1, 0, 1),
                Arrays.asList(null, null, null, null, null),
                Arrays.asList(0, 1, 0, 1, 0));
        String text5 = CsvExporter.build(content, fiveQuestions, fiveAnswers);
        String[] lines5 = text5.split("\r\n", -1);
        assertEquals(4, lines5.length); // 3 行 + 空尾段
        for (int i = 0; i < 3; i++) {
            assertEquals("6 列规则下每行应有 1+5 个字段", 6,
                    parseSimple(lines5[i]).size());
        }
        assertEquals("A-1,1,0,1,0,1", lines5[0]);
        assertEquals("A-2,,,,,", lines5[1]);

        // 规则表 2 列 -> 1 个小题 -> 导出 2 列
        List<String> oneQuestion = Arrays.asList("only");
        List<List<Integer>> oneAnswers = Arrays.asList(
                Arrays.asList(1), Arrays.asList(0), Arrays.asList((Integer) null));
        String text1 = CsvExporter.build(content, oneQuestion, oneAnswers);
        String[] lines1 = text1.split("\r\n", -1);
        assertEquals("A-1,1", lines1[0]);
        assertEquals("A-2,0", lines1[1]);
        assertEquals("A-3,", lines1[2]);
    }

    @Test
    public void emptyContentProducesEmptyText() {
        assertEquals("", CsvExporter.build(new ArrayList<ContentRow>(),
                Arrays.asList("q1"), new ArrayList<List<Integer>>()));
    }

    @Test
    public void dimensionMismatchThrowsIllegalArgumentException() {
        List<ContentRow> content = Arrays.asList(
                new ContentRow("A-1", "", ""), new ContentRow("A-2", "", ""));
        List<String> questions = Arrays.asList("q1", "q2");

        // answers 行数 != content 行数
        assertThrowsIae(() -> CsvExporter.build(content, questions,
                new ArrayList<List<Integer>>(Arrays.asList(Arrays.asList(1, 0)))));
        // 某行答案数 != 小题数（少）
        assertThrowsIae(() -> CsvExporter.build(content, questions,
                Arrays.asList(Arrays.asList(1, 0), Arrays.asList(1))));
        // 某行答案数 != 小题数（多）
        assertThrowsIae(() -> CsvExporter.build(content, questions,
                Arrays.asList(Arrays.asList(1, 0), Arrays.asList(1, 0, 1))));
        // 空 answers 但 content 非空
        assertThrowsIae(() -> CsvExporter.build(content, questions,
                new ArrayList<List<Integer>>()));
    }

    @Test
    public void invalidAnswerValuesThrowIllegalArgumentException() {
        List<ContentRow> content = Arrays.asList(new ContentRow("A-1", "", ""));
        List<String> questions = Arrays.asList("q1");
        assertThrowsIae(() -> CsvExporter.build(content, questions,
                Arrays.asList(Arrays.asList(2))));
        assertThrowsIae(() -> CsvExporter.build(content, questions,
                Arrays.asList(Arrays.asList(-1))));
        assertThrowsIae(() -> CsvExporter.build(content, questions,
                Arrays.asList(Arrays.asList(100))));
        // 合法边界：(Integer) null / 0 / 1 不应抛
        try {
            CsvExporter.build(content, questions,
                    Arrays.asList(Arrays.asList((Integer) null)));
            CsvExporter.build(content, questions, Arrays.asList(Arrays.asList(0)));
            CsvExporter.build(content, questions, Arrays.asList(Arrays.asList(1)));
        } catch (IllegalArgumentException e) {
            fail("合法答案 1/0/null 不应抛 IllegalArgumentException: " + e.getMessage());
        }
    }

    // ------------------------------------------------------------------
    // helpers
    // ------------------------------------------------------------------

    private static void assertThrowsIae(Runnable r) {
        try {
            r.run();
            fail("应抛 IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
            // OK
        }
    }

    private static int countOccurrences(String haystack, String needle) {
        int count = 0;
        int idx = 0;
        while ((idx = haystack.indexOf(needle, idx)) >= 0) {
            count++;
            idx += needle.length();
        }
        return count;
    }

    private static String head(String s, int n) {
        return s.length() <= n ? s : s.substring(0, n);
    }

    /**
     * Minimal RFC4180 reader used only to re-parse bytes produced by the exporter in
     * these tests (never used to produce expected values).
     */
    private static List<String> parseSimple(String line) {
        List<String> out = new ArrayList<>();
        StringBuilder cur = new StringBuilder();
        boolean quoted = false;
        for (int i = 0; i < line.length(); i++) {
            char c = line.charAt(i);
            if (quoted) {
                if (c == '"') {
                    if (i + 1 < line.length() && line.charAt(i + 1) == '"') {
                        cur.append('"');
                        i++;
                    } else {
                        quoted = false;
                    }
                } else {
                    cur.append(c);
                }
            } else if (c == '"') {
                quoted = true;
            } else if (c == ',') {
                out.add(cur.toString());
                cur.setLength(0);
            } else {
                cur.append(c);
            }
        }
        out.add(cur.toString());
        return out;
    }
}
