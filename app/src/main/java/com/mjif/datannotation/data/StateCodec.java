package com.mjif.datannotation.data;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * 标注数据 JSON 编解码器（纯 Java，org.json；Android 用系统自带 org.json，JVM 单测用 testImplementation org.json）。
 *
 * <p>JSON schema（版本 1）：</p>
 * <pre>{@code
 * {
 *   "version": 1,
 *   "currentPage": 27,
 *   "content": [ { "seq": "...", "title": "...", "body": "..." }, ... ],
 *   "questions": [ "...", ... ],
 *   "answers": [ [ 1, 0, null ], ... ]
 * }
 * }</pre>
 *
 * <p>解码采用严格校验：JSON 语法损坏、缺少必要字段、版本不支持、尺寸不一致、答案取值非法，
 * 均抛未检查的 {@link IllegalArgumentException}（中文消息）。{@link Repository} 捕获后按「无数据」处理，
 * 因此损坏的状态文件不会导致应用崩溃。</p>
 */
public final class StateCodec {

    /** 当前 JSON schema 版本号。 */
    public static final int VERSION = 1;

    private static final String KEY_VERSION = "version";
    private static final String KEY_CURRENT_PAGE = "currentPage";
    private static final String KEY_CONTENT = "content";
    private static final String KEY_QUESTIONS = "questions";
    private static final String KEY_ANSWERS = "answers";
    private static final String KEY_SEQ = "seq";
    private static final String KEY_TITLE = "title";
    private static final String KEY_BODY = "body";

    private StateCodec() {
    }

    /** 序列化为紧凑 JSON 文本；data 为 null 抛 IllegalArgumentException。 */
    public static String encode(AnnotationData data) {
        if (data == null) {
            throw new IllegalArgumentException("标注数据为空，无法生成状态 JSON");
        }
        try {
            JSONObject root = new JSONObject();
            root.put(KEY_VERSION, VERSION);
            root.put(KEY_CURRENT_PAGE, data.currentPage());

            JSONArray contentArray = new JSONArray();
            for (ContentRow row : data.content()) {
                JSONObject item = new JSONObject();
                item.put(KEY_SEQ, row.seq);
                item.put(KEY_TITLE, row.title);
                item.put(KEY_BODY, row.body);
                contentArray.put(item);
            }
            root.put(KEY_CONTENT, contentArray);

            JSONArray questionArray = new JSONArray();
            for (String question : data.questions()) {
                questionArray.put(question);
            }
            root.put(KEY_QUESTIONS, questionArray);

            JSONArray answerArray = new JSONArray();
            for (List<Integer> rowAnswers : data.answers()) {
                JSONArray rowArray = new JSONArray();
                for (Integer value : rowAnswers) {
                    rowArray.put(value == null ? JSONObject.NULL : value);
                }
                answerArray.put(rowArray);
            }
            root.put(KEY_ANSWERS, answerArray);

            return root.toString();
        } catch (JSONException e) {
            // 正常数据不会走到这里，兜底转成未检查异常，便于上层统一容错。
            throw new IllegalArgumentException("生成标注状态 JSON 失败：" + describe(e), e);
        }
    }

    /**
     * 反序列化并校验。JSON 损坏/版本不符/结构不一致时抛未检查的 IllegalArgumentException。
     */
    public static AnnotationData decode(String json) {
        if (json == null || json.trim().isEmpty()) {
            throw new IllegalArgumentException("标注状态内容为空");
        }
        try {
            JSONObject root = new JSONObject(json);

            int version = root.optInt(KEY_VERSION, -1);
            if (version != VERSION) {
                throw new IllegalArgumentException("标注状态版本不支持：" + version);
            }

            JSONArray contentArray = root.optJSONArray(KEY_CONTENT);
            JSONArray questionArray = root.optJSONArray(KEY_QUESTIONS);
            JSONArray answerArray = root.optJSONArray(KEY_ANSWERS);
            if (contentArray == null || questionArray == null || answerArray == null) {
                throw new IllegalArgumentException("标注状态缺少必要字段");
            }
            if (contentArray.length() != answerArray.length()) {
                throw new IllegalArgumentException(
                        "标注状态答案行数（" + answerArray.length() + "）与内容行数（"
                                + contentArray.length() + "）不一致");
            }

            List<ContentRow> content = new ArrayList<>(contentArray.length());
            for (int i = 0; i < contentArray.length(); i++) {
                JSONObject item = contentArray.optJSONObject(i);
                if (item == null) {
                    throw new IllegalArgumentException("标注状态第 " + (i + 1) + " 行内容格式错误");
                }
                content.add(new ContentRow(
                        item.optString(KEY_SEQ, ""),
                        item.optString(KEY_TITLE, ""),
                        item.optString(KEY_BODY, "")));
            }

            List<String> questions = new ArrayList<>(questionArray.length());
            for (int i = 0; i < questionArray.length(); i++) {
                questions.add(questionArray.optString(i, ""));
            }

            List<List<Integer>> answers = new ArrayList<>(answerArray.length());
            for (int rowIndex = 0; rowIndex < answerArray.length(); rowIndex++) {
                JSONArray rowArray = answerArray.optJSONArray(rowIndex);
                if (rowArray == null) {
                    throw new IllegalArgumentException("标注状态第 " + (rowIndex + 1) + " 行答案格式错误");
                }
                if (rowArray.length() != questions.size()) {
                    throw new IllegalArgumentException(
                            "标注状态第 " + (rowIndex + 1) + " 行答案数为 " + rowArray.length()
                                    + "，应为 " + questions.size());
                }
                List<Integer> rowAnswers = new ArrayList<>(rowArray.length());
                for (int q = 0; q < rowArray.length(); q++) {
                    if (rowArray.isNull(q)) {
                        rowAnswers.add(null);
                        continue;
                    }
                    int value = rowArray.optInt(q, -1);
                    if (value != 0 && value != 1) {
                        throw new IllegalArgumentException(
                                "标注状态第 " + (rowIndex + 1) + " 行第 " + (q + 1)
                                        + " 个答案不是 1/0/空");
                    }
                    rowAnswers.add(value);
                }
                answers.add(rowAnswers);
            }

            int currentPage = root.optInt(KEY_CURRENT_PAGE, 0);
            return new AnnotationData(content, questions, answers, currentPage);
        } catch (JSONException e) {
            throw new IllegalArgumentException("标注状态已损坏：" + describe(e), e);
        }
    }

    private static String describe(Exception e) {
        String message = e.getMessage();
        return message == null || message.isEmpty() ? e.getClass().getSimpleName() : message;
    }
}
