package com.mjif.datannotation.data.translate.tokenizer;

import java.util.ArrayList;
import java.util.List;

/**
 * NMT 翻译的文本分段器（纯 Java，无 Android 依赖）。
 *
 * <p>契约（SPEC v2.0-R18，必须被 {@code tools/nmt_reference.py} 完全相同复刻）：</p>
 * <ul>
 *   <li>{@link #splitParagraphs(String)}：按 {@code '\n'} 切段（行尾 {@code '\r'} 去除），
 *       每段 trim，丢弃纯空白段。</li>
 *   <li>{@link #splitSentences(String)}：按句末标点 {@code 。！？!?；; .} 切句并保留标点，
 *       紧随其后的收尾引号/括号并入本句；单句超过 300 个 code point 时，在前 300 个
 *       code point 内找最后一个软断点（{@code ，,、}）处再切，找不到则硬切，
 *       保证每个单元 ≤ 300 个 code point。</li>
 *   <li>{@link #joinSentences(List, boolean)}：{@code zhToEn=true} 用单空格连接；
 *       否则（英→中）直接拼接。</li>
 * </ul>
 *
 * <p>段落之间的连接由调用方负责（App/NmtTranslator 与参考实现约定：用单个 {@code '\n'} 连接）。</p>
 */
public final class TextSegmenter {

    /** 单个句单元的最大 code point 数。 */
    public static final int MAX_UNIT_CODE_POINTS = 300;

    /** 句末标点（保留在句末）。 */
    private static final String SENTENCE_ENDINGS = "\u3002\uFF01\uFF1F!?\uFF1B;."; // 。！？!?；; .（ASCII 句点按 Lead 决定）
    /** 句末标点之后并入本句的收尾引号/括号。 */
    private static final String CLOSERS = "\"'\u201D\u2019\uFF09)\u3011\u300B\u300D\u300F"; // ”’)】》」』
    /** 超长句再切时的软断点（切在该标点之后）。 */
    private static final String SOFT_BREAKS = "\uFF0C,\u3001"; // ，,、

    private TextSegmenter() {
    }

    /** 按段落切分：{@code '\n'} 分隔，去行尾 {@code '\r'}，trim 后丢弃空段。 */
    public static List<String> splitParagraphs(String text) {
        List<String> paragraphs = new ArrayList<>();
        if (text == null || text.isEmpty()) {
            return paragraphs;
        }
        int length = text.length();
        int start = 0;
        for (int i = 0; i <= length; i++) {
            if (i == length || text.charAt(i) == '\n') {
                String paragraph = text.substring(start, i);
                if (!paragraph.isEmpty() && paragraph.charAt(paragraph.length() - 1) == '\r') {
                    paragraph = paragraph.substring(0, paragraph.length() - 1);
                }
                paragraph = trimWhitespace(paragraph);
                if (!paragraph.isEmpty()) {
                    paragraphs.add(paragraph);
                }
                start = i + 1;
            }
        }
        return paragraphs;
    }

    /** 按句末标点切句并保留标点；超长句再按软断点/硬切保证单句 ≤ 300 code point。 */
    public static List<String> splitSentences(String paragraph) {
        List<String> units = new ArrayList<>();
        if (paragraph == null || paragraph.isEmpty()) {
            return units;
        }
        int length = paragraph.length();
        int start = 0;
        int index = 0;
        while (index < length) {
            char c = paragraph.charAt(index);
            if (SENTENCE_ENDINGS.indexOf(c) < 0) {
                index++;
                continue;
            }
            int end = index + 1;
            while (end < length) {
                char next = paragraph.charAt(end);
                if (SENTENCE_ENDINGS.indexOf(next) >= 0 || CLOSERS.indexOf(next) >= 0) {
                    end++;
                } else {
                    break;
                }
            }
            addUnit(units, paragraph.substring(start, end));
            start = end;
            index = end;
        }
        if (start < length) {
            addUnit(units, paragraph.substring(start));
        }
        return units;
    }

    /** 连接译文句子：zhToEn=true 用单空格，否则直接拼接；null/空列表返回 ""。 */
    public static String joinSentences(List<String> sentences, boolean zhToEn) {
        if (sentences == null || sentences.isEmpty()) {
            return "";
        }
        StringBuilder builder = new StringBuilder();
        for (String sentence : sentences) {
            if (sentence == null || sentence.isEmpty()) {
                continue;
            }
            if (builder.length() > 0 && zhToEn) {
                builder.append(' ');
            }
            builder.append(sentence);
        }
        return builder.toString();
    }

    // ------------------------------------------------------------------ //
    // 内部实现
    // ------------------------------------------------------------------ //

    private static void addUnit(List<String> units, String rawUnit) {
        String unit = trimWhitespace(rawUnit);
        if (unit.isEmpty()) {
            return;
        }
        if (unit.codePointCount(0, unit.length()) <= MAX_UNIT_CODE_POINTS) {
            units.add(unit);
            return;
        }
        units.addAll(splitLongUnit(unit));
    }

    private static List<String> splitLongUnit(String unit) {
        List<String> pieces = new ArrayList<>();
        int totalCodePoints = unit.codePointCount(0, unit.length());
        int codePointStart = 0;
        int charStart = 0;
        while (codePointStart < totalCodePoints) {
            int codePointEnd = Math.min(totalCodePoints, codePointStart + MAX_UNIT_CODE_POINTS);
            int charEnd = unit.offsetByCodePoints(charStart, codePointEnd - codePointStart);
            int cutCodePoint = codePointEnd;
            // 在前 300 个 code point 内找最后一个软断点（至少保留 1 个 code point）
            for (int cp = codePointEnd; cp > codePointStart; cp--) {
                int charIndex = unit.offsetByCodePoints(charStart, cp - 1 - codePointStart);
                int codePoint = unit.codePointAt(charIndex);
                if (SOFT_BREAKS.indexOf(codePoint) >= 0) {
                    cutCodePoint = cp;
                    break;
                }
            }
            int cutChar = cutCodePoint == codePointEnd
                    ? charEnd
                    : unit.offsetByCodePoints(charStart, cutCodePoint - codePointStart);
            String piece = trimWhitespace(unit.substring(charStart, cutChar));
            if (!piece.isEmpty()) {
                pieces.add(piece);
            }
            charStart = cutChar;
            codePointStart = cutCodePoint;
        }
        return pieces;
    }

    private static String trimWhitespace(String text) {
        int start = 0;
        int end = text.length();
        while (start < end) {
            int codePoint = text.codePointAt(start);
            if (!isUnicodeWhitespace(codePoint)) {
                break;
            }
            start += Character.charCount(codePoint);
        }
        while (end > start) {
            int codePoint = text.codePointBefore(end);
            if (!isUnicodeWhitespace(codePoint)) {
                break;
            }
            end -= Character.charCount(codePoint);
        }
        return text.substring(start, end);
    }

    /** Unicode White_Space 属性（与 Python 参考实现保持同一集合）。 */
    private static boolean isUnicodeWhitespace(int codePoint) {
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
}
