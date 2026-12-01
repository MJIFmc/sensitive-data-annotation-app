package com.mjif.datannotation.data;

/** 内容输入表格的一行（恰好三列：序号、标题、正文）。 */
public final class ContentRow {
    public final String seq;
    public final String title;
    public final String body;

    public ContentRow(String seq, String title, String body) {
        this.seq = seq == null ? "" : seq;
        this.title = title == null ? "" : title;
        this.body = body == null ? "" : body;
    }

    @Override
    public boolean equals(Object o) {
        if (this == o) {
            return true;
        }
        if (!(o instanceof ContentRow)) {
            return false;
        }
        ContentRow other = (ContentRow) o;
        return seq.equals(other.seq)
                && title.equals(other.title)
                && body.equals(other.body);
    }

    @Override
    public int hashCode() {
        int result = seq.hashCode();
        result = 31 * result + title.hashCode();
        result = 31 * result + body.hashCode();
        return result;
    }

    @Override
    public String toString() {
        return "ContentRow{seq=" + seq + ", title=" + title + ", bodyLength=" + body.length() + "}";
    }
}
