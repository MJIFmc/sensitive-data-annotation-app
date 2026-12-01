package com.mjif.datannotation.data;

/** CSV 结构错误，message 为可直接展示给用户的中文错误说明。 */
public class CsvFormatException extends Exception {
    public CsvFormatException(String message) {
        super(message);
    }
}
