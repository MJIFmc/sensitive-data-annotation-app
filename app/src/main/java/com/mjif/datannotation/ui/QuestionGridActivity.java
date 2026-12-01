package com.mjif.datannotation.ui;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.widget.AdapterView;
import android.widget.GridView;
import android.widget.TextView;

import com.mjif.datannotation.R;
import com.mjif.datannotation.data.PageStatus;
import com.mjif.datannotation.data.Repository;

import java.util.Arrays;

/**
 * 题号选择界面（dev-ui-aux，SPEC §6.4）。
 *
 * <p>接收 {@link #EXTRA_PAGE_COUNT}、{@link #EXTRA_STATUSES}（int[]，元素为
 * {@link PageStatus#ordinal()}：0=已答完 1=答了未答完 2=未答）与 {@link #EXTRA_CURRENT_PAGE}，
 * 用 5 列可滚动网格展示所有题号与状态色；点击某格返回 {@link #EXTRA_RESULT_PAGE} 并结束，返回键为
 * RESULT_CANCELED。</p>
 */
public class QuestionGridActivity extends Activity {

    public static final String EXTRA_PAGE_COUNT = "page_count";
    public static final String EXTRA_STATUSES = "statuses";
    public static final String EXTRA_CURRENT_PAGE = "current_page";
    public static final String EXTRA_RESULT_PAGE = "result_page";

    /** 网格固定 5 列（SPEC §6.4）。 */
    private static final int COLUMN_COUNT = 5;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_question_list);

        Intent intent = getIntent();
        int pageCount = intent.getIntExtra(EXTRA_PAGE_COUNT, 0);
        int[] statuses = intent.getIntArrayExtra(EXTRA_STATUSES);
        int currentPage = intent.getIntExtra(EXTRA_CURRENT_PAGE, 0);

        if (statuses == null || statuses.length == 0 || pageCount <= 0) {
            // 兜底：调用方未提供完整信息时从 Repository 读取当前状态（正常流程不会走到）。
            int[] fallback = statusesFromRepository();
            if (fallback != null && fallback.length > 0) {
                statuses = fallback;
                pageCount = fallback.length;
            }
        }
        if (statuses == null) {
            statuses = new int[0];
        }
        if (pageCount > statuses.length) {
            int[] padded = new int[pageCount];
            Arrays.fill(padded, PageStatus.NONE.ordinal());
            System.arraycopy(statuses, 0, padded, 0, statuses.length);
            statuses = padded;
        }
        if (pageCount < statuses.length) {
            pageCount = statuses.length;
        }

        TextView emptyView = findViewById(R.id.tv_grid_empty);
        GridView grid = findViewById(R.id.grid_questions);

        if (pageCount <= 0) {
            grid.setVisibility(View.GONE);
            emptyView.setVisibility(View.VISIBLE);
            return;
        }

        grid.setVisibility(View.VISIBLE);
        emptyView.setVisibility(View.GONE);
        grid.setNumColumns(COLUMN_COUNT);
        grid.setAdapter(new QuestionGridAdapter(this, statuses, currentPage));
        grid.setOnItemClickListener(new AdapterView.OnItemClickListener() {
            @Override
            public void onItemClick(AdapterView<?> parent, View view, int position, long id) {
                Intent result = new Intent();
                result.putExtra(EXTRA_RESULT_PAGE, position);
                setResult(RESULT_OK, result);
                finish();
            }
        });

        // 页数可能很多：首次打开时把当前页滚动到可见位置。
        if (currentPage > 0 && currentPage < pageCount) {
            final int scrollTarget = currentPage;
            grid.post(new Runnable() {
                @Override
                public void run() {
                    grid.setSelection(scrollTarget);
                }
            });
        }
    }

    /** 从 Repository 组装状态数组；数据层异常时返回 null，由界面显示空状态而不是崩溃。 */
    private int[] statusesFromRepository() {
        try {
            Repository repository = Repository.get(this);
            int count = repository.pageCount();
            if (count <= 0) {
                return null;
            }
            int[] statuses = new int[count];
            for (int i = 0; i < count; i++) {
                PageStatus status = repository.pageStatus(i);
                statuses[i] = status == null ? PageStatus.NONE.ordinal() : status.ordinal();
            }
            return statuses;
        } catch (RuntimeException e) {
            return null;
        }
    }
}
