package com.mjif.datannotation.data.translate;

/**
 * 翻译方向常量与检测（纯 Java，无 Android 依赖）。
 *
 * <p>从 {@link DictionaryTranslator} 抽出的公共逻辑，供 NMT 引擎与词典引擎共用；
 * {@link DictionaryTranslator} 自身保持 v1.1 行为不变（不强制改用本类）。</p>
 */
public final class TranslateDirection {

    /** 中文 → 英文。 */
    public static final int DIR_ZH_EN = 1;

    /** 英文 → 中文。 */
    public static final int DIR_EN_ZH = 2;

    private TranslateDirection() {
    }

    /**
     * 自动识别方向：统计 CJK 字符数 c 与 ASCII 字母数 l；
     * 二者皆 0（空文本/纯标点/纯数字等）抛 {@link IllegalArgumentException("没有可翻译的文本")}；
     * {@code c >= l} → 中→英，否则英→中。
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

    /** 方向标签：{@code "中 → 英"} / {@code "英 → 中"}；非法方向抛 IllegalArgumentException。 */
    public static String directionLabel(int direction) {
        if (direction == DIR_ZH_EN) {
            return "中 → 英";
        }
        if (direction == DIR_EN_ZH) {
            return "英 → 中";
        }
        throw new IllegalArgumentException("未知翻译方向：" + direction);
    }

    private static boolean isCjk(int codePoint) {
        return Character.UnicodeScript.of(codePoint) == Character.UnicodeScript.HAN;
    }

    private static boolean isAsciiLetter(int codePoint) {
        return (codePoint >= 'A' && codePoint <= 'Z') || (codePoint >= 'a' && codePoint <= 'z');
    }
}
