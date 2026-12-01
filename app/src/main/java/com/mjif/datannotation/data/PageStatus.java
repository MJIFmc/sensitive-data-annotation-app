package com.mjif.datannotation.data;

/** 一道大题的作答状态。 */
public enum PageStatus {
    /** 所有小题均已作答。 */
    COMPLETE,
    /** 已作答部分小题，但未答完。 */
    PARTIAL,
    /** 完全未答。 */
    NONE
}
