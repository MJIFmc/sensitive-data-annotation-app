package com.mjif.datannotation.data;

import android.content.Context;
import android.util.Log;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * 应用级数据仓库：负责两阶段导入、状态持久化（自动保存）、页面状态统计与导出文本生成。
 * 单例，懒加载持久化状态；公开方法均 synchronized（在主线程调用即可）。
 *
 * <p>持久化：{@code getFilesDir()/annotation_state.json}，UTF-8 JSON（{@link StateCodec}，含版本号）。
 * 写入采用「先写 .tmp → fsync → 原子 rename 覆盖」，避免进程被杀导致文件半截；
 * 读取失败 / JSON 损坏一律视为「无数据」，绝不崩溃。</p>
 */
public final class Repository {

    private static final String TAG = "Repository";
    private static final String STATE_FILE_NAME = "annotation_state.json";
    private static final String TMP_FILE_NAME = "annotation_state.json.tmp";

    private static volatile Repository instance;

    public static Repository get(Context context) {
        if (instance == null) {
            synchronized (Repository.class) {
                if (instance == null) {
                    instance = new Repository(context.getApplicationContext());
                }
            }
        }
        return instance;
    }

    private final File stateFile;
    private final File tmpFile;

    /** 已提交的标注数据；null 表示还没有可用数据。 */
    private AnnotationData data;
    /** 导入阶段暂存的内容行；null 表示尚未导入。 */
    private List<ContentRow> pendingContentRows;
    /** 导入阶段暂存的小题；null 表示尚未导入。 */
    private List<String> pendingRuleQuestions;

    private Repository(Context appContext) {
        File dir = appContext.getFilesDir();
        if (dir == null) {
            // 极端情况下（存储未就绪）退回私有目录，保证不 NPE。
            dir = appContext.getDir("files", Context.MODE_PRIVATE);
        }
        this.stateFile = new File(dir, STATE_FILE_NAME);
        this.tmpFile = new File(dir, TMP_FILE_NAME);
        this.data = loadFromDisk();
    }

    // ---------- 导入阶段（首次启动） ----------

    /** 解析并暂存内容输入表格；失败抛 ImportException（含中文原因）。 */
    public synchronized void importContent(InputStream in) throws ImportException {
        byte[] bytes = readImportStream(in);
        if (bytes.length == 0) {
            throw new ImportException("内容输入表格为空");
        }
        List<List<String>> records;
        try {
            String text = CsvParser.decode(bytes);
            records = CsvParser.parseAll(text);
        } catch (CsvFormatException e) {
            throw new ImportException("内容输入表格：" + e.getMessage());
        }
        if (records.isEmpty()) {
            throw new ImportException("内容输入表格为空");
        }
        List<ContentRow> content = new ArrayList<>(records.size());
        for (int i = 0; i < records.size(); i++) {
            List<String> record = records.get(i);
            if (record.size() != 3) {
                throw new ImportException(
                        "内容输入表格第 " + (i + 1) + " 行列数为 " + record.size() + "，应为 3 列");
            }
            content.add(new ContentRow(record.get(0), record.get(1), record.get(2)));
        }
        // 全部校验通过后才覆盖暂存：失败不影响另一份已成功导入的状态。
        this.pendingContentRows = Collections.unmodifiableList(content);
    }

    /** 解析并暂存规则输入表格；失败抛 ImportException（含中文原因）。不解析第二行及以后。 */
    public synchronized void importRule(InputStream in) throws ImportException {
        byte[] bytes = readImportStream(in);
        List<String> firstRecord;
        try {
            String text = CsvParser.decode(bytes);
            firstRecord = CsvParser.parseFirstRecord(text);
        } catch (CsvFormatException e) {
            throw new ImportException("规则输入表格：" + e.getMessage());
        }
        if (firstRecord.isEmpty()) {
            throw new ImportException("规则输入表格为空");
        }
        if (firstRecord.size() < 2) {
            throw new ImportException("规则输入表格首行至少需要 2 列（A 列占位 + 至少一个小题）");
        }
        List<String> questions = new ArrayList<>(firstRecord.size() - 1);
        for (int i = 1; i < firstRecord.size(); i++) {
            questions.add(firstRecord.get(i));
        }
        this.pendingRuleQuestions = Collections.unmodifiableList(questions);
    }

    public synchronized boolean hasPendingContent() {
        return pendingContentRows != null;
    }

    public synchronized boolean hasPendingRule() {
        return pendingRuleQuestions != null;
    }

    /** 已暂存的内容行数；未导入返回 0。 */
    public synchronized int pendingContentRows() {
        return pendingContentRows == null ? 0 : pendingContentRows.size();
    }

    /** 已暂存的小题数；未导入返回 0。 */
    public synchronized int pendingRuleQuestions() {
        return pendingRuleQuestions == null ? 0 : pendingRuleQuestions.size();
    }

    /** 已暂存的规则表列数（含 A 列）；未导入返回 0。 */
    public synchronized int pendingRuleColumns() {
        return pendingRuleQuestions == null ? 0 : pendingRuleQuestions.size() + 1;
    }

    /** 两份表格都导入后调用：提交为正式标注数据并持久化，清空暂存。 */
    public synchronized void startAnnotation() throws ImportException {
        if (pendingContentRows == null || pendingRuleQuestions == null) {
            throw new ImportException("请先导入两份表格");
        }
        List<ContentRow> content = pendingContentRows;
        List<String> questions = pendingRuleQuestions;
        List<List<Integer>> answers = new ArrayList<>(content.size());
        for (int i = 0; i < content.size(); i++) {
            List<Integer> row = new ArrayList<>(questions.size());
            for (int q = 0; q < questions.size(); q++) {
                row.add(null);
            }
            answers.add(row);
        }
        AnnotationData created = new AnnotationData(content, questions, answers, 0);
        try {
            saveToDisk(created);
        } catch (IOException e) {
            throw new ImportException("保存标注数据失败：" + describe(e));
        } catch (RuntimeException e) {
            throw new ImportException("保存标注数据失败：" + describe(e));
        }
        this.data = created;
        this.pendingContentRows = null;
        this.pendingRuleQuestions = null;
    }

    // ---------- 标注阶段 ----------

    /** 是否已有可用的标注数据（导入完成并持久化）。 */
    public synchronized boolean hasAnnotationData() {
        return data != null;
    }

    public synchronized int pageCount() {
        return data == null ? 0 : data.content().size();
    }

    public synchronized int questionCount() {
        return data == null ? 0 : data.questions().size();
    }

    public synchronized int currentPage() {
        return data == null ? 0 : data.currentPage();
    }

    /** 设置当前页（按范围夹取）并立即持久化。 */
    public synchronized void setCurrentPage(int page) {
        if (data == null) {
            return;
        }
        int pageCount = data.content().size();
        int target = page;
        if (pageCount <= 0) {
            target = 0;
        } else if (target < 0) {
            target = 0;
        } else if (target >= pageCount) {
            target = pageCount - 1;
        }
        commit(new AnnotationData(data.content(), data.questions(), data.answers(), target));
    }

    public synchronized ContentRow contentRow(int page) {
        requireData();
        checkPage(page);
        return data.content().get(page);
    }

    /** 全部小题文本（不可变视图）。 */
    public synchronized List<String> questions() {
        if (data == null) {
            return Collections.emptyList();
        }
        return data.questions();
    }

    /** 1=是，0=否，null=未答。 */
    public synchronized Integer answer(int page, int questionIndex) {
        requireData();
        checkPage(page);
        checkQuestion(questionIndex);
        return data.answers().get(page).get(questionIndex);
    }

    /** 设置答案并立即持久化；允许 null。 */
    public synchronized void setAnswer(int page, int questionIndex, Integer value) {
        requireData();
        checkPage(page);
        checkQuestion(questionIndex);
        if (value != null && value.intValue() != 0 && value.intValue() != 1) {
            throw new IllegalArgumentException("答案只能为 1（是）、0（否）或空（未答）");
        }
        List<List<Integer>> answers = copyAnswers(data.answers());
        answers.get(page).set(questionIndex, value);
        commit(new AnnotationData(data.content(), data.questions(), answers, data.currentPage()));
    }

    public synchronized PageStatus pageStatus(int page) {
        requireData();
        checkPage(page);
        List<Integer> row = data.answers().get(page);
        int answered = 0;
        for (Integer value : row) {
            if (value != null) {
                answered++;
            }
        }
        if (answered == 0) {
            return PageStatus.NONE;
        }
        if (answered == row.size()) {
            return PageStatus.COMPLETE;
        }
        return PageStatus.PARTIAL;
    }

    /** 生成导出 CSV 文本；无数据抛 IllegalStateException。 */
    public synchronized String exportCsv() {
        requireData();
        return CsvExporter.build(data.content(), data.questions(), data.answers());
    }

    /**
     * 导入已标注数据并替换当前全部答案（SPEC v1.1-R17）。
     *
     * <p>对 {@code answers} 再做尺寸/取值校验：行数 = 内容行数、每行长度 = 小题数、
     * 元素仅允许 1 / 0 / null。全部通过后原子替换并立即持久化；任一步失败抛
     * {@link ImportException} 且**不改动内存中的现有答案**。成功后 {@link #pageStatus(int)}、
     * {@link #exportCsv()} 立即反映新答案，当前页保持不变。</p>
     */
    public synchronized void applyImportedAnswers(List<List<Integer>> answers) throws ImportException {
        requireData();
        if (answers == null) {
            throw new ImportException("已标注数据为空");
        }
        List<List<Integer>> contentRows = data.answers();
        int expectedRows = contentRows.size();
        if (answers.size() != expectedRows) {
            throw new ImportException(
                    "已标注数据行数为 " + answers.size() + "，与当前内容表 " + expectedRows + " 行不一致");
        }
        int questionCount = data.questions().size();
        List<List<Integer>> copied = new ArrayList<>(answers.size());
        for (int rowIndex = 0; rowIndex < answers.size(); rowIndex++) {
            int rowNumber = rowIndex + 1;
            List<Integer> row = answers.get(rowIndex);
            if (row == null) {
                throw new ImportException("已标注数据第 " + rowNumber + " 行缺失");
            }
            if (row.size() != questionCount) {
                throw new ImportException(
                        "第 " + rowNumber + " 行列数为 " + (1 + row.size()) + "，应为 " + (1 + questionCount) + " 列");
            }
            List<Integer> copiedRow = new ArrayList<>(row.size());
            for (int questionIndex = 0; questionIndex < row.size(); questionIndex++) {
                Integer value = row.get(questionIndex);
                if (value != null && value.intValue() != 0 && value.intValue() != 1) {
                    throw new ImportException(
                            "第 " + rowNumber + " 行第 " + (questionIndex + 1)
                                    + " 个答案只能为 1、0 或空，实际为「" + value + "」");
                }
                copiedRow.add(value);
            }
            copied.add(copiedRow);
        }
        AnnotationData updated;
        try {
            updated = new AnnotationData(data.content(), data.questions(), copied, data.currentPage());
        } catch (RuntimeException e) {
            throw new ImportException("答案数据格式错误：" + describe(e));
        }
        try {
            saveToDisk(updated);
        } catch (IOException e) {
            throw new ImportException("保存标注数据失败：" + describe(e));
        }
        this.data = updated;
    }

    // ---------- 内部：校验 / 持久化 ----------

    private void requireData() {
        if (data == null) {
            throw new IllegalStateException("尚未导入标注数据");
        }
    }

    private void checkPage(int page) {
        int pageCount = data.content().size();
        if (page < 0 || page >= pageCount) {
            throw new IndexOutOfBoundsException(
                    "题号超出范围：" + page + "（共 " + pageCount + " 题）");
        }
    }

    private void checkQuestion(int questionIndex) {
        int questionCount = data.questions().size();
        if (questionIndex < 0 || questionIndex >= questionCount) {
            throw new IndexOutOfBoundsException(
                    "小题序号超出范围：" + questionIndex + "（共 " + questionCount + " 个小题）");
        }
    }

    private static List<List<Integer>> copyAnswers(List<List<Integer>> source) {
        List<List<Integer>> copy = new ArrayList<>(source.size());
        for (List<Integer> row : source) {
            copy.add(new ArrayList<>(row));
        }
        return copy;
    }

    /** 更新内存状态并尝试立即落盘；落盘失败只记日志（内存数据仍可用，下次变更会重试）。 */
    private void commit(AnnotationData updated) {
        this.data = updated;
        try {
            saveToDisk(updated);
        } catch (IOException e) {
            Log.e(TAG, "自动保存标注状态失败：" + describe(e), e);
        }
    }

    /** 原子写：写 .tmp → flush/sync → 原子 rename 覆盖正式文件。 */
    private void saveToDisk(AnnotationData value) throws IOException {
        byte[] bytes = StateCodec.encode(value).getBytes(StandardCharsets.UTF_8);
        File dir = stateFile.getParentFile();
        if (dir != null && !dir.exists() && !dir.mkdirs() && !dir.isDirectory()) {
            throw new IOException("无法创建数据目录：" + dir.getAbsolutePath());
        }
        FileOutputStream out = new FileOutputStream(tmpFile);
        try {
            out.write(bytes);
            out.flush();
            out.getFD().sync();
        } finally {
            out.close();
        }
        Path tmp = tmpFile.toPath();
        Path dest = stateFile.toPath();
        try {
            Files.move(tmp, dest, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (AtomicMoveNotSupportedException e) {
            Files.move(tmp, dest, StandardCopyOption.REPLACE_EXISTING);
        } catch (IOException e) {
            // 个别文件系统不支持 NIO 原子移动，退回 renameTo；仍失败才真正报错。
            if (tmpFile.renameTo(stateFile)) {
                return;
            }
            if (stateFile.exists() && !stateFile.delete()) {
                throw e;
            }
            if (!tmpFile.renameTo(stateFile)) {
                throw e;
            }
        }
    }

    /** 读取状态文件；文件不存在 / 读取失败 / JSON 损坏 → 返回 null（视为无数据）。 */
    private AnnotationData loadFromDisk() {
        if (!stateFile.isFile()) {
            return null;
        }
        try (InputStream in = new FileInputStream(stateFile)) {
            byte[] bytes = readAllBytes(in);
            if (bytes.length == 0) {
                return null;
            }
            AnnotationData decoded = StateCodec.decode(new String(bytes, StandardCharsets.UTF_8));
            if (decoded.content().isEmpty() || decoded.questions().isEmpty()) {
                return null;
            }
            return decoded;
        } catch (Exception e) {
            Log.w(TAG, "读取标注状态失败，按无数据处理：" + describe(e));
            return null;
        }
    }

    private static byte[] readImportStream(InputStream in) throws ImportException {
        if (in == null) {
            throw new ImportException("读取文件失败：输入流为空");
        }
        try (InputStream source = in) {
            return readAllBytes(source);
        } catch (IOException e) {
            throw new ImportException("读取文件失败：" + describe(e));
        }
    }

    private static byte[] readAllBytes(InputStream in) throws IOException {
        int initialSize = Math.max(1024, in.available());
        ByteArrayOutputStream buffer = new ByteArrayOutputStream(initialSize);
        byte[] chunk = new byte[8192];
        int read;
        while ((read = in.read(chunk)) != -1) {
            buffer.write(chunk, 0, read);
        }
        return buffer.toByteArray();
    }

    private static String describe(Exception e) {
        String message = e.getMessage();
        return message == null || message.isEmpty() ? e.getClass().getSimpleName() : message;
    }
}
