package com.mjif.datannotation.data;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.Charset;
import java.nio.charset.CharsetDecoder;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/**
 * RFC 4180 风格 CSV 解析器（纯 Java，不依赖 Android）。
 * 支持：双引号包裹字段、字段内逗号、字段内换行、"" 转义双引号、CRLF/LF。
 *
 * <p>约定（见 SPEC.md §5.1）：</p>
 * <ul>
 *   <li>完全空的物理行忽略；文件末尾换行不产生多余记录；空文本 → 空列表。</li>
 *   <li>记录边界只认引号外的 LF / CRLF（另兼容孤立的 CR，视为换行）。</li>
 *   <li>引号未闭合、闭合引号后紧跟非分隔符 → {@link CsvFormatException}，
 *       消息中含 1 起始的物理行号，可直接展示给用户。</li>
 * </ul>
 */
public final class CsvParser {

    /** 编码非法时的统一中文错误消息（SPEC 钉死文案）。 */
    static final String ERR_ENCODING = "文件不是有效的 UTF-8/UTF-16 文本";

    private CsvParser() {
    }

    /**
     * 解码字节：去 UTF-8 BOM；支持 UTF-16LE(FF FE) / UTF-16BE(FE FF) BOM；默认 UTF-8。
     * 空字节数组返回空字符串（由上层判定「表格为空」）。解析失败抛 {@link CsvFormatException}。
     */
    public static String decode(byte[] bytes) throws CsvFormatException {
        if (bytes == null || bytes.length == 0) {
            return "";
        }
        int offset = 0;
        Charset charset = StandardCharsets.UTF_8;
        if (hasPrefix(bytes, 0xEF, 0xBB, 0xBF)) {
            offset = 3;
        } else if (hasPrefix(bytes, 0xFF, 0xFE)) {
            offset = 2;
            charset = StandardCharsets.UTF_16LE;
        } else if (hasPrefix(bytes, 0xFE, 0xFF)) {
            offset = 2;
            charset = StandardCharsets.UTF_16BE;
        }
        // 严格解码：遇到非法字节/孤立代理对立即报错，而不是静默替换成 U+FFFD。
        CharsetDecoder decoder = charset.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT);
        try {
            return decoder.decode(ByteBuffer.wrap(bytes, offset, bytes.length - offset)).toString();
        } catch (CharacterCodingException e) {
            throw new CsvFormatException(ERR_ENCODING);
        }
    }

    /**
     * 只解析第一条记录（规则输入表只用首行，第二行及以后可能是任意垃圾内容，不得解析）。
     * 空文本 → 空列表。
     */
    public static List<String> parseFirstRecord(String text) throws CsvFormatException {
        List<List<String>> records = parse(text, true);
        if (records.isEmpty()) {
            return new ArrayList<>();
        }
        return records.get(0);
    }

    /** 解析全部记录（内容输入表全部行/列都要）。空文本 → 空列表。 */
    public static List<List<String>> parseAll(String text) throws CsvFormatException {
        return parse(text, false);
    }

    // ---------- 内部实现 ----------

    private static List<List<String>> parse(String text, boolean firstOnly) throws CsvFormatException {
        List<List<String>> records = new ArrayList<>();
        if (text == null || text.isEmpty()) {
            return records;
        }
        // 兼容「字符串里带 BOM 字符」的调用方式（字节 BOM 已在 decode 中剥掉）。
        if (text.charAt(0) == '\uFEFF') {
            text = text.substring(1);
        }
        final int len = text.length();
        int i = 0;
        int line = 1; // 1 起始的物理行号，仅用于错误消息
        List<String> record = new ArrayList<>();
        StringBuilder field = new StringBuilder();
        boolean recordStarted = false;

        while (i < len) {
            char c = text.charAt(i);

            // 1) 引号外的记录终止符：LF / CRLF（兼容孤立 CR）
            if (c == '\r' || c == '\n') {
                int newlineLength = 1;
                if (c == '\r' && i + 1 < len && text.charAt(i + 1) == '\n') {
                    newlineLength = 2;
                }
                if (!recordStarted) {
                    // 完全空的物理行：整行忽略，不产生记录
                    i += newlineLength;
                    line++;
                    continue;
                }
                record.add(field.toString());
                field.setLength(0);
                records.add(record);
                if (firstOnly) {
                    return records;
                }
                record = new ArrayList<>();
                recordStarted = false;
                i += newlineLength;
                line++;
                continue;
            }

            // 2) 字段分隔符
            if (c == ',') {
                record.add(field.toString());
                field.setLength(0);
                recordStarted = true;
                i++;
                continue;
            }

            // 3) 引号字段（双引号只在该字段第一个字符处才有特殊含义）
            if (c == '"' && field.length() == 0) {
                recordStarted = true;
                int quoteStartLine = line;
                i++; // 跳过开引号
                boolean closed = false;
                while (i < len) {
                    char q = text.charAt(i);
                    if (q == '"') {
                        if (i + 1 < len && text.charAt(i + 1) == '"') {
                            field.append('"'); // "" → 字面双引号
                            i += 2;
                            continue;
                        }
                        i++; // 闭合引号
                        closed = true;
                        break;
                    }
                    if (q == '\r') {
                        field.append('\r');
                        if (i + 1 < len && text.charAt(i + 1) == '\n') {
                            field.append('\n');
                            i += 2;
                        } else {
                            i++;
                        }
                        line++;
                        continue;
                    }
                    if (q == '\n') {
                        field.append('\n');
                        i++;
                        line++;
                        continue;
                    }
                    field.append(q);
                    i++;
                }
                if (!closed) {
                    throw new CsvFormatException("第 " + quoteStartLine + " 行：字段引号未闭合");
                }
                // RFC 4180：闭合引号后只能跟分隔符/行尾/文件尾
                if (i < len) {
                    char next = text.charAt(i);
                    if (next != ',' && next != '\r' && next != '\n') {
                        throw new CsvFormatException("第 " + line + " 行：双引号闭合后紧跟非分隔符字符");
                    }
                }
                continue;
            }

            // 4) 普通未加引号字符（含未加引号字段内部的字面双引号）
            field.append(c);
            recordStarted = true;
            i++;
        }

        // 文件末尾没有换行：收尾最后一条记录
        if (recordStarted) {
            record.add(field.toString());
            records.add(record);
        }
        return records;
    }

    private static boolean hasPrefix(byte[] bytes, int... prefix) {
        if (bytes.length < prefix.length) {
            return false;
        }
        for (int i = 0; i < prefix.length; i++) {
            if ((bytes[i] & 0xFF) != prefix[i]) {
                return false;
            }
        }
        return true;
    }
}
