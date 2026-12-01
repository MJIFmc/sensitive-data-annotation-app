package com.mjif.datannotation.data.translate.tokenizer;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * NMT 词表 + Unigram 分词器（纯 Java，无 Android 依赖）。
 *
 * <p>二进制格式（SPEC v2.0-R18，小端）：</p>
 * <pre>
 * magic "NMTV"(4B) + version=int32=1
 * int32 vocabSize, eosId, unkId, padId, decoderStartId,
 *       numLayers, numHeads, headDim, hiddenSize, maxPieceLen
 * vocabSize × { int32 byteLen, byte[byteLen] utf8 piece, float32 score }   // 按 id 升序
 * </pre>
 *
 * <p>分词规则与 HF tokenizers 的 tokenizer.json 等价（fixtures 逐 id 验证）：</p>
 * <ol>
 *   <li>身份归一化（normalizer=null）；</li>
 *   <li>预分词 Sequence[WhitespaceSplit, Metaspace(add_prefix_space, split=true)]：
 *       先按 Unicode White_Space 切词；再对每个词按字面 "▁" 切分为若干片段
 *       （每个片段以 "▁" 开头；首个片段不以 "▁" 开头时补前缀 "▁"）；</li>
 *   <li>每个片段做 Unigram Viterbi（按 Unicode code point，最长匹配候选 + 动态规划），
 *       词表未覆盖的字符用 unkId，score = minScore - 10；</li>
 *   <li>末尾追加 eosId(0)（等价 tokenizer.json 的 post_processor）。</li>
 * </ol>
 *
 * <p>{@link #decode(int[])} 跳过 eos/unk/pad，把 "▁" 还原为空格后 trim。</p>
 *
 * <p>线程安全：实例不可变（加载后只读），可多线程共享。</p>
 */
public final class NmtVocab {

    private static final byte[] MAGIC = {'N', 'M', 'T', 'V'};
    /** 支持的 vocab.bin 格式版本。 */
    public static final int SUPPORTED_VERSION = 1;

    private static final String METASPACE_MARK = "▁";
    private static final double UNK_PENALTY = 10.0;

    /** 词表条目数。 */
    public final int size;
    /** 句子结束符（解码时跳过；encode 末尾追加）。 */
    public final int eosId;
    /** 未知字符 id（词表未覆盖字符）。 */
    public final int unkId;
    /** padding id（解码时跳过）。 */
    public final int padId;
    /** 解码起始 id（NmtTranslator 解码首步输入）。 */
    public final int decoderStartId;

    private final String[] pieces;
    private final float[] scores;
    private final Map<String, Integer> pieceIds;
    private final int maxPieceCodePoints;
    private final double unknownScore;

    private NmtVocab(int size, int eosId, int unkId, int padId, int decoderStartId,
                     String[] pieces, float[] scores) {
        this.size = size;
        this.eosId = eosId;
        this.unkId = unkId;
        this.padId = padId;
        this.decoderStartId = decoderStartId;
        this.pieces = pieces;
        this.scores = scores;
        Map<String, Integer> ids = new HashMap<>(Math.max(16, size * 2));
        int maxCodePoints = 0;
        float minScore = Float.MAX_VALUE;
        for (int i = 0; i < size; i++) {
            ids.put(pieces[i], i);
            int codePoints = pieces[i].codePointCount(0, pieces[i].length());
            if (codePoints > maxCodePoints) {
                maxCodePoints = codePoints;
            }
            if (scores[i] < minScore) {
                minScore = scores[i];
            }
        }
        this.pieceIds = ids;
        this.maxPieceCodePoints = Math.max(1, maxCodePoints);
        this.unknownScore = (double) minScore - UNK_PENALTY;
    }

    /** 词表条目数（与字段 {@link #size} 相同）。 */
    public int size() {
        return size;
    }

    /** 句子结束符 id（与字段 {@link #eosId} 相同）。 */
    public int eosId() {
        return eosId;
    }

    /** 未知字符 id（与字段 {@link #unkId} 相同）。 */
    public int unkId() {
        return unkId;
    }

    /** padding id（与字段 {@link #padId} 相同）。 */
    public int padId() {
        return padId;
    }

    /** 解码起始 id（与字段 {@link #decoderStartId} 相同）。 */
    public int decoderStartId() {
        return decoderStartId;
    }

    /**
     * 从 vocab.bin 字节流加载词表（不关闭传入流，调用方负责）。
     *
     * @throws IOException 格式错误/截断/版本不支持/词表尺寸异常
     */
    public static NmtVocab load(InputStream in) throws IOException {
        if (in == null) {
            throw new IOException("词表输入流为空");
        }
        DataInputStream data = new DataInputStream(new BufferedInputStream(in, 1 << 16));
        try {
            byte[] magic = new byte[MAGIC.length];
            data.readFully(magic);
            if (!Arrays.equals(magic, MAGIC)) {
                throw new IOException("词表格式错误：文件头不是 NMTV");
            }
            int version = readIntLittleEndian(data);
            if (version != SUPPORTED_VERSION) {
                throw new IOException("词表版本不支持：" + version + "（期望 " + SUPPORTED_VERSION + "）");
            }
            int size = readIntLittleEndian(data);
            int eosId = readIntLittleEndian(data);
            int unkId = readIntLittleEndian(data);
            int padId = readIntLittleEndian(data);
            int decoderStartId = readIntLittleEndian(data);
            int numLayers = readIntLittleEndian(data);
            int numHeads = readIntLittleEndian(data);
            int headDim = readIntLittleEndian(data);
            int hiddenSize = readIntLittleEndian(data);
            int maxPieceLen = readIntLittleEndian(data);

            if (size <= 0 || size > 5_000_000) {
                throw new IOException("词表尺寸异常：" + size);
            }
            if (eosId < 0 || eosId >= size || unkId < 0 || unkId >= size
                    || padId < 0 || padId >= size || decoderStartId < 0 || decoderStartId >= size) {
                throw new IOException("词表特殊 token id 非法");
            }
            if (numLayers <= 0 || numHeads <= 0 || headDim <= 0 || hiddenSize <= 0 || maxPieceLen <= 0) {
                throw new IOException("词表 header 模型参数非法");
            }

            String[] pieces = new String[size];
            float[] scores = new float[size];
            byte[] buffer = new byte[0];
            for (int id = 0; id < size; id++) {
                int byteLen = readIntLittleEndian(data);
                if (byteLen < 0 || byteLen > 1 << 20) {
                    throw new IOException("词表第 " + id + " 项长度异常：" + byteLen);
                }
                if (buffer.length < byteLen) {
                    buffer = new byte[Math.max(byteLen, 32)];
                }
                data.readFully(buffer, 0, byteLen);
                pieces[id] = new String(buffer, 0, byteLen, StandardCharsets.UTF_8);
                scores[id] = readFloatLittleEndian(data);
            }
            return new NmtVocab(size, eosId, unkId, padId, decoderStartId, pieces, scores);
        } catch (EOFException e) {
            throw new IOException("词表文件被截断", e);
        }
    }

    /**
     * 文本 → token id 数组（末尾含 eosId）。null/空串/纯空白 → {@code [eosId]}。
     * 与 Python tokenizers 的 {@code encode(text).ids} 逐 id 一致（见 tools/nmt-fixtures）。
     */
    public int[] encode(String text) {
        List<Integer> out = new ArrayList<>();
        if (text != null && !text.isEmpty()) {
            int length = text.length();
            int index = 0;
            while (index < length) {
                int codePoint = text.codePointAt(index);
                if (isWhitespace(codePoint)) {
                    index += Character.charCount(codePoint);
                    continue;
                }
                int wordStart = index;
                while (index < length) {
                    int next = text.codePointAt(index);
                    if (isWhitespace(next)) {
                        break;
                    }
                    index += Character.charCount(next);
                }
                String word = text.substring(wordStart, index);
                for (String segment : metaspaceSegments(word)) {
                    encodeSegment(segment, out);
                }
            }
        }
        out.add(eosId);
        return toIntArray(out);
    }

    /** token id 数组 → 文本：跳过 eos/unk/pad，把 "▁" 还原为空格并 trim。 */
    public String decode(int[] ids) {
        if (ids == null || ids.length == 0) {
            return "";
        }
        StringBuilder builder = new StringBuilder(ids.length * 2);
        for (int id : ids) {
            if (id == eosId || id == unkId || id == padId) {
                continue;
            }
            if (id < 0 || id >= size) {
                continue;
            }
            String piece = pieces[id];
            for (int i = 0; i < piece.length(); i++) {
                char c = piece.charAt(i);
                builder.append(c == '▁' ? ' ' : c);
            }
        }
        return trimWhitespace(builder.toString());
    }

    // ------------------------------------------------------------------ //
    // 分词内部实现
    // ------------------------------------------------------------------ //

    /** 复刻 tokenizers Sequence[WhitespaceSplit, Metaspace]：把一个词切成若干以 "▁" 开头的片段。 */
    private static List<String> metaspaceSegments(String word) {
        List<String> segments = new ArrayList<>(2);
        if (word.isEmpty()) {
            return segments;
        }
        if (word.charAt(0) == '▁') {
            splitOnMetaspaceMark(word, 0, segments);
            return segments;
        }
        int firstMark = word.indexOf('▁');
        if (firstMark < 0) {
            segments.add("▁" + word);
            return segments;
        }
        segments.add("▁" + word.substring(0, firstMark));
        splitOnMetaspaceMark(word, firstMark, segments);
        return segments;
    }

    private static void splitOnMetaspaceMark(String text, int from, List<String> segments) {
        int start = from;
        for (int i = from + 1; i < text.length(); i++) {
            if (text.charAt(i) == '▁') {
                segments.add(text.substring(start, i));
                start = i;
            }
        }
        segments.add(text.substring(start));
    }

    /** 对一个 Metaspace 片段做 Unigram Viterbi（按 code point）。 */
    private void encodeSegment(String segment, List<Integer> out) {
        if (segment.isEmpty()) {
            return;
        }
        int codePointCount = segment.codePointCount(0, segment.length());
        // code point 下标 → char 偏移
        int[] offsets = new int[codePointCount + 1];
        int charIndex = 0;
        for (int i = 0; i < codePointCount; i++) {
            offsets[i] = charIndex;
            charIndex += Character.charCount(segment.codePointAt(charIndex));
        }
        offsets[codePointCount] = segment.length();

        double negativeInfinity = Double.NEGATIVE_INFINITY;
        double[] best = new double[codePointCount + 1];
        int[] backStart = new int[codePointCount + 1];
        int[] backId = new int[codePointCount + 1];
        Arrays.fill(best, negativeInfinity);

        best[0] = 0.0;
        for (int start = 0; start < codePointCount; start++) {
            if (best[start] == negativeInfinity) {
                continue;
            }
            boolean found = false;
            int maxLength = Math.min(maxPieceCodePoints, codePointCount - start);
            for (int length = 1; length <= maxLength; length++) {
                int end = start + length;
                String candidate = segment.substring(offsets[start], offsets[end]);
                Integer pieceId = pieceIds.get(candidate);
                if (pieceId == null) {
                    continue;
                }
                found = true;
                double candidateScore = best[start] + (double) scores[pieceId];
                if (candidateScore > best[end]) {
                    best[end] = candidateScore;
                    backStart[end] = start;
                    backId[end] = pieceId;
                }
            }
            if (!found) {
                int end = start + 1;
                double candidateScore = best[start] + unknownScore;
                if (candidateScore > best[end]) {
                    best[end] = candidateScore;
                    backStart[end] = start;
                    backId[end] = unkId;
                }
            }
        }

        if (best[codePointCount] == negativeInfinity) {
            // 理论上不可达（每个位置都有 unk 兜底），防御性处理
            for (int i = 0; i < codePointCount; i++) {
                out.add(unkId);
            }
            return;
        }
        int[] reversed = new int[codePointCount];
        int reversedCount = 0;
        int position = codePointCount;
        while (position > 0) {
            reversed[reversedCount++] = backId[position];
            position = backStart[position];
        }
        for (int i = reversedCount - 1; i >= 0; i--) {
            out.add(reversed[i]);
        }
    }

    private static int[] toIntArray(List<Integer> values) {
        int[] result = new int[values.size()];
        for (int i = 0; i < result.length; i++) {
            result[i] = values.get(i);
        }
        return result;
    }

    /** Unicode White_Space 属性（与 tokenizers WhitespaceSplit 一致）。 */
    private static boolean isWhitespace(int codePoint) {
        if (codePoint >= 0x09 && codePoint <= 0x0D) {
            return true;
        }
        switch (codePoint) {
            case 0x20:
            case 0x85:
            case 0xA0:
            case 0x1680:
            case 0x2028:
            case 0x2029:
            case 0x202F:
            case 0x205F:
            case 0x3000:
                return true;
            default:
                return codePoint >= 0x2000 && codePoint <= 0x200A;
        }
    }

    private static String trimWhitespace(String text) {
        int start = 0;
        int end = text.length();
        while (start < end) {
            int codePoint = text.codePointAt(start);
            if (!isWhitespace(codePoint)) {
                break;
            }
            start += Character.charCount(codePoint);
        }
        while (end > start) {
            int codePoint = text.codePointBefore(end);
            if (!isWhitespace(codePoint)) {
                break;
            }
            end -= Character.charCount(codePoint);
        }
        return text.substring(start, end);
    }

    // ------------------------------------------------------------------ //
    // 小端读取
    // ------------------------------------------------------------------ //

    private static int readIntLittleEndian(DataInputStream data) throws IOException {
        int b0 = data.read();
        int b1 = data.read();
        int b2 = data.read();
        int b3 = data.read();
        if ((b0 | b1 | b2 | b3) < 0) {
            throw new EOFException();
        }
        return (b0 & 0xFF) | ((b1 & 0xFF) << 8) | ((b2 & 0xFF) << 16) | ((b3 & 0xFF) << 24);
    }

    private static float readFloatLittleEndian(DataInputStream data) throws IOException {
        return Float.intBitsToFloat(readIntLittleEndian(data));
    }
}
