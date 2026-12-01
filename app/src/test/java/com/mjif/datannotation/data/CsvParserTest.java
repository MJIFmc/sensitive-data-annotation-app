package com.mjif.datannotation.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * SPEC.md §7 第 1–3 项：CsvParser 契约（纯 JVM 单测，无 Android 依赖）。
 *
 * <p>样例表格的期望值来自独立的 Python 参考实现（Python stdlib {@code csv}），
 * 见 {@code tools/gen_expected.py} / {@code tools/gen_fixtures.py}。</p>
 */
public class CsvParserTest {

    // 用户原始样例的 sha256，防止测试资源被误改（Python: sha256sum tools/testdata/*.csv）
    private static final String CONTENT_SHA256 =
            "5361cbbbe0fab719afb4b88890263a3f64c92b194ad3bab4f26ef89607cce914";
    private static final String RULE_SHA256 =
            "2aae14f188ac25bea88e303047e60456cc57d1c1cbf33f624b8d1e33b5c62178";

    // ------------------------------------------------------------------
    // §7.1 样例内容表：28 行 x 3 列，逐字段与 Python csv 结果一致
    // ------------------------------------------------------------------

    @Test
    public void sampleFixturesAreTheUserProvidedBytes() {
        assertEquals("content_input_sample.csv 应与用户原始样例逐字节一致",
                CONTENT_SHA256, Fixtures.sha256Hex(Fixtures.bytes(Fixtures.CONTENT_CSV)));
        assertEquals("rule_input_sample.csv 应与用户原始样例逐字节一致",
                RULE_SHA256, Fixtures.sha256Hex(Fixtures.bytes(Fixtures.RULE_CSV)));
    }

    @Test
    public void parseAllSampleContentIs28RowsBy3ColumnsFieldByField() throws Exception {
        List<List<String>> expected = Fixtures.contentRowsExpected();
        String text = CsvParser.decode(Fixtures.bytes(Fixtures.CONTENT_CSV));
        List<List<String>> actual = CsvParser.parseAll(text);

        assertEquals("内容表记录数应为 28（说明文字行也是数据，不得过滤）",
                28, expected.size());
        assertEquals("解析出的记录数应为 28", 28, actual.size());
        for (int i = 0; i < expected.size(); i++) {
            List<String> exp = expected.get(i);
            List<String> act = actual.get(i);
            assertEquals("第 " + (i + 1) + " 条记录应为 3 列，实际 " + act,
                    3, act.size());
            for (int j = 0; j < 3; j++) {
                assertEquals("第 " + (i + 1) + " 行第 " + (j + 1) + " 列",
                        exp.get(j), act.get(j));
            }
        }
    }

    @Test
    public void sampleContentKeepsExplanationRowsAndFidelityDetails() throws Exception {
        List<List<String>> rows = CsvParser.parseAll(
                CsvParser.decode(Fixtures.bytes(Fixtures.CONTENT_CSV)));

        // 第 1 行 A 列是说明长文而非 NO-xxx，仍必须是真实数据且原样保留
        String seq1 = rows.get(0).get(0);
        assertTrue("第 1 行 A 列说明文字不得被过滤或改写: " + seq1,
                seq1.startsWith("现在,需要为敏感数据标注"));
        assertTrue("第 1 行 A 列原文含逗号且应原样保留", seq1.contains(","));
        assertEquals("第 2 行 A 列原文", "如果有问题或者不清楚的地方就问,别猜",
                rows.get(1).get(0));
        assertEquals("第 5 行 A 列原文",
                "本列(A列)全部为序号,序号应当忠实地抄到输出结果的对应行列",
                rows.get(4).get(0));
        // 第 3 行才是第一个 NO- 序号
        assertEquals("NO-1003", rows.get(2).get(0));
        // 第 1 行 B/C 列分别是说明文字，均为真实数据
        assertTrue(rows.get(0).get(1).startsWith("在APP首次启动时"));
        assertTrue(rows.get(0).get(2).startsWith("导入完成后"));

        // 第 27 行正文：374 字符、8 个换行（4 组连续空行）——SPEC §7.5
        String body27 = rows.get(26).get(2);
        assertEquals("第 27 行正文长度", 374, body27.length());
        assertEquals("第 27 行正文换行数应为 8", 8,
                body27.length() - body27.replace("\n", "").length());
        assertTrue("第 27 行正文必须保留连续空行（\\n\\n）", body27.contains("\n\n"));
        assertTrue("第 27 行正文应包含多个段落", body27.startsWith("这一列是阅读材料"));
    }

    @Test
    public void parseAllTreatsCrlfAndLfRecordSeparatorsTheSame() throws Exception {
        String text = CsvParser.decode(Fixtures.bytes(Fixtures.CONTENT_CSV));
        List<List<String>> crlf = CsvParser.parseAll(text);
        // 只替换记录分隔符；被引号包裹的字段内部本来就是裸 LF（样例如此），不受影响
        List<List<String>> lf = CsvParser.parseAll(text.replace("\r\n", "\n"));
        assertEquals(crlf.size(), lf.size());
        for (int i = 0; i < crlf.size(); i++) {
            assertEquals("第 " + (i + 1) + " 条记录在 LF 文件下应一致",
                    crlf.get(i), lf.get(i));
        }
    }

    // ------------------------------------------------------------------
    // §7.2 解析边界
    // ------------------------------------------------------------------

    @Test
    public void decodeStripsUtf8Bom() throws Exception {
        byte[] raw = concat(new byte[]{(byte) 0xEF, (byte) 0xBB, (byte) 0xBF},
                "序号,标题\r\n".getBytes(StandardCharsets.UTF_8));
        assertEquals("序号,标题\r\n", CsvParser.decode(raw));
    }

    @Test
    public void decodeSupportsUtf16LeBom() throws Exception {
        String payload = "NO-1,标题,正文\r\n";
        byte[] raw = concat(new byte[]{(byte) 0xFF, (byte) 0xFE},
                payload.getBytes(StandardCharsets.UTF_16LE));
        assertEquals(payload, CsvParser.decode(raw));
    }

    @Test
    public void decodeSupportsUtf16BeBom() throws Exception {
        String payload = "NO-1,标题,正文\r\n";
        byte[] raw = concat(new byte[]{(byte) 0xFE, (byte) 0xFF},
                payload.getBytes(StandardCharsets.UTF_16BE));
        assertEquals(payload, CsvParser.decode(raw));
    }

    @Test
    public void decodePlainUtf8WithoutBom() throws Exception {
        String payload = "甲,乙\r\n丙,丁";
        assertEquals(payload,
                CsvParser.decode(payload.getBytes(StandardCharsets.UTF_8)));
    }

    @Test
    public void decodeEmptyBytesReturnsEmptyText() throws Exception {
        // Repository 空文件路径：先 decode 成功，再判定「内容输入表格为空」
        assertEquals("", CsvParser.decode(new byte[0]));
        assertEquals("", CsvParser.decode(new byte[]{(byte) 0xEF, (byte) 0xBB, (byte) 0xBF}));
    }

    @Test
    public void decodeInvalidUtf8ThrowsExactChineseMessage() {
        byte[] invalid = new byte[]{'a', (byte) 0xFF, (byte) 0xFE, 'b'};
        try {
            CsvParser.decode(invalid);
            fail("非法 UTF-8 字节应抛 CsvFormatException");
        } catch (CsvFormatException e) {
            assertEquals("文件不是有效的 UTF-8/UTF-16 文本", e.getMessage());
        }
    }

    @Test
    public void decodeTruncatedUtf16IsInvalidEncoding() {
        // UTF-16LE BOM + 奇数个字节 -> 非法编码
        byte[] invalid = new byte[]{(byte) 0xFF, (byte) 0xFE, 'A'};
        try {
            CsvParser.decode(invalid);
            fail("截断的 UTF-16 应抛 CsvFormatException");
        } catch (CsvFormatException e) {
            assertEquals("文件不是有效的 UTF-8/UTF-16 文本", e.getMessage());
        }
    }

    @Test
    public void parseAllQuotedFieldsWithCommaQuoteAndNewlines() throws Exception {
        String text = "\"a,b\",\"c\"\"d\",\"e\nf\"";
        assertEquals(Arrays.asList(Arrays.asList("a,b", "c\"d", "e\nf")),
                CsvParser.parseAll(text));

        // 引号字段内的 CRLF 原样保留
        List<List<String>> recs = CsvParser.parseAll("a,\"line1\r\nline2\",b");
        assertEquals(1, recs.size());
        assertEquals(Arrays.asList("a", "line1\r\nline2", "b"), recs.get(0));
    }

    @Test
    public void parseAllIgnoresCompletelyEmptyPhysicalLines() throws Exception {
        assertEquals(Arrays.asList(Arrays.asList("a", "b"), Arrays.asList("c", "d")),
                CsvParser.parseAll("a,b\r\n\r\n\r\nc,d\r\n"));
        // 前后空行也忽略；空文本 -> 空列表
        assertEquals(Arrays.asList(Arrays.asList("A", "B")),
                CsvParser.parseAll("\r\n\r\nA,B\r\n\r\n"));
        assertEquals(new ArrayList<List<String>>(), CsvParser.parseAll(""));
        assertEquals(new ArrayList<List<String>>(), CsvParser.parseAll("\r\n\r\n"));
    }

    @Test
    public void parseAllTrailingNewlineDoesNotCreateExtraRecord() throws Exception {
        assertEquals(1, CsvParser.parseAll("a,b\r\n").size());
        assertEquals(1, CsvParser.parseAll("a,b").size());
        assertEquals(1, CsvParser.parseAll("a,b\n").size());
    }

    @Test
    public void parseAllKeepsEmptyFields() throws Exception {
        // 空字段不是空行：A,,C 是 3 字段记录
        assertEquals(Arrays.asList(Arrays.asList("A", "", "C")),
                CsvParser.parseAll("A,,C\r\n"));
        assertEquals(Arrays.asList(Arrays.asList("", "", "")),
                CsvParser.parseAll(",,\r\n"));
    }

    @Test
    public void parseAllUnclosedQuoteThrowsWithPhysicalLineNumber() {
        try {
            CsvParser.parseAll("a,b\nc,\"unclosed");
            fail("引号未闭合应抛 CsvFormatException");
        } catch (CsvFormatException e) {
            String msg = e.getMessage();
            assertTrue("错误消息应为中文且含行号: " + msg,
                    msg != null && msg.contains("行") && msg.contains("引号"));
            assertTrue("引号从第 2 物理行开始，消息应含 2: " + msg, msg.contains("2"));
        }
    }

    @Test
    public void parseAllClosingQuoteFollowedByGarbageThrows() {
        try {
            CsvParser.parseAll("\"a\"x,b");
            fail("闭合引号后紧跟非分隔符应抛 CsvFormatException");
        } catch (CsvFormatException e) {
            String msg = e.getMessage();
            assertTrue("错误消息应为中文且含行号: " + msg,
                    msg != null && msg.contains("行") && msg.contains("引号"));
            assertTrue("错误在第 1 物理行: " + msg, msg.contains("1"));
        }
    }

    // ------------------------------------------------------------------
    // §7.3 parseFirstRecord（规则表只取首行，第 2 行起全部忽略）
    // ------------------------------------------------------------------

    @Test
    public void parseFirstRecordSampleRuleHas4Fields() throws Exception {
        List<String> expected = Fixtures.ruleFirstRecordExpected();
        String text = CsvParser.decode(Fixtures.bytes(Fixtures.RULE_CSV));
        List<String> record = CsvParser.parseFirstRecord(text);

        assertEquals("规则样例首行应为 4 字段（A 占位 + 3 题）", 4, expected.size());
        assertEquals("规则样例首行字段数", 4, record.size());
        assertEquals("A 列占位字段", expected.get(0), record.get(0));
        for (int i = 1; i < 4; i++) {
            assertEquals("第 " + i + " 个小题文本（须保留内部 \" 双引号）",
                    expected.get(i), record.get(i));
        }
        // 第 2 行即使字段更多/内容不同也不得影响首行
        assertNotEquals(record.get(3),
                "此外,这个文件可以是任意列数,输出的表格列数和本规则输入的列数相同");
    }

    @Test
    public void parseFirstRecordIgnoresTenGarbageRowsIncludingUnclosedQuote()
            throws Exception {
        StringBuilder sb = new StringBuilder();
        sb.append("A,\"题1\",\"题2\",\"题3\"\r\n");
        for (int i = 0; i < 10; i++) {
            // 第 2 行起可能是任意垃圾内容：未闭合引号、错列、乱码引号都要忽略
            sb.append("垃圾行").append(i).append(",\"未闭合引号,")
                    .append("\"\"双引号\"\",x,,,\r\n");
        }
        List<String> record = CsvParser.parseFirstRecord(sb.toString());
        assertEquals(4, record.size());
        assertEquals("A", record.get(0));
        assertEquals("题1", record.get(1));
        assertEquals("题2", record.get(2));
        assertEquals("题3", record.get(3));
    }

    @Test
    public void parseFirstRecordStopsAtFirstRecord() throws Exception {
        String text = "only,A,B\r\nsecond,C\r\nthird,D\r\n";
        assertEquals(Arrays.asList("only", "A", "B"),
                CsvParser.parseFirstRecord(text));
        // 空文本 -> 空列表
        assertEquals(new ArrayList<String>(), CsvParser.parseFirstRecord(""));
        // 单字段首行
        assertEquals(Arrays.asList("only"), CsvParser.parseFirstRecord("only\r\nx,y"));
        // 首部空物理行应跳过（dev-data 契约）
        assertEquals(Arrays.asList("A", "B"),
                CsvParser.parseFirstRecord("\r\n\r\nA,B\r\njunk,\"unclosed"));
    }

    @Test
    public void parseFirstRecordSupportsMultiLineQuotedFirstRecord() throws Exception {
        List<String> record = CsvParser.parseFirstRecord("\"题1\n第二行\",题2\r\n垃圾");
        assertEquals(2, record.size());
        assertEquals("题1\n第二行", record.get(0));
        assertEquals("题2", record.get(1));
    }

    @Test
    public void parseFirstRecordSampleRuleSecondLineIgnoredEvenWithFourColumns()
            throws Exception {
        String text = CsvParser.decode(Fixtures.bytes(Fixtures.RULE_CSV));
        // 样例规则表共 3 行，首行 4 字段；解析首行后必须忽略后面 2 行
        List<String> first = CsvParser.parseFirstRecord(text);
        assertEquals(4, first.size());
        assertEquals("你是否遵循你的想法填写本题?", first.get(3));
        // 对照：整表解析应得到 3 条记录（证明后面两行确实存在于文件里）
        assertEquals(3, CsvParser.parseAll(text).size());
    }

    // ------------------------------------------------------------------
    // fixture 自检：期望文件与 Python 生成器 manifest 一致，防止手改/漂移
    // ------------------------------------------------------------------

    @Test
    public void expectedFixturesMatchManifestChecksums() {
        assertEquals("content_input_sample.csv",
                Fixtures.sha256Hex(Fixtures.bytes(Fixtures.CONTENT_CSV)),
                Fixtures.manifestSourceSha("content_input_sample.csv"));
        assertEquals("rule_input_sample.csv",
                Fixtures.sha256Hex(Fixtures.bytes(Fixtures.RULE_CSV)),
                Fixtures.manifestSourceSha("rule_input_sample.csv"));
        assertEquals("content_expected.json",
                Fixtures.sha256Hex(Fixtures.bytes(Fixtures.CONTENT_EXPECTED_JSON)),
                Fixtures.manifestContentExpectedSha());
        assertEquals(28, Fixtures.manifestContentRecords());
        assertEquals(4, Fixtures.manifestRuleFirstRecordFields());
        assertEquals(3, Fixtures.manifestRuleQuestions());
    }

    private static byte[] concat(byte[] a, byte[] b) {
        byte[] out = new byte[a.length + b.length];
        System.arraycopy(a, 0, out, 0, a.length);
        System.arraycopy(b, 0, out, a.length, b.length);
        return out;
    }
}
