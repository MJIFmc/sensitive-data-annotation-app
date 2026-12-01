package com.mjif.datannotation.data.translate.nmt;

/**
 * 离线神经网络翻译（NMT）引擎异常。
 *
 * <p>契约（SPEC v2.0-R18）：</p>
 * <ul>
 *   <li>{@link #getMessage()} 为**可直接展示给用户的中文**原因（UI 会放进「翻译失败：…」文案或回退提示）。</li>
 *   <li>取消翻译时 message 固定为 {@link NmtTranslator#CANCELLED_MESSAGE}（{@code "已取消"}），
 *       UI 按该字符串精确匹配后走「取消」分支（关闭进度框 + Toast，不弹失败框）。</li>
 * </ul>
 */
public final class TranslationException extends Exception {

    private static final long serialVersionUID = 1L;

    /** @param message 可展示给用户的中文原因 */
    public TranslationException(String message) {
        super(message);
    }

    /**
     * @param message 可展示给用户的中文原因
     * @param cause   底层原因（仅用于日志/调试，UI 不展示 cause 的原始 message）
     */
    public TranslationException(String message, Throwable cause) {
        super(message, cause);
    }
}
