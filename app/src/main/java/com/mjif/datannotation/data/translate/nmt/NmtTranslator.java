package com.mjif.datannotation.data.translate.nmt;

import android.content.Context;
import android.content.res.AssetFileDescriptor;
import android.content.res.AssetManager;

import ai.onnxruntime.OnnxTensor;
import ai.onnxruntime.OnnxValue;
import ai.onnxruntime.OrtEnvironment;
import ai.onnxruntime.OrtException;
import ai.onnxruntime.OrtSession;

import com.mjif.datannotation.data.translate.TranslateDirection;
import com.mjif.datannotation.data.translate.tokenizer.NmtVocab;
import com.mjif.datannotation.data.translate.tokenizer.TextSegmenter;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.FloatBuffer;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;

/**
 * 离线神经机器翻译（NMT）推理引擎：opus-mt int8 ONNX + onnxruntime-android，纯本地推理、零网络。
 *
 * <p><b>契约</b>见 SPEC.md 末尾「v2.0 增补契约」§R18（以及 {@code tools/nmt-fixtures/README.md}
 * 的参考实现约定）：</p>
 * <ul>
 *   <li>{@link #translate(String, int, ProgressListener)}：输入原文与方向（{@link TranslateDirection#DIR_ZH_EN}/
 *       {@link TranslateDirection#DIR_EN_ZH}），输出译文；失败/取消抛 {@link TranslationException}（中文可展示消息，
 *       取消的 message 固定 {@link #CANCELLED_MESSAGE}）。</li>
 *   <li>模型按方向**懒加载并缓存**：每个方向一个 encoder {@link OrtSession} + 一个 decoder（merged）{@link OrtSession}；
 *       assets 路径 {@code translate/nmt/{zh_en,en_zh}/{encoder.onnx,decoder.onnx,vocab.bin}}。</li>
 *   <li>句级翻译：{@link TextSegmenter#splitParagraphs(String)} → {@link TextSegmenter#splitSentences(String)}
 *       → 逐句贪心解码 → {@link TextSegmenter#joinSentences(List, boolean)}；段落之间用单个 {@code '\n'} 连接
 *       （与 Python 参考实现一致，保证 E2E 逐字一致）。</li>
 *   <li>进度：模型首次加载前回调 {@code onProgress("loading", 0, total)}；每完成一句回调
 *       {@code onProgress("translating", done, total)}；每个 token 步进与句间检查 {@link ProgressListener#isCancelled()}。</li>
 * </ul>
 *
 * <p><b>推理参数（必须与 Python 参考实现一致，否则 E2E 译文无法逐字一致）</b>：</p>
 * <ul>
 *   <li>encoder：{@code input_ids/attention_mask} int64[1,L]，其中 {@code input_ids} 是
 *       {@link NmtVocab#encode(String)} 的原样输出（**含末尾 eos(0)**，L 含 eos）；输出
 *       {@code last_hidden_state} float32[1,L,512]。</li>
 *   <li>decoder（{@code decoder_model_merged}）：{@code encoder_attention_mask} int64[1,L]、
 *       {@code input_ids} int64[1,1]、{@code encoder_hidden_states} float32[1,L,512]、
 *       24 个 {@code past_key_values.{0..5}.{decoder,encoder}.{key,value}}、{@code use_cache_branch} bool[1]。</li>
 *   <li>第 1 步：past 全为**零长 [1,8,0,64]**、{@code use_cache_branch=false}、{@code input_ids=[[decoderStart=65000]]}；
 *       输出 {@code present.*}（encoder KV 形状 [1,8,L,64]，decoder KV 形状 [1,8,1,64]）。</li>
 *   <li>第 2 步起：past decoder = 上一步的 {@code present.*.decoder.*}；**past encoder 固定为第 1 步输出的
 *       {@code present.*.encoder.*}（pinned，绝不使用后续步的 present.encoder，因为 cache 分支下它们是
 *       dummy 形状 (0,8,1,64)，反馈回去会触发 ORT Reshape 报错）**；{@code use_cache_branch=true}；
 *       {@code input_ids=[[上一步生成的 token]]}。</li>
 *   <li>贪心：取 {@code logits[0,last,:]} 的 argmax；**no-repeat-3-gram 屏蔽**（序列 = [decoderStart] + 已生成 tokens，
 *       n=3，若最后 2 个 token 与前面某相邻 2 token 相同则屏蔽其后继；置 -inf 后仍按“第一个最大值”取 argmax，
 *       与 np.argmax 等价）；遇到 eos(0) 停止；{@code maxNewTokens = min(256, max(16, srcTokens*3 + 8))}，
 *       srcTokens = {@link NmtVocab#encode(String)} 的长度（含 eos）。</li>
 * </ul>
 *
 * <p><b>线程与生命周期</b>：线程不安全（SPEC 约定调用方保证后台线程 + 串行），{@link #translate} 已加
 * {@code synchronized} 兜底；构造后可在多次翻译间复用（session 常驻进程内）。{@link OrtEnvironment} 是进程级
 * 单例，不主动关闭。</p>
 *
 * <p><b>内存策略</b>：encoder sess 约 53MB、decoder sess 约 60MB（int8，native），首次加载时从 assets 读入
 * byte[] 后立即交给 ORT（{@code createSession(byte[])}），byte[] 随后可被 GC；每句创建的张量在句末统一关闭；
 * 第 1 步的 {@link OrtSession.Result} 必须保持打开到句末（pinned encoder KV 是它的输出），其余步的 Result
 * 在下一步 {@code run()} 返回后立即关闭（其 decoder present 已作为输入用完），峰值约为 3 份单步输出。</p>
 *
 * <p><b>零长 past 的实现说明（重要）</b>：ORT Java 1.20.0 的**嵌套数组**创建路径会拒绝含 0 的维度
 * （{@code TensorInfo.extractShape} 抛 “Supplied array has a zero dimension…”，已实测）；零长张量必须用
 * {@code OnnxTensor.createTensor(env, FloatBuffer.allocate(0), new long[]{1,8,0,64})} 的「缓冲区 + 显式 shape」
 * 路径创建（ORT Java ≥1.16 支持零长张量，本工程 1.20.0 实测可用）。若个别平台仍拒绝，会退化为长度 1 的
 * 全零 past：第 1 步走 {@code use_cache_branch=false} 分支，该 If 分支完全不读取 past（已核对模型图结构），
 * 且实测零长与长度 1 的 step-1 logits **逐位相同**，故数值上完全等价（见方法注释）。</p>
 */
public final class NmtTranslator {

    /** {@link ProgressListener#onProgress} 的 stage：正在加载模型（首次约需数秒）。 */
    public static final String STAGE_LOADING = "loading";
    /** {@link ProgressListener#onProgress} 的 stage：正在逐句翻译。 */
    public static final String STAGE_TRANSLATING = "translating";
    /** 取消翻译时的固定异常 message（MainActivity 按此精确匹配后走取消分支，不弹失败框）。 */
    public static final String CANCELLED_MESSAGE = "已取消";

    /** assets 下的 NMT 模型根目录。 */
    private static final String ASSET_DIR = "translate/nmt";
    private static final String ASSET_VOCAB = "vocab.bin";
    private static final String ASSET_ENCODER = "encoder.onnx";
    private static final String ASSET_DECODER = "decoder.onnx";

    // ---- 模型结构常量（与 vocab.bin header / merged decoder 输入形状一致）----
    /** decoder 层数。 */
    private static final int NUM_LAYERS = 6;
    /** 注意力头数。 */
    private static final int NUM_HEADS = 8;
    /** 每头维度。 */
    private static final int HEAD_DIM = 64;
    /** 首步 past 的序列维长度：0（零长 KV）。 */
    private static final int FIRST_STEP_PAST_SEQ_LEN = 0;

    // ---- 解码参数（SPEC v2.0-R18，必须与 Python 参考一致）----
    /** 单句生成 token 上限。 */
    private static final int MAX_NEW_TOKENS = 256;
    /** 单句生成 token 下限。 */
    private static final int MIN_NEW_TOKENS = 16;
    /** maxNewTokens = srcTokens * MULTIPLIER + EXTRA（再夹到 [MIN, MAX]）。 */
    private static final int NEW_TOKENS_PER_SOURCE_TOKEN = 3;
    private static final int NEW_TOKENS_EXTRA = 8;
    /** 句内重复 3-gram 的 n。 */
    private static final int NO_REPEAT_NGRAM = 3;

    /** SessionOptions 的 intra-op 线程数上限（min(4, availableProcessors)）。 */
    private static final int MAX_INTRA_OP_THREADS = 4;

    // ---- ONNX 输入/输出名（SPEC v2.0-R18）----
    private static final String INPUT_INPUT_IDS = "input_ids";
    private static final String INPUT_ATTENTION_MASK = "attention_mask";
    private static final String ENCODER_OUTPUT_HIDDEN = "last_hidden_state";
    private static final String DECODER_INPUT_ENCODER_ATTENTION_MASK = "encoder_attention_mask";
    private static final String DECODER_INPUT_ENCODER_HIDDEN = "encoder_hidden_states";
    private static final String DECODER_INPUT_USE_CACHE_BRANCH = "use_cache_branch";
    private static final String DECODER_OUTPUT_LOGITS = "logits";

    /** {@code past_key_values.<layer>.decoder.key} 等名字；present 侧同理（静态初始化，见下）。 */
    private static final String[] PAST_DECODER_KEY = new String[NUM_LAYERS];
    private static final String[] PAST_DECODER_VALUE = new String[NUM_LAYERS];
    private static final String[] PAST_ENCODER_KEY = new String[NUM_LAYERS];
    private static final String[] PAST_ENCODER_VALUE = new String[NUM_LAYERS];
    private static final String[] PRESENT_DECODER_KEY = new String[NUM_LAYERS];
    private static final String[] PRESENT_DECODER_VALUE = new String[NUM_LAYERS];
    private static final String[] PRESENT_ENCODER_KEY = new String[NUM_LAYERS];
    private static final String[] PRESENT_ENCODER_VALUE = new String[NUM_LAYERS];

    static {
        for (int layer = 0; layer < NUM_LAYERS; layer++) {
            PAST_DECODER_KEY[layer] = String.format(Locale.ROOT, "past_key_values.%d.decoder.key", layer);
            PAST_DECODER_VALUE[layer] = String.format(Locale.ROOT, "past_key_values.%d.decoder.value", layer);
            PAST_ENCODER_KEY[layer] = String.format(Locale.ROOT, "past_key_values.%d.encoder.key", layer);
            PAST_ENCODER_VALUE[layer] = String.format(Locale.ROOT, "past_key_values.%d.encoder.value", layer);
            PRESENT_DECODER_KEY[layer] = String.format(Locale.ROOT, "present.%d.decoder.key", layer);
            PRESENT_DECODER_VALUE[layer] = String.format(Locale.ROOT, "present.%d.decoder.value", layer);
            PRESENT_ENCODER_KEY[layer] = String.format(Locale.ROOT, "present.%d.encoder.key", layer);
            PRESENT_ENCODER_VALUE[layer] = String.format(Locale.ROOT, "present.%d.encoder.value", layer);
        }
    }

    /**
     * 翻译进度回调（UI 侧实现；{@link #isCancelled()} 会在每个 token 步进与句间被调用）。
     *
     * <p>回调线程 = 调用 {@link #translate} 的线程（后台线程），实现方若更新 UI 需自行切主线程。
     * 回调里不要做耗时操作（每步都会调用 {@link #isCancelled()}）。</p>
     */
    public interface ProgressListener {

        /**
         * @param stage {@link #STAGE_LOADING}（模型加载开始）或 {@link #STAGE_TRANSLATING}（逐句进度）
         * @param done  已完成的句数（loading 阶段固定 0；translating 阶段 0..total）
         * @param total 总句数
         */
        void onProgress(String stage, int done, int total);

        /** @return true 表示用户已取消，引擎会在下一个检查点抛 {@link TranslationException}（message="已取消"）。 */
        boolean isCancelled();
    }

    /**
     * 进程级 ONNX Runtime 环境（单例，不在本类关闭）。
     *
     * <p>懒创建：构造器保持轻量（不加载 native 库），首次加载模型时经 {@link #environment()} 初始化，
     * 这样 native 库加载失败（LinkageError）也能被转换成中文 {@link TranslationException} 由 UI 回退词典，
     * 而不是在构造/后台线程里直接崩溃。</p>
     */
    private OrtEnvironment environment;
    /** APK assets（只保存 AssetManager，不持有 Context/Activity）。 */
    private final AssetManager assets;

    /** 中 → 英 的懒加载模型（volatile + synchronized 双保险，写入发生在 translate 的同步块内）。 */
    private volatile DirectionModel zhToEnModel;
    /** 英 → 中 的懒加载模型。 */
    private volatile DirectionModel enToZhModel;

    /**
     * @param context 任意 Context（内部只取 applicationContext 的 AssetManager，不持有 Activity）
     * @throws IllegalArgumentException context 为 null
     */
    public NmtTranslator(Context context) {
        if (context == null) {
            throw new IllegalArgumentException("Context 不能为空");
        }
        Context applicationContext = context.getApplicationContext();
        Context stableContext = applicationContext != null ? applicationContext : context;
        this.assets = stableContext.getAssets();
    }

    /** 懒创建（进程级单例）；native 库不可用时转成中文异常，保证 UI 能回退词典直译。 */
    private OrtEnvironment environment() throws TranslationException {
        OrtEnvironment env = environment;
        if (env == null) {
            try {
                env = OrtEnvironment.getEnvironment();
            } catch (LinkageError e) {
                throw new TranslationException("离线翻译模型加载失败：ONNX Runtime 原生库不可用（" + describe(e) + "）", e);
            }
            environment = env;
        }
        return env;
    }

    /**
     * 翻译整段文本。
     *
     * <p>流程：分段 → 懒加载/复用该方向模型 → 逐段逐句贪心解码 → 按方向 joinSentences，段落间 {@code '\n'} 连接。
     * 每个 token 步进与句间检查取消；模型加载阶段回调 {@code "loading"}，每完成一句回调 {@code "translating"}。</p>
     *
     * @param text     原文（不可为 null/纯空白）
     * @param direction {@link TranslateDirection#DIR_ZH_EN} 或 {@link TranslateDirection#DIR_EN_ZH}
     * @param listener 进度/取消回调，可为 null（表示不关心进度、不可取消）
     * @return 译文（不含首尾空白）
     * @throws TranslationException 文本为空、方向非法、模型加载失败、推理失败；用户取消时 message 为
     *                              {@link #CANCELLED_MESSAGE}
     */
    public synchronized String translate(String text, int direction, ProgressListener listener) throws TranslationException {
        if (text == null) {
            throw new TranslationException("没有可翻译的文本");
        }
        if (direction != TranslateDirection.DIR_ZH_EN && direction != TranslateDirection.DIR_EN_ZH) {
            throw new TranslationException("未知翻译方向：" + direction);
        }
        final boolean zhToEn = direction == TranslateDirection.DIR_ZH_EN;

        // 1) 先分段：total 句数用于进度回调（也用于 loading 阶段回调的 total）。
        final List<List<String>> paragraphSentences = new ArrayList<>();
        int totalSentences = 0;
        for (String paragraph : TextSegmenter.splitParagraphs(text)) {
            List<String> sentences = TextSegmenter.splitSentences(paragraph);
            if (sentences.isEmpty()) {
                continue;
            }
            paragraphSentences.add(sentences);
            totalSentences += sentences.size();
        }
        if (totalSentences == 0) {
            // 纯空白/纯换行等：与 v1.1 词典引擎的「没有可翻译的文本」保持一致。
            throw new TranslationException("没有可翻译的文本");
        }
        checkCancelled(listener);

        // 2) 懒加载模型（首次约数秒；按方向缓存 encoder/decoder 两个 session）。
        final DirectionModel model = obtainModel(direction, totalSentences, listener);
        // 模型就绪后先回调一次 done=0：模型已缓存时 UI 能立即从「正在加载…」切到「正在翻译（0/n 句）」。
        notifyProgress(listener, STAGE_TRANSLATING, 0, totalSentences);

        // 3) 逐段逐句翻译。段内用 joinSentences 连接，段落之间用单个 '\n'（与 Python 参考一致）。
        //    空译文段落跳过（参考实现同样丢弃空段，避免出现多余空行）。
        final StringBuilder translatedText = new StringBuilder(text.length() + 64);
        boolean firstTranslatedParagraph = true;
        int doneSentences = 0;
        for (List<String> sentences : paragraphSentences) {
            List<String> translatedSentences = new ArrayList<>(sentences.size());
            for (String sentence : sentences) {
                checkCancelled(listener);
                translatedSentences.add(translateSentence(model, sentence, listener));
                doneSentences++;
                notifyProgress(listener, STAGE_TRANSLATING, doneSentences, totalSentences);
            }
            String translatedParagraph = TextSegmenter.joinSentences(translatedSentences, zhToEn);
            if (translatedParagraph.isEmpty()) {
                continue;
            }
            if (!firstTranslatedParagraph) {
                translatedText.append('\n');
            }
            translatedText.append(translatedParagraph);
            firstTranslatedParagraph = false;
        }
        return translatedText.toString();
    }

    // ------------------------------------------------------------------ //
    // 模型加载与缓存
    // ------------------------------------------------------------------ //

    /**
     * 取该方向的模型：已缓存直接返回；否则回调 loading 阶段并加载，成功后缓存（即使加载刚结束就被取消，
     * 也先缓存再抛取消，避免下次重复加载约 110MB 模型）。
     */
    private DirectionModel obtainModel(int direction, int totalSentences, ProgressListener listener) throws TranslationException {
        final boolean zhToEn = direction == TranslateDirection.DIR_ZH_EN;
        DirectionModel cached = zhToEn ? zhToEnModel : enToZhModel;
        if (cached != null) {
            return cached;
        }
        checkCancelled(listener);
        notifyProgress(listener, STAGE_LOADING, 0, totalSentences);
        DirectionModel loaded = loadModel(direction);
        if (zhToEn) {
            zhToEnModel = loaded;
        } else {
            enToZhModel = loaded;
        }
        checkCancelled(listener);
        return loaded;
    }

    /**
     * 按方向加载 vocab.bin + encoder/decoder ONNX（assets byte[] → OrtSession）。
     * 任一步失败都关闭已创建资源并抛中文 {@link TranslationException}（前缀固定「离线翻译模型加载失败：」）。
     */
    private DirectionModel loadModel(int direction) throws TranslationException {
        final String base = modelAssetBase(direction);
        final NmtVocab vocab = loadVocab(base);

        OrtSession encoder = null;
        OrtSession decoder = null;
        try {
            final OrtEnvironment env = environment();
            // 每个 session 用独立 SessionOptions（同一 native options 对象只创建一次 session，避免平台差异）。
            // 用局部作用域让 53MB/60MB 的 byte[] 在 createSession 返回后尽快不可达（可被 GC）。
            {
                byte[] encoderBytes = readAssetBytes(base + ASSET_ENCODER);
                try (OrtSession.SessionOptions options = createSessionOptions()) {
                    encoder = env.createSession(encoderBytes, options);
                }
            }
            {
                byte[] decoderBytes = readAssetBytes(base + ASSET_DECODER);
                try (OrtSession.SessionOptions options = createSessionOptions()) {
                    decoder = env.createSession(decoderBytes, options);
                }
            }
            return new DirectionModel(vocab, encoder, decoder);
        } catch (IOException e) {
            closeSession(decoder);
            closeSession(encoder);
            throw new TranslationException("离线翻译模型加载失败：无法读取模型资产「" + base + "」：" + describe(e), e);
        } catch (OrtException e) {
            closeSession(decoder);
            closeSession(encoder);
            throw new TranslationException("离线翻译模型加载失败：ONNX Runtime 初始化失败：" + describe(e), e);
        } catch (RuntimeException e) {
            closeSession(decoder);
            closeSession(encoder);
            throw new TranslationException("离线翻译模型加载失败：" + describe(e), e);
        }
    }

    /** 从 assets 读取并解析 vocab.bin。 */
    private NmtVocab loadVocab(String base) throws TranslationException {
        final String path = base + ASSET_VOCAB;
        try (InputStream in = assets.open(path)) {
            return NmtVocab.load(in);
        } catch (IOException e) {
            throw new TranslationException("离线翻译模型加载失败：无法读取分词器资产「" + path + "」：" + describe(e), e);
        } catch (RuntimeException e) {
            throw new TranslationException("离线翻译模型加载失败：分词器资产「" + path + "」解析失败：" + describe(e), e);
        }
    }

    /** SessionOptions：ALL_OPT + intraOp=min(4, availableProcessors)。 */
    private static OrtSession.SessionOptions createSessionOptions() throws OrtException {
        OrtSession.SessionOptions options = new OrtSession.SessionOptions();
        boolean success = false;
        try {
            options.setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT);
            int processors = Runtime.getRuntime().availableProcessors();
            options.setIntraOpNumThreads(Math.max(1, Math.min(MAX_INTRA_OP_THREADS, processors)));
            success = true;
            return options;
        } finally {
            if (!success) {
                try {
                    options.close();
                } catch (RuntimeException ignored) {
                    // 构造失败路径：尽力释放，忽略二次异常。
                }
            }
        }
    }

    private static String modelAssetBase(int direction) {
        String directionDir = direction == TranslateDirection.DIR_ZH_EN ? "zh_en" : "en_zh";
        return ASSET_DIR + "/" + directionDir + "/";
    }

    /**
     * 读取 assets 文件为 byte[]。模型 asset 已配置 noCompress（未压缩），优先用
     * {@link AssetManager#openFd(String)} 拿声明长度一次性精确分配，避免 ByteArrayOutputStream 扩容复制带来的
     * 60MB→120MB 峰值；拿不到长度（个别打包方式压缩了资产）时退化为流式读取。
     */
    private byte[] readAssetBytes(String path) throws IOException {
        int declaredSize = -1;
        try (AssetFileDescriptor descriptor = assets.openFd(path)) {
            long length = descriptor.getLength();
            if (length > 0 && length <= Integer.MAX_VALUE) {
                declaredSize = (int) length;
            }
        } catch (IOException ignored) {
            // 压缩资产没有可用的文件描述符：走下面的流式回退。
        }
        if (declaredSize > 0) {
            byte[] data = new byte[declaredSize];
            try (InputStream in = assets.open(path)) {
                int offset = 0;
                while (offset < data.length) {
                    int read = in.read(data, offset, data.length - offset);
                    if (read < 0) {
                        throw new IOException("资产数据不完整：" + path + "（期望 " + declaredSize + " 字节，实际 " + offset + " 字节）");
                    }
                    offset += read;
                }
                if (in.read() != -1) {
                    throw new IOException("资产数据长度与声明长度不一致：" + path);
                }
            }
            return data;
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream(1 << 16);
        try (InputStream in = assets.open(path)) {
            byte[] buffer = new byte[1 << 20];
            int read;
            while ((read = in.read(buffer)) != -1) {
                output.write(buffer, 0, read);
            }
        }
        return output.toByteArray();
    }

    // ------------------------------------------------------------------ //
    // 单句翻译
    // ------------------------------------------------------------------ //

    /**
     * 翻译单个句单元。
     *
     * <ol>
     *   <li>{@link NmtVocab#encode(String)}（含末尾 eos）→ encoder 输入。</li>
     *   <li>encoder 运行得到 {@code last_hidden_state}（本方法内保持 encoder Result 打开，直至句末）。</li>
     *   <li>{@link #greedyDecode} 贪心解码出目标 token（不含 eos）。</li>
     *   <li>{@link NmtVocab#decode(int[])} 还原为字符串。</li>
     * </ol>
     */
    private String translateSentence(DirectionModel model, String sentence, ProgressListener listener) throws TranslationException {
        checkCancelled(listener);
        // 1) 分词：encode 末尾自带 eos(0)，与参考实现一致（含 eos 喂 encoder 才是正确翻译，去掉会退化）。
        final int[] sourceIds = model.vocab.encode(sentence);
        final int sourceLength = sourceIds.length;
        final long[][] inputIdsData = new long[1][sourceLength];
        final long[][] attentionMaskData = new long[1][sourceLength];
        for (int i = 0; i < sourceLength; i++) {
            inputIdsData[0][i] = sourceIds[i];
            attentionMaskData[0][i] = 1L;
        }

        OnnxTensor inputIds = null;
        OnnxTensor attentionMask = null;
        OrtSession.Result encoderResult = null;
        try {
            // 2) encoder：input_ids/attention_mask 均 int64[1,L]；attentionMask 复用为 decoder 的
            //    encoder_attention_mask，因此保持到句末。
            inputIds = OnnxTensor.createTensor(environment, inputIdsData);
            attentionMask = OnnxTensor.createTensor(environment, attentionMaskData);
            Map<String, OnnxTensor> encoderFeed = new HashMap<>(4);
            encoderFeed.put(INPUT_INPUT_IDS, inputIds);
            encoderFeed.put(INPUT_ATTENTION_MASK, attentionMask);
            encoderResult = model.encoder.run(encoderFeed);
            closeValue(inputIds);
            inputIds = null;

            final OnnxTensor encoderHiddenStates = expectTensor(encoderResult, ENCODER_OUTPUT_HIDDEN);

            // 3) 贪心解码（内部负责 decoder 每步资源）
            final int[] generatedIds = greedyDecode(model, encoderHiddenStates, attentionMask, sourceLength, listener);

            // 4) 还原文本（decode 跳过 eos/unk/pad、▁→空格、trim）
            return model.vocab.decode(generatedIds);
        } catch (OrtException e) {
            throw new TranslationException("离线翻译失败：" + describe(e), e);
        } catch (RuntimeException e) {
            throw new TranslationException("离线翻译失败：" + describe(e), e);
        } finally {
            closeValue(inputIds);
            closeValue(attentionMask);
            // encoder Result 持有 last_hidden_state，句末统一关闭。
            closeResult(encoderResult);
        }
    }

    /**
     * 贪心解码一句（decoder_model_merged）。
     *
     * <p>第 1 步用零长 past + {@code use_cache_branch=false}；后续每步 decoder past 用上一步 present、
     * encoder past 用第 1 步 present（pinned）。每步读 logits 最后一行做 no-repeat-3 屏蔽后 argmax，
     * 遇 eos 停止或达到 maxNewTokens。每步前检查取消。</p>
     *
     * <p>资源：第 1 步的 Result 保持到句末（pinned encoder KV 属于它）；第 k 步的 Result 在第 k+1 步
     * {@code run()} 返回后立即关闭；本方法创建的所有输入张量记录在 scratch 列表最后统一关闭。</p>
     *
     * @return 生成的 token id 数组（不含 decoderStart/eos；可能为空数组）
     */
    private int[] greedyDecode(DirectionModel model, OnnxTensor encoderHiddenStates, OnnxTensor encoderAttentionMask,
                               int sourceLength, ProgressListener listener) throws TranslationException {
        final NmtVocab vocab = model.vocab;
        // maxNewTokens = min(256, max(16, srcTokens*3 + 8))，srcTokens 含末尾 eos（与参考实现一致）。
        final int maxNewTokens = Math.min(MAX_NEW_TOKENS,
                Math.max(MIN_NEW_TOKENS, sourceLength * NEW_TOKENS_PER_SOURCE_TOKEN + NEW_TOKENS_EXTRA));

        // 解码序列 = [decoderStart] + 已生成 token；no-repeat-3 的屏蔽范围基于整个序列（与 HF 一致）。
        final int[] sequence = new int[maxNewTokens + 1];
        sequence[0] = vocab.decoderStartId;
        int sequenceLength = 1;
        int generatedCount = 0;

        final OnnxTensor[] pinnedEncoderKey = new OnnxTensor[NUM_LAYERS];
        final OnnxTensor[] pinnedEncoderValue = new OnnxTensor[NUM_LAYERS];
        OnnxTensor[] decoderPastKey = new OnnxTensor[NUM_LAYERS];
        OnnxTensor[] decoderPastValue = new OnnxTensor[NUM_LAYERS];

        OrtSession.Result stepOneResult = null;
        OrtSession.Result decoderOwner = null;

        // 本方法创建的输入张量（token/bool/past 等）：逐句统一关闭（数量最多 maxNewTokens+25，均极小）。
        final List<OnnxValue> scratch = new ArrayList<>(maxNewTokens + 32);
        final int[] bannedTokens = new int[maxNewTokens];

        try {
            // ---------- 第 1 步：零长 past + use_cache_branch=false ----------
            OnnxTensor firstStepInput = OnnxTensor.createTensor(environment, new long[][] {{vocab.decoderStartId}});
            scratch.add(firstStepInput);
            OnnxTensor firstStepBranch = OnnxTensor.createTensor(environment, new boolean[] {false});
            scratch.add(firstStepBranch);
            OnnxTensor[][] initialPast = createInitialPastTensors();
            for (OnnxTensor[] row : initialPast) {
                for (OnnxTensor tensor : row) {
                    if (tensor != null) {
                        scratch.add(tensor);
                    }
                }
            }
            Map<String, OnnxTensor> firstStepFeed = createDecoderFeed(encoderAttentionMask, firstStepInput, encoderHiddenStates,
                    firstStepBranch, initialPast[0], initialPast[1], initialPast[2], initialPast[3]);
            stepOneResult = model.decoder.run(firstStepFeed);
            decoderOwner = stepOneResult;

            // pinned encoder KV：只在第 1 步（false 分支）present 里有效，必须一直留到句末。
            collectPresent(stepOneResult, PRESENT_ENCODER_KEY, PRESENT_ENCODER_VALUE, pinnedEncoderKey, pinnedEncoderValue);
            // 第 1 步的 decoder KV 作为第 2 步的 past。
            collectPresent(stepOneResult, PRESENT_DECODER_KEY, PRESENT_DECODER_VALUE, decoderPastKey, decoderPastValue);

            int nextToken = pickNextToken(stepOneResult, vocab, sequence, sequenceLength, bannedTokens);
            OnnxTensor useCacheTrue = null;

            // ---------- 第 2 步起：decoder past=上一步 present，encoder past=pinned，use_cache_branch=true ----------
            while (nextToken != vocab.eosId) {
                sequence[sequenceLength] = nextToken;
                sequenceLength++;
                generatedCount++;
                if (generatedCount >= maxNewTokens) {
                    break;
                }
                // 每 token 步进检查取消（SPEC 要求），并让出机会给 UI 更新。
                checkCancelled(listener);
                if (useCacheTrue == null) {
                    useCacheTrue = OnnxTensor.createTensor(environment, new boolean[] {true});
                    scratch.add(useCacheTrue);
                }
                OnnxTensor stepInput = OnnxTensor.createTensor(environment, new long[][] {{nextToken}});
                scratch.add(stepInput);
                Map<String, OnnxTensor> stepFeed = createDecoderFeed(encoderAttentionMask, stepInput, encoderHiddenStates,
                        useCacheTrue, decoderPastKey, decoderPastValue, pinnedEncoderKey, pinnedEncoderValue);
                OrtSession.Result currentResult = model.decoder.run(stepFeed);

                // 上一步的 present 已作为本次输入使用完毕：若不是第 1 步（pinned KV 还在里面）就释放。
                if (decoderOwner != stepOneResult) {
                    closeResult(decoderOwner);
                }
                decoderOwner = currentResult;
                collectPresent(currentResult, PRESENT_DECODER_KEY, PRESENT_DECODER_VALUE, decoderPastKey, decoderPastValue);
                nextToken = pickNextToken(currentResult, vocab, sequence, sequenceLength, bannedTokens);
            }

            final int[] generatedIds = new int[generatedCount];
            System.arraycopy(sequence, 1, generatedIds, 0, generatedCount);
            return generatedIds;
        } catch (OrtException e) {
            throw new TranslationException("离线翻译失败：" + describe(e), e);
        } finally {
            // 先释放“上一步”的 Result（不含 pinned），再释放第 1 步 Result（含 pinned encoder KV）。
            if (decoderOwner != null && decoderOwner != stepOneResult) {
                closeResult(decoderOwner);
            }
            closeResult(stepOneResult);
            for (OnnxValue value : scratch) {
                closeValue(value);
            }
        }
    }

    /**
     * 组装 merged decoder 的完整输入（28 个）：encoder_attention_mask/input_ids/encoder_hidden_states/
     * use_cache_branch + 24 个 past KV。
     */
    private static Map<String, OnnxTensor> createDecoderFeed(OnnxTensor encoderAttentionMask, OnnxTensor inputIds,
                                                             OnnxTensor encoderHiddenStates, OnnxTensor useCacheBranch,
                                                             OnnxTensor[] pastDecoderKey, OnnxTensor[] pastDecoderValue,
                                                             OnnxTensor[] pastEncoderKey, OnnxTensor[] pastEncoderValue) {
        Map<String, OnnxTensor> feed = new HashMap<>(64);
        feed.put(DECODER_INPUT_ENCODER_ATTENTION_MASK, encoderAttentionMask);
        feed.put(INPUT_INPUT_IDS, inputIds);
        feed.put(DECODER_INPUT_ENCODER_HIDDEN, encoderHiddenStates);
        feed.put(DECODER_INPUT_USE_CACHE_BRANCH, useCacheBranch);
        for (int layer = 0; layer < NUM_LAYERS; layer++) {
            feed.put(PAST_DECODER_KEY[layer], pastDecoderKey[layer]);
            feed.put(PAST_DECODER_VALUE[layer], pastDecoderValue[layer]);
            feed.put(PAST_ENCODER_KEY[layer], pastEncoderKey[layer]);
            feed.put(PAST_ENCODER_VALUE[layer], pastEncoderValue[layer]);
        }
        return feed;
    }

    /**
     * 创建第 1 步的 24 个 past KV 张量：形状 [1, 8, 0, 64]（零长，SPEC 要求）。
     *
     * <p>零长张量用「FloatBuffer.allocate(0) + 显式 shape」路径创建（ORT Java 1.20 的嵌套数组路径不支持
     * 0 维度，会抛 “Supplied array has a zero dimension…”）。万一某平台仍创建失败，退化为 [1,8,1,64] 全零：
     * 第 1 步走 {@code use_cache_branch=false} 的 If 分支，该分支**完全不读取** past 输入（已核对
     * decoder.onnx 图结构：else 分支无任何 past 引用；并实测两种 shape 的 step-1 logits 逐位相同），
     * 因此数值上与零长等价，不影响译文。</p>
     *
     * @return [4][NUM_LAYERS]：index 0=decoder.key、1=decoder.value、2=encoder.key、3=encoder.value
     */
    private OnnxTensor[][] createInitialPastTensors() throws TranslationException {
        OnnxTensor[][] tensors = new OnnxTensor[4][NUM_LAYERS];
        if (createPastTensors(tensors, FIRST_STEP_PAST_SEQ_LEN)) {
            return tensors;
        }
        // 零长张量创建失败：清理半成品后用长度 1 的全零 past 兜底（数值等价，见方法注释）。
        for (OnnxTensor[] row : tensors) {
            for (OnnxTensor tensor : row) {
                closeValue(tensor);
            }
        }
        OnnxTensor[][] fallback = new OnnxTensor[4][NUM_LAYERS];
        if (createPastTensors(fallback, 1)) {
            return fallback;
        }
        for (OnnxTensor[] row : fallback) {
            for (OnnxTensor tensor : row) {
                closeValue(tensor);
            }
        }
        throw new TranslationException("离线翻译失败：无法创建解码器 KV 缓存张量");
    }

    /**
     * 按给定序列长度创建 4×6 个零值 past 张量。
     *
     * @return true 表示全部创建成功；false 表示创建失败（调用方清理后走兜底）
     */
    private boolean createPastTensors(OnnxTensor[][] tensors, int pastSequenceLength) {
        final long[] shape = {1L, NUM_HEADS, pastSequenceLength, HEAD_DIM};
        for (int kind = 0; kind < tensors.length; kind++) {
            for (int layer = 0; layer < NUM_LAYERS; layer++) {
                try {
                    if (pastSequenceLength == 0) {
                        // 零长：必须走 FloatBuffer + 显式 shape（嵌套数组路径会因 0 维度被 Java 侧拒绝）。
                        tensors[kind][layer] = OnnxTensor.createTensor(environment, FloatBuffer.allocate(0), shape);
                    } else {
                        tensors[kind][layer] = OnnxTensor.createTensor(environment,
                                new float[1][NUM_HEADS][pastSequenceLength][HEAD_DIM]);
                    }
                } catch (OrtException | RuntimeException e) {
                    return false;
                }
            }
        }
        return true;
    }

    /** 从 decoder Result 中按名字收集 6 层的 present key/value，作为下一步的 past 输入。 */
    private static void collectPresent(OrtSession.Result result, String[] presentKeyNames, String[] presentValueNames,
                                       OnnxTensor[] keyTarget, OnnxTensor[] valueTarget) throws TranslationException {
        for (int layer = 0; layer < NUM_LAYERS; layer++) {
            keyTarget[layer] = expectTensor(result, presentKeyNames[layer]);
            valueTarget[layer] = expectTensor(result, presentValueNames[layer]);
        }
    }

    /**
     * 取 logits 最后一个位置，做 no-repeat-3-gram 屏蔽（置为不参与比较）后 argmax。
     *
     * <p>no-repeat-3 精确定义（与 HF {@code NoRepeatNGramLogitsProcessor} / Python 参考一致）：
     * 序列 = [decoderStart] + 已生成 token；{@code len(sequence) < 3} 不屏蔽；否则令
     * {@code prefix = (sequence[len-2], sequence[len-1])}，对 {@code i ∈ [0, len-3]} 若
     * {@code sequence[i:i+2] == prefix}，把 {@code sequence[i+2]} 的 logits 置 -inf；
     * 再取最大值（升序扫描 + 严格 {@code >}，等价于 np.argmax 的第一个最大值）。
     * 若所有候选都被屏蔽（实践中不会发生），返回 0（eos）停止，与 np.argmax(全 -inf)=0 一致。</p>
     */
    private static int pickNextToken(OrtSession.Result result, NmtVocab vocab, int[] sequence, int sequenceLength,
                                     int[] bannedTokens) throws TranslationException {
        OnnxTensor logits = expectTensor(result, DECODER_OUTPUT_LOGITS);
        long[] shape = logits.getInfo().getShape();
        if (shape.length != 3 || shape[0] != 1 || shape[1] <= 0 || shape[2] <= 0 || shape[2] > Integer.MAX_VALUE) {
            throw new TranslationException("离线翻译失败：logits 形状异常（期望 [1,1,V]）");
        }
        final int vocabSize = (int) shape[2];
        final long numElements = logits.getInfo().getNumElements();
        final int offset = (int) (numElements - vocabSize); // 最后一个位置（decoder 每步只输入 1 个 token）
        if (offset < 0) {
            throw new TranslationException("离线翻译失败：logits 元素数量异常");
        }

        // 计算被屏蔽的后继 token（复制到复用数组，避免每步分配集合）。
        int bannedCount = 0;
        if (NO_REPEAT_NGRAM > 1 && sequenceLength >= NO_REPEAT_NGRAM) {
            final int prefixFirst = sequence[sequenceLength - 2];
            final int prefixSecond = sequence[sequenceLength - 1];
            for (int i = 0; i + NO_REPEAT_NGRAM - 1 < sequenceLength; i++) {
                if (sequence[i] == prefixFirst && sequence[i + 1] == prefixSecond) {
                    bannedTokens[bannedCount] = sequence[i + NO_REPEAT_NGRAM - 1];
                    bannedCount++;
                }
            }
        }

        // getFloatBuffer() 会复制到堆内 FloatBuffer：每步 65,001 floats ≈ 260KB，单步可控。
        final FloatBuffer buffer = logits.getFloatBuffer();
        final int limit = Math.min(vocabSize, buffer.capacity() - offset);
        int bestToken = 0;
        float bestScore = Float.NEGATIVE_INFINITY;
        for (int tokenId = 0; tokenId < limit; tokenId++) {
            boolean banned = false;
            for (int b = 0; b < bannedCount; b++) {
                if (bannedTokens[b] == tokenId) {
                    banned = true;
                    break;
                }
            }
            if (banned) {
                continue;
            }
            float score = buffer.get(offset + tokenId);
            if (score > bestScore) {
                bestScore = score;
                bestToken = tokenId;
            }
        }
        return bestToken;
    }

    /**
     * 从 Result 取输出并断言为 {@link OnnxTensor}。模型资产固定，正常情况下不会失败；
     * 失败时给出可展示的中文原因（便于定位资产损坏/模型版本不匹配）。
     */
    private static OnnxTensor expectTensor(OrtSession.Result result, String outputName) throws TranslationException {
        OnnxValue value = expectValue(result, outputName);
        if (!(value instanceof OnnxTensor)) {
            throw new TranslationException("离线翻译失败：模型输出「" + outputName + "」不是张量");
        }
        return (OnnxTensor) value;
    }

    private static OnnxValue expectValue(OrtSession.Result result, String outputName) throws TranslationException {
        Optional<OnnxValue> optional;
        try {
            optional = result.get(outputName);
        } catch (RuntimeException e) {
            throw new TranslationException("离线翻译失败：读取模型输出「" + outputName + "」失败：" + describe(e), e);
        }
        if (optional == null || !optional.isPresent()) {
            throw new TranslationException("离线翻译失败：模型缺少输出「" + outputName + "」");
        }
        return optional.get();
    }

    // ------------------------------------------------------------------ //
    // 进度/取消/资源/消息工具
    // ------------------------------------------------------------------ //

    private static void notifyProgress(ProgressListener listener, String stage, int done, int total) {
        if (listener != null) {
            listener.onProgress(stage, done, total);
        }
    }

    /** 检查用户是否已取消；是则抛 message 固定为 {@link #CANCELLED_MESSAGE} 的异常。 */
    private static void checkCancelled(ProgressListener listener) throws TranslationException {
        if (listener != null && listener.isCancelled()) {
            throw new TranslationException(CANCELLED_MESSAGE);
        }
    }

    /** 关闭 OnnxValue（幂等：已关闭则跳过，避免 ORT Java 打印重复关闭告警）。 */
    private static void closeValue(OnnxValue value) {
        if (value == null) {
            return;
        }
        try {
            if (!value.isClosed()) {
                value.close();
            }
        } catch (RuntimeException ignored) {
            // 清理路径：异常不影响主流程。
        }
    }

    private static void closeResult(OrtSession.Result result) {
        if (result == null) {
            return;
        }
        try {
            result.close();
        } catch (RuntimeException ignored) {
            // 清理路径：异常不影响主流程。
        }
    }

    private static void closeSession(OrtSession session) {
        if (session == null) {
            return;
        }
        try {
            session.close();
        } catch (OrtException | RuntimeException ignored) {
            // 清理路径：异常不影响主流程。
        }
    }

    /** 取异常的中文/可读原因（UI 展示用；无 message 时退化为类名）。 */
    private static String describe(Throwable error) {
        String message = error.getMessage();
        if (message == null || message.trim().isEmpty()) {
            return error.getClass().getSimpleName();
        }
        return message.trim();
    }

    /** 单个方向的推理资源：分词器 + encoder session + merged decoder session。 */
    private static final class DirectionModel {
        final NmtVocab vocab;
        final OrtSession encoder;
        final OrtSession decoder;

        DirectionModel(NmtVocab vocab, OrtSession encoder, OrtSession decoder) {
            this.vocab = vocab;
            this.encoder = encoder;
            this.decoder = decoder;
        }
    }
}
