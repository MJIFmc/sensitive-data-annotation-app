package com.mjif.datannotation.data;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.List;

/**
 * JUnit fixtures shared by the data-layer tests.
 *
 * <p>Every fixture under {@code src/test/resources/testdata/} is generated from the
 * user-provided samples in {@code tools/testdata/} by the independent Python
 * reference implementation {@code tools/gen_expected.py} (see
 * {@code tools/gen_fixtures.py}).  Nothing here reimplements the app logic:
 * {@link #contentRowsExpected()}, {@link #questions()} and {@link #answersExpected()}
 * only read the Python-generated JSON so the Java parser can be checked against it.</p>
 *
 * <p>All {@code org.json} access is funnelled through this class and every call is
 * wrapped in {@code try/catch}.  Gradle's unit-test compile classpath resolves
 * {@code org.json.JSONException} from the platform {@code android.jar}, where it is
 * a <em>checked</em> exception, while the {@code org.json:json} runtime dependency
 * has it unchecked — wrapping here compiles and runs correctly in both worlds.</p>
 */
final class Fixtures {

    static final String CONTENT_CSV = "testdata/content_input_sample.csv";
    static final String RULE_CSV = "testdata/rule_input_sample.csv";
    static final String OUTPUT_MOCK_CSV = "testdata/content_output_sample.csv";
    static final String CONTENT_EXPECTED_JSON = "testdata/content_expected.json";
    static final String RULE_EXPECTED_JSON = "testdata/rule_expected.json";
    static final String EXPORT_ANSWERS_JSON = "testdata/export_answers.json";
    static final String EXPORT_EXPECTED_CSV = "testdata/export_expected.csv";
    static final String MANIFEST_JSON = "testdata/fixtures_manifest.json";

    private Fixtures() {
    }

    /** Reads a classpath fixture as raw bytes; fails the test run if it is missing. */
    static byte[] bytes(String name) {
        try (InputStream in = Fixtures.class.getClassLoader()
                .getResourceAsStream(name)) {
            if (in == null) {
                throw new IllegalStateException("测试资源缺失: " + name
                        + "（请运行 python3 tools/gen_fixtures.py 重新生成）");
            }
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) {
                out.write(buf, 0, n);
            }
            return out.toByteArray();
        } catch (IOException e) {
            throw new IllegalStateException("读取测试资源失败: " + name, e);
        }
    }

    /** Reads a classpath fixture as UTF-8 text (fixtures are all UTF-8/CSV/JSON). */
    static String text(String name) {
        return new String(bytes(name), StandardCharsets.UTF_8);
    }

    /** Parsed content table rows straight from the Python reference JSON. */
    static List<List<String>> contentRowsExpected() {
        JSONArray rows = arrayOf(text(CONTENT_EXPECTED_JSON));
        List<List<String>> out = new ArrayList<>(lengthOf(rows));
        for (int i = 0; i < lengthOf(rows); i++) {
            JSONArray rec = arrayAt(rows, i);
            List<String> fields = new ArrayList<>(lengthOf(rec));
            for (int j = 0; j < lengthOf(rec); j++) {
                fields.add(stringAt(rec, j));
            }
            out.add(fields);
        }
        return out;
    }

    /** First rule record straight from the Python reference JSON (4 fields). */
    static List<String> ruleFirstRecordExpected() {
        JSONArray rec = arrayOf(text(RULE_EXPECTED_JSON));
        List<String> out = new ArrayList<>(lengthOf(rec));
        for (int j = 0; j < lengthOf(rec); j++) {
            out.add(stringAt(rec, j));
        }
        return out;
    }

    /** Deterministic answers from the Python generator: 28 x 3 entries of 1/0/null. */
    static List<List<Integer>> answersExpected() {
        JSONObject doc = objectOf(text(EXPORT_ANSWERS_JSON));
        JSONArray rows = objectArray(doc, "rows");
        List<List<Integer>> out = new ArrayList<>(lengthOf(rows));
        for (int i = 0; i < lengthOf(rows); i++) {
            JSONArray rec = arrayAt(rows, i);
            List<Integer> row = new ArrayList<>(lengthOf(rec));
            for (int j = 0; j < lengthOf(rec); j++) {
                row.add(isNullAt(rec, j) ? null : Integer.valueOf(intAt(rec, j)));
            }
            out.add(row);
        }
        return out;
    }

    /** Content rows as typed {@link ContentRow} values (parsed by the Python oracle). */
    static List<ContentRow> contentRows() {
        List<List<String>> raw = contentRowsExpected();
        List<ContentRow> out = new ArrayList<>(raw.size());
        for (List<String> row : raw) {
            out.add(new ContentRow(row.get(0), row.get(1), row.get(2)));
        }
        return out;
    }

    /** Questions = rule first record minus its A-column placeholder. */
    static List<String> questions() {
        List<String> record = ruleFirstRecordExpected();
        return new ArrayList<>(record.subList(1, record.size()));
    }

    // ------------------------------------------------------------------
    // fixtures_manifest.json accessors（org.json 调用全部包在 try/catch 里）
    // ------------------------------------------------------------------

    static String manifestSourceSha(String fileName) {
        JSONObject samples = objectFrom(objectOf(text(MANIFEST_JSON)),
                "source_samples");
        return stringFrom(samples, fileName);
    }

    static String manifestContentExpectedSha() {
        return stringFrom(objectFrom(objectOf(text(MANIFEST_JSON)), "content_parsed"),
                "sha256_canonical_json");
    }

    static int manifestContentRecords() {
        return intFrom(objectFrom(objectOf(text(MANIFEST_JSON)), "content_parsed"),
                "records");
    }

    static int manifestRuleFirstRecordFields() {
        return intFrom(objectFrom(objectOf(text(MANIFEST_JSON)), "rule_parsed"),
                "first_record_fields");
    }

    static int manifestRuleQuestions() {
        return intFrom(objectFrom(objectOf(text(MANIFEST_JSON)), "rule_parsed"),
                "questions");
    }

    // ------------------------------------------------------------------
    // generic JSON helpers used by StateCodecTest / CsvParserTest
    // ------------------------------------------------------------------

    /** Top-level integer field of a JSON object string. */
    static int jsonInt(String json, String key) {
        return intFrom(objectOf(json), key);
    }

    /** Length of a top-level JSON array field. */
    static int jsonArrayLength(String json, String key) {
        return lengthOf(objectArray(objectOf(json), key));
    }

    /** True when {@code json[outerKey][row][col]} is JSON null. */
    static boolean jsonNestedArrayIsNull(String json, String outerKey,
                                        int row, int col) {
        JSONArray rows = objectArray(objectOf(json), outerKey);
        return isNullAt(arrayAt(rows, row), col);
    }

    /** Returns a copy of a JSON object string with an integer field replaced. */
    static String jsonWithInt(String json, String key, int value) {
        try {
            JSONObject obj = new JSONObject(json);
            obj.put(key, value);
            return obj.toString();
        } catch (Exception e) {
            throw new IllegalStateException("JSON 修改失败: " + key, e);
        }
    }

    static String sha256Hex(byte[] data) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] digest = md.digest(data);
            StringBuilder sb = new StringBuilder(digest.length * 2);
            for (byte b : digest) {
                sb.append(Character.forDigit((b >> 4) & 0xF, 16));
                sb.append(Character.forDigit(b & 0xF, 16));
            }
            return sb.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    // ------------------------------------------------------------------
    // wrapped org.json primitives (checked in android.jar, unchecked in json-java)
    // ------------------------------------------------------------------

    private static JSONObject objectOf(String json) {
        try {
            return new JSONObject(json);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 解析失败", e);
        }
    }

    private static JSONArray arrayOf(String json) {
        try {
            return new JSONArray(json);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 数组解析失败", e);
        }
    }

    private static JSONArray arrayAt(JSONArray array, int index) {
        try {
            return array.getJSONArray(index);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 数组下标 " + index + " 解析失败", e);
        }
    }

    private static String stringAt(JSONArray array, int index) {
        try {
            return array.getString(index);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 字符串下标 " + index + " 读取失败", e);
        }
    }

    private static int intAt(JSONArray array, int index) {
        try {
            return array.getInt(index);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 整数下标 " + index + " 读取失败", e);
        }
    }

    private static boolean isNullAt(JSONArray array, int index) {
        try {
            return array.isNull(index);
        } catch (Exception e) {
            throw new IllegalStateException("JSON null 判定失败", e);
        }
    }

    private static int lengthOf(JSONArray array) {
        try {
            return array.length();
        } catch (Exception e) {
            throw new IllegalStateException("JSON 数组长度读取失败", e);
        }
    }

    private static JSONObject objectFrom(JSONObject obj, String key) {
        try {
            return obj.getJSONObject(key);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 对象字段 " + key + " 读取失败", e);
        }
    }

    private static JSONArray objectArray(JSONObject obj, String key) {
        try {
            return obj.getJSONArray(key);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 数组字段 " + key + " 读取失败", e);
        }
    }

    private static String stringFrom(JSONObject obj, String key) {
        try {
            return obj.getString(key);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 字符串字段 " + key + " 读取失败", e);
        }
    }

    private static int intFrom(JSONObject obj, String key) {
        try {
            return obj.getInt(key);
        } catch (Exception e) {
            throw new IllegalStateException("JSON 整数字段 " + key + " 读取失败", e);
        }
    }
}
