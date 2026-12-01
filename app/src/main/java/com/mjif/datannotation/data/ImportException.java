package com.mjif.datannotation.data;

/** 导入失败，message 为可直接展示给用户的中文错误说明。 */
public class ImportException extends Exception {
    public ImportException(String message) {
        super(message);
    }
}
