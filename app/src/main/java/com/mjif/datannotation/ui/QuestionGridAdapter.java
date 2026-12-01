package com.mjif.datannotation.ui;

import android.content.Context;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.TextView;

import com.mjif.datannotation.R;
import com.mjif.datannotation.data.PageStatus;

/**
 * 题号选择网格适配器：每格显示 1 起始题号，按作答状态着色（浅底 + 同色描边文字），
 * 当前页使用加粗描边并显示「当前」小字标记。见 SPEC §6.4。
 */
public final class QuestionGridAdapter extends BaseAdapter {

    /** 下标即 PageStatus.ordinal()：0=COMPLETE 蓝、1=PARTIAL 绿、2=NONE 红。 */
    private static final int[] TEXT_COLOR_RES = {
            R.color.statusComplete,
            R.color.statusPartial,
            R.color.statusNone
    };
    private static final int[] BACKGROUND_RES = {
            R.drawable.aux_cell_complete,
            R.drawable.aux_cell_partial,
            R.drawable.aux_cell_none
    };
    private static final int[] CURRENT_BACKGROUND_RES = {
            R.drawable.aux_cell_complete_current,
            R.drawable.aux_cell_partial_current,
            R.drawable.aux_cell_none_current
    };
    private static final int[] LABEL_RES = {
            R.string.aux_grid_legend_complete,
            R.string.aux_grid_legend_partial,
            R.string.aux_grid_legend_none
    };

    private final Context context;
    private final LayoutInflater inflater;
    private final int[] statuses;
    private final int currentPage;

    /**
     * @param statuses   每题状态，元素为 {@link PageStatus#ordinal()}；长度即题目页数
     * @param currentPage 当前页下标（0 起始），越界或负数时不标记当前页
     */
    public QuestionGridAdapter(Context context, int[] statuses, int currentPage) {
        this.context = context;
        this.inflater = LayoutInflater.from(context);
        this.statuses = statuses;
        this.currentPage = currentPage;
    }

    @Override
    public int getCount() {
        return statuses.length;
    }

    @Override
    public Object getItem(int position) {
        return statuses[position];
    }

    @Override
    public long getItemId(int position) {
        return position;
    }

    @Override
    public View getView(int position, View convertView, ViewGroup parent) {
        View cell = convertView;
        if (cell == null) {
            cell = inflater.inflate(R.layout.item_question_cell, parent, false);
        }
        bindCell(cell, position);
        return cell;
    }

    private void bindCell(View cell, int position) {
        int status = normalizeStatus(statuses[position]);
        int number = position + 1;
        boolean current = position == currentPage;

        TextView numberView = cell.findViewById(R.id.tv_cell_number);
        TextView markerView = cell.findViewById(R.id.tv_cell_marker);
        int statusColor = context.getColor(TEXT_COLOR_RES[status]);

        numberView.setText(String.valueOf(number));
        numberView.setTextColor(statusColor);
        cell.setBackgroundResource(
                (current ? CURRENT_BACKGROUND_RES : BACKGROUND_RES)[status]);

        markerView.setVisibility(current ? View.VISIBLE : View.GONE);
        markerView.setTextColor(statusColor);

        String label = context.getString(LABEL_RES[status]);
        cell.setContentDescription(
                context.getString(R.string.aux_grid_cd, number, label));
    }

    /** 容错：非法状态值按「未答」处理，保证不会因调用方脏数据崩溃。 */
    private static int normalizeStatus(int status) {
        if (status < PageStatus.COMPLETE.ordinal() || status > PageStatus.NONE.ordinal()) {
            return PageStatus.NONE.ordinal();
        }
        return status;
    }
}
