package com.mjif.datannotation.data.translate;

import android.content.Context;
import android.content.res.AssetManager;

import java.io.BufferedInputStream;
import java.io.BufferedReader;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.zip.GZIPInputStream;

/**
 * 离线翻译词典加载器（Android 依赖）。
 *
 * <p>从 APK assets 读取 {@code translate/zh_en.tsv.gz} 与 {@code translate/en_zh.tsv.gz}，
 * 构建两张 Map 并组装 {@link DictionaryTranslator}；进程内缓存，重复调用直接复用。
 * 必须在后台线程调用（SPEC v1.1-R16），主线程只更新 UI。</p>
 *
 * <p><b>资产格式双兼容（重要）</b>：aapt2 打包 APK 时会把以 {@code .gz} 结尾的 assets
 * 自动解压并去掉 {@code .gz} 后缀（实际 APK 内是 {@code translate/zh_en.tsv} 明文）。
 * 因此这里不能只按 {@code .gz} 打开：先尝试 {@code .tsv.gz} 并用 {@link GZIPInputStream}
 * 解压读取（磁盘 assets / 单测环境），若抛 {@link FileNotFoundException} 则回退到
 * {@code .tsv} 明文直接读取（打包后的 APK 环境）。错误消息会列出两种实际尝试过的资产名。</p>
 *
 * <p>文件缺失 / gzip 损坏 / TSV 格式错误 → 抛 {@link IOException}（中文原因，UI 可展示）。</p>
 */
public final class TranslateDictionaryLoader {

    /** assets 下的词典目录。 */
    public static final String ASSET_DIR = "translate";
    /** 简体 → 英文释义表（磁盘资产名；APK 内 aapt2 会解压为同名 .tsv）。 */
    public static final String ASSET_ZH_EN = ASSET_DIR + "/zh_en.tsv.gz";
    /** 英文小写 → 中文释义表（磁盘资产名；APK 内 aapt2 会解压为同名 .tsv）。 */
    public static final String ASSET_EN_ZH = ASSET_DIR + "/en_zh.tsv.gz";

    private static final String GZIP_SUFFIX = ".gz";
    private static final int ZH_EN_INITIAL_CAPACITY = 1 << 17; // 131072
    private static final int EN_ZH_INITIAL_CAPACITY = 1 << 16; // 65536
    private static final int BUFFER_SIZE = 16 * 1024;

    private static volatile DictionaryTranslator cached;

    private TranslateDictionaryLoader() {
    }

    /**
     * 加载（或复用缓存的）离线词典翻译器。
     *
     * @throws IOException 词典资产缺失/损坏，或 Context 不可用
     */
    public static DictionaryTranslator load(Context context) throws IOException {
        DictionaryTranslator result = cached;
        if (result != null) {
            return result;
        }
        synchronized (TranslateDictionaryLoader.class) {
            if (cached != null) {
                return cached;
            }
            if (context == null) {
                throw new IOException("本地词典加载失败：Context 为空");
            }
            Context appContext = context.getApplicationContext();
            if (appContext == null) {
                appContext = context;
            }
            AssetManager assets = appContext.getAssets();
            Map<String, String> zhEn = loadTable(assets, ASSET_ZH_EN, ZH_EN_INITIAL_CAPACITY);
            Map<String, String> enZh = loadTable(assets, ASSET_EN_ZH, EN_ZH_INITIAL_CAPACITY);
            cached = new DictionaryTranslator(zhEn, enZh);
            return cached;
        }
    }

    /** 清空进程内缓存（一般用于测试或极端内存场景，正常使用无需调用）。 */
    public static void clearCache() {
        synchronized (TranslateDictionaryLoader.class) {
            cached = null;
        }
    }

    /**
     * 打开词表资产：优先 {@code .tsv.gz}（磁盘原始形态，需 gunzip），
     * 不存在则回退 {@code .tsv}（aapt2 打包后 APK 内的解压形态，明文）。
     *
     * @param gzAssetName 磁盘资产名（以 .gz 结尾）
     */
    private static OpenedAsset openTable(AssetManager assets, String gzAssetName) throws IOException {
        String plainAssetName = gzAssetName.endsWith(GZIP_SUFFIX)
                ? gzAssetName.substring(0, gzAssetName.length() - GZIP_SUFFIX.length())
                : gzAssetName;
        try {
            InputStream input = assets.open(gzAssetName);
            return new OpenedAsset(input, gzAssetName, true);
        } catch (FileNotFoundException gzMissing) {
            // aapt2 打包时把 .gz 资产解压并去掉后缀，回退读取 APK 内的明文 .tsv
            try {
                InputStream input = assets.open(plainAssetName);
                return new OpenedAsset(input, plainAssetName, false);
            } catch (FileNotFoundException plainMissing) {
                plainMissing.addSuppressed(gzMissing);
                throw new IOException(
                        "词典资产不存在：已尝试 " + gzAssetName + " 与 " + plainAssetName, plainMissing);
            }
        }
    }

    /** 读取一个 TSV 资产（.tsv.gz 自动解压 / .tsv 直接读）→ Map（每行 "词条<TAB>释义"）。 */
    private static Map<String, String> loadTable(AssetManager assets, String assetName, int initialCapacity)
            throws IOException {
        OpenedAsset opened = openTable(assets, assetName);
        try (InputStream raw = opened.input;
             BufferedInputStream buffered = new BufferedInputStream(raw, BUFFER_SIZE);
             InputStream decompressed = opened.gzipCompressed
                     ? new GZIPInputStream(buffered, BUFFER_SIZE)
                     : buffered;
             BufferedReader reader = new BufferedReader(
                     new InputStreamReader(decompressed, StandardCharsets.UTF_8), BUFFER_SIZE)) {
            Map<String, String> table = new HashMap<>(initialCapacity);
            String line;
            int lineNumber = 0;
            while ((line = reader.readLine()) != null) {
                lineNumber++;
                if (line.isEmpty()) {
                    continue;
                }
                int tabIndex = line.indexOf('\t');
                if (tabIndex <= 0) {
                    throw new IOException(
                            "词典文件 " + opened.assetName + " 第 " + lineNumber + " 行格式错误（缺少 TAB 分隔）");
                }
                table.put(line.substring(0, tabIndex), line.substring(tabIndex + 1));
            }
            return table;
        } catch (IOException e) {
            throw new IOException(
                    "读取词典文件 " + opened.assetName + " 失败：" + describe(e), e);
        } catch (RuntimeException e) {
            throw new IOException(
                    "读取词典文件 " + opened.assetName + " 失败：" + describe(e), e);
        }
    }

    private static String describe(Exception e) {
        String message = e.getMessage();
        return message == null || message.isEmpty() ? e.getClass().getSimpleName() : message;
    }

    /** 已打开的资产：实际资产名 + 是否需要 gunzip。 */
    private static final class OpenedAsset {
        final InputStream input;
        final String assetName;
        final boolean gzipCompressed;

        OpenedAsset(InputStream input, String assetName, boolean gzipCompressed) {
            this.input = input;
            this.assetName = assetName;
            this.gzipCompressed = gzipCompressed;
        }
    }
}
