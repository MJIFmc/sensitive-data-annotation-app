package com.mjif.datannotation.data.translate;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Before;
import org.junit.Test;

import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * SPEC.md v1.1-R16 单元测试：离线词典翻译（纯 Java，无 Android 依赖）。
 *
 * <p>被测公共契约（SPEC v1.1 增补契约）：
 * <ul>
 *   <li>{@code DIR_ZH_EN=1} / {@code DIR_EN_ZH=2}；</li>
 *   <li>{@code detectDirection(String)}：CJK 数 c 与 ASCII 字母数 l，皆 0 → IAE
 *       「没有可翻译的文本」，c&gt;=l → ZH_EN，否则 EN_ZH；</li>
 *   <li>{@code directionLabel(int)} → 「中 → 英」/「英 → 中」；</li>
 *   <li>{@code translate(String)}：空白 → IAE；中→英按行正向最大匹配（键长 1..8）、
 *       未命中单字符原样、释义整体（含 {@code "; "}）、token 空格连接、ASCII 标点整理、
 *       保留段落/空行；英→中 4→1 词短语最长优先、未命中保留、标点转换、中英数字间空格规则；
 *       同一输入同一词典输出确定。</li>
 * </ul>
 */
public class DictionaryTranslatorTest {

    private Map<String, String> zhEn;
    private Map<String, String> enZh;

    @Before
    public void setUp() {
        zhEn = new LinkedHashMap<>();
        enZh = new LinkedHashMap<>();
    }

    private DictionaryTranslator translator() {
        return new DictionaryTranslator(zhEn, enZh);
    }

    // ------------------------------------------------------------------
    // 方向检测（纯中/纯英/混排/相等/无字母）
    // ------------------------------------------------------------------

    @Test
    public void detectDirectionPureChinese() {
        assertEquals(DictionaryTranslator.DIR_ZH_EN,
                DictionaryTranslator.detectDirection("你好世界"));
    }

    @Test
    public void detectDirectionPureEnglish() {
        assertEquals(DictionaryTranslator.DIR_EN_ZH,
                DictionaryTranslator.detectDirection("hello world"));
        assertEquals("大写英文同样是英→中", DictionaryTranslator.DIR_EN_ZH,
                DictionaryTranslator.detectDirection("HELLO"));
    }

    @Test
    public void detectDirectionMixedUsesCharacterCountComparison() {
        // 4 个 CJK vs 3 个 ASCII 字母 -> 中→英
        assertEquals(DictionaryTranslator.DIR_ZH_EN,
                DictionaryTranslator.detectDirection("中文中文abc"));
        // 2 个 CJK vs 6 个 ASCII 字母 -> 英→中
        assertEquals(DictionaryTranslator.DIR_EN_ZH,
                DictionaryTranslator.detectDirection("中文abcdef"));
        // 数字不参与计数：只有 CJK -> 中→英
        assertEquals(DictionaryTranslator.DIR_ZH_EN,
                DictionaryTranslator.detectDirection("123中文"));
        // 相等时归中→英
        assertEquals(DictionaryTranslator.DIR_ZH_EN,
                DictionaryTranslator.detectDirection("中a"));
    }

    @Test
    public void detectDirectionWithoutTranslatableTextThrows() {
        String[] bad = {"", "   ", "\n\t ", "12345.,!?()[]", "——…"};
        for (String text : bad) {
            try {
                DictionaryTranslator.detectDirection(text);
                fail("无法翻译的文本应抛 IllegalArgumentException: " + escape(text));
            } catch (IllegalArgumentException e) {
                assertEquals("没有可翻译的文本", e.getMessage());
            }
        }
    }

    @Test
    public void directionLabels() {
        assertEquals("中 → 英", DictionaryTranslator.directionLabel(
                DictionaryTranslator.DIR_ZH_EN));
        assertEquals("英 → 中", DictionaryTranslator.directionLabel(
                DictionaryTranslator.DIR_EN_ZH));
    }

    // ------------------------------------------------------------------
    // 中 → 英
    // ------------------------------------------------------------------

    @Test
    public void zhToEnUsesLongestMatch() {
        zhEn.put("中国", "China");
        zhEn.put("中", "middle");
        zhEn.put("国", "country");
        assertEquals("最长匹配优先（2 字符词条优先于单字）", "China",
                translator().translate("中国"));
    }

    @Test
    public void zhToEnTokenJoinAndUnmatchedCharPreserved() {
        zhEn.put("你好", "hello");
        zhEn.put("世界", "world");
        DictionaryTranslator t = translator();
        assertEquals("hello world", t.translate("你好世界"));
        // 未命中字符原样保留，token 间以空格连接
        assertEquals("hello 吗", t.translate("你好吗"));
    }

    @Test
    public void zhToEnKeepsWholeEnglishDefinition() {
        zhEn.put("好", "good; fine");
        zhEn.put("你", "you; thou");
        DictionaryTranslator t = translator();
        assertEquals("good; fine", t.translate("好"));
        assertEquals("you; thou", t.translate("你"));
    }

    @Test
    public void zhToEnTidiesAsciiPunctuationSpacing() {
        zhEn.put("你", "you");
        zhEn.put("好", "good");
        zhEn.put("世界", "world");
        DictionaryTranslator t = translator();
        // ` , . ; : ! ? ) ]` 前不加空格；`( [` 后不加空格
        assertEquals("you good, world!", t.translate("你好,世界!"));
        assertEquals("you good (world)", t.translate("你好(世界)"));
    }

    @Test
    public void zhToEnPreservesLineBreaksAndBlankLines() {
        zhEn.put("你好", "hello");
        zhEn.put("世界", "world");
        DictionaryTranslator t = translator();
        assertEquals("hello\nworld", t.translate("你好\n世界"));
        String withBlank = t.translate("你好\n\n世界");
        assertTrue("空行必须保留: " + escape(withBlank), withBlank.contains("\n\n"));
        assertTrue(withBlank.startsWith("hello"));
        assertTrue(withBlank.endsWith("world"));
    }

    @Test
    public void zhToEnUnmatchedCharactersKeptVerbatim() {
        zhEn.put("猫", "cat");
        DictionaryTranslator t = translator();
        String out = t.translate("猫狗");
        assertTrue("命中词应翻译: " + escape(out), out.contains("cat"));
        assertTrue("未命中字符应原样保留: " + escape(out), out.contains("狗"));
    }

    // ------------------------------------------------------------------
    // 英 → 中
    // ------------------------------------------------------------------

    @Test
    public void enToZhSingleWordsAndNoSpaceBetweenChinese() {
        enZh.put("hello", "你好");
        enZh.put("world", "世界");
        DictionaryTranslator t = translator();
        assertEquals("中文与中文之间无空格", "你好世界", t.translate("hello world"));
        assertEquals("你好", t.translate("hello"));
    }

    @Test
    public void enToZhMatchedPhraseAndFourToOneWordPhrase() {
        enZh.put("good morning", "早上好");
        enZh.put("good", "好");
        enZh.put("morning", "早上");
        assertEquals("2 词短语优先于单词", "早上好", translator().translate("good morning"));

        Map<String, String> four = new HashMap<>();
        four.put("one two three four", "四合一");
        four.put("one", "一");
        Map<String, String> empty = new HashMap<>();
        assertEquals("4 词短语优先匹配", "四合一",
                new DictionaryTranslator(empty, four).translate("one two three four"));
    }

    @Test
    public void enToZhUnmatchedWordsPreservedWithSpacing() {
        enZh.put("hello", "你好");
        DictionaryTranslator t = translator();
        assertEquals("中文与英文之间 1 空格", "你好 zzz", t.translate("hello zzz"));
        assertEquals("中文与数字之间 1 空格", "你好 123", t.translate("hello 123"));
        assertEquals("英文未命中且连续时保留原词", "你好 world", t.translate("hello world"));
    }

    @Test
    public void enToZhIsCaseInsensitiveForDictionaryLookup() {
        enZh.put("hello", "你好");
        zhEn.put("你", "you");
        DictionaryTranslator t = translator();
        assertEquals("你好", t.translate("Hello"));
        assertEquals("你好", t.translate("HELLO"));
    }

    @Test
    public void enToZhConvertsAsciiPunctuationToChinese() {
        enZh.put("hello", "你好");
        enZh.put("world", "世界");
        enZh.put("good", "好");
        DictionaryTranslator t = translator();
        assertEquals("你好，世界。好！", t.translate("hello, world. good!"));
        assertEquals("你好；世界：好？", t.translate("hello; world: good?"));
    }

    @Test
    public void enToZhPreservesLineBreaks() {
        enZh.put("hello", "你好");
        enZh.put("world", "世界");
        DictionaryTranslator t = translator();
        assertEquals("你好\n世界", t.translate("hello\nworld"));
        assertTrue(t.translate("hello\n\nworld").contains("\n\n"));
    }

    // ------------------------------------------------------------------
    // 通用：确定性 + 空白输入异常
    // ------------------------------------------------------------------

    @Test
    public void translationIsDeterministic() {
        zhEn.put("你好", "hello");
        zhEn.put("世界", "world");
        enZh.put("hello", "你好");
        DictionaryTranslator t1 = translator();
        DictionaryTranslator t2 = translator();
        String zhInput = "你好世界\n你好";
        String enInput = "hello world, hello!";
        assertEquals("同实例两次结果一致", t1.translate(zhInput), t1.translate(zhInput));
        assertEquals("不同实例同一词典结果一致", t1.translate(zhInput), t2.translate(zhInput));
        assertEquals(t1.translate(enInput), t2.translate(enInput));
    }

    @Test
    public void translateBlankInputThrows() {
        DictionaryTranslator t = translator();
        String[] bad = {"", "   ", " \n\t ", "\r\n"};
        for (String text : bad) {
            try {
                t.translate(text);
                fail("空白输入应抛 IllegalArgumentException: " + escape(text));
            } catch (IllegalArgumentException e) {
                assertEquals("没有可翻译的文本", e.getMessage());
            }
        }
    }

    private static String escape(String s) {
        return s.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t");
    }
}
