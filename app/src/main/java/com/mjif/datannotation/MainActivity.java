package com.mjif.datannotation;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.database.Cursor;
import android.view.Menu;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.mjif.datannotation.data.AnnotatedAnswersImporter;
import com.mjif.datannotation.data.ContentRow;
import com.mjif.datannotation.data.CsvParser;
import com.mjif.datannotation.data.ImportException;
import com.mjif.datannotation.data.Repository;
import com.mjif.datannotation.data.translate.DictionaryTranslator;
import com.mjif.datannotation.data.translate.TranslateDirection;
import com.mjif.datannotation.data.translate.TranslateDictionaryLoader;
import com.mjif.datannotation.data.translate.nmt.NmtTranslator;
import com.mjif.datannotation.data.translate.nmt.TranslationException;
import com.mjif.datannotation.ui.ImportActivity;
import com.mjif.datannotation.ui.QuestionGridActivity;
import com.mjif.datannotation.ui.QuestionItemView;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * 问卷主界面：每大题一页，三张阅读材料卡片 + 动态小题作答 + 上一题/下一题/题号跳转 + CSV 导出
 * + 本地神经网络翻译（v2.0，离线 opus-mt；失败自动回退 v1.1 词典直译）+ 导入已标注数据。
 * 逻辑由 Lead 实现；布局与 QuestionItemView 由 dev-ui-main 提供（ID 见 SPEC.md §6.3、v1.1/v2.0 增补契约）。
 */
public class MainActivity extends Activity {

    private static final int REQ_JUMP = 1001;
    private static final int REQ_EXPORT = 1002;
    private static final int REQ_IMPORT_ANSWERS = 1003;

    private static final int MENU_IMPORT_ANSWERS = 2001;

    private static final String EXPORT_MIME = "text/csv";
    private static final String EXPORT_FILE_NAME = "标注输出.csv";

    /** 与首次导入页一致的 CSV MIME 白名单，避免部分文件管理器把 CSV 识别成 octet-stream 而不可选。 */
    private static final String[] CSV_MIME_TYPES = {
            "text/csv",
            "text/comma-separated-values",
            "text/plain",
            "application/csv",
            "application/octet-stream"
    };

    private Repository repo;

    private TextView tvPageIndicator;
    private TextView tvAnsweredProgress;
    private TextView cardSeq;
    private TextView cardTitle;
    private TextView cardBody;
    private LinearLayout questionsContainer;
    private ScrollView scrollContent;
    private Button btnTranslate;
    private Button btnJump;
    private Button btnExport;
    private Button btnMore;
    private Button btnPrev;
    private Button btnNext;

    private int page;
    /** 等待 SAF 保存时缓存的导出文本。 */
    private String pendingCsv;

    /** v2.0：神经网络翻译引擎（懒创建，注意 NmtTranslator 内部缓存模型 session）。 */
    private volatile NmtTranslator nmtTranslator;
    /** v1.1 词典翻译器（NMT 失败时回退用）。 */
    private volatile DictionaryTranslator dictionaryTranslator;

    /** 翻译进度对话框及控件。 */
    private AlertDialog translateProgressDialog;
    private ProgressBar pbTranslateProgress;
    private TextView tvTranslateProgress;

    /** 翻译任务状态：防止重复触发 / 支持取消 / 防止迟到回调覆盖新状态。 */
    private volatile boolean translating;
    private volatile boolean translationCancelled;
    private int translationSeq;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        repo = Repository.get(this);
        if (!repo.hasAnnotationData()) {
            startActivity(new Intent(this, ImportActivity.class));
            finish();
            return;
        }

        setContentView(R.layout.activity_main);

        tvPageIndicator = findViewById(R.id.tv_page_indicator);
        tvAnsweredProgress = findViewById(R.id.tv_answered_progress); // 可选控件，允许为空
        cardSeq = findViewById(R.id.card_seq);
        cardTitle = findViewById(R.id.card_title);
        cardBody = findViewById(R.id.card_body);
        questionsContainer = findViewById(R.id.questions_container);
        scrollContent = findViewById(R.id.scroll_content);
        btnTranslate = findViewById(R.id.btn_translate);
        btnJump = findViewById(R.id.btn_jump);
        btnExport = findViewById(R.id.btn_export);
        btnMore = findViewById(R.id.btn_more);
        btnPrev = findViewById(R.id.btn_prev);
        btnNext = findViewById(R.id.btn_next);

        btnPrev.setOnClickListener(v -> goTo(page - 1));
        btnNext.setOnClickListener(v -> goTo(page + 1));
        btnJump.setOnClickListener(v -> openQuestionGrid());
        btnExport.setOnClickListener(v -> startExport());
        btnTranslate.setOnClickListener(v -> startTranslate());
        btnMore.setOnClickListener(v -> showMoreMenu());

        int saved = repo.currentPage();
        if (saved < 0 || saved >= repo.pageCount()) {
            saved = 0;
        }
        page = saved;
        renderPage();
    }

    @Override
    protected void onResume() {
        super.onResume();
        // 从其他界面返回时，若数据页发生变化（例如已无数据）则回到导入页。
        if (!repo.hasAnnotationData()) {
            startActivity(new Intent(this, ImportActivity.class));
            finish();
        }
    }

    @Override
    protected void onDestroy() {
        translationCancelled = true;
        dismissTranslateProgress();
        super.onDestroy();
    }

    private void renderPage() {
        int pageCount = repo.pageCount();
        page = Math.max(0, Math.min(page, pageCount - 1));
        repo.setCurrentPage(page);

        ContentRow row = repo.contentRow(page);
        cardSeq.setText(row.seq);
        cardTitle.setText(row.title);
        cardBody.setText(row.body);

        List<String> questions = repo.questions();
        questionsContainer.removeAllViews();
        for (int i = 0; i < questions.size(); i++) {
            final int questionIndex = i;
            QuestionItemView item = new QuestionItemView(this);
            item.bind(questionIndex, questions.get(i), repo.answer(page, questionIndex),
                    (idx, newValue) -> {
                        repo.setAnswer(page, idx, newValue);
                        updateAnsweredProgress();
                    });
            questionsContainer.addView(item);
        }

        tvPageIndicator.setText("第 " + (page + 1) + " / " + pageCount + " 题");
        btnPrev.setEnabled(page > 0);
        btnNext.setEnabled(page < pageCount - 1);
        updateAnsweredProgress();
        if (scrollContent != null) {
            scrollContent.post(() -> scrollContent.scrollTo(0, 0));
        }
    }

    private void updateAnsweredProgress() {
        if (tvAnsweredProgress == null) {
            return;
        }
        int total = repo.questionCount();
        int answered = 0;
        for (int i = 0; i < total; i++) {
            if (repo.answer(page, i) != null) {
                answered++;
            }
        }
        tvAnsweredProgress.setText("已答 " + answered + " / " + total);
    }

    private void goTo(int target) {
        int pageCount = repo.pageCount();
        if (target < 0 || target >= pageCount || target == page) {
            return;
        }
        page = target;
        renderPage();
    }

    private void openQuestionGrid() {
        int pageCount = repo.pageCount();
        int[] statuses = new int[pageCount];
        for (int i = 0; i < pageCount; i++) {
            statuses[i] = repo.pageStatus(i).ordinal();
        }
        Intent intent = new Intent(this, QuestionGridActivity.class);
        intent.putExtra(QuestionGridActivity.EXTRA_PAGE_COUNT, pageCount);
        intent.putExtra(QuestionGridActivity.EXTRA_STATUSES, statuses);
        intent.putExtra(QuestionGridActivity.EXTRA_CURRENT_PAGE, page);
        startActivityForResult(intent, REQ_JUMP);
    }

    // ==================== 本地神经网络翻译（v2.0；失败回退 v1.1 词典） ====================

    /** 把当前页三张卡片（序号/标题/正文）拼成待翻译文本；全空返回空串。 */
    private String collectPageText() {
        ContentRow row = repo.contentRow(page);
        StringBuilder sb = new StringBuilder();
        appendCardText(sb, row.seq);
        appendCardText(sb, row.title);
        appendCardText(sb, row.body);
        return sb.toString();
    }

    private static void appendCardText(StringBuilder sb, String text) {
        if (text == null || text.trim().isEmpty()) {
            return;
        }
        if (sb.length() > 0) {
            sb.append("\n\n");
        }
        sb.append(text);
    }

    private void startTranslate() {
        if (translating) {
            return;
        }
        final String text = collectPageText();
        if (text.trim().isEmpty()) {
            Toast.makeText(this, R.string.main_translate_empty, Toast.LENGTH_SHORT).show();
            return;
        }
        final int direction;
        try {
            direction = TranslateDirection.detectDirection(text);
        } catch (IllegalArgumentException e) {
            Toast.makeText(this, R.string.main_translate_empty, Toast.LENGTH_SHORT).show();
            return;
        }

        translating = true;
        translationCancelled = false;
        final int seq = ++translationSeq;
        btnTranslate.setEnabled(false);
        showTranslateProgress(direction, -1, 0);

        final Context appContext = getApplicationContext();
        new Thread(() -> {
            String result = null;
            boolean fallbackUsed = false;
            try {
                NmtTranslator local = nmtTranslator;
                if (local == null) {
                    local = new NmtTranslator(appContext);
                    nmtTranslator = local;
                }
                result = local.translate(text, direction, new NmtTranslator.ProgressListener() {
                    @Override
                    public void onProgress(final String stage, final int done, final int total) {
                        runOnUiThread(() -> {
                            if (seq != translationSeq || translationCancelled) {
                                return;
                            }
                            if ("loading".equals(stage)) {
                                tvTranslateProgress.setText(R.string.main_translate_model_loading);
                                if (pbTranslateProgress != null) {
                                    pbTranslateProgress.setIndeterminate(true);
                                }
                            } else {
                                if (pbTranslateProgress != null) {
                                    pbTranslateProgress.setIndeterminate(false);
                                    pbTranslateProgress.setMax(Math.max(1, total));
                                    pbTranslateProgress.setProgress(done);
                                }
                                tvTranslateProgress.setText(getString(
                                        R.string.main_translate_progress, done, total));
                            }
                        });
                    }

                    @Override
                    public boolean isCancelled() {
                        return translationCancelled || seq != translationSeq;
                    }
                });
            } catch (TranslationException e) {
                if (translationCancelled || seq != translationSeq || "已取消".equals(e.getMessage())) {
                    runOnUiThread(() -> onTranslationCancelled(seq));
                    return;
                }
                // NMT 失败 → 回退词典直译
                try {
                    DictionaryTranslator dict = dictionaryTranslator;
                    if (dict == null) {
                        dict = TranslateDictionaryLoader.load(appContext);
                        dictionaryTranslator = dict;
                    }
                    result = dict.translate(text);
                    fallbackUsed = true;
                } catch (Exception dictError) {
                    final String message = safeMessage(e) + "；词典回退也失败：" + safeMessage(dictError);
                    runOnUiThread(() -> onTranslationFailed(seq, message));
                    return;
                }
            } catch (Exception e) {
                if (translationCancelled || seq != translationSeq) {
                    runOnUiThread(() -> onTranslationCancelled(seq));
                    return;
                }
                final String message = safeMessage(e);
                runOnUiThread(() -> onTranslationFailed(seq, message));
                return;
            }

            if (translationCancelled || seq != translationSeq) {
                runOnUiThread(() -> onTranslationCancelled(seq));
                return;
            }
            final String finalResult = result;
            final boolean finalFallback = fallbackUsed;
            runOnUiThread(() -> onTranslationDone(seq, direction, finalResult, finalFallback));
        }, "translate-nmt").start();
    }

    private void onTranslationDone(int seq, int direction, String result, boolean fallbackUsed) {
        if (seq != translationSeq) {
            return;
        }
        translating = false;
        btnTranslate.setEnabled(true);
        dismissTranslateProgress();
        String directionLabel = TranslateDirection.directionLabel(direction);
        if (fallbackUsed) {
            Toast.makeText(this, R.string.main_translate_fallback_note, Toast.LENGTH_LONG).show();
            showTranslateDialog(getString(R.string.main_translate_dict_title, directionLabel),
                    getString(R.string.main_translate_fallback_note), result);
        } else {
            showTranslateDialog(getString(R.string.main_translate_nmt_title, directionLabel),
                    getString(R.string.main_translate_nmt_note), result);
        }
    }

    private void onTranslationCancelled(int seq) {
        if (seq != translationSeq) {
            return;
        }
        translating = false;
        translationCancelled = true;
        btnTranslate.setEnabled(true);
        dismissTranslateProgress();
        Toast.makeText(this, R.string.main_translate_cancelled, Toast.LENGTH_SHORT).show();
    }

    private void onTranslationFailed(int seq, String message) {
        if (seq != translationSeq) {
            return;
        }
        translating = false;
        btnTranslate.setEnabled(true);
        dismissTranslateProgress();
        showResultDialog("翻译失败", getString(R.string.main_translate_failed, message));
    }

    private void showTranslateProgress(int direction, int done, int total) {
        if (isFinishing() || isDestroyed()) {
            return;
        }
        View content = getLayoutInflater().inflate(R.layout.dialog_translate_progress, null);
        pbTranslateProgress = content.findViewById(R.id.pb_translate_progress);
        tvTranslateProgress = content.findViewById(R.id.tv_translate_progress);
        Button btnCancel = content.findViewById(R.id.btn_translate_cancel);
        if (tvTranslateProgress != null) {
            tvTranslateProgress.setText(R.string.main_translate_model_loading);
        }
        if (pbTranslateProgress != null) {
            pbTranslateProgress.setIndeterminate(true);
        }
        AlertDialog dialog = new AlertDialog.Builder(this)
                .setView(content)
                .setCancelable(false)
                .create();
        if (btnCancel != null) {
            btnCancel.setOnClickListener(v -> {
                translationCancelled = true;
                translationSeq++;
                translating = false;
                btnTranslate.setEnabled(true);
                dismissTranslateProgress();
                Toast.makeText(this, R.string.main_translate_cancelled, Toast.LENGTH_SHORT).show();
            });
        }
        translateProgressDialog = dialog;
        dialog.show();
    }

    private void dismissTranslateProgress() {
        AlertDialog dialog = translateProgressDialog;
        translateProgressDialog = null;
        pbTranslateProgress = null;
        tvTranslateProgress = null;
        if (dialog != null) {
            try {
                if (dialog.isShowing()) {
                    dialog.dismiss();
                }
            } catch (Exception ignored) {
                // 弹窗可能随 Activity 销毁，忽略
            }
        }
    }

    private void showTranslateDialog(String titleText, String noteText, String translated) {
        if (isFinishing() || isDestroyed()) {
            return;
        }
        View content = getLayoutInflater().inflate(R.layout.dialog_translate, null);
        TextView title = content.findViewById(R.id.tv_translate_title);
        TextView note = content.findViewById(R.id.tv_translate_note);
        TextView result = content.findViewById(R.id.tv_translate_result);
        title.setText(titleText);
        if (note != null) {
            note.setText(noteText);
        }
        result.setText(translated);

        new AlertDialog.Builder(this)
                .setView(content)
                .setNegativeButton(R.string.main_translate_close, null)
                .setNeutralButton(R.string.main_translate_copy, (dialog, which) -> copyTranslation(translated))
                .show();
    }

    private void copyTranslation(String translated) {
        ClipboardManager clipboard = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (clipboard == null) {
            return;
        }
        clipboard.setPrimaryClip(ClipData.newPlainText("translation", translated));
        Toast.makeText(this, R.string.main_translate_copied, Toast.LENGTH_SHORT).show();
    }

    // ==================== 导入已标注数据（v1.1） ====================

    private void showMoreMenu() {
        PopupMenu popup = new PopupMenu(this, btnMore);
        popup.getMenu().add(Menu.NONE, MENU_IMPORT_ANSWERS, Menu.NONE,
                getString(R.string.main_menu_import_answers));
        popup.setOnMenuItemClickListener(item -> {
            if (item.getItemId() == MENU_IMPORT_ANSWERS) {
                startImportAnnotatedData();
                return true;
            }
            return false;
        });
        popup.show();
    }

    private void startImportAnnotatedData() {
        int answered = countAnswered();
        if (answered <= 0) {
            openAnswerPicker();
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle("导入已标注数据")
                .setMessage("将用所选 CSV 覆盖当前全部答案（当前已答 " + answered + " 个），确定继续？")
                .setNegativeButton("取消", null)
                .setPositiveButton("继续", (dialog, which) -> openAnswerPicker())
                .show();
    }

    private int countAnswered() {
        int total = 0;
        for (int p = 0; p < repo.pageCount(); p++) {
            for (int q = 0; q < repo.questionCount(); q++) {
                if (repo.answer(p, q) != null) {
                    total++;
                }
            }
        }
        return total;
    }

    private void openAnswerPicker() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("*/*");
        intent.putExtra(Intent.EXTRA_MIME_TYPES, CSV_MIME_TYPES);
        try {
            startActivityForResult(intent, REQ_IMPORT_ANSWERS);
        } catch (Exception e) {
            showResultDialog("导入已标注数据失败", "无法打开系统文件选择界面：" + safeMessage(e));
        }
    }

    private void importAnnotatedData(final Uri uri) {
        final String fileName = displayName(uri);
        Toast.makeText(this, "正在导入已标注数据…", Toast.LENGTH_SHORT).show();
        new Thread(() -> {
            try {
                byte[] bytes;
                try (InputStream in = getContentResolver().openInputStream(uri)) {
                    if (in == null) {
                        throw new IOException("无法打开所选文件");
                    }
                    bytes = readAll(in);
                }
                if (bytes.length == 0) {
                    throw new ImportException("已标注数据为空");
                }
                String text = CsvParser.decode(bytes);
                List<List<String>> records = CsvParser.parseAll(text);
                List<ContentRow> content = new ArrayList<>(repo.pageCount());
                for (int i = 0; i < repo.pageCount(); i++) {
                    content.add(repo.contentRow(i));
                }
                final List<List<Integer>> answers =
                        AnnotatedAnswersImporter.parseAndValidate(records, content, repo.questionCount());
                repo.applyImportedAnswers(answers);

                final int rows = answers.size();
                final int unanswered = countUnanswered(answers);
                runOnUiThread(() -> {
                    renderPage();
                    showResultDialog("导入成功",
                            "已导入 " + rows + " 行答案，其中未答 " + unanswered + " 个。\n文件：" + fileName);
                });
            } catch (ImportException e) {
                runOnUiThread(() -> showResultDialog("导入已标注数据失败", safeMessage(e)));
            } catch (IOException e) {
                runOnUiThread(() -> showResultDialog("导入已标注数据失败", "读取文件失败：" + safeMessage(e)));
            } catch (Exception e) {
                runOnUiThread(() -> showResultDialog("导入已标注数据失败", safeMessage(e)));
            }
        }, "import-answers").start();
    }

    private static int countUnanswered(List<List<Integer>> answers) {
        int count = 0;
        for (List<Integer> row : answers) {
            for (Integer value : row) {
                if (value == null) {
                    count++;
                }
            }
        }
        return count;
    }

    // ==================== 导出 CSV ====================

    private void startExport() {
        final String csv;
        try {
            csv = repo.exportCsv();
        } catch (RuntimeException e) {
            showResultDialog("导出失败", "生成导出数据失败：" + safeMessage(e));
            return;
        }
        pendingCsv = csv;

        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType(EXPORT_MIME);
        intent.putExtra(Intent.EXTRA_TITLE, EXPORT_FILE_NAME);
        try {
            startActivityForResult(intent, REQ_EXPORT);
        } catch (Exception e) {
            pendingCsv = null;
            showResultDialog("导出失败", "无法打开系统文件保存界面：" + safeMessage(e));
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);

        if (requestCode == REQ_JUMP) {
            if (resultCode == RESULT_OK && data != null) {
                goTo(data.getIntExtra(QuestionGridActivity.EXTRA_RESULT_PAGE, page));
            }
            return;
        }

        if (requestCode == REQ_EXPORT) {
            String csv = pendingCsv;
            pendingCsv = null;
            if (resultCode != RESULT_OK || data == null || data.getData() == null) {
                return; // 用户取消导出：不误报任何状态
            }
            writeAndVerify(data.getData(), csv);
            return;
        }

        if (requestCode == REQ_IMPORT_ANSWERS) {
            if (resultCode != RESULT_OK || data == null || data.getData() == null) {
                return; // 用户取消导入：不做任何修改、不提示
            }
            importAnnotatedData(data.getData());
        }
    }

    /** 写入 SAF 目标并回读逐字节校验，只有校验通过才提示成功。 */
    private void writeAndVerify(Uri uri, String csv) {
        if (csv == null) {
            showResultDialog("导出失败", "内部错误：导出数据为空，请重试。");
            return;
        }
        byte[] expected = csv.getBytes(StandardCharsets.UTF_8);
        String displayName = displayName(uri);

        try (OutputStream out = getContentResolver().openOutputStream(uri, "wt")) {
            if (out == null) {
                throw new IOException("无法打开目标文件的输出流");
            }
            out.write(expected);
            out.flush();
        } catch (Exception e) {
            showResultDialog("导出失败",
                    "写入「" + displayName + "」失败：\n" + safeMessage(e) + "\n\n数据未确认写入，请重试或改选其他目录。");
            return;
        }

        try {
            byte[] actual;
            try (InputStream in = getContentResolver().openInputStream(uri)) {
                if (in == null) {
                    throw new IOException("无法重新读取目标文件用于校验");
                }
                actual = readAll(in);
            }
            if (!Arrays.equals(expected, actual)) {
                showResultDialog("导出失败",
                        "「" + displayName + "」回读校验不一致（应写入 " + expected.length
                                + " 字节，实际读到 " + actual.length + " 字节）。\n请重试或改选其他目录。");
                return;
            }
        } catch (Exception e) {
            showResultDialog("导出失败",
                    "「" + displayName + "」回读校验失败：\n" + safeMessage(e) + "\n请重试或改选其他目录。");
            return;
        }

        showResultDialog("导出成功",
                "已导出 " + repo.pageCount() + " 道大题（" + repo.questionCount()
                        + " 个小题）到：\n" + displayName + "\n\n文件已回读校验，逐字节一致。");
    }

    private String displayName(Uri uri) {
        try (Cursor cursor = getContentResolver().query(uri, null, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (index >= 0) {
                    String name = cursor.getString(index);
                    if (name != null && !name.isEmpty()) {
                        return name;
                    }
                }
            }
        } catch (Exception ignored) {
            // 查询失败时退回 URI 展示
        }
        return uri.getLastPathSegment() == null ? uri.toString() : uri.getLastPathSegment();
    }

    private static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        byte[] chunk = new byte[8192];
        int read;
        while ((read = in.read(chunk)) != -1) {
            buffer.write(chunk, 0, read);
        }
        return buffer.toByteArray();
    }

    private static String safeMessage(Throwable t) {
        String message = t.getMessage();
        if (message == null || message.trim().isEmpty()) {
            message = t.getClass().getSimpleName();
        }
        return message;
    }

    private void showResultDialog(String title, String message) {
        new AlertDialog.Builder(this)
                .setTitle(title)
                .setMessage(message)
                .setPositiveButton("确定", null)
                .show();
    }
}
