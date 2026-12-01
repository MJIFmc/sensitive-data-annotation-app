package com.mjif.datannotation.ui;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.view.View;
import android.widget.Button;
import android.widget.TextView;

import com.mjif.datannotation.MainActivity;
import com.mjif.datannotation.R;
import com.mjif.datannotation.data.ImportException;
import com.mjif.datannotation.data.Repository;

import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;

/**
 * 首次启动导入界面（dev-ui-aux，SPEC §6.2）。
 *
 * <p>通过系统文件选择器（SAF，ACTION_OPEN_DOCUMENT）分别导入「内容输入表格」与「规则输入表格」两份 CSV，
 * 两份都成功后「开始标注」才可用。整个流程不申请存储权限、不联网，错误在有界面的地方全部转成中文提示，
 * 任何一步失败都不允许崩溃。</p>
 */
public class ImportActivity extends Activity {

    /** SAF 选文件的请求码：内容表 / 规则表各一个。 */
    private static final int REQUEST_PICK_CONTENT = 1001;
    private static final int REQUEST_PICK_RULE = 1002;

    /** CSV 在各系统里注册的 MIME 类型并不统一，这里把所有常见类型都放行。 */
    private static final String[] CSV_MIME_TYPES = {
            "text/csv",
            "text/comma-separated-values",
            "text/plain",
            "application/csv",
            "application/octet-stream"
    };

    private Repository repository;

    private Button btnPickContent;
    private Button btnPickRule;
    private Button btnStart;
    private TextView tvContentStatus;
    private TextView tvRuleStatus;
    private TextView tvImportError;

    /** 最近一次成功导入的文件显示名；为 null 时状态文案退化为不带文件名。 */
    private String contentFileName;
    private String ruleFileName;

    /** 该槽位最近一次导入失败：按 SPEC 要求重置为「未导入」，并阻止开始标注。 */
    private boolean contentSlotFailed;
    private boolean ruleSlotFailed;

    /** 正在读取/解析文件：期间禁用所有导入按钮与开始按钮，避免重复点击。 */
    private boolean importing;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_import);

        repository = Repository.get(this);
        bindViews();
        bindClickListeners();
        refreshUi();

        // 正常流程不会带着已有数据进入本页；若用户误入则直接回到主界面（SPEC §6.2）。
        if (hasAnnotationData()) {
            openMainActivity();
        }
    }

    private void bindViews() {
        btnPickContent = findViewById(R.id.btn_pick_content);
        btnPickRule = findViewById(R.id.btn_pick_rule);
        btnStart = findViewById(R.id.btn_start);
        tvContentStatus = findViewById(R.id.tv_content_status);
        tvRuleStatus = findViewById(R.id.tv_rule_status);
        tvImportError = findViewById(R.id.tv_import_error);
    }

    private void bindClickListeners() {
        btnPickContent.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                openDocumentPicker(REQUEST_PICK_CONTENT);
            }
        });
        btnPickRule.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                openDocumentPicker(REQUEST_PICK_RULE);
            }
        });
        btnStart.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                onStartClicked();
            }
        });
    }

    // ==================== 选文件 ====================

    private void openDocumentPicker(int requestCode) {
        if (importing) {
            return;
        }
        hideError();
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("*/*");
        intent.putExtra(Intent.EXTRA_MIME_TYPES, CSV_MIME_TYPES);
        try {
            startActivityForResult(intent, requestCode);
        } catch (ActivityNotFoundException e) {
            showError(getString(R.string.aux_import_error_picker_missing));
        } catch (RuntimeException e) {
            showError(getString(R.string.aux_import_error_picker, describe(e)));
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);

        final boolean contentSlot;
        if (requestCode == REQUEST_PICK_CONTENT) {
            contentSlot = true;
        } else if (requestCode == REQUEST_PICK_RULE) {
            contentSlot = false;
        } else {
            return;
        }

        // 用户取消选择：保持原状，不做任何错误提示。
        if (resultCode != RESULT_OK || data == null || data.getData() == null) {
            return;
        }
        startImport(contentSlot, data.getData());
    }

    // ==================== 导入（IO + 解析放到工作线程，避免卡 UI） ====================

    private void startImport(final boolean contentSlot, final Uri uri) {
        if (importing) {
            return;
        }
        final String displayName = resolveDisplayName(uri);
        hideError();
        setBusyState(true, contentSlot, displayName);

        Thread worker = new Thread(new Runnable() {
            @Override
            public void run() {
                String failure = null;
                try (InputStream in = getContentResolver().openInputStream(uri)) {
                    if (in == null) {
                        throw new FileNotFoundException("无法打开所选文件");
                    }
                    if (contentSlot) {
                        repository.importContent(in);
                    } else {
                        repository.importRule(in);
                    }
                } catch (ImportException e) {
                    // ImportException 的 message 已经是可直接展示的中文原因。
                    failure = describe(e);
                } catch (IOException e) {
                    failure = getString(R.string.aux_import_error_read, describe(e));
                } catch (Exception e) {
                    failure = getString(R.string.aux_import_error_generic, describe(e));
                }
                final String result = failure;
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        applyImportResult(contentSlot, result == null, displayName, result);
                    }
                });
            }
        }, "csv-import");
        worker.setDaemon(true);
        worker.start();
    }

    private void applyImportResult(boolean contentSlot, boolean success, String displayName, String failure) {
        importing = false;
        if (isFinishing() || isDestroyed()) {
            return;
        }
        if (success) {
            if (contentSlot) {
                contentSlotFailed = false;
                contentFileName = displayName;
            } else {
                ruleSlotFailed = false;
                ruleFileName = displayName;
            }
        } else {
            // 失败：重置该槽位为未导入（另一份已成功状态不受影响）。
            if (contentSlot) {
                contentSlotFailed = true;
                contentFileName = null;
            } else {
                ruleSlotFailed = true;
                ruleFileName = null;
            }
        }
        refreshUi();
        if (!success) {
            showError(failure);
        }
    }

    // ==================== 开始标注 ====================

    private void onStartClicked() {
        if (importing) {
            return;
        }
        hideError();
        try {
            repository.startAnnotation();
        } catch (ImportException e) {
            showError(describe(e));
            refreshUi();
            return;
        } catch (RuntimeException e) {
            showError(getString(R.string.aux_import_error_start, describe(e)));
            refreshUi();
            return;
        }
        openMainActivity();
    }

    private void openMainActivity() {
        try {
            startActivity(new Intent(this, MainActivity.class));
        } catch (RuntimeException e) {
            showError(getString(R.string.aux_import_error_start, describe(e)));
            return;
        }
        finish();
    }

    private boolean hasAnnotationData() {
        try {
            return repository.hasAnnotationData();
        } catch (RuntimeException e) {
            return false;
        }
    }

    // ==================== 界面状态 ====================

    /** 根据 Repository 暂存状态刷新两个槽位、开始按钮与文案。 */
    private void refreshUi() {
        boolean contentOk;
        boolean ruleOk;
        int rows = 0;
        int questions = 0;
        int columns = 0;
        try {
            contentOk = !contentSlotFailed && repository.hasPendingContent();
            ruleOk = !ruleSlotFailed && repository.hasPendingRule();
            if (contentOk) {
                rows = repository.pendingContentRows();
            }
            if (ruleOk) {
                questions = repository.pendingRuleQuestions();
                columns = repository.pendingRuleColumns();
            }
        } catch (RuntimeException e) {
            // 数据层异常不应让导入页崩溃，按「未导入」展示。
            contentOk = false;
            ruleOk = false;
        }
        renderContentStatus(contentOk, rows);
        renderRuleStatus(ruleOk, questions, columns);

        btnPickContent.setEnabled(!importing);
        btnPickRule.setEnabled(!importing);
        boolean startEnabled = !importing && contentOk && ruleOk;
        btnStart.setEnabled(startEnabled);
        btnStart.setTextColor(getColor(startEnabled ? R.color.colorSelectedText : R.color.colorTextHint));
    }

    private void renderContentStatus(boolean imported, int rows) {
        if (imported) {
            tvContentStatus.setText(contentFileName == null
                    ? getString(R.string.aux_import_status_content_done_no_name, rows)
                    : getString(R.string.aux_import_status_content_done, contentFileName, rows));
            tvContentStatus.setTextColor(getColor(R.color.statusPartial));
        } else {
            tvContentStatus.setText(R.string.aux_import_status_not_imported);
            tvContentStatus.setTextColor(getColor(R.color.colorTextHint));
        }
    }

    private void renderRuleStatus(boolean imported, int questions, int columns) {
        if (imported) {
            tvRuleStatus.setText(ruleFileName == null
                    ? getString(R.string.aux_import_status_rule_done_no_name, questions, columns)
                    : getString(R.string.aux_import_status_rule_done, ruleFileName, questions, columns));
            tvRuleStatus.setTextColor(getColor(R.color.statusPartial));
        } else {
            tvRuleStatus.setText(R.string.aux_import_status_not_imported);
            tvRuleStatus.setTextColor(getColor(R.color.colorTextHint));
        }
    }

    /** 导入进行中：禁用按钮并在目标槽位显示「正在读取：文件名…」。 */
    private void setBusyState(boolean busy, boolean contentSlot, String displayName) {
        importing = busy;
        btnPickContent.setEnabled(!busy);
        btnPickRule.setEnabled(!busy);
        if (busy) {
            btnStart.setEnabled(false);
            TextView target = contentSlot ? tvContentStatus : tvRuleStatus;
            target.setText(getString(R.string.aux_import_status_importing, displayName));
            target.setTextColor(getColor(R.color.colorTextSecondary));
        }
    }

    private void showError(String message) {
        if (message == null || message.trim().isEmpty()) {
            message = getString(R.string.aux_import_error_unknown);
        }
        tvImportError.setText(message);
        tvImportError.setVisibility(View.VISIBLE);
    }

    private void hideError() {
        tvImportError.setText("");
        tvImportError.setVisibility(View.GONE);
    }

    // ==================== 小工具 ====================

    /** 从 SAF Uri 解析文件名（OpenableColumns.DISPLAY_NAME），失败时回退到路径末段。 */
    private String resolveDisplayName(Uri uri) {
        String name = null;
        Cursor cursor = null;
        try {
            cursor = getContentResolver().query(
                    uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null);
            if (cursor != null && cursor.moveToFirst()) {
                int index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (index >= 0) {
                    name = cursor.getString(index);
                }
            }
        } catch (RuntimeException e) {
            // 查询显示名失败不致命，下面回退到路径末段。
        } finally {
            if (cursor != null) {
                try {
                    cursor.close();
                } catch (RuntimeException ignored) {
                    // 忽略关闭异常
                }
            }
        }
        if (name == null || name.trim().isEmpty()) {
            name = uri.getLastPathSegment();
        }
        if (name == null || name.trim().isEmpty()) {
            name = getString(R.string.aux_import_unknown_file);
        }
        return name;
    }

    private static String describe(Throwable throwable) {
        String message = throwable.getMessage();
        if (message == null || message.trim().isEmpty()) {
            return throwable.getClass().getSimpleName();
        }
        return message;
    }
}
