package com.mjif.datannotation.data.translate.tokenizer;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.BeforeClass;
import org.junit.Test;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

/**
 * SPEC v2.0-R18 单元测试：{@link NmtVocab}（离线 opus-mt Unigram tokenizer 的纯 Java 实现）。
 *
 * <p>契约（SPEC v2.0「纯 Java tokenizer」）：
 * <ul>
 *   <li>{@code static NmtVocab load(InputStream)}：读取 vocab.bin（magic "NMTV" + header + pieces）；</li>
 *   <li>{@code encode(String)}：身份归一化（normalizer=null）、空白切分后每词前加 {@code ▁}、
 *       Unigram Viterbi（按 code point，未覆盖字符用 unk=1）、<b>末尾追加 eos(0)</b>；</li>
 *   <li>{@code decode(int[])}：跳过 0/1/65000，{@code ▁}→空格，trim；</li>
 *   <li>header：vocabSize=65001、eos=0、unk=1、pad=65000、decoderStart=65000。</li>
 * </ul>
 *
 * <p>fixtures 由 dev-data 的 {@code tools/build_nmt_assets.py --fixtures} 用 Python
 * {@code tokenizers}（与 HF tokenizer.json 相同实现）生成：{@code tools/nmt-fixtures/tokenizer_cases.json}
 * 中每个 case 提供 {@code text / ids_zh_en / ids_en_zh / decoded_zh_en / decoded_en_zh}。
 * 测试资源副本位于 {@code app/src/test/resources/nmt/}（vocab 副本 + tokenizer_cases.json）。</p>
 */
public class NmtVocabTest {

    private static final String CASES_RES = "nmt/tokenizer_cases.json";
    private static final String ZH_EN_VOCAB = "nmt/vocab/zh_en.bin";
    private static final String EN_ZH_VOCAB = "nmt/vocab/en_zh.bin";

    private static final int VOCAB_SIZE = 65001;
    private static final int EOS = 0;
    private static final int UNK = 1;
    private static final int PAD = 65000;
    private static final int DECODER_START = 65000;

    private static NmtVocab zhEn;
    private static NmtVocab enZh;
    private static JSONArray cases;

    @BeforeClass
    public static void loadFixtures() throws Exception {
        zhEn = NmtVocab.load(resource(ZH_EN_VOCAB));
        enZh = NmtVocab.load(resource(EN_ZH_VOCAB));
        cases = objectOf(readAll(CASES_RES)).getJSONArray("cases");
        assertTrue("tokenizer_cases.json 至少应有 10 个 case", lengthOf(cases) >= 10);
    }

    private static InputStream resource(String name) {
        InputStream in = NmtVocabTest.class.getClassLoader().getResourceAsStream(name);
        if (in == null) {
            throw new IllegalStateException("测试资源缺失: " + name);
        }
        return in;
    }

    private static String readAll(String name) throws IOException {
        try (InputStream in = resource(name)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) {
                out.write(buf, 0, n);
            }
            return out.toString(StandardCharsets.UTF_8);
        }
    }

    // ------------------------------------------------------------------
    // header
    // ------------------------------------------------------------------

    @Test
    public void vocabHeadersMatchSpec() {
        assertEquals("zh_en vocabSize", VOCAB_SIZE, zhEn.size());
        assertEquals("en_zh vocabSize", VOCAB_SIZE, enZh.size());
        for (NmtVocab vocab : new NmtVocab[]{zhEn, enZh}) {
            assertEquals("eosId", EOS, vocab.eosId());
            assertEquals("unkId", UNK, vocab.unkId());
            assertEquals("padId", PAD, vocab.padId());
            assertEquals("decoderStartId", DECODER_START, vocab.decoderStartId());
        }
    }

    // ------------------------------------------------------------------
    // encode：与 Python/HF tokenizers 的 ids 逐元素相等
    // ------------------------------------------------------------------

    @Test
    public void encodeMatchesPythonFixturesElementByElement() {
        int checked = 0;
        for (int i = 0; i < lengthOf(cases); i++) {
            JSONObject c = caseAt(i);
            String text = stringField(c, "text");
            int[] expectedZhEn = intArrayField(c, "ids_zh_en");
            int[] expectedEnZh = intArrayField(c, "ids_en_zh");
            int[] actualZhEn = zhEn.encode(text);
            int[] actualEnZh = enZh.encode(text);
            assertArrayEquals("case#" + i + " text=" + shortText(text)
                    + " zh_en ids 与 Python 不一致", expectedZhEn, actualZhEn);
            assertArrayEquals("case#" + i + " text=" + shortText(text)
                    + " en_zh ids 与 Python 不一致", expectedEnZh, actualEnZh);
            checked++;
        }
        assertEquals("应检查全部 fixture case", lengthOf(cases), checked);
    }

    @Test
    public void encodeAppendsEosAndKeepsIdsInRange() {
        for (int i = 0; i < lengthOf(cases); i++) {
            JSONObject c = caseAt(i);
            String text = stringField(c, "text");
            for (NmtVocab vocab : new NmtVocab[]{zhEn, enZh}) {
                int[] ids = vocab.encode(text);
                assertTrue("ids 不能为空（至少含 eos）", ids.length >= 1);
                assertEquals("末位必须是 eos(0)：case#" + i, EOS, ids[ids.length - 1]);
                for (int id : ids) {
                    assertTrue("id 必须在 [0, vocabSize)：case#" + i + " id=" + id,
                            id >= 0 && id < vocab.size());
                }
            }
        }
    }

    @Test
    public void encodeEmptyAndWhitespaceOnlyGivesJustEos() {
        for (String blank : new String[]{"", "   ", "\n\t ", "\r\n"}) {
            assertArrayEquals("空白输入只应产生 eos：[" + blank + "]",
                    new int[]{EOS}, zhEn.encode(blank));
            assertArrayEquals("空白输入只应产生 eos：[" + blank + "]",
                    new int[]{EOS}, enZh.encode(blank));
        }
    }

    @Test
    public void encodeNullGivesJustEos() {
        // dev-data 契约：null 输入按空白处理，只返回 eos(0)
        assertArrayEquals("null 输入只应产生 eos", new int[]{EOS}, zhEn.encode(null));
        assertArrayEquals("null 输入只应产生 eos", new int[]{EOS}, enZh.encode(null));
    }

    @Test
    public void fixturesCoverOovUnkId1() {
        // SPEC/dev-data 契约：tokenizer.json 镜像的 unk_id=2 是转换瑕疵，实现用真实 <unk> id=1。
        // fixture 中带 emoji 的 case 的 ids 必须出现 unk=1，且 Java encode 与其逐元素相等。
        boolean checked = false;
        for (int i = 0; i < lengthOf(cases); i++) {
            JSONObject c = caseAt(i);
            String text = stringField(c, "text");
            if (!text.contains("😀") && !text.contains("🚀")) {
                continue;
            }
            int[] pythonIds = intArrayField(c, "ids_zh_en");
            boolean hasUnk = false;
            for (int id : pythonIds) {
                if (id == UNK) {
                    hasUnk = true;
                }
            }
            assertTrue("OOV（emoji）case 的 Python ids 应含 unk=1: " + text, hasUnk);
            assertArrayEquals("OOV case Java encode 仍与 Python 一致", pythonIds,
                    zhEn.encode(text));
            checked = true;
        }
        assertTrue("fixtures 应覆盖至少一个 OOV/emoji case", checked);
    }

    @Test
    public void encodeIsDeterministic() {
        String text = zhEnFixtureText(4); // 长文 fixture
        assertArrayEquals(zhEn.encode(text), zhEn.encode(text));
        assertArrayEquals(enZh.encode(text), enZh.encode(text));
    }

    @Test
    public void encodeKeepsMixedTextAndFullWidthPunctuation() {
        // fixture 已覆盖中英混排/全角标点；这里额外断言 encode 后再 decode 不丢 CJK/拉丁字母
        String text = "中文abc，全角标点！混合 Test 123";
        for (NmtVocab vocab : new NmtVocab[]{zhEn, enZh}) {
            String decoded = vocab.decode(vocab.encode(text));
            assertTrue("decode 结果应含中文: " + decoded, decoded.contains("中文"));
            assertTrue("decode 结果应含拉丁字母: " + decoded, decoded.contains("abc"));
        }
    }

    // ------------------------------------------------------------------
    // decode：与 Python 解码逐字相等 / 特殊 token 处理
    // ------------------------------------------------------------------

    @Test
    public void decodeMatchesPythonFixtures() {
        for (int i = 0; i < lengthOf(cases); i++) {
            JSONObject c = caseAt(i);
            assertEquals("case#" + i + " zh_en decode 与 Python 不一致",
                    stringField(c, "decoded_zh_en"),
                    zhEn.decode(intArrayField(c, "ids_zh_en")));
            assertEquals("case#" + i + " en_zh decode 与 Python 不一致",
                    stringField(c, "decoded_en_zh"),
                    enZh.decode(intArrayField(c, "ids_en_zh")));
        }
    }

    @Test
    public void decodeSkipsSpecialTokensAndTrims() {
        for (NmtVocab vocab : new NmtVocab[]{zhEn, enZh}) {
            assertEquals("eos/unk/pad 应被跳过", "", vocab.decode(
                    new int[]{vocab.eosId(), vocab.unkId(), vocab.padId()}));
            assertEquals("空 id 数组解码为空串", "", vocab.decode(new int[0]));
        }
    }

    @Test
    public void encodeDecodeRoundTripMatchesFixtureDecoded() {
        for (int i = 0; i < lengthOf(cases); i++) {
            JSONObject c = caseAt(i);
            String text = stringField(c, "text");
            assertEquals("case#" + i + " zh_en 往返",
                    stringField(c, "decoded_zh_en"), zhEn.decode(zhEn.encode(text)));
            assertEquals("case#" + i + " en_zh 往返",
                    stringField(c, "decoded_en_zh"), enZh.decode(enZh.encode(text)));
        }
    }

    @Test
    public void decodeTurnsSentencePieceMarkerIntoSpace() {
        // 编码 "" 之外，取一个含空白的 fixture，断言解码后的空格语义（不丢分隔）
        String text = "hello world";
        String decoded = enZh.decode(enZh.encode(text));
        assertNotNull(decoded);
        assertTrue("解码应保留 hello 与 world（以空格分隔）: " + decoded,
                decoded.contains("hello") || decoded.contains("HELLO"));
        assertTrue("解码应保留 world: " + decoded, decoded.toLowerCase().contains("world"));
    }

    // ------------------------------------------------------------------
    // org.json 包装（android.jar 的 JSONException 是受检异常）
    // ------------------------------------------------------------------

    private static JSONObject objectOf(String text) {
        try {
            return new JSONObject(text);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 解析失败", e);
        }
    }

    private static JSONObject caseAt(int index) {
        try {
            return cases.getJSONObject(index);
        } catch (Exception e) {
            throw new IllegalStateException("case 下标 " + index, e);
        }
    }

    private static String stringField(JSONObject obj, String key) {
        try {
            return obj.getString(key);
        } catch (Exception e) {
            throw new IllegalStateException("字段 " + key, e);
        }
    }

    private static int[] intArrayField(JSONObject obj, String key) {
        try {
            JSONArray arr = obj.getJSONArray(key);
            int[] out = new int[arr.length()];
            for (int i = 0; i < arr.length(); i++) {
                out[i] = arr.getInt(i);
            }
            return out;
        } catch (Exception e) {
            throw new IllegalStateException("数组字段 " + key, e);
        }
    }

    private static int lengthOf(JSONArray array) {
        try {
            return array.length();
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    private static String zhEnFixtureText(int index) {
        return stringField(caseAt(Math.min(index, lengthOf(cases) - 1)), "text");
    }

    private static String shortText(String text) {
        String flat = text == null ? "null" : text.replace("\n", "\\n");
        return flat.length() <= 60 ? flat : flat.substring(0, 60) + "…";
    }
}
