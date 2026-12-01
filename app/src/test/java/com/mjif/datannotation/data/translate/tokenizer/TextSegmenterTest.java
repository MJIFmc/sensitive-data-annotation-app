package com.mjif.datannotation.data.translate.tokenizer;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;
import java.util.List;

/**
 * SPEC v2.0-R18 单元测试：{@link TextSegmenter}（NMT 翻译的段落/句子分段器，纯 Java）。
 *
 * <p>契约（SPEC v2.0「纯 Java tokenizer」/ TextSegmenter 类注释）：
 * <ul>
 *   <li>{@code splitParagraphs(text)}：按 {@code '\n'} 切段（去行尾 {@code '\r'}），
 *       每段 trim，丢弃纯空白段；</li>
 *   <li>{@code splitSentences(paragraph)}：按句末标点 {@code 。！？!?；;} 切句并保留标点，
 *       紧随其后的收尾引号/括号并入本句；单句超过 300 个 <b>code point</b> 时，
 *       在前 300 个 code point 内找最后一个软断点（{@code ，,、}）处再切，找不到则硬切，
 *       保证每个单元 ≤ 300 code point；</li>
 *   <li>{@code joinSentences(list, zhToEn)}：zhToEn=true 单空格连接；否则直接拼接。</li>
 * </ul>
 * 与 {@code tools/nmt_reference.py} 的分段/拼接逻辑一致（fixture 译文按此生成）。
 */
public class TextSegmenterTest {

    private static int cpLen(String s) {
        return s.codePointCount(0, s.length());
    }

    // ------------------------------------------------------------------
    // splitParagraphs
    // ------------------------------------------------------------------

    @Test
    public void splitParagraphsByNewlineAndDropBlank() {
        assertEquals(Arrays.asList("p1", "p2", "p3"),
                TextSegmenter.splitParagraphs("p1\n\np2\n   \n\t\np3"));
        assertEquals("行尾 \\r 应去除", Arrays.asList("p1", "p2"),
                TextSegmenter.splitParagraphs("p1\r\np2\r\n"));
        assertEquals("空字符串 → 空列表", Collections.<String>emptyList(),
                TextSegmenter.splitParagraphs(""));
        assertEquals("null → 空列表", Collections.<String>emptyList(),
                TextSegmenter.splitParagraphs(null));
        assertEquals("纯空白 → 空列表", Collections.<String>emptyList(),
                TextSegmenter.splitParagraphs("  \n\t\r\n "));
        assertEquals("保留段内空格但 trim 首尾", Arrays.asList("a b", "c"),
                TextSegmenter.splitParagraphs("  a b  \n c "));
    }

    @Test
    public void splitParagraphsKeepsParagraphCountOfSampleLongText() {
        // 样例第 27 行正文：5 个段落（4 个空行），分段后应得 5 段
        String page27 = "段落一\n\n段落二\n\n段落三\n\n段落四\n\n段落五";
        List<String> paragraphs = TextSegmenter.splitParagraphs(page27);
        assertEquals(5, paragraphs.size());
        assertEquals("段落一", paragraphs.get(0));
        assertEquals("段落五", paragraphs.get(4));
    }

    // ------------------------------------------------------------------
    // splitSentences：句末标点保留
    // ------------------------------------------------------------------

    @Test
    public void splitSentencesPreservesEndingPunctuation() {
        assertEquals(Arrays.asList("你好。", "世界！"),
                TextSegmenter.splitSentences("你好。世界！"));
        assertEquals(Arrays.asList("a!", "b?", "c;", "d；", "e。"),
                TextSegmenter.splitSentences("a! b? c; d；e。"));
        assertEquals("无句末标点时整段为一个单元",
                Collections.singletonList("没有句末标点的句子"),
                TextSegmenter.splitSentences("没有句末标点的句子"));
        assertEquals("空段落 → 空列表", Collections.<String>emptyList(),
                TextSegmenter.splitSentences(""));
        assertEquals("纯空白 → 空列表", Collections.<String>emptyList(),
                TextSegmenter.splitSentences("   \n "));
    }

    @Test
    public void splitSentencesSplitsOnAsciiPeriod() {
        // Lead/dev-data 决定：ASCII "." 也计入句末标点（英文切句）
        assertEquals(Arrays.asList("Hello world.", "How are you?"),
                TextSegmenter.splitSentences("Hello world. How are you?"));
        assertEquals(Arrays.asList("第一句.", "第二句！"),
                TextSegmenter.splitSentences("第一句. 第二句！"));
        // 句点 + 紧随的收尾引号应并入本句
        assertEquals(Arrays.asList("He said \"Hi.\"", "(Really?)"),
                TextSegmenter.splitSentences("He said \"Hi.\" (Really?)"));
    }

    @Test
    public void splitSentencesMatchesLeadApprovedEnglishExamples() {
        // Lead 09:52 拍板：英文句号计入句末标点
        assertEquals(Arrays.asList("I'm a student.", "It's nice!", "Is it?"),
                TextSegmenter.splitSentences("I'm a student. It's nice! Is it?"));
        // 数字小数点也会被切分（Lead 已接受该简化行为；此处记录最终契约）
        assertEquals(Arrays.asList("Value is 1.", "5"),
                TextSegmenter.splitSentences("Value is 1.5"));
    }

    @Test
    public void splitSentencesAttachesClosingQuotesAndBrackets() {
        assertEquals("中文引号/括号应并入前句",
                Arrays.asList("他说：“你好！”", "（真的吗？）"),
                TextSegmenter.splitSentences("他说：“你好！”（真的吗？）"));
        // SPEC 的句末标点集合不含 ASCII "."，这里用 ! 触发切句、随后收尾引号/括号并入
        assertEquals("ASCII 引号/括号应并入前句",
                Arrays.asList("He said \"Hi!\"", "(Really?)"),
                TextSegmenter.splitSentences("He said \"Hi!\" (Really?)"));
    }

    // ------------------------------------------------------------------
    // splitSentences：> 300 code point 的硬/软断点
    // ------------------------------------------------------------------

    @Test
    public void longSentenceWithoutSoftBreakIsHardCutAt300CodePoints() {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < 650; i++) {
            sb.append('字');
        }
        String text = sb.toString();
        List<String> units = TextSegmenter.splitSentences(text);
        assertTrue("应拆成多个单元: " + units.size(), units.size() >= 3);
        StringBuilder joined = new StringBuilder();
        for (String unit : units) {
            assertTrue("单元不能超过 300 code point: " + cpLen(unit),
                    cpLen(unit) <= TextSegmenter.MAX_UNIT_CODE_POINTS);
            joined.append(unit);
        }
        assertEquals("拼接后应等于原文", text, joined.toString());
    }

    @Test
    public void longSentenceCutsAfterLastSoftBreakWithin300CodePoints() {
        StringBuilder a = new StringBuilder();
        for (int i = 0; i < 250; i++) {
            a.append('甲');
        }
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < 149; i++) {
            b.append('乙');
        }
        String text = a + "，" + b;
        List<String> units = TextSegmenter.splitSentences(text);
        assertEquals("应在软断点处切成 2 单元: " + units, 2, units.size());
        assertTrue("第一单元应以软断点结尾: " + units.get(0).substring(
                Math.max(0, units.get(0).length() - 2)), units.get(0).endsWith("，"));
        assertTrue(cpLen(units.get(0)) <= 300);
        assertTrue(cpLen(units.get(1)) <= 300);
        assertEquals(text, units.get(0) + units.get(1));
    }

    @Test
    public void hardCutCountsUnicodeCodePointsNotUtf16Units() {
        // 350 个 emoji（每个 2 个 UTF-16 char、1 个 code point）：应按 code point 计 ≤300
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < 350; i++) {
            sb.append("😀");
        }
        String text = sb.toString();
        List<String> units = TextSegmenter.splitSentences(text);
        StringBuilder joined = new StringBuilder();
        for (String unit : units) {
            assertTrue("按 code point 计应 ≤300（UTF-16 长度=%d, codePoint=%d）"
                            .formatted(unit.length(), cpLen(unit)),
                    cpLen(unit) <= TextSegmenter.MAX_UNIT_CODE_POINTS);
            joined.append(unit);
        }
        assertEquals(text, joined.toString());
    }

    @Test
    public void splitSentencesHandlesNewlinesInsideParagraph() {
        // splitSentences 接收单段落；含换行时按普通空白处理（不丢内容）
        List<String> units = TextSegmenter.splitSentences("第一行\n第二行。结束！");
        StringBuilder joined = new StringBuilder();
        for (String unit : units) {
            joined.append(unit);
        }
        assertEquals("第一行\n第二行。结束！", joined.toString());
        assertTrue("最后一个单元应保留句末标点: " + units, units.get(units.size() - 1).endsWith("！"));
    }

    // ------------------------------------------------------------------
    // joinSentences
    // ------------------------------------------------------------------

    @Test
    public void joinSentencesZhToEnUsesSingleSpace() {
        assertEquals("a b c", TextSegmenter.joinSentences(
                Arrays.asList("a", "b", "c"), true));
        assertEquals("你好 世界", TextSegmenter.joinSentences(
                Arrays.asList("你好", "世界"), true));
        assertEquals("单元素不加空格", "only",
                TextSegmenter.joinSentences(Collections.singletonList("only"), true));
        assertEquals("空列表 → 空串", "",
                TextSegmenter.joinSentences(Collections.<String>emptyList(), true));
    }

    @Test
    public void joinSentencesEnToZhConcatenatesDirectly() {
        assertEquals("你好世界", TextSegmenter.joinSentences(
                Arrays.asList("你好", "世界"), false));
        assertEquals("abc", TextSegmenter.joinSentences(
                Arrays.asList("a", "b", "c"), false));
        assertEquals("", TextSegmenter.joinSentences(
                Collections.<String>emptyList(), false));
    }

    @Test
    public void joinDoesNotIntroduceSpaceInsideEndToEndTranslation() {
        // 英→中：直拼，不产生多余空格（fixture 参考译文同样直拼）
        List<String> units = Arrays.asList("你好。", "世界！");
        String joined = TextSegmenter.joinSentences(units, false);
        assertFalse("英→中不应插入空格: " + joined, joined.contains(" "));
    }

    @Test
    public void segmentConstantsMatchSpec() {
        assertEquals("SPEC 规定单句单元 ≤300 code point", 300,
                TextSegmenter.MAX_UNIT_CODE_POINTS);
    }
}
