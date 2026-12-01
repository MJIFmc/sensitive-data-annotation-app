package com.mjif.datannotation.data;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Objects;

/**
 * 标注数据值对象（纯 Java，不依赖 Android，可在 JVM 单测中直接构造/断言）。
 *
 * <p>不可变：构造时对传入列表做防御性拷贝并包装为不可变视图；修改答案请新建实例
 * （{@link Repository} 内部即如此实现自动保存）。</p>
 *
 * <p>不变式：{@code answers.size() == content.size()}，且每个答案行长度等于 {@code questions.size()}，
 * 答案元素只能是 null（未答）/ 0（否）/ 1（是）。{@code currentPage} 会被夹取到
 * {@code [0, content.size()-1]}（content 为空时固定为 0）。</p>
 */
public final class AnnotationData {

    private final List<ContentRow> content;
    private final List<String> questions;
    private final List<List<Integer>> answers;
    private final int currentPage;

    public AnnotationData(List<ContentRow> content,
                          List<String> questions,
                          List<List<Integer>> answers,
                          int currentPage) {
        if (content == null) {
            throw new IllegalArgumentException("内容列表不能为空");
        }
        if (questions == null) {
            throw new IllegalArgumentException("小题列表不能为空");
        }
        if (answers == null) {
            throw new IllegalArgumentException("答案列表不能为空");
        }
        if (answers.size() != content.size()) {
            throw new IllegalArgumentException(
                    "答案行数为 " + answers.size() + "，与内容行数 " + content.size() + " 不一致");
        }
        List<ContentRow> contentCopy = new ArrayList<>(content.size());
        for (ContentRow row : content) {
            if (row == null) {
                throw new IllegalArgumentException("内容行不能为空");
            }
            contentCopy.add(row);
        }
        List<String> questionCopy = new ArrayList<>(questions.size());
        for (String question : questions) {
            questionCopy.add(question == null ? "" : question);
        }
        List<List<Integer>> answerCopy = new ArrayList<>(answers.size());
        for (int rowIndex = 0; rowIndex < answers.size(); rowIndex++) {
            List<Integer> rowAnswers = answers.get(rowIndex);
            if (rowAnswers == null) {
                throw new IllegalArgumentException("第 " + (rowIndex + 1) + " 行答案为空");
            }
            if (rowAnswers.size() != questionCopy.size()) {
                throw new IllegalArgumentException(
                        "第 " + (rowIndex + 1) + " 行有 " + rowAnswers.size()
                                + " 个答案，应为 " + questionCopy.size() + " 个");
            }
            List<Integer> copiedRow = new ArrayList<>(rowAnswers.size());
            for (Integer value : rowAnswers) {
                if (value != null && value.intValue() != 0 && value.intValue() != 1) {
                    throw new IllegalArgumentException("答案只能为 1（是）、0（否）或空（未答）");
                }
                copiedRow.add(value);
            }
            answerCopy.add(Collections.unmodifiableList(copiedRow));
        }
        this.content = Collections.unmodifiableList(contentCopy);
        this.questions = Collections.unmodifiableList(questionCopy);
        this.answers = Collections.unmodifiableList(answerCopy);

        int page = currentPage;
        int pageCount = contentCopy.size();
        if (pageCount <= 0) {
            page = 0;
        } else if (page < 0) {
            page = 0;
        } else if (page >= pageCount) {
            page = pageCount - 1;
        }
        this.currentPage = page;
    }

    /** 内容行（不可变视图，顺序即题号顺序）。 */
    public List<ContentRow> content() {
        return content;
    }

    /** 全部小题文本（不可变视图，所有大题共用）。 */
    public List<String> questions() {
        return questions;
    }

    /** 全部答案（不可变视图；外层按内容行、内层按小题，元素 null/0/1）。 */
    public List<List<Integer>> answers() {
        return answers;
    }

    /** 当前页（0 起始）。 */
    public int currentPage() {
        return currentPage;
    }

    @Override
    public boolean equals(Object o) {
        if (this == o) {
            return true;
        }
        if (!(o instanceof AnnotationData)) {
            return false;
        }
        AnnotationData other = (AnnotationData) o;
        return currentPage == other.currentPage
                && content.equals(other.content)
                && questions.equals(other.questions)
                && answers.equals(other.answers);
    }

    @Override
    public int hashCode() {
        return Objects.hash(content, questions, answers, currentPage);
    }

    @Override
    public String toString() {
        return "AnnotationData{content=" + content.size()
                + ", questions=" + questions.size()
                + ", currentPage=" + currentPage + "}";
    }
}
