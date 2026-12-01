package com.mjif.datannotation.data.translate;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 离线词典直译器（纯 Java，无 Android 依赖，可在 JVM 单测中直接使用）。
 *
 * <p>契约见 SPEC.md §v1.1-R16：</p>
 * <ul>
 *   <li>中→英：按行保留段落；每行用正向最大匹配（词典键长度 1~8 个字符，最长优先，
 *       未命中则单字符原样保留）；命中词条输出英文释义；token 之间以空格连接；
 *       随后整理标点空格（{@code , . ; : ! ? ) ]} 前不加空格、{@code ( [} 后不加空格），
 *       连续空格折叠；保留原文换行/空行结构。</li>
 *   <li>英→中：按行保留段落；用正则 {@code [A-Za-z][A-Za-z'’-]*} 提取英文词、其余为分隔；
 *       对连续英文词尝试 4→1 词短语匹配（小写、去尾部标点，最长优先），命中输出中文释义，
 *       未命中保留原词；英文标点 {@code , . ; : ! ?} 转中文全角；中文与中文之间无空格，
 *       中文与英文/数字之间 1 空格，英文单词之间 1 空格。</li>
 *   <li>同一输入、同一词典 → 同一输出（确定性）。</li>
 * </ul>
 *
 * <p>实现补充（不改变契约）：非汉字连续片段（英文单词/数字/标点串）在中文文本里整体保留，
 * 避免把 "APP" 拆成 "A P P"；全角标点也按“标点前后不留空格”处理，提高直译可读性。</p>
 */
public final class DictionaryTranslator {

    /** 中文 → 英文。 */
    public static final int DIR_ZH_EN = 1;

    /** 英文 → 中文。 */
    public static final int DIR_EN_ZH = 2;

    private static final int MAX_ZH_WORD_LENGTH = 8;
    private static final int MAX_EN_PHRASE_LENGTH = 4;

    private static final Pattern EN_WORD_PATTERN = Pattern.compile("[A-Za-z][A-Za-z'’-]*");

    /** 这些字符前不留空格（含中文全角标点，属实现补充）。 */
    private static final String NO_SPACE_BEFORE = ",.;:!?)]}，。；：！？、）】》」』”’”";
    /** 这些字符后不留空格（含中文全角标点，属实现补充）。 */
    private static final String NO_SPACE_AFTER = "([{（【《「『“‘";

    private final Map<String, String> zhEn;
    private final Map<String, String> enZh;

    public DictionaryTranslator(Map<String, String> zhEn, Map<String, String> enZh) {
        if (zhEn == null || enZh == null) {
            throw new IllegalArgumentException("词典不能为空");
        }
        this.zhEn = Collections.unmodifiableMap(zhEn);
        this.enZh = Collections.unmodifiableMap(enZh);
    }

    /**
     * 自动识别翻译方向：统计 CJK 字符数 c 与 ASCII 字母数 l；c >= l → 中→英，否则英→中。
     * 二者皆 0（空文本/纯标点/纯数字等）抛 {@link IllegalArgumentException}。
     */
    public static int detectDirection(String text) {
        if (text == null) {
            throw new IllegalArgumentException("没有可翻译的文本");
        }
        int cjkCount = 0;
        int latinCount = 0;
        for (int i = 0; i < text.length(); ) {
            int codePoint = text.codePointAt(i);
            i += Character.charCount(codePoint);
            if (isCjk(codePoint)) {
                cjkCount++;
            } else if (isAsciiLetter(codePoint)) {
                latinCount++;
            }
        }
        if (cjkCount == 0 && latinCount == 0) {
            throw new IllegalArgumentException("没有可翻译的文本");
        }
        return cjkCount >= latinCount ? DIR_ZH_EN : DIR_EN_ZH;
    }

    /** 方向标签：{@code "中 → 英"} / {@code "英 → 中"}。 */
    public static String directionLabel(int direction) {
        if (direction == DIR_ZH_EN) {
            return "中 → 英";
        }
        if (direction == DIR_EN_ZH) {
            return "英 → 中";
        }
        throw new IllegalArgumentException("未知翻译方向：" + direction);
    }

    /**
     * 翻译整段文本（自动识别方向）。空白输入抛 {@link IllegalArgumentException("没有可翻译的文本")}。
     * 换行符（\n、\r\n、\r）按原样保留，空行/段落结构不变。
     */
    public String translate(String text) {
        if (text == null || trimWhitespace(text).isEmpty()) {
            throw new IllegalArgumentException("没有可翻译的文本");
        }
        int direction = detectDirection(text);
        int length = text.length();
        StringBuilder result = new StringBuilder(length + 32);
        int lineStart = 0;
        int i = 0;
        while (i < length) {
            char c = text.charAt(i);
            if (c == '\r' || c == '\n') {
                result.append(translateLine(text.substring(lineStart, i), direction));
                if (c == '\r' && i + 1 < length && text.charAt(i + 1) == '\n') {
                    result.append("\r\n");
                    i += 2;
                } else {
                    result.append(c);
                    i++;
                }
                lineStart = i;
            } else {
                i++;
            }
        }
        if (lineStart < length) {
            result.append(translateLine(text.substring(lineStart), direction));
        }
        return result.toString();
    }

    // ------------------------------------------------------------------ //
    // 行级翻译
    // ------------------------------------------------------------------ //

    private String translateLine(String line, int direction) {
        if (line.isEmpty()) {
            return line;
        }
        if (trimWhitespace(line).isEmpty()) {
            // 纯空白行：规范为空行，保留段落结构
            return "";
        }
        if (direction == DIR_ZH_EN) {
            return translateZhToEn(line);
        }
        return translateEnToZh(line);
    }

    // ------------------------------------------------------------------ //
    // 中 → 英
    // ------------------------------------------------------------------ //

    private String translateZhToEn(String line) {
        List<String> tokens = new ArrayList<>();
        int length = line.length();
        int i = 0;
        while (i < length) {
            int codePoint = line.codePointAt(i);
            int charCount = Character.charCount(codePoint);

            boolean matched = false;
            int maxLength = Math.min(MAX_ZH_WORD_LENGTH, length - i);
            for (int wordLength = maxLength; wordLength >= 1; wordLength--) {
                String candidate = line.substring(i, i + wordLength);
                String gloss = zhEn.get(candidate);
                if (gloss != null && !gloss.isEmpty()) {
                    tokens.add(gloss);
                    i += wordLength;
                    matched = true;
                    break;
                }
            }
            if (matched) {
                continue;
            }
            if (!isCjk(codePoint)) {
                // 非汉字连续片段整体保留（英文单词/数字/标点串不拆成单字符）
                int runStart = i;
                i += charCount;
                while (i < length) {
                    int next = line.codePointAt(i);
                    if (isCjk(next)) {
                        break;
                    }
                    i += Character.charCount(next);
                }
                tokens.add(line.substring(runStart, i));
            } else {
                tokens.add(new String(Character.toChars(codePoint)));
                i += charCount;
            }
        }
        return tidyZhToEn(String.join(" ", tokens));
    }

    /** 折叠连续空格、去掉标点前/开括号后的空格、去掉行首行尾空白。 */
    private static String tidyZhToEn(String joined) {
        StringBuilder out = new StringBuilder(joined.length());
        int length = joined.length();
        for (int i = 0; i < length; i++) {
            char c = joined.charAt(i);
            if (c == ' ' || c == '\t') {
                if (out.length() == 0) {
                    continue; // 行首空白
                }
                if (out.charAt(out.length() - 1) == ' ') {
                    continue; // 连续空格折叠
                }
                int next = i + 1;
                while (next < length && (joined.charAt(next) == ' ' || joined.charAt(next) == '\t')) {
                    next++;
                }
                if (next >= length) {
                    continue; // 行尾空白
                }
                char nextChar = joined.charAt(next);
                char previousChar = out.charAt(out.length() - 1);
                if (NO_SPACE_BEFORE.indexOf(nextChar) >= 0) {
                    continue;
                }
                if (NO_SPACE_AFTER.indexOf(previousChar) >= 0) {
                    continue;
                }
                out.append(' ');
            } else {
                out.append(c);
            }
        }
        return out.toString();
    }

    // ------------------------------------------------------------------ //
    // 英 → 中
    // ------------------------------------------------------------------ //

    private String translateEnToZh(String line) {
        Matcher matcher = EN_WORD_PATTERN.matcher(line);
        List<int[]> wordSpans = new ArrayList<>();
        while (matcher.find()) {
            wordSpans.add(new int[]{matcher.start(), matcher.end()});
        }
        List<Fragment> fragments = new ArrayList<>();
        if (wordSpans.isEmpty()) {
            appendSeparatorFragments(fragments, line);
            return joinFragments(fragments);
        }

        appendSeparatorFragments(fragments, line.substring(0, wordSpans.get(0)[0]));
        int index = 0;
        while (index < wordSpans.size()) {
            // 连续英文词：词与词之间只有空白（无标点）视为同一 run
            int runEnd = index;
            while (runEnd + 1 < wordSpans.size()) {
                String gap = line.substring(wordSpans.get(runEnd)[1], wordSpans.get(runEnd + 1)[0]);
                if (trimWhitespace(gap).isEmpty()) {
                    runEnd++;
                } else {
                    break;
                }
            }
            List<String> words = new ArrayList<>(runEnd - index + 1);
            for (int k = index; k <= runEnd; k++) {
                words.add(line.substring(wordSpans.get(k)[0], wordSpans.get(k)[1]));
            }
            translateWordRun(words, fragments);
            if (runEnd + 1 < wordSpans.size()) {
                appendSeparatorFragments(fragments,
                        line.substring(wordSpans.get(runEnd)[1], wordSpans.get(runEnd + 1)[0]));
            }
            index = runEnd + 1;
        }
        appendSeparatorFragments(fragments, line.substring(wordSpans.get(wordSpans.size() - 1)[1]));
        return joinFragments(fragments);
    }

    /** 对一段连续英文词做 4→1 词最长短语匹配；未命中保留原词。 */
    private void translateWordRun(List<String> words, List<Fragment> fragments) {
        int index = 0;
        while (index < words.size()) {
            String translation = null;
            int matchedLength = 0;
            int maxLength = Math.min(MAX_EN_PHRASE_LENGTH, words.size() - index);
            for (int length = maxLength; length >= 1; length--) {
                String candidate = buildPhraseKey(words, index, length);
                String value = enZh.get(candidate);
                if (value != null && !value.isEmpty()) {
                    translation = value;
                    matchedLength = length;
                    break;
                }
            }
            if (translation != null) {
                fragments.add(new Fragment(translation, false));
                index += matchedLength;
            } else {
                fragments.add(new Fragment(words.get(index), false));
                index++;
            }
        }
    }

    private static String buildPhraseKey(List<String> words, int start, int length) {
        StringBuilder key = new StringBuilder();
        for (int i = 0; i < length; i++) {
            if (i > 0) {
                key.append(' ');
            }
            key.append(cleanWord(words.get(start + i)));
        }
        return key.toString().toLowerCase(Locale.ROOT);
    }

    /** 去尾部标点（' ’ -）后用于查词典。 */
    private static String cleanWord(String word) {
        int end = word.length();
        while (end > 0 && "'’-".indexOf(word.charAt(end - 1)) >= 0) {
            end--;
        }
        return end == word.length() ? word : word.substring(0, end);
    }

    /**
     * 处理两段英文词之间的分隔文本：
     * 全字母数字 → 作为普通词片段（保持 1 空格规则）；含标点/符号 → 紧贴片段
     * （去空白、英文标点转中文全角，数字之间的 '.' 不转换）。
     */
    private static void appendSeparatorFragments(List<Fragment> fragments, String separator) {
        String trimmed = trimWhitespace(separator);
        if (trimmed.isEmpty()) {
            return;
        }
        boolean alphanumericOnly = true;
        for (int i = 0; i < trimmed.length(); i++) {
            char c = trimmed.charAt(i);
            if (!isAsciiLetter(c) && !Character.isDigit(c)) {
                alphanumericOnly = false;
                break;
            }
        }
        if (alphanumericOnly) {
            fragments.add(new Fragment(trimmed, false));
            return;
        }
        StringBuilder tight = new StringBuilder(trimmed.length());
        for (int i = 0; i < trimmed.length(); i++) {
            char c = trimmed.charAt(i);
            if (Character.isWhitespace(c)) {
                continue;
            }
            tight.append(convertEnglishPunctuation(trimmed, i));
        }
        if (tight.length() > 0) {
            fragments.add(new Fragment(tight.toString(), true));
        }
    }

    /** 英文标点转中文全角：, . ; : ! ?（数字之间的 '.' 保留）。 */
    private static char convertEnglishPunctuation(String text, int index) {
        char c = text.charAt(index);
        switch (c) {
            case ',':
                return '，';
            case ';':
                return '；';
            case ':':
                return '：';
            case '!':
                return '！';
            case '?':
                return '？';
            case '.':
                boolean betweenDigits = index > 0
                        && index + 1 < text.length()
                        && Character.isDigit(text.charAt(index - 1))
                        && Character.isDigit(text.charAt(index + 1));
                return betweenDigits ? '.' : '。';
            default:
                return c;
        }
    }

    private static String joinFragments(List<Fragment> fragments) {
        StringBuilder out = new StringBuilder();
        boolean previousTight = false;
        for (Fragment fragment : fragments) {
            if (fragment.text.isEmpty()) {
                continue;
            }
            boolean addSpace = false;
            if (out.length() > 0 && !fragment.tight && !previousTight) {
                addSpace = needsSpace(out.charAt(out.length() - 1), fragment.text.charAt(0));
            }
            if (addSpace) {
                out.append(' ');
            }
            out.append(fragment.text);
            previousTight = fragment.tight;
        }
        return out.toString();
    }

    private static boolean needsSpace(char previous, char next) {
        if (isTight(previous) || isTight(next)) {
            return false;
        }
        if (isCjk(previous) && isCjk(next)) {
            return false;
        }
        return true;
    }

    /** 标点/符号：非 ASCII 字母、非数字、非 CJK 字符。 */
    private static boolean isTight(char c) {
        return !(isAsciiLetter(c) || Character.isDigit(c) || isCjk(c));
    }

    // ------------------------------------------------------------------ //
    // 字符工具
    // ------------------------------------------------------------------ //

    private static boolean isCjk(int codePoint) {
        return Character.UnicodeScript.of(codePoint) == Character.UnicodeScript.HAN;
    }

    private static boolean isAsciiLetter(int codePoint) {
        return (codePoint >= 'A' && codePoint <= 'Z') || (codePoint >= 'a' && codePoint <= 'z');
    }

    private static String trimWhitespace(String text) {
        int start = 0;
        int end = text.length();
        while (start < end && Character.isWhitespace(text.charAt(start))) {
            start++;
        }
        while (end > start && Character.isWhitespace(text.charAt(end - 1))) {
            end--;
        }
        return text.substring(start, end);
    }

    /** 输出片段：tight=true 表示标点类片段，与前一片段及后一片段之间都不加空格。 */
    private static final class Fragment {
        final String text;
        final boolean tight;

        Fragment(String text, boolean tight) {
            this.text = text;
            this.tight = tight;
        }
    }
}
