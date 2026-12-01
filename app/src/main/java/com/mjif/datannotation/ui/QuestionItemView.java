package com.mjif.datannotation.ui;

import android.content.Context;
import android.util.AttributeSet;
import android.view.LayoutInflater;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.mjif.datannotation.R;

/**
 * 单道小题的作答控件：小题序号 + 题干 +「是」「否」两个选项。
 *
 * <p>交互约定（SPEC §6.3）：
 * <ul>
 *   <li>点击未选中的选项 → 答案变为 1（是）/ 0（否），并回调 listener；</li>
 *   <li>再次点击已选中的选项 → 答案取消为 null（未答），并回调 listener；</li>
 *   <li>整题 {@code contentDescription} 始终为「小题N 答案:是 / 否 / 未答」（N 从 1 开始），
 *       便于自动化与无障碍测试；</li>
 *   <li>{@link #bind(int, String, Integer, OnAnswerChangedListener)} 可重复调用，
 *       每次都完整套用新状态（幂等，不复用旧状态）。</li>
 * </ul>
 *
 * <p>外观：白底描边卡片；选项未选中为浅灰底深灰字，选中为深灰底白字（中性色，不使用彩色）。
 * 所有选项高度 ≥ 48dp。
 */
public class QuestionItemView extends LinearLayout {

    /** 答案变化回调：newValue 为 1（是）/ 0（否）/ null（未答）。 */
    public interface OnAnswerChangedListener {
        void onAnswerChanged(int questionIndex, Integer newValue);
    }

    /** 答案值：「是」 */
    public static final Integer ANSWER_YES = 1;
    /** 答案值：「否」 */
    public static final Integer ANSWER_NO = 0;

    private final TextView tvIndex;
    private final TextView tvText;
    private final Button btnYes;
    private final Button btnNo;

    private int questionIndex = 0;
    private Integer currentValue = null;
    private OnAnswerChangedListener listener = null;

    public QuestionItemView(Context context) {
        this(context, null);
    }

    public QuestionItemView(Context context, AttributeSet attrs) {
        super(context, attrs);
        setOrientation(VERTICAL);
        LayoutInflater.from(context).inflate(R.layout.item_question, this, true);

        tvIndex = findViewById(R.id.tv_question_index);
        tvText = findViewById(R.id.tv_question_text);
        btnYes = findViewById(R.id.btn_answer_yes);
        btnNo = findViewById(R.id.btn_answer_no);

        btnYes.setOnClickListener(v -> handleAnswerClick(ANSWER_YES));
        btnNo.setOnClickListener(v -> handleAnswerClick(ANSWER_NO));

        updateAnswerVisuals();
        updateContentDescription();
    }

    /**
     * 绑定/刷新一道小题。可重复调用（翻页后复用或重建均可），每次都重置旧状态。
     *
     * @param questionIndex 小题下标（0 起始；界面显示与 contentDescription 用 index+1）
     * @param questionText  题干原文，可为 null（按空串显示）
     * @param value         当前答案：1 / 0 / null；其他值按 null（未答）处理
     * @param listener      答案变化回调，可为 null
     */
    public void bind(int questionIndex, String questionText, Integer value,
                     OnAnswerChangedListener listener) {
        this.questionIndex = questionIndex;
        this.listener = listener;

        tvIndex.setText(getContext().getString(R.string.main_question_label_format, questionIndex + 1));
        tvText.setText(questionText == null ? "" : questionText);

        // 幂等：所有视觉与描述都完全由 currentValue 推导，不会残留上一次绑定的状态。
        currentValue = normalize(value);
        updateAnswerVisuals();
        updateContentDescription();
    }

    /** 当前答案：1（是）/ 0（否）/ null（未答）。 */
    public Integer getValue() {
        return currentValue;
    }

    /** 当前小题下标（0 起始）。 */
    public int getQuestionIndex() {
        return questionIndex;
    }

    private static Integer normalize(Integer value) {
        if (ANSWER_YES.equals(value)) {
            return ANSWER_YES;
        }
        if (ANSWER_NO.equals(value)) {
            return ANSWER_NO;
        }
        return null;
    }

    private void handleAnswerClick(int clickedValue) {
        // 再次点击已选项 → 取消为未答；否则设为该选项。
        final Integer newValue;
        if (currentValue != null && currentValue == clickedValue) {
            newValue = null;
        } else {
            newValue = clickedValue;
        }
        applyAnswer(newValue);
        if (listener != null) {
            listener.onAnswerChanged(questionIndex, newValue);
        }
    }

    private void applyAnswer(Integer value) {
        currentValue = value;
        updateAnswerVisuals();
        updateContentDescription();
    }

    private void updateAnswerVisuals() {
        final boolean yesSelected = currentValue != null && currentValue == ANSWER_YES;
        final boolean noSelected = currentValue != null && currentValue == ANSWER_NO;
        applyOptionState(btnYes, yesSelected);
        applyOptionState(btnNo, noSelected);
    }

    private void applyOptionState(Button button, boolean selected) {
        final Context context = getContext();
        if (selected) {
            button.setBackgroundResource(R.drawable.main_option_selected_bg);
            button.setTextColor(context.getColor(R.color.colorSelectedText));
            button.setSelected(true);
        } else {
            button.setBackgroundResource(R.drawable.main_button_bg);
            button.setTextColor(context.getColor(R.color.colorTextPrimary));
            button.setSelected(false);
        }
    }

    private void updateContentDescription() {
        final String answerLabel;
        if (currentValue == null) {
            answerLabel = getContext().getString(R.string.main_answer_unanswered);
        } else if (currentValue == ANSWER_YES) {
            answerLabel = getContext().getString(R.string.main_answer_yes);
        } else {
            answerLabel = getContext().getString(R.string.main_answer_no);
        }
        setContentDescription(getContext().getString(
                R.string.main_content_desc_format, questionIndex + 1, answerLabel));
    }
}
