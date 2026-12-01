package com.mjif.datannotation.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * SPEC.md §7 第 6 项：StateCodec JSON 编解码往返等价（含 null 答案、长文本、多页）。
 *
 * <p>与 dev-data 约定的公共 API（均已在实现中钉死）：
 * {@code new AnnotationData(content, questions, answers, currentPage)} +
 * {@code content()/questions()/answers()/currentPage()}；
 * {@code StateCodec.encode(AnnotationData)} / {@code StateCodec.decode(String)}，
 * JSON 顶层含 {@code version} 字段，损坏/版本不符抛 {@link IllegalArgumentException}。</p>
 */
public class StateCodecTest {

    private static List<List<Integer>> sampleAnswers() {
        return Fixtures.answersExpected();
    }

    private static AnnotationData sampleData(int currentPage) {
        return new AnnotationData(Fixtures.contentRows(), Fixtures.questions(),
                sampleAnswers(), currentPage);
    }

    // ------------------------------------------------------------------
    // 往返等价
    // ------------------------------------------------------------------

    @Test
    public void roundTripSamplePreservesEverything() throws Exception {
        AnnotationData original = sampleData(26);
        String json = StateCodec.encode(original);
        assertNotNull("encode 结果不得为 null", json);
        AnnotationData decoded = StateCodec.decode(json);
        assertNotNull("decode 结果不得为 null", decoded);

        assertEquals("整体值对象应相等（含 equals/hashCode 约定）", original, decoded);
        assertEquals("currentPage 保真（第 27 页，0 起始 26）", 26, decoded.currentPage());
        assertEquals("内容行数保真", 28, decoded.content().size());
        assertEquals("小题数保真", 3, decoded.questions().size());
        assertEquals("答案行数保真", 28, decoded.answers().size());
        assertEquals("小题文本保真", Fixtures.questions(), decoded.questions());

        // 逐字段比对内容表（含说明文字行）
        for (int i = 0; i < 28; i++) {
            ContentRow want = Fixtures.contentRows().get(i);
            ContentRow got = decoded.content().get(i);
            assertEquals("第 " + (i + 1) + " 行 seq", want.seq, got.seq);
            assertEquals("第 " + (i + 1) + " 行 title", want.title, got.title);
            assertEquals("第 " + (i + 1) + " 行 body", want.body, got.body);
        }

        // 逐元素比对答案（null 必须保真，而不是变成 0/空串）
        List<List<Integer>> want = sampleAnswers();
        List<List<Integer>> got = decoded.answers();
        for (int i = 0; i < want.size(); i++) {
            assertEquals("第 " + (i + 1) + " 行答案列表", want.get(i), got.get(i));
            for (int j = 0; j < want.get(i).size(); j++) {
                Integer w = want.get(i).get(j);
                Integer g = got.get(i).get(j);
                if (w == null) {
                    assertNull("第 " + (i + 1) + " 行第 " + (j + 1)
                            + " 题未答应保持 null", g);
                } else {
                    assertEquals("第 " + (i + 1) + " 行第 " + (j + 1) + " 题答案",
                            w, g);
                }
            }
        }
        // 第 9 页全未答
        for (int j = 0; j < 3; j++) {
            assertNull("第 9 页答案应全部为 null", decoded.answers().get(8).get(j));
        }
    }

    @Test
    public void roundTripPreservesLongTextWithEightNewlines() throws Exception {
        AnnotationData decoded = StateCodec.decode(
                StateCodec.encode(sampleData(26)));
        String body = decoded.content().get(26).body;
        String original = Fixtures.contentRows().get(26).body;
        assertEquals("第 27 行正文（374 字符、8 个换行）必须逐字保真", original, body);
        assertEquals(374, body.length());
        assertEquals(8, body.length() - body.replace("\n", "").length());
        assertTrue("必须保留连续空行", body.contains("\n\n"));
    }

    @Test
    public void roundTripMultiPageCurrentPage() throws Exception {
        for (int page : new int[]{0, 1, 13, 27}) {
            AnnotationData decoded = StateCodec.decode(StateCodec.encode(sampleData(page)));
            assertEquals("currentPage=" + page + " 应保真", page, decoded.currentPage());
            assertEquals(28, decoded.content().size());
        }
    }

    @Test
    public void roundTripCustomAnnotationWithAllNullAnswers() throws Exception {
        List<ContentRow> content = Arrays.asList(
                new ContentRow("A-1", "标题1", "正文1"),
                new ContentRow("A,2", "标\"题", "多行\n正文\n\n结束"));
        List<String> questions = Arrays.asList("题一", "题二");
        List<List<Integer>> answers = Arrays.asList(
                Arrays.asList((Integer) null, null),
                Arrays.asList(null, null));
        AnnotationData original = new AnnotationData(content, questions, answers, 1);

        AnnotationData decoded = StateCodec.decode(StateCodec.encode(original));
        assertEquals(original, decoded);
        assertNull(decoded.answers().get(0).get(0));
        assertNull(decoded.answers().get(1).get(1));
        assertEquals("A,2", decoded.content().get(1).seq);
        assertEquals("多行\n正文\n\n结束", decoded.content().get(1).body);
    }

    // ------------------------------------------------------------------
    // JSON schema（dev-data 约定：带 version 字段）
    // ------------------------------------------------------------------

    @Test
    public void encodedJsonHasVersionAndPinnedFields() {
        String json = StateCodec.encode(sampleData(26));
        assertEquals("JSON 必须含版本号（SPEC §5.3）", StateCodec.VERSION,
                Fixtures.jsonInt(json, "version"));
        assertEquals(1, StateCodec.VERSION);
        assertEquals(26, Fixtures.jsonInt(json, "currentPage"));
        assertEquals(28, Fixtures.jsonArrayLength(json, "content"));
        assertEquals(3, Fixtures.jsonArrayLength(json, "questions"));
        assertEquals(28, Fixtures.jsonArrayLength(json, "answers"));
        // null 答案必须在 JSON 中保留为 null（不是 0、不是空串）
        assertTrue("第 9 页第一题应为 JSON null",
                Fixtures.jsonNestedArrayIsNull(json, "answers", 8, 0));
    }

    // ------------------------------------------------------------------
    // 非法输入：不崩溃路径（Repository 会捕获并按无数据处理）
    // ------------------------------------------------------------------

    @Test
    public void encodeNullThrowsIllegalArgumentException() {
        try {
            StateCodec.encode(null);
            fail("encode(null) 应抛 IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
            // OK
        }
    }

    @Test
    public void decodeCorruptOrWrongVersionThrowsIllegalArgumentException() {
        String valid = StateCodec.encode(sampleData(3));
        String wrongVersion = Fixtures.jsonWithInt(valid, "version", 999);
        String[] corrupt = {
                "",                       // 空串
                "{",                      // 半截 JSON
                "{}",                     // 缺版本/缺字段
                "null",                   // 顶层 null
                "[1,2,3]",                // 顶层类型错误
                wrongVersion,             // 版本不符
                valid.replace("\"content\"", "\"contentX\""), // 缺必需字段
        };
        for (String bad : corrupt) {
            try {
                StateCodec.decode(bad);
                fail("损坏/版本不符的 JSON 应抛 IllegalArgumentException: " + bad);
            } catch (IllegalArgumentException expected) {
                // OK：Repository 会 catch 后按无数据处理
            }
        }
    }

    // ------------------------------------------------------------------
    // 构造校验（dev-data 契约：尺寸非法抛 IAE，currentPage 夹取到范围内）
    // ------------------------------------------------------------------

    @Test
    public void constructorValidatesAnswerDimensions() {
        List<ContentRow> content = Arrays.asList(new ContentRow("A", "", ""));
        List<String> questions = Arrays.asList("q1");
        try {
            new AnnotationData(content, questions,
                    new ArrayList<List<Integer>>(), 0); // 行数不符
            fail("答案行数与内容行数不符应抛 IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
            // OK
        }
        try {
            new AnnotationData(content, questions,
                    Arrays.asList(Arrays.asList(1, 0)), 0); // 每行过长
            fail("每行答案数与小题数不符应抛 IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
            // OK
        }
    }

    @Test
    public void constructorClampsCurrentPageIntoRange() {
        assertEquals("超过末页应夹取到 pageCount-1", 27,
                new AnnotationData(Fixtures.contentRows(), Fixtures.questions(),
                        sampleAnswers(), 999).currentPage());
        assertEquals("负数应夹取到 0", 0,
                new AnnotationData(Fixtures.contentRows(), Fixtures.questions(),
                        sampleAnswers(), -5).currentPage());
    }
}
