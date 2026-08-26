"use strict";
// @ts-nocheck
// Source-restored from koishi-plugin-monetary-bourse@3.0.2 npm tarball.
// Keep behavior-equivalent changes isolated in later commits.
Object.defineProperty(exports, "__esModule", { value: true });
exports.usage = exports.name = exports.inject = exports.Config = void 0;
exports.apply = apply;
var __defProp = Object.defineProperty;
var __name = (target, value) => __defProp(target, "name", { value, configurable: true });
var import_koishi2 = require("koishi");
// src/render.ts
var import_fs = require("fs");
var import_koishi = require("koishi");
var import_path = require("path");
var import_url = require("url");
var import_fs2 = require("fs");
var templatesDir = (0, import_path.resolve)(__dirname, "templates");
var assetsDir = (0, import_path.resolve)(__dirname, "..", "assets");
var assetsBaseUrl = (0, import_url.pathToFileURL)(assetsDir).toString().replace(/\/$/, "");
var iconMap = {
    stock: "icons/stock.svg",
    user: "icons/user.svg",
    empty: "icons/empty.svg",
    clock: "icons/clock.svg",
    trendUp: "icons/trend-up.svg",
    trendDown: "icons/trend-down.svg"
};
var iconDataUrls = {};
function getAssetUrl(relativePath) {
    return `${assetsBaseUrl}/${relativePath}`;
}
__name(getAssetUrl, "getAssetUrl");
for (const [key, relativePath] of Object.entries(iconMap)) {
    try {
        const absolutePath = (0, import_path.resolve)(assetsDir, relativePath);
        const buffer = (0, import_fs.readFileSync)(absolutePath);
        iconDataUrls[key] = `data:image/svg+xml;base64,${buffer.toString("base64")}`;
    }
    catch {
        iconDataUrls[key] = getAssetUrl(relativePath);
    }
}
function getFontFaceCss() {
    const fontRegularUrl = getAssetUrl("fonts/RobotoMono-Regular.ttf");
    const fontBoldUrl = getAssetUrl("fonts/RobotoMono-Bold.ttf");
    return `
    @font-face {
      font-family: 'Roboto Mono';
      src: url('${fontRegularUrl}') format('truetype');
      font-weight: 400;
      font-style: normal;
      font-display: swap;
    }

    @font-face {
      font-family: 'Roboto Mono';
      src: url('${fontBoldUrl}') format('truetype');
      font-weight: 700;
      font-style: normal;
      font-display: swap;
    }
  `;
}
__name(getFontFaceCss, "getFontFaceCss");
function injectFontFace(template) {
    return template.replace("{{FONT_FACE}}", getFontFaceCss());
}
__name(injectFontFace, "injectFontFace");
function getIconUrl(iconName) {
    return iconDataUrls[iconName] || "";
}
__name(getIconUrl, "getIconUrl");
function replaceTemplateTokens(template, replacements) {
    let result = template;
    for (const [key, value] of Object.entries(replacements)) {
        result = result.replace(new RegExp(key, "g"), () => value);
    }
    return result;
}
__name(replaceTemplateTokens, "replaceTemplateTokens");
function injectStaticAssets(template) {
    return replaceTemplateTokens(injectFontFace(template), {
        "{{ICON_STOCK}}": getIconUrl("stock"),
        "{{ICON_USER}}": getIconUrl("user"),
        "{{ICON_EMPTY}}": getIconUrl("empty"),
        "{{ICON_CLOCK}}": getIconUrl("clock"),
        "{{ICON_TREND_UP}}": getIconUrl("trendUp"),
        "{{ICON_TREND_DOWN}}": getIconUrl("trendDown")
    });
}
__name(injectStaticAssets, "injectStaticAssets");
async function renderHoldingImage(ctx, logger2, username, holding, pending, currency) {
    try {
        const templatePath = (0, import_path.resolve)(templatesDir, "holding-card.html");
        let template = await import_fs2.promises.readFile(templatePath, "utf-8");
        template = injectStaticAssets(template);
        const data = {
            username,
            holding,
            pending,
            currency,
            updateTime: ( /* @__PURE__ */new Date()).toLocaleString("zh-CN")
        };
        template = template.replace("{{DATA}}", JSON.stringify(data));
        const page = await ctx.puppeteer.page();
        try {
            await page.setContent(template);
            const element = await page.$(".card");
            if (!element)
                throw new Error("找不到 .card 元素");
            const imgBuf = await element.screenshot({ encoding: "binary" });
            return import_koishi.h.image(imgBuf, "image/png");
        }
        finally {
            await page.close();
        }
    }
    catch (err) {
        logger2.error("renderHoldingImage 失败:", err);
        return `[错误] 生成图片失败: ${err.message}`;
    }
}
__name(renderHoldingImage, "renderHoldingImage");
async function renderTradeResultImage(ctx, logger2, tradeType, stockName, amount, tradePrice, totalCost, currency, priceHistory, sellInfo, newHolding, tradeMeta) {
    try {
        const templatePath = (0, import_path.resolve)(templatesDir, "trade-result.html");
        let template = await import_fs2.promises.readFile(templatePath, "utf-8");
        template = injectStaticAssets(template);
        const tradeIndex = priceHistory.length - 1;
        const status = tradeMeta?.status ?? "settled";
        const pendingMinutes = tradeMeta?.pendingMinutes ?? 0;
        const pendingEndTime = tradeMeta?.pendingEndTime ?? null;
        const data = {
            tradeType,
            stockName,
            amount,
            tradePrice,
            totalCost,
            currency,
            tradeTime: ( /* @__PURE__ */new Date()).toLocaleString("zh-CN"),
            prices: priceHistory.map((d) => d.price),
            timestamps: priceHistory.map((d) => d.timestamp),
            tradeIndex,
            avgBuyPrice: sellInfo?.avgBuyPrice ?? null,
            buyCost: sellInfo?.buyCost ?? null,
            profit: sellInfo?.profit ?? null,
            profitPercent: sellInfo?.profitPercent ?? null,
            fee: sellInfo?.fee ?? null,
            feePercent: sellInfo?.feePercent ?? null,
            newHolding: newHolding ?? amount,
            status,
            pendingMinutes,
            pendingEndTime
        };
        template = template.replace("{{DATA}}", JSON.stringify(data));
        const page = await ctx.puppeteer.page();
        try {
            await page.setContent(template);
            const element = await page.$(".card");
            if (!element)
                throw new Error("找不到 .card 元素");
            const imgBuf = await element.screenshot({ encoding: "binary" });
            return import_koishi.h.image(imgBuf, "image/png");
        }
        finally {
            await page.close();
        }
    }
    catch (err) {
        logger2.error("renderTradeResultImage 失败:", err);
        return `[错误] 生成交易确认单失败: ${err.message}`;
    }
}
__name(renderTradeResultImage, "renderTradeResultImage");
async function renderStockImage(ctx, logger2, data, name2, viewLabel, current, high, low, chartType = "line", klineOptions) {
    if (data.length < 2) {
        logger2.warn(`renderStockImage: 数据点不足(${data.length})，无法绘制图表`);
        return "数据不足，无法绘制走势图。";
    }
    try {
        const startPrice = data[0].price;
        const change = current - startPrice;
        const changePercent = change / startPrice * 100;
        const isUp = change >= 0;
        const klineData = chartType === "kline" ? buildKLineData(data, {
            bucketMs: klineOptions?.bucketMs ?? 2 * 3600 * 1e3,
            candleCount: klineOptions?.candleCount,
            endTimestamp: klineOptions?.endTimestamp,
            includeEmpty: klineOptions?.includeEmpty
        }) : [];
        const templatePath = (0, import_path.resolve)(templatesDir, "stock-chart.html");
        let html = await import_fs2.promises.readFile(templatePath, "utf-8");
        html = injectStaticAssets(html);
        const colorScheme = {
            mainColor: isUp ? "#f23645" : "#089981",
            gradientStart: isUp ? "rgba(242, 54, 69, 0.25)" : "rgba(8, 153, 129, 0.25)",
            gradientEnd: "rgba(255, 255, 255, 0)",
            glowColor: isUp ? "rgba(242, 54, 69, 0.4)" : "rgba(8, 153, 129, 0.4)",
            iconGradientStart: isUp ? "#f23645" : "#089981",
            iconGradientEnd: isUp ? "#ff7e87" : "#40c2aa",
            iconShadow: isUp ? "rgba(242, 54, 69, 0.3)" : "rgba(8, 153, 129, 0.3)",
            changeBadgeBg: isUp ? "rgba(242, 54, 69, 0.12)" : "rgba(8, 153, 129, 0.12)"
        };
        const replacements = {
            "{{MAIN_COLOR}}": colorScheme.mainColor,
            "{{GRADIENT_START}}": colorScheme.gradientStart,
            "{{GRADIENT_END}}": colorScheme.gradientEnd,
            "{{GLOW_COLOR}}": colorScheme.glowColor,
            "{{ICON_GRADIENT_START}}": colorScheme.iconGradientStart,
            "{{ICON_GRADIENT_END}}": colorScheme.iconGradientEnd,
            "{{ICON_SHADOW}}": colorScheme.iconShadow,
            "{{CHANGE_BADGE_BG}}": colorScheme.changeBadgeBg,
            "{{STOCK_NAME}}": name2,
            "{{VIEW_LABEL}}": viewLabel,
            "{{CURRENT_TIME}}": ( /* @__PURE__ */new Date()).toLocaleTimeString("zh-CN", {
                hour: "2-digit",
                minute: "2-digit"
            }),
            "{{CURRENT_PRICE}}": current.toFixed(2),
            "{{CHANGE_VALUE}}": `${change >= 0 ? "+" : ""}${change.toFixed(2)}`,
            "{{CHANGE_ICON}}": change >= 0 ? getIconUrl("trendUp") : getIconUrl("trendDown"),
            "{{CHANGE_PERCENT}}": Math.abs(changePercent).toFixed(2),
            "{{CHART_TYPE}}": chartType,
            "{{HIGH_PRICE}}": high.toFixed(2),
            "{{LOW_PRICE}}": low.toFixed(2),
            "{{AMPLITUDE}}": ((high - low) / startPrice * 100).toFixed(2),
            "{{START_PRICE}}": startPrice.toFixed(2),
            "{{UPDATE_TIME}}": ( /* @__PURE__ */new Date()).toLocaleString("zh-CN"),
            "{{PRICES}}": JSON.stringify(data.map((d) => d.price)),
            "{{VOLUMES}}": JSON.stringify(data.map((d) => Number(d.volume || 0))),
            "{{TIMES}}": JSON.stringify(data.map((d) => d.time)),
            "{{TIMESTAMPS}}": JSON.stringify(data.map((d) => d.timestamp)),
            "{{KLINE_DATA}}": JSON.stringify(klineData),
            "{{G2_SCRIPT}}": ""
        };
        html = replaceTemplateTokens(html, replacements);
        const page = await ctx.puppeteer.page();
        try {
            await page.setContent(html);
            await page.waitForFunction(() => {
                const element2 = document.querySelector(".chart-ready");
                return Boolean(element2);
            }, { timeout: 1e4 });
            const element = await page.$(".card");
            if (!element)
                throw new Error("找不到 .card 元素");
            const imgBuf = await element.screenshot({ encoding: "binary" });
            return import_koishi.h.image(imgBuf, "image/png");
        }
        finally {
            await page.close();
        }
    }
    catch (err) {
        logger2.error("renderStockImage 失败:", err);
        return `[错误] 生成行情图失败: ${err.message}`;
    }
}
__name(renderStockImage, "renderStockImage");
function buildKLineData(data, options) {
    if (data.length === 0)
        return [];
    const bucketMs = options.bucketMs;
    const candleCount = options.candleCount ?? 12;
    const includeEmpty = options.includeEmpty ?? true;
    if (bucketMs <= 0 || candleCount <= 0)
        return [];
    const sorted = data.slice().sort((a, b) => a.timestamp - b.timestamp);
    const endTs = options.endTimestamp ?? sorted[sorted.length - 1].timestamp;
    const startTs = endTs - bucketMs * candleCount;
    const buckets = Array.from({ length: candleCount }, () => []);
    for (const point of sorted) {
        if (point.timestamp < startTs || point.timestamp > endTs)
            continue;
        const rawIndex = Math.floor((point.timestamp - startTs) / bucketMs);
        const index = Math.min(candleCount - 1, Math.max(0, rawIndex));
        buckets[index].push(point);
    }
    const candles = [];
    let lastClose = sorted[0].price;
    for (let i = 0; i < candleCount; i++) {
        const bucket = buckets[i];
        const bucketEnd = startTs + (i + 1) * bucketMs;
        const endDate = new Date(bucketEnd);
        if (bucket.length === 0) {
            if (!includeEmpty)
                continue;
            const lastPrice = Number(lastClose.toFixed(2));
            candles.push({
                time: formatKLineTime(endDate),
                timeKey: endDate.toISOString(),
                start: lastPrice,
                max: lastPrice,
                min: lastPrice,
                end: lastPrice,
                volume: 0,
                timestamp: bucketEnd
            });
            continue;
        }
        const prices = bucket.map((d) => d.price);
        const volume = bucket.reduce((sum, d) => sum + Number(d.volume || 0), 0);
        const first = bucket[0];
        const last = bucket[bucket.length - 1];
        lastClose = last.price;
        candles.push({
            time: formatKLineTime(endDate),
            timeKey: endDate.toISOString(),
            start: Number(first.price.toFixed(2)),
            max: Number(Math.max(...prices).toFixed(2)),
            min: Number(Math.min(...prices).toFixed(2)),
            end: Number(last.price.toFixed(2)),
            volume: Number(volume.toFixed(2)),
            timestamp: bucketEnd
        });
    }
    return candles;
}
__name(buildKLineData, "buildKLineData");
function formatKLineTime(date) {
    return `${date.getMonth() + 1}-${date.getDate()} ${date.getHours().toString().padStart(2, "0")}:00`;
}
__name(formatKLineTime, "formatKLineTime");
// src/utils/broadcast.ts
function parseChannelTarget(input) {
    if (!input)
        return null;
    const trimmed = input.trim();
    if (!trimmed)
        return null;
    const colonIndex = trimmed.indexOf(":");
    if (colonIndex === -1) {
        return { channelId: trimmed };
    }
    const platform = trimmed.slice(0, colonIndex).trim();
    const channelId = trimmed.slice(colonIndex + 1).trim();
    if (!platform || !channelId)
        return null;
    return { platform, channelId };
}
__name(parseChannelTarget, "parseChannelTarget");
function chunkLines(header, lines, maxLines) {
    if (!lines.length)
        return [];
    const safeMax = Math.max(1, Math.floor(maxLines));
    const chunks = [];
    for (let i = 0; i < lines.length; i += safeMax) {
        const block = lines.slice(i, i + safeMax);
        chunks.push([header, ...block].join("\n"));
    }
    return chunks;
}
__name(chunkLines, "chunkLines");
// src/pattern.ts
var kLinePatterns = {
    // ==================== 看涨模型 ====================
    bullish_steady: {
        fn: /* @__PURE__ */ __name((p) => Math.sin(p * Math.PI / 2) * 0.8 + Math.sin(p * Math.PI * 3) * 0.08, "fn"),
        category: "bullish",
        name: "单边上涨",
        description: "持续稳健上涨",
        endBias: 0.8
    },
    bullish_v_reversal: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.25)
                return -Math.sin(p / 0.25 * Math.PI / 2) * 0.6;
            return -0.6 + (p - 0.25) / 0.75 * 1.4;
        }, "fn"),
        category: "bullish",
        name: "V型反转",
        description: "快速下跌后强势反弹",
        endBias: 0.8
    },
    bullish_stair: {
        fn: /* @__PURE__ */ __name((p) => {
            const step = Math.floor(p * 4);
            const inStep = p * 4 % 1;
            const base = step * 0.22;
            const stepMove = inStep < 0.7 ? Math.sin(inStep / 0.7 * Math.PI / 2) * 0.25 : 0.25 - (inStep - 0.7) / 0.3 * 0.08;
            return base + stepMove;
        }, "fn"),
        category: "bullish",
        name: "阶梯上涨",
        description: "分阶段上涨，每段有小回调",
        endBias: 0.72
    },
    bullish_late_rally: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.7)
                return Math.sin(p / 0.7 * Math.PI * 2) * 0.15;
            return (p - 0.7) / 0.3 * 0.9;
        }, "fn"),
        category: "bullish",
        name: "尾盘拉升",
        description: "前期平稳，尾盘急拉",
        endBias: 0.9
    },
    bullish_double_bottom: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.25)
                return -Math.sin(p / 0.25 * Math.PI / 2) * 0.5;
            if (p < 0.5)
                return -0.5 + Math.sin((p - 0.25) / 0.25 * Math.PI / 2) * 0.35;
            if (p < 0.75)
                return -0.15 - Math.sin((p - 0.5) / 0.25 * Math.PI / 2) * 0.35;
            return -0.5 + (p - 0.75) / 0.25 * 1.1;
        }, "fn"),
        category: "bullish",
        name: "W底突破",
        description: "双底确认后持续上涨",
        endBias: 0.6
    },
    bullish_gap_up: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.1)
                return p / 0.1 * 0.4;
            return 0.4 + Math.sin((p - 0.1) / 0.9 * Math.PI / 2) * 0.4 + Math.sin(p * Math.PI * 4) * 0.05;
        }, "fn"),
        category: "bullish",
        name: "跳空高开",
        description: "跳空高开后震荡上行",
        endBias: 0.8
    },
    bullish_three_soldiers: {
        fn: /* @__PURE__ */ __name((p) => {
            const phase = p * 3;
            const segment = Math.floor(phase);
            const inSegment = phase % 1;
            if (segment === 0)
                return Math.sin(inSegment * Math.PI / 2) * 0.3;
            if (segment === 1)
                return 0.3 + Math.sin(inSegment * Math.PI / 2) * 0.28;
            return 0.58 + Math.sin(inSegment * Math.PI / 2) * 0.25;
        }, "fn"),
        category: "bullish",
        name: "红三兵",
        description: "连续三段上涨，渐次抬升",
        endBias: 0.75
    },
    bullish_morning_dip: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.2)
                return -Math.sin(p / 0.2 * Math.PI / 2) * 0.3;
            return -0.3 + (p - 0.2) / 0.8 * 1.1;
        }, "fn"),
        category: "bullish",
        name: "早盘低开高走",
        description: "早盘低开后持续上涨",
        endBias: 0.8
    },
    bullish_shakeout_rally: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.18)
                return -Math.sin(p / 0.18 * Math.PI / 2) * 0.45;
            if (p < 0.38)
                return -0.45 + Math.sin((p - 0.18) / 0.2 * Math.PI / 2) * 0.35;
            if (p < 0.58)
                return -0.1 + Math.sin((p - 0.38) / 0.2 * Math.PI * 2) * 0.16;
            return -0.1 + (p - 0.58) / 0.42 * 0.95;
        }, "fn"),
        category: "bullish",
        name: "洗盘拉升",
        description: "先急跌洗盘，随后放量上攻",
        endBias: 0.85
    },
    bullish_false_breakdown: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.28)
                return -p / 0.28 * 0.55;
            if (p < 0.45)
                return -0.55 + (p - 0.28) / 0.17 * 0.75;
            return 0.2 + Math.sin((p - 0.45) / 0.55 * Math.PI / 2) * 0.55;
        }, "fn"),
        category: "bullish",
        name: "假跌破反包",
        description: "跌破后快速收回并继续上行",
        endBias: 0.75
    },
    bullish_volume_pulse: {
        fn: /* @__PURE__ */ __name((p) => {
            const pulse = Math.exp(-Math.pow((p - 0.42) / 0.12, 2)) * 0.5;
            return p * 0.45 + pulse + Math.sin(p * Math.PI * 6) * 0.08;
        }, "fn"),
        category: "bullish",
        name: "放量脉冲",
        description: "中段突然放量上冲后维持强势",
        endBias: 0.5
    },
    // ==================== 看跌模型 ====================
    bearish_steady: {
        fn: /* @__PURE__ */ __name((p) => -Math.sin(p * Math.PI / 2) * 0.8 + Math.sin(p * Math.PI * 3) * 0.08, "fn"),
        category: "bearish",
        name: "单边下跌",
        description: "持续稳健下跌",
        endBias: -0.8
    },
    bearish_inverted_v: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.35)
                return Math.sin(p / 0.35 * Math.PI / 2) * 0.5;
            return 0.5 - (p - 0.35) / 0.65 * 1.3;
        }, "fn"),
        category: "bearish",
        name: "冲高回落",
        description: "快速上涨后深度回落",
        endBias: -0.8
    },
    bearish_stair: {
        fn: /* @__PURE__ */ __name((p) => {
            const step = Math.floor(p * 4);
            const inStep = p * 4 % 1;
            const base = -step * 0.22;
            const stepMove = inStep < 0.7 ? -Math.sin(inStep / 0.7 * Math.PI / 2) * 0.25 : -0.25 + (inStep - 0.7) / 0.3 * 0.08;
            return base + stepMove;
        }, "fn"),
        category: "bearish",
        name: "阶梯下跌",
        description: "分阶段下跌，每段有小反弹",
        endBias: -0.72
    },
    bearish_late_dive: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.7)
                return Math.sin(p / 0.7 * Math.PI / 2) * 0.25;
            return 0.25 - (p - 0.7) / 0.3 * 1.15;
        }, "fn"),
        category: "bearish",
        name: "尾盘跳水",
        description: "前期平稳，尾盘急跌",
        endBias: -0.9
    },
    bearish_double_top: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.25)
                return Math.sin(p / 0.25 * Math.PI / 2) * 0.5;
            if (p < 0.5)
                return 0.5 - Math.sin((p - 0.25) / 0.25 * Math.PI / 2) * 0.35;
            if (p < 0.75)
                return 0.15 + Math.sin((p - 0.5) / 0.25 * Math.PI / 2) * 0.35;
            return 0.5 - (p - 0.75) / 0.25 * 1.1;
        }, "fn"),
        category: "bearish",
        name: "M顶回落",
        description: "双顶确认后持续下跌",
        endBias: -0.6
    },
    bearish_gap_down: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.1)
                return -p / 0.1 * 0.4;
            return -0.4 - Math.sin((p - 0.1) / 0.9 * Math.PI / 2) * 0.4 + Math.sin(p * Math.PI * 4) * 0.05;
        }, "fn"),
        category: "bearish",
        name: "跳空低开",
        description: "跳空低开后震荡下行",
        endBias: -0.8
    },
    bearish_three_crows: {
        fn: /* @__PURE__ */ __name((p) => {
            const phase = p * 3;
            const segment = Math.floor(phase);
            const inSegment = phase % 1;
            if (segment === 0)
                return -Math.sin(inSegment * Math.PI / 2) * 0.3;
            if (segment === 1)
                return -0.3 - Math.sin(inSegment * Math.PI / 2) * 0.28;
            return -0.58 - Math.sin(inSegment * Math.PI / 2) * 0.25;
        }, "fn"),
        category: "bearish",
        name: "黑三鸦",
        description: "连续三段下跌，渐次走低",
        endBias: -0.75
    },
    bearish_morning_bounce: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.2)
                return Math.sin(p / 0.2 * Math.PI / 2) * 0.3;
            return 0.3 - (p - 0.2) / 0.8 * 1.1;
        }, "fn"),
        category: "bearish",
        name: "早盘高开低走",
        description: "早盘高开后持续下跌",
        endBias: -0.8
    },
    bearish_false_breakout: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.28)
                return p / 0.28 * 0.55;
            if (p < 0.45)
                return 0.55 - (p - 0.28) / 0.17 * 0.78;
            return -0.23 - Math.sin((p - 0.45) / 0.55 * Math.PI / 2) * 0.52;
        }, "fn"),
        category: "bearish",
        name: "假突破回落",
        description: "突破失败后快速回落",
        endBias: -0.75
    },
    bearish_panic_rebound: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.36)
                return -Math.sin(p / 0.36 * Math.PI / 2) * 0.85;
            if (p < 0.62)
                return -0.85 + Math.sin((p - 0.36) / 0.26 * Math.PI / 2) * 0.45;
            return -0.4 - (p - 0.62) / 0.38 * 0.25;
        }, "fn"),
        category: "bearish",
        name: "恐慌反抽",
        description: "急跌后弱反抽，尾段继续走低",
        endBias: -0.65
    },
    bearish_waterfall: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.45)
                return Math.sin(p / 0.45 * Math.PI * 2) * 0.12;
            return -Math.pow((p - 0.45) / 0.55, 1.45) * 0.95;
        }, "fn"),
        category: "bearish",
        name: "瀑布下跌",
        description: "横盘后突然加速下跌",
        endBias: -0.95
    },
    // ==================== 中性模型 ====================
    neutral_consolidation: {
        fn: /* @__PURE__ */ __name((p) => Math.sin(p * Math.PI * 4) * 0.25 + Math.sin(p * Math.PI * 7) * 0.1, "fn"),
        category: "neutral",
        name: "横盘整理",
        description: "窄幅震荡，无明显方向",
        endBias: 0
    },
    neutral_wide_range: {
        fn: /* @__PURE__ */ __name((p) => Math.sin(p * Math.PI * 2) * 0.5 + Math.sin(p * Math.PI * 5) * 0.15, "fn"),
        category: "neutral",
        name: "宽幅震荡",
        description: "大幅波动但最终回归起点",
        endBias: 0
    },
    neutral_converging: {
        fn: /* @__PURE__ */ __name((p) => Math.sin(p * Math.PI * 6) * 0.4 * (1 - p), "fn"),
        category: "neutral",
        name: "收敛三角",
        description: "波动逐渐收窄",
        endBias: 0
    },
    neutral_diverging: {
        fn: /* @__PURE__ */ __name((p) => Math.sin(p * Math.PI * 6) * 0.15 * (1 + p * 2), "fn"),
        category: "neutral",
        name: "发散三角",
        description: "波动逐渐放大",
        endBias: 0
    },
    neutral_box: {
        fn: /* @__PURE__ */ __name((p) => {
            const cycles = 3;
            const phase = p * cycles % 1;
            if (phase < 0.25)
                return phase / 0.25 * 0.35;
            if (phase < 0.75)
                return 0.35 - (phase - 0.25) / 0.5 * 0.7;
            return -0.35 + (phase - 0.75) / 0.25 * 0.35;
        }, "fn"),
        category: "neutral",
        name: "箱体震荡",
        description: "在固定区间内来回波动",
        endBias: 0
    },
    neutral_up_down: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.5)
                return Math.sin(p / 0.5 * Math.PI / 2) * 0.5;
            return 0.5 - (p - 0.5) / 0.5 * 0.5;
        }, "fn"),
        category: "neutral",
        name: "先涨后跌",
        description: "上涨后回落至起点",
        endBias: 0
    },
    neutral_down_up: {
        fn: /* @__PURE__ */ __name((p) => {
            if (p < 0.5)
                return -Math.sin(p / 0.5 * Math.PI / 2) * 0.5;
            return -0.5 + (p - 0.5) / 0.5 * 0.5;
        }, "fn"),
        category: "neutral",
        name: "先跌后涨",
        description: "下跌后反弹至起点",
        endBias: 0
    },
    neutral_slight_up: {
        fn: /* @__PURE__ */ __name((p) => p * 0.15 + Math.sin(p * Math.PI * 5) * 0.12, "fn"),
        category: "neutral",
        name: "微涨震荡",
        description: "小幅上涨伴随震荡",
        endBias: 0.15
    },
    neutral_slight_down: {
        fn: /* @__PURE__ */ __name((p) => -p * 0.15 + Math.sin(p * Math.PI * 5) * 0.12, "fn"),
        category: "neutral",
        name: "微跌震荡",
        description: "小幅下跌伴随震荡",
        endBias: -0.15
    },
    neutral_shrink_range: {
        fn: /* @__PURE__ */ __name((p) => Math.sin(p * Math.PI * 9) * 0.28 * (1 - p * 0.75), "fn"),
        category: "neutral",
        name: "缩量横盘",
        description: "波动逐渐变小，等待方向选择",
        endBias: 0
    },
    neutral_pinbar_up: {
        fn: /* @__PURE__ */ __name((p) => {
            const spike = Math.exp(-Math.pow((p - 0.32) / 0.055, 2)) * 0.65;
            return Math.sin(p * Math.PI * 4) * 0.12 + spike * (p < 0.45 ? 1 : 0.25);
        }, "fn"),
        category: "neutral",
        name: "上影试盘",
        description: "盘中快速拉高后回落",
        endBias: 0.08
    },
    neutral_pinbar_down: {
        fn: /* @__PURE__ */ __name((p) => {
            const spike = Math.exp(-Math.pow((p - 0.32) / 0.055, 2)) * 0.65;
            return Math.sin(p * Math.PI * 4) * 0.12 - spike * (p < 0.45 ? 1 : 0.25);
        }, "fn"),
        category: "neutral",
        name: "下影试盘",
        description: "盘中快速下探后回收",
        endBias: -0.08
    }
};
// src/commands-admin.ts
function registerAdminCommands(deps) {
    const { ctx, config, logger: logger2, stockId, resolveStock, getStockName, getCurrentPrice, getDailyOpenPrice, setWasMarketOpen, isMarketOpen, switchKLinePattern, broadcastMacroNews } = deps;
    ctx.command("stock.control <input:text>", "管理员：设置宏观调控目标", { authority: 3 }).action(async ({ session }, input) => {
        const tokens = String(input || "").trim().split(/\s+/).filter(Boolean);
        const maybeStock = resolveStock(tokens[0]);
        const targetStockId = maybeStock ? maybeStock.id : stockId;
        const targetStock = resolveStock(targetStockId);
        const price = Number(maybeStock ? tokens[1] : tokens[0]);
        const hours = Number(maybeStock ? tokens[2] : tokens[1]);
        if (!targetStock)
            return `未知股票代码：${targetStockId}`;
        if (!price || price <= 0) {
            logger2.warn(`stock.control: 非法目标价格 user=${session.userId}, stock=${targetStockId}, price=${price}`);
            return "请输入有效的目标价格。示例：stock.control DF 800 5";
        }
        const duration = hours || 24;
        const now = /* @__PURE__ */ new Date();
        const endTime = new Date(now.getTime() + duration * 3600 * 1e3);
        const currentPrice = getCurrentPrice(targetStockId);
        const baseStart = currentPrice;
        const maxMoveRatio = resolveManualControlMaxMoveRatio(config);
        const upper = baseStart * (1 + maxMoveRatio);
        const lower = Math.max(1, baseStart * (1 - maxMoveRatio));
        const targetPriceClamped = Math.max(lower, Math.min(upper, price));
        const minutes = duration * 60;
        const trendFactor = (targetPriceClamped - currentPrice) / minutes;
        const stateKey = `macro_state:${targetStockId}`;
        const newState = {
            key: stateKey,
            lastCycleStart: now,
            startPrice: currentPrice,
            targetPrice: targetPriceClamped,
            trendFactor,
            mode: "manual",
            endTime
        };
        const existing = await ctx.database.get("bourse_state", { key: stateKey });
        if (existing.length === 0)
            await ctx.database.create("bourse_state", newState);
        else {
            const { key, ...updateFields } = newState;
            await ctx.database.set("bourse_state", { key: stateKey }, updateFields);
        }
        switchKLinePattern(targetStockId, "管理员调控", targetPriceClamped, 0, targetPriceClamped >= currentPrice ? "bullish" : "bearish");
        await broadcastMacroNews(targetStockId, targetPriceClamped, currentPrice, {
            manual: true,
            hours: duration
        });
        const hint = targetPriceClamped !== price ? `（已按±${Number((maxMoveRatio * 100).toFixed(2))}%限幅从${price}调整为${Number(targetPriceClamped.toFixed(2))}）` : "";
        return `宏观调控已设置：
股票：${targetStock.name || getStockName(targetStockId)}（${targetStockId}）
目标价格：${Number(targetPriceClamped.toFixed(2))}${hint}
期限：${duration}小时
模式：手动干预
到期后将自动切回随机调控。`;
    });
    ctx.command("bourse.admin.market <status>", "设置股市开关状态 (open/close/auto)", { authority: 3 }).action(async ({ session }, status) => {
        if (!["open", "close", "auto"].includes(status)) {
            logger2.warn(`bourse.admin.market: 非法状态 user=${session.userId}, status=${status}`);
            return "无效状态，请使用 open, close, 或 auto";
        }
        const wasOpen = await isMarketOpen();
        const now = /* @__PURE__ */ new Date();
        for (const stock of deps.stocks) {
            const key = `macro_state:${stock.id}`;
            const existing = await ctx.database.get("bourse_state", { key });
            if (existing.length === 0) {
                const price = getCurrentPrice(stock.id);
                await ctx.database.create("bourse_state", {
                    key,
                    lastCycleStart: now,
                    startPrice: price,
                    targetPrice: price,
                    trendFactor: 0,
                    mode: "auto",
                    endTime: new Date(now.getTime() + 24 * 3600 * 1e3),
                    marketOpenStatus: status
                });
            }
            else {
                await ctx.database.set("bourse_state", { key }, { marketOpenStatus: status });
            }
        }
        if (status === "open" && !wasOpen) {
            for (const stock of deps.stocks)
                switchKLinePattern(stock.id, "管理员开市");
            setWasMarketOpen(true);
        }
        else if (status === "close") {
            setWasMarketOpen(false);
        }
        return `股市状态已设置为: ${status}`;
    });
    ctx.command("stock.pattern", "管理员：强制切换K线模型", { authority: 3 }).action(() => {
        for (const stock of deps.stocks)
            switchKLinePattern(stock.id, "管理员手动");
        return "已切换K线模型。";
    });
}
__name(registerAdminCommands, "registerAdminCommands");
// src/utils/holding-summary.ts
function buildHoldingSummary(input) {
    const holdingAmount = input.holding?.amount ?? 0;
    const pendingBuys = input.pending.filter((p) => p.type === "buy");
    const pendingSells = input.pending.filter((p) => p.type === "sell");
    const pendingBuyAmount = pendingBuys.reduce((sum, p) => sum + p.amount, 0);
    const pendingSellAmount = pendingSells.reduce((sum, p) => sum + p.amount, 0);
    const totalAmount = holdingAmount + pendingBuyAmount + pendingSellAmount;
    if (totalAmount <= 0)
        return null;
    const holdingValue = holdingAmount * input.currentPrice;
    const pendingBuyValue = pendingBuyAmount * input.currentPrice;
    const pendingSellValue = pendingSells.reduce((sum, p) => sum + p.amount * p.price, 0);
    const marketValue = holdingValue + pendingBuyValue + pendingSellValue;
    let hasCostData = true;
    let totalCost = 0;
    if (holdingAmount > 0) {
        const holdingCost = input.holding?.totalCost ?? null;
        if (!holdingCost || holdingCost <= 0) {
            hasCostData = false;
        }
        else {
            totalCost += holdingCost;
        }
    }
    for (const pending of pendingBuys) {
        if (!pending.cost || pending.cost <= 0)
            hasCostData = false;
        else
            totalCost += pending.cost;
    }
    for (const pending of pendingSells) {
        if (!pending.buyCost || pending.buyCost <= 0)
            hasCostData = false;
        else
            totalCost += pending.buyCost;
    }
    if (!hasCostData) {
        return {
            amount: totalAmount,
            marketValue,
            totalCost: null,
            avgCost: null,
            profit: null,
            profitPercent: null,
            hasCostData: false
        };
    }
    const avgCost = totalCost / totalAmount;
    const profit = marketValue - totalCost;
    const profitPercent = totalCost > 0 ? profit / totalCost * 100 : 0;
    return {
        amount: totalAmount,
        marketValue,
        totalCost,
        avgCost,
        profit,
        profitPercent,
        hasCostData: true
    };
}
__name(buildHoldingSummary, "buildHoldingSummary");
// src/commands-stock.ts
function resolveSellFeePercent(amount, tiers) {
    if (!Array.isArray(tiers) || tiers.length === 0)
        return 0;
    const sorted = [...tiers].sort((a, b) => b.minAmount - a.minAmount);
    const matched = sorted.find((tier) => amount >= tier.minAmount);
    if (!matched)
        return 0;
    const percent = Number.isFinite(matched.feePercent) ? matched.feePercent : 0;
    return Math.min(100, Math.max(0, percent));
}
__name(resolveSellFeePercent, "resolveSellFeePercent");
function resolveFreezeMinutes(config, value) {
    if (Number(config.maxFreezeTime || 0) <= 0)
        return 0;
    const costPerMinute = Math.max(1, Number(config.freezeCostPerMinute) || 1);
    const minFreeze = Math.max(0, Number(config.minFreezeTime) || 0);
    const maxFreeze = Math.max(0, Number(config.maxFreezeTime) || 0);
    return Math.max(minFreeze, Math.min(maxFreeze, Number(value || 0) / costPerMinute));
}
__name(resolveFreezeMinutes, "resolveFreezeMinutes");
function resolveMaxPendingQueueMs(config) {
    const minutes = Math.max(0, Number(config.maxPendingQueueMinutes ?? 60) || 0);
    return minutes > 0 ? minutes * 60 * 1e3 : 0;
}
__name(resolveMaxPendingQueueMs, "resolveMaxPendingQueueMs");
function resolveManualControlMaxMoveRatio(config) {
    return Math.max(0.1, Math.min(0.99, Number(config.manualControlMaxMovePercent || 90) / 100));
}
__name(resolveManualControlMaxMoveRatio, "resolveManualControlMaxMoveRatio");
function normalizeStockId(input) {
    const value = String(input || "").trim().toUpperCase();
    return value === LEGACY_STOCK_ID ? DEFAULT_STOCK_ID : value;
}
__name(normalizeStockId, "normalizeStockId");
function resolveStockDefinitions(config) {
    const rawStocks = Array.isArray(config.stocks) && config.stocks.length ? config.stocks : DEFAULT_STOCKS;
    const seen = /* @__PURE__ */ new Set();
    const stocks = [];
    for (const item of rawStocks) {
        const id = normalizeStockId(item?.id);
        if (!id || seen.has(id))
            continue;
        seen.add(id);
        stocks.push({
            id,
            name: String(item?.name || id),
            initialPrice: Math.max(0.01, Number(item?.initialPrice || config.initialPrice || 100)),
            volatility: Math.max(0.1, Math.min(3, Number(item?.volatility || 1))),
            maxHoldings: item?.maxHoldings ? Math.max(1, Number(item.maxHoldings)) : void 0
        });
    }
    if (!stocks.some((stock) => stock.id === DEFAULT_STOCK_ID)) {
        stocks.unshift({
            id: DEFAULT_STOCK_ID,
            name: config.stockName || "洋葱股份",
            initialPrice: Math.max(0.01, Number(config.initialPrice || 1200)),
            volatility: 1,
            maxHoldings: config.maxHoldings
        });
    }
    return stocks;
}
__name(resolveStockDefinitions, "resolveStockDefinitions");
function cloneNewsItems(items) {
    return Array.isArray(items) ? items.map((item) => ({
        text: String(item?.text || ""),
        weight: Math.max(1, Number(item?.weight) || 1)
    })).filter((item) => item.text) : [];
}
__name(cloneNewsItems, "cloneNewsItems");
function cloneDealerNewsItems(items) {
    return Array.isArray(items) ? items.map((item) => ({
        type: String(item?.type || "").trim(),
        text: String(item?.text || ""),
        weight: Math.max(1, Number(item?.weight) || 1)
    })).filter((item) => item.type && item.text) : [];
}
__name(cloneDealerNewsItems, "cloneDealerNewsItems");
function resolveStockNewsProfiles(config) {
    const result = /* @__PURE__ */ new Map();
    const mergeProfile = /* @__PURE__ */ __name((profile, override) => {
        const stockId2 = normalizeStockId(profile?.stockId);
        if (!stockId2)
            return;
        const existing = result.get(stockId2) || { stockId: stockId2 };
        const next = { ...existing, stockId: stockId2 };
        for (const key of [
            "positiveNews",
            "negativeNews",
            "volatileNews",
            "manualPositiveNews",
            "manualNegativeNews",
            "manualVolatileNews"
        ]) {
            const items = cloneNewsItems(profile?.[key]);
            if (items.length || override)
                next[key] = items.length ? items : existing[key];
        }
        const dealerItems = cloneDealerNewsItems(profile?.dealerNews);
        if (dealerItems.length || override)
            next.dealerNews = dealerItems.length ? dealerItems : existing.dealerNews;
        result.set(stockId2, next);
    }, "mergeProfile");
    for (const profile of DEFAULT_STOCK_NEWS_PROFILES)
        mergeProfile(profile, false);
    for (const profile of Array.isArray(config.stockNewsProfiles) ? config.stockNewsProfiles : [])
        mergeProfile(profile, true);
    return result;
}
__name(resolveStockNewsProfiles, "resolveStockNewsProfiles");
function registerStockCommands(deps) {
    const { ctx, config, logger: logger2, stockId, stocks, resolveStock, getStockName, getCurrentPrice, fmtPrice, fmtAmount, isMarketOpen, getPriceHistory, processPendingTransactions, capLongPendingOrders, renderStockImage: renderStockImage2, renderTradeResultImage: renderTradeResultImage2, renderHoldingImage: renderHoldingImage2, pay, applyTradeImpact } = deps;
    function parseStockToken(value) {
        const stock = resolveStock(value);
        return stock ? stock.id : null;
    }
    __name(parseStockToken, "parseStockToken");
    function parseStockInterval(rawInput) {
        const tokens = String(rawInput || "").trim().split(/\s+/).filter(Boolean);
        if (!tokens.length)
            return { list: true, stockId, interval: "" };
        const first = tokens[0];
        if (["buy", "sell", "my"].includes(first)) {
            return { route: first, rest: tokens.slice(1).join(" ") };
        }
        const stockToken = parseStockToken(first);
        if (stockToken)
            return { stockId: stockToken, interval: tokens[1] || "" };
        if (["day", "week"].includes(first))
            return { stockId, interval: first };
        return { error: `未知股票代码：${first}` };
    }
    __name(parseStockInterval, "parseStockInterval");
    function parseTradeInput(rawInput) {
        const tokens = String(rawInput || "").trim().split(/\s+/).filter(Boolean);
        if (!tokens.length)
            return { stockId, amount: NaN };
        const firstStock = parseStockToken(tokens[0]);
        if (firstStock)
            return { stockId: firstStock, amount: Number(tokens[1]) };
        return { stockId, amount: Number(tokens[0]) };
    }
    __name(parseTradeInput, "parseTradeInput");
    function formatStockList() {
        const lines = ["股市行情："];
        for (const stock of stocks) {
            const price = fmtPrice(getCurrentPrice(stock.id));
            lines.push(`${stock.id} ${stock.name}：${price} ${config.currency}`);
        }
        lines.push("查看：stock <代码>；买入：stock.buy <代码> <股数>；卖出：stock.sell <代码> <股数>");
        return lines.join("\n");
    }
    __name(formatStockList, "formatStockList");
    ctx.command("stock [input:text]", "查看股市行情").userFields(["id"]).action(async ({ session }, input) => {
        const parsed = parseStockInterval(input);
        if (parsed.route) {
            return session.execute(`stock.${parsed.route} ${parsed.rest}`);
        }
        if (parsed.error)
            return parsed.error;
        if (parsed.list)
            return formatStockList();
        const targetStockId = parsed.stockId || stockId;
        const targetStock = resolveStock(targetStockId);
        const interval = parsed.interval || "";
        const marketOpenNow = await isMarketOpen(targetStockId);
        if (!marketOpenNow && !["day", "week"].includes(interval)) {
            const tradingDayLabel = config.tradingDayMode === "weekday" ? "工作日 " : "每日 ";
            return "股市目前休市中。（开放时间：" + tradingDayLabel + config.openHour + ":00 - " + config.closeHour + ":00）";
        }
        let history;
        const now = /* @__PURE__ */ new Date();
        let klineOptions;
        let appendCurrent = true;
        if (interval === "day") {
            const todayOpen = new Date(now);
            todayOpen.setHours(config.openHour, 0, 0, 0);
            const isWeekend = now.getDay() === 0 || now.getDay() === 6;
            const isClosedTradingDay = config.tradingDayMode === "weekday" && isWeekend;
            const hasMarketOpenToday = marketOpenNow || !isClosedTradingDay && now >= todayOpen;
            const dayCandleCount = 12;
            if (hasMarketOpenToday) {
                history = await ctx.database.get("bourse_history", { stockId: targetStockId, time: { $gte: todayOpen } }, { sort: { time: "asc" } });
                const rangeMs = Math.max(1, now.getTime() - todayOpen.getTime());
                const bucketMs = Math.max(1, Math.floor(rangeMs / dayCandleCount));
                klineOptions = {
                    bucketMs,
                    candleCount: dayCandleCount,
                    endTimestamp: now.getTime(),
                    includeEmpty: true
                };
            }
            else {
                const fallbackCandleCount = 7;
                const fallbackBucketMs = 2 * 3600 * 1e3;
                const fallbackLimit = 400;
                history = await ctx.database.get("bourse_history", { stockId: targetStockId }, { sort: { time: "desc" }, limit: fallbackLimit });
                history = history.reverse();
                const endTimestamp = history.length ? new Date(history[history.length - 1].time).getTime() : now.getTime();
                const rangeStart = endTimestamp - fallbackBucketMs * fallbackCandleCount;
                history = history.filter((h2) => {
                    const ts = h2.time.getTime();
                    return ts >= rangeStart && ts <= endTimestamp;
                });
                klineOptions = {
                    bucketMs: fallbackBucketMs,
                    candleCount: fallbackCandleCount,
                    endTimestamp,
                    includeEmpty: false
                };
                appendCurrent = false;
            }
        }
        else if (interval === "week") {
            const weekAgo = new Date(now.getTime() - 7 * 24 * 3600 * 1e3);
            weekAgo.setHours(config.openHour, 0, 0, 0);
            history = await ctx.database.get("bourse_history", { stockId: targetStockId, time: { $gte: weekAgo } }, { sort: { time: "asc" } });
            klineOptions = {
                bucketMs: 14 * 3600 * 1e3,
                candleCount: 12,
                endTimestamp: now.getTime(),
                includeEmpty: true
            };
        }
        else {
            history = await ctx.database.get("bourse_history", { stockId: targetStockId }, {
                limit: 100,
                sort: { time: "desc" }
            });
            history = history.reverse();
        }
        if (history.length === 0) {
            logger2.warn(`stock: 数据库中未找到 ${targetStockId} 的行情数据`);
            return "暂无行情数据。";
        }
        if (interval !== "day" && interval !== "week" && history.length > 300) {
            const step = Math.ceil(history.length / 300);
            history = history.filter((_, index) => index % step === 0);
        }
        const formattedData = history.map((h2) => {
            let timeStr = h2.time.toLocaleTimeString();
            if (interval === "week" || interval === "day") {
                timeStr = `${h2.time.getMonth() + 1}-${h2.time.getDate()} ${h2.time.getHours()}:${h2.time.getMinutes().toString().padStart(2, "0")}`;
            }
            return {
                time: timeStr,
                price: h2.price,
                volume: Number(h2.volume || 0),
                timestamp: h2.time.getTime()
            };
        });
        const currentPrice = getCurrentPrice(targetStockId);
        const lastHistoryPrice = formattedData[formattedData.length - 1]?.price;
        if (appendCurrent && lastHistoryPrice !== currentPrice) {
            const nowTime = /* @__PURE__ */ new Date();
            let nowTimeStr = nowTime.toLocaleTimeString();
            if (interval === "week" || interval === "day") {
                nowTimeStr = `${nowTime.getMonth() + 1}-${nowTime.getDate()} ${nowTime.getHours()}:${nowTime.getMinutes().toString().padStart(2, "0")}`;
            }
            formattedData.push({
                time: nowTimeStr,
                price: currentPrice,
                volume: 0,
                timestamp: nowTime.getTime()
            });
        }
        const high = Math.max(...formattedData.map((d) => d.price), currentPrice);
        const low = Math.min(...formattedData.map((d) => d.price), currentPrice);
        const viewLabel = interval === "week" ? "周走势" : interval === "day" ? "日走势" : "实时走势";
        const chartType = interval === "day" || interval === "week" ? "kline" : "line";
        const img = await renderStockImage2(ctx, logger2, formattedData, targetStock?.name || getStockName(targetStockId), viewLabel, currentPrice, high, low, chartType, klineOptions);
        return img;
    });
    ctx.command("stock.buy <input:text>", "买入股票").userFields(["id"]).action(async ({ session }, input) => {
        const tradeInput = parseTradeInput(input);
        const targetStockId = tradeInput.stockId;
        const targetStock = resolveStock(targetStockId);
        const amount = tradeInput.amount;
        if (!amount || amount <= 0 || !Number.isInteger(amount)) {
            logger2.warn(`stock.buy: 非法买入数量 user=${session.userId}, amount=${amount}`);
            return "请输入有效的购买股数（整数）。示例：stock.buy DF 10";
        }
        if (!targetStock)
            return `未知股票代码：${targetStockId}`;
        if (!await isMarketOpen(targetStockId))
            return "休市中，无法交易。";
        const visibleUserId = session.userId;
        if (!session.user || session.user.id === void 0 || session.user.id === null) {
            logger2.error(`stock.buy: session.user 不存在或 id 为空 user=${session.userId}`);
            return "无法获取用户ID，请稍后重试。";
        }
        const uid = session.user.id;
        if (typeof uid !== "number") {
            logger2.error(`stock.buy: 无法获取数字UID user=${session.userId}, rawId=${uid}`);
            return "无法获取用户ID，请稍后重试。";
        }
        const currentPrice = getCurrentPrice(targetStockId);
        const cost = fmtAmount(currentPrice * amount);
        const payResult = await pay(uid, cost, config.currency);
        if (!payResult.success) {
            logger2.warn(`stock.buy: 支付失败 user=${session.userId}, amount=${amount}, cost=${cost}, reason=${payResult.msg}`);
            return payResult.msg;
        }
        let freezeMinutes = resolveFreezeMinutes(config, cost);
        const freezeMs = freezeMinutes * 60 * 1e3;
        const userPendingOrders = await ctx.database.get("bourse_pending", { userId: visibleUserId, type: "buy" }, { sort: { endTime: "desc" }, limit: 1 });
        let startTime = /* @__PURE__ */ new Date();
        if (userPendingOrders.length > 0) {
            const lastOrderEndTime = userPendingOrders[0].endTime;
            if (lastOrderEndTime > startTime) {
                startTime = lastOrderEndTime;
            }
        }
        let endTime = new Date(startTime.getTime() + freezeMs);
        const queueLimitMs = resolveMaxPendingQueueMs(config);
        if (queueLimitMs > 0) {
            const queueLimitEnd = new Date(Date.now() + queueLimitMs);
            if (endTime > queueLimitEnd)
                endTime = queueLimitEnd;
        }
        freezeMinutes = Math.max(0, (endTime.getTime() - Date.now()) / 6e4);
        await ctx.database.create("bourse_pending", {
            userId: visibleUserId,
            uid,
            stockId: targetStockId,
            type: "buy",
            amount,
            price: currentPrice,
            cost,
            startTime,
            endTime
        });
        applyTradeImpact(targetStockId, "buy", amount, cost);
        const tradeMeta = freezeMinutes === 0 ? {
            status: "settled",
            pendingMinutes: 0,
            pendingEndTime: null
        } : {
            status: "pending",
            pendingMinutes: freezeMinutes,
            pendingEndTime: endTime.toLocaleString("zh-CN")
        };
        if (freezeMinutes === 0) {
            await processPendingTransactions();
            const priceHistory2 = await getPriceHistory(targetStockId);
            const newHoldingData = await ctx.database.get("bourse_holding", {
                userId: visibleUserId,
                stockId: targetStockId
            });
            const newHoldingAmount = newHoldingData.length > 0 ? newHoldingData[0].amount : amount;
            return await renderTradeResultImage2(ctx, logger2, "buy", targetStock.name, amount, currentPrice, cost, config.currency, priceHistory2, void 0, newHoldingAmount, tradeMeta);
        }
        const priceHistory = await getPriceHistory(targetStockId);
        const existingHolding = await ctx.database.get("bourse_holding", {
            userId: visibleUserId,
            stockId: targetStockId
        });
        const projectedHolding = (existingHolding.length > 0 ? existingHolding[0].amount : 0) + amount;
        return await renderTradeResultImage2(ctx, logger2, "buy", targetStock.name, amount, currentPrice, cost, config.currency, priceHistory, void 0, projectedHolding, tradeMeta);
    });
    ctx.command("stock.sell <input:text>", "卖出股票").userFields(["id"]).action(async ({ session }, input) => {
        const tradeInput = parseTradeInput(input);
        const targetStockId = tradeInput.stockId;
        const targetStock = resolveStock(targetStockId);
        const amount = tradeInput.amount;
        if (!amount || amount <= 0 || !Number.isInteger(amount)) {
            logger2.warn(`stock.sell: 非法卖出数量 user=${session.userId}, amount=${amount}`);
            return "请输入有效的卖出股数。示例：stock.sell DF 10";
        }
        if (!targetStock)
            return `未知股票代码：${targetStockId}`;
        if (!await isMarketOpen(targetStockId))
            return "休市中，无法交易。";
        const visibleUserId = session.userId;
        if (!session.user || session.user.id === void 0 || session.user.id === null) {
            logger2.error(`stock.sell: session.user 不存在或 id 为空 user=${session.userId}`);
            return "无法获取用户ID，请稍后重试。";
        }
        const uid = session.user.id;
        if (typeof uid !== "number") {
            logger2.error(`stock.buy: 无法获取数字UID user=${session.userId}, rawId=${uid}`);
            return "无法获取用户ID，请稍后重试。";
        }
        const holding = await ctx.database.get("bourse_holding", {
            userId: visibleUserId,
            stockId: targetStockId
        });
        if (holding.length === 0 || holding[0].amount < amount) {
            const currentAmount = holding.length ? holding[0].amount : 0;
            logger2.warn(`stock.sell: 持仓不足 user=${session.userId}, amount=${amount}, current=${currentAmount}`);
            return `持仓不足！当前持有: ${currentAmount} 股。`;
        }
        const currentPrice = getCurrentPrice(targetStockId);
        const currentHolding = holding[0];
        let existingTotalCost = currentHolding.totalCost;
        if (!existingTotalCost || existingTotalCost <= 0) {
            existingTotalCost = fmtAmount(currentHolding.amount * currentPrice);
            logger2.info(`stock.sell: 旧持仓无成本记录，使用当前市价估算: ${currentHolding.amount}股 * ${currentPrice} = ${existingTotalCost}`);
        }
        const avgCostPerShare = fmtPrice(existingTotalCost / currentHolding.amount);
        const soldCost = fmtAmount(avgCostPerShare * amount);
        const newAmount = currentHolding.amount - amount;
        if (newAmount === 0) {
            await ctx.database.remove("bourse_holding", {
                userId: visibleUserId,
                stockId: targetStockId
            });
        }
        else {
            const newTotalCost = fmtAmount(existingTotalCost - soldCost);
            await ctx.database.set("bourse_holding", { userId: visibleUserId, stockId: targetStockId }, {
                amount: newAmount,
                totalCost: Math.max(0, newTotalCost)
            });
        }
        const gain = fmtAmount(currentPrice * amount);
        const feePercent = resolveSellFeePercent(amount, config.sellFeeTiers);
        const fee = feePercent > 0 ? fmtAmount(gain * feePercent / 100) : 0;
        const netGain = fmtAmount(gain - fee);
        let freezeMinutes = resolveFreezeMinutes(config, netGain);
        const freezeMs = freezeMinutes * 60 * 1e3;
        const userPendingOrders = await ctx.database.get("bourse_pending", { userId: visibleUserId, type: "sell" }, { sort: { endTime: "desc" }, limit: 1 });
        let startTime = /* @__PURE__ */ new Date();
        if (userPendingOrders.length > 0) {
            const lastOrderEndTime = userPendingOrders[0].endTime;
            if (lastOrderEndTime > startTime) {
                startTime = lastOrderEndTime;
            }
        }
        let endTime = new Date(startTime.getTime() + freezeMs);
        const queueLimitMs = resolveMaxPendingQueueMs(config);
        if (queueLimitMs > 0) {
            const queueLimitEnd = new Date(Date.now() + queueLimitMs);
            if (endTime > queueLimitEnd)
                endTime = queueLimitEnd;
        }
        freezeMinutes = Math.max(0, (endTime.getTime() - Date.now()) / 6e4);
        await ctx.database.create("bourse_pending", {
            userId: visibleUserId,
            uid,
            stockId: targetStockId,
            type: "sell",
            amount,
            price: currentPrice,
            cost: netGain,
            buyCost: soldCost,
            startTime,
            endTime
        });
        applyTradeImpact(targetStockId, "sell", amount, gain);
        const hasCostRecord = existingTotalCost > 0;
        const profit = hasCostRecord ? fmtAmount(netGain - soldCost) : null;
        const profitPercent = hasCostRecord && soldCost > 0 ? Number((profit / soldCost * 100).toFixed(2)) : null;
        const tradeMeta = freezeMinutes === 0 ? {
            status: "settled",
            pendingMinutes: 0,
            pendingEndTime: null
        } : {
            status: "pending",
            pendingMinutes: freezeMinutes,
            pendingEndTime: endTime.toLocaleString("zh-CN")
        };
        if (freezeMinutes === 0) {
            await processPendingTransactions();
            const priceHistory2 = await getPriceHistory(targetStockId);
            return await renderTradeResultImage2(ctx, logger2, "sell", targetStock.name, amount, currentPrice, gain, config.currency, priceHistory2, {
                avgBuyPrice: hasCostRecord ? avgCostPerShare : null,
                buyCost: hasCostRecord ? soldCost : null,
                profit,
                profitPercent,
                fee: fee > 0 ? fee : null,
                feePercent: feePercent > 0 ? feePercent : null
            }, void 0, tradeMeta);
        }
        const priceHistory = await getPriceHistory(targetStockId);
        return await renderTradeResultImage2(ctx, logger2, "sell", targetStock.name, amount, currentPrice, gain, config.currency, priceHistory, {
            avgBuyPrice: hasCostRecord ? avgCostPerShare : null,
            buyCost: hasCostRecord ? soldCost : null,
            profit,
            profitPercent,
            fee: fee > 0 ? fee : null,
            feePercent: feePercent > 0 ? feePercent : null
        }, void 0, tradeMeta);
    });
    ctx.command("stock.my", "我的持仓").userFields(["id"]).action(async ({ session }) => {
        if (!session.user || session.user.id === void 0 || session.user.id === null) {
            logger2.error(`stock.my: session.user 不存在或 id 为空 user=${session.userId}`);
            return "无法获取用户ID，请稍后重试。";
        }
        const userId = session.userId;
        await capLongPendingOrders({ userId });
        const holdings = await ctx.database.get("bourse_holding", { userId });
        const pending = await ctx.database.get("bourse_pending", { userId });
        if (!holdings.length && !pending.length)
            return "暂无持仓或挂单。";
        const lines = [`${session.username || "我的"}持仓：`];
        for (const holding of holdings) {
            const sid = normalizeStockId(holding.stockId || stockId);
            const currentPrice = getCurrentPrice(sid);
            const marketValue = fmtAmount(Number(holding.amount || 0) * currentPrice);
            const totalCost = fmtAmount(Number(holding.totalCost || 0));
            const profit = totalCost > 0 ? fmtAmount(marketValue - totalCost) : null;
            lines.push(`${sid} ${getStockName(sid)}：${holding.amount} 股，现价 ${fmtPrice(currentPrice)}，市值 ${marketValue}${profit !== null ? `，盈亏 ${profit}` : ""}`);
        }
        if (pending.length) {
            lines.push("挂单：");
            for (const p of pending) {
                const sid = normalizeStockId(p.stockId || stockId);
                const timeLeft = Math.max(0, Math.ceil((p.endTime.getTime() - Date.now()) / 1e3));
                const minutes = Math.floor(timeLeft / 60);
                const seconds = timeLeft % 60;
                lines.push(`${sid} ${p.type === "buy" ? "买入" : "卖出"} ${p.amount} 股，金额 ${fmtAmount(p.cost)}，剩余 ${minutes}分${seconds}秒`);
            }
        }
        return lines.join("\n");
    });
}
__name(registerStockCommands, "registerStockCommands");
// src/commands-tests.ts
function registerTestCommands(deps) {
    const { ctx, config, getCurrentPrice, setTestNow, updatePrice, getDailyOpenPrice } = deps;
    ctx.command("bourse.test.price [ticks:number]", "开发测试：推进价格更新若干次并返回当前价格", { authority: 3 }).action(async ({ session }, ticks) => {
        if (!config.enableDebug)
            return "调试模式未开启，请在插件配置中启用 enableDebug。";
        const n = typeof ticks === "number" && ticks > 0 ? Math.min(ticks, 500) : 1;
        const stepMs = 2 * 60 * 1e3;
        const startNow = /* @__PURE__ */ new Date();
        setTestNow(new Date(startNow));
        let minP = getCurrentPrice();
        let maxP = minP;
        for (let i = 0; i < n; i++) {
            await updatePrice();
            const price = getCurrentPrice();
            minP = Math.min(minP, price);
            maxP = Math.max(maxP, price);
            setTestNow(new Date(startNow.getTime() + (i + 1) * stepMs));
        }
        setTestNow(null);
        return `测试完成：推进${n}步（每步2分钟）
当前价格：${Number(getCurrentPrice().toFixed(2))}
区间最高：${Number(maxP.toFixed(2))} 最低：${Number(minP.toFixed(2))}`;
    });
    ctx.command("bourse.test.run <ticks:number> [step:number]", "开发测试：按虚拟时间推进并统计价格分布", { authority: 3 }).action(async ({ session }, ticks, step) => {
        if (!config.enableDebug)
            return "调试模式未开启，请在插件配置中启用 enableDebug。";
        const n = Math.max(1, Math.min(Number(ticks) || 1, 2e3));
        const stepSec = Math.max(10, Math.min(Number(step) || 120, 3600));
        const stepMs = stepSec * 1e3;
        const startPrice = getCurrentPrice();
        let minP = startPrice;
        let maxP = startPrice;
        let clampHits = 0;
        const startNow = /* @__PURE__ */ new Date();
        setTestNow(new Date(startNow));
        for (let i = 0; i < n; i++) {
            await updatePrice();
            const after = getCurrentPrice();
            minP = Math.min(minP, after);
            maxP = Math.max(maxP, after);
            const baseStart = (await ctx.database.get("bourse_state", { key: `macro_state:${stockId}` }))[0]?.startPrice ?? after;
            const dayBase = getDailyOpenPrice() ?? baseStart;
            const upper = Math.min(baseStart * 1.5, dayBase * 1.5);
            const lower = Math.max(baseStart * 0.5, dayBase * 0.5);
            if (after >= upper * 0.99 || after <= lower * 1.01)
                clampHits++;
            setTestNow(new Date(startNow.getTime() + (i + 1) * stepMs));
        }
        setTestNow(null);
        const drift = Number((getCurrentPrice() - startPrice).toFixed(2));
        return `内部测试
步数：${n}；步长：${stepSec}s
起始：${startPrice.toFixed(2)}；结束：${getCurrentPrice().toFixed(2)}（Δ=${drift}）
最高：${maxP.toFixed(2)}；最低：${minP.toFixed(2)}
接近限幅次数：${clampHits}`;
    });
    ctx.command("bourse.test.manualThenAuto <target:number> [hours:number] [ticks:number]", "开发测试：手动周期后切回自动的连续性", { authority: 3 }).action(async ({ session }, target, hours, ticks) => {
        if (!config.enableDebug)
            return "调试模式未开启，请在插件配置中启用 enableDebug。";
        const dur = Math.max(1, Math.min(Number(hours) || 6, 48));
        const n = Math.max(10, Math.min(Number(ticks) || 300, 5e3));
        await session?.execute?.(`stock.control ${target} ${dur}`);
        const stepMs = 2 * 60 * 1e3;
        const startNow = /* @__PURE__ */ new Date();
        setTestNow(new Date(startNow));
        for (let i = 0; i < dur * 30; i++) {
            await updatePrice();
            setTestNow(new Date(startNow.getTime() + (i + 1) * stepMs));
        }
        const before = getCurrentPrice();
        for (let i = 0; i < n; i++) {
            await updatePrice();
            setTestNow(new Date(startNow.getTime() + (dur * 30 + i + 1) * stepMs));
        }
        const after = getCurrentPrice();
        setTestNow(null);
        const moved = Math.abs(after - before) >= 0.01;
        return `手动→自动 测试
目标=${target}，期限=${dur}小时
手动结束价：${before.toFixed(2)}；后续${n}步结束：${after.toFixed(2)}
是否继续波动：${moved ? "是" : "否（需检查）"}`;
    });
}
__name(registerTestCommands, "registerTestCommands");
// src/index.ts
var name = "onion-bourse";
exports.name = name;
var inject = {
    required: ["database", "puppeteer"],
    optional: ["monetary"]
};
exports.inject = inject;
var logger = new import_koishi2.Logger("bourse");
var DEFAULT_STOCKS = [
    { id: "ONION", name: "洋葱股份", initialPrice: 1200, volatility: 1, maxHoldings: 1e5 },
    { id: "DF", name: "DeepFunk科技", initialPrice: 800, volatility: 1.35, maxHoldings: 1e5 },
    { id: "ZIP", name: "ZipMod物流", initialPrice: 500, volatility: 0.8, maxHoldings: 1e5 },
    { id: "MGW", name: "麻瓜屋文娱", initialPrice: 650, volatility: 1.15, maxHoldings: 1e5 }
];
var DEFAULT_STOCK_NEWS_PROFILES = [
    {
        stockId: "ONION",
        positiveNews: [
            { text: "【洋葱公司快讯】{stockName} 宣布机器人生态升级，Mod 查询、抽奖与股票业务打通，市场预期升温。", weight: 1 },
            { text: "【技术突破】{stockName} 云端补齐服务命中率提升，机构认为群聊生产力业务想象空间扩大。", weight: 1 },
            { text: "【产品发布】{stockName} 推出 OnionGPT Mini，主打低成本、高整活、强陪聊，资金关注度上升。", weight: 1 },
            { text: "【战略升级】{stockName} 宣布成立群聊金融事业群，业务覆盖签到、银行、抽奖和股市四大赛道。", weight: 1 },
            { text: "【业绩预喜】{stockName} 抽奖流水创下阶段新高，管理层称“群友娱乐需求韧性很强”。", weight: 1 },
            { text: "【研发进展】{stockName} 修复一个困扰群友三天的按钮文案问题，市场认为执行力显著改善。", weight: 1 },
            { text: "【生态合作】{stockName} 与麻瓜屋、云仓、AI 部门打通数据看板，投资者开始给故事估值。", weight: 1 }
        ],
        negativeNews: [
            { text: "【运营事故】{stockName} 机器人关键时刻忘记重启插件，短线投资者信心受挫。", weight: 1 },
            { text: "【接口异常】{stockName} 群文件业务遭遇神秘风控，市场担忧交付体验。", weight: 1 },
            { text: "【舆情发酵】群友质疑 {stockName} 业务线太多，管理层回应称“先能跑再说”。", weight: 1 },
            { text: "【财务压力】{stockName} 被曝奖励发放太慷慨，财务部门开始研究如何优雅回收洋葱币。", weight: 1 },
            { text: "【系统波动】{stockName} 后台日志出现连续警告，分析师表示“虽然看不懂，但先下调评级”。", weight: 1 },
            { text: "【产品争议】{stockName} 新功能说明太像考试大纲，群友阅读完成率短线承压。", weight: 1 },
            { text: "【治理疑云】{stockName} 管理层一天内连续拍板三个新玩法，市场担忧开发排期膨胀。", weight: 1 }
        ],
        volatileNews: [
            { text: "【盘面异动】{stockName} 在抽奖、银行、股票三条业务间反复横跳，市场波动加剧。", weight: 1 },
            { text: "【市场观察】{stockName} 暂无重大公告，但群里气氛突然很像牛市。", weight: 1 },
            { text: "【午间快评】葱花证券称 {stockName} 基本面稳定，主要风险来自管理员突然有新想法。", weight: 1 },
            { text: "【资金轮动】群友资金在下载、抽奖、股票之间快速迁移，{stockName} 盘中波动放大。", weight: 1 },
            { text: "【交易提醒】{stockName} 今日换手活跃，疑似有人终于看懂了买入和卖出的区别。", weight: 1 }
        ],
        dealerNews: [
            { type: "accumulate", text: "【市场传闻】{stockName} 盘中出现神秘买盘，疑似有资金正在悄悄吸筹。", weight: 1 },
            { type: "accumulate", text: "【盘口细节】{stockName} 小单连续吃货，市场传闻有资金在菜单底部低调扫货。", weight: 1 },
            { type: "pump", text: "【异动观察】{stockName} 突然放量拉升，洋葱生态概念短线升温。", weight: 1 },
            { type: "pump", text: "【盘中快讯】{stockName} 直线拉起，交易员怀疑有人把买入键当成发送键连点。", weight: 1 },
            { type: "wash", text: "【盘口观察】{stockName} 快速震荡洗盘，短线筹码出现松动。", weight: 1 },
            { type: "wash", text: "【市场观察】{stockName} 上蹿下跳，像是在测试群友的止损键有没有装好。", weight: 1 },
            { type: "smash", text: "【异动观察】{stockName} 遭遇大单砸盘，市场情绪转弱。", weight: 1 },
            { type: "smash", text: "【盘口急报】{stockName} 突遭卖压，疑似有大户决定先把洋葱切了再说。", weight: 1 },
            { type: "support", text: "【盘口观察】{stockName} 下方疑似有资金护盘，跌势暂缓。", weight: 1 },
            { type: "support", text: "【异动观察】{stockName} 下跌途中出现承接，护盘资金像在说“差不多得了”。", weight: 1 },
            { type: "distribution", text: "【市场传闻】{stockName} 高位换手放大，疑似有资金正在出货。", weight: 1 },
            { type: "distribution", text: "【盘面观察】{stockName} 高位成交密集，部分资金疑似边讲故事边落袋为安。", weight: 1 }
        ]
    },
    {
        stockId: "DF",
        positiveNews: [
            { text: "【AI快讯】{stockName} 发布 DeepFunk 5.6，号称能把报错解释得像产品特性，市场热度上升。", weight: 1 },
            { text: "【算力进展】{stockName} 宣布完成新一轮模型训练，识别率与幻觉率同步创新高。", weight: 1 },
            { text: "【技术突破】{stockName} 推出多模态识别方案，分析师称“至少名字很先进”。", weight: 1 },
            { text: "【模型升级】{stockName} 宣布小数点识别准确率提升，市场认为这是迈向通用智能的重要一步。", weight: 1 },
            { text: "【商业落地】{stockName} 获得群聊 OCR 场景订单，客户要求很简单：别把 GUID 后半截吃掉。", weight: 1 },
            { text: "【AI大会】{stockName} 展示新版识别引擎，现场成功把 shader、front hair 和日文括号分清楚。", weight: 1 },
            { text: "【资本追捧】多家机构调研 {stockName}，认为“只要它少报错一点，空间就很大”。", weight: 1 }
        ],
        negativeNews: [
            { text: "【产品事故】{stockName} 被曝将 zipmod 识别成芝士馍，AI 概念短线降温。", weight: 1 },
            { text: "【算力压力】{stockName} 训练账单超预期，管理层考虑让群友众筹显卡。", weight: 1 },
            { text: "【技术回撤】{stockName} 更新后识别率疑似下降，研发团队表示“先别急”。", weight: 1 },
            { text: "【演示翻车】{stockName} 发布会现场把小数点识别成灰尘，AI 板块情绪降温。", weight: 1 },
            { text: "【模型争议】{stockName} 被质疑训练数据里混入太多群友口癖，输出结果开始阴阳怪气。", weight: 1 },
            { text: "【成本警报】{stockName} GPU 集群电费超预期，财务建议先训练会省电的模型。", weight: 1 },
            { text: "【识别事故】{stockName} 再次漏掉空格后的关键词，市场担忧多行识别业务稳定性。", weight: 1 }
        ],
        volatileNews: [
            { text: "【AI概念异动】{stockName} 多空分歧扩大，市场正在等待下一版模型解释。", weight: 1 },
            { text: "【盘中观察】{stockName} 受 DeepFunk 传闻影响震荡加剧，资金分歧明显。", weight: 1 },
            { text: "【技术观察】{stockName} 同时被贴上 AI、OCR、玄学调参三重标签，盘面分歧扩大。", weight: 1 },
            { text: "【市场快评】分析师称 {stockName} 的估值模型很复杂，因为它自己也在生成估值模型。", weight: 1 },
            { text: "【盘面异动】{stockName} 跟随 AI 概念大幅波动，群友表示“听起来很贵”。", weight: 1 }
        ],
        dealerNews: [
            { type: "accumulate", text: "【市场传闻】{stockName} 出现隐蔽买盘，AI 概念资金疑似提前埋伏。", weight: 1 },
            { type: "accumulate", text: "【盘口细节】{stockName} 低位买盘不断，疑似有资金押注下一次模型更新别翻车。", weight: 1 },
            { type: "pump", text: "【异动观察】{stockName} 放量拉升，DeepFunk 概念被资金点火。", weight: 1 },
            { type: "pump", text: "【AI异动】{stockName} 快速冲高，市场传闻 DeepFunk 5.7 已经学会假装听懂需求。", weight: 1 },
            { type: "wash", text: "【盘口观察】{stockName} 急跌后快速回抽，疑似主力洗盘。", weight: 1 },
            { type: "wash", text: "【盘中观察】{stockName} 剧烈震荡，像模型在训练集和测试集之间来回横跳。", weight: 1 },
            { type: "smash", text: "【异动观察】{stockName} 遭遇高位抛压，AI 赛道短线退潮。", weight: 1 },
            { type: "smash", text: "【盘口急报】{stockName} 被大单砸落，市场怀疑有资金突然看懂了训练账单。", weight: 1 },
            { type: "support", text: "【盘口观察】{stockName} 下方承接增强，算力资金疑似护盘。", weight: 1 },
            { type: "support", text: "【资金动向】{stockName} 跌势中出现承接，疑似算力派资金出手维护信仰。", weight: 1 },
            { type: "distribution", text: "【市场传闻】{stockName} 高位成交密集，部分 AI 资金疑似兑现收益。", weight: 1 },
            { type: "distribution", text: "【交易观察】{stockName} 高位换手升温，资金一边喊长期主义一边提交卖单。", weight: 1 }
        ]
    },
    {
        stockId: "ZIP",
        positiveNews: [
            { text: "【物流快讯】{stockName} 云端仓储节点扩容，下载与补档业务预期改善。", weight: 1 },
            { text: "【基础设施】{stockName} 宣布优化 zipmod 分发链路，市场看好文件业务稳定性。", weight: 1 },
            { text: "【行业合作】{stockName} 与云端文件部门达成合作，仓储物流板块获得关注。", weight: 1 },
            { text: "【网络优化】{stockName} 启用 IPv4 优先通道，下载速度预期改善，物流板块情绪回暖。", weight: 1 },
            { text: "【仓储升级】{stockName} 新增临时文件保留策略，市场认为大文件交付确定性提升。", weight: 1 },
            { text: "【运力扩张】{stockName} 宣布建设备用中转节点，分析师称“至少听起来比等十分钟强”。", weight: 1 },
            { text: "【服务改善】{stockName} 文件名兼容策略上线，zipmod 业务有望绕开部分审核摩擦。", weight: 1 }
        ],
        negativeNews: [
            { text: "【上传事故】{stockName} 群文件管线延迟超预期，市场担忧交付速度。", weight: 1 },
            { text: "【网络波动】{stockName} 遭遇 Cloudflare 选路异常，物流效率短线承压。", weight: 1 },
            { text: "【库存压力】{stockName} 临时文件堆积如山，仓储成本引发投资者担忧。", weight: 1 },
            { text: "【交付延迟】{stockName} 部分文件十分钟后才出现，市场开始重新定义“即时发送”。", weight: 1 },
            { text: "【接口波动】{stockName} 上传准备阶段偶发 500，物流板块短线遭遇抛压。", weight: 1 },
            { text: "【路线风险】{stockName} 海外节点访问不稳，分析师建议先确认路是不是通的。", weight: 1 },
            { text: "【审核压力】{stockName} zipmod 文件疑似被重点观察，文件分发业务预期下修。", weight: 1 }
        ],
        volatileNews: [
            { text: "【仓储异动】{stockName} 下载、上传、审核三段链路波动，市场观望情绪浓厚。", weight: 1 },
            { text: "【盘面观察】{stockName} 受群文件显示延迟影响，短线情绪反复。", weight: 1 },
            { text: "【运输观察】{stockName} 盘中波动扩大，像一个文件正在上传进度条 99% 反复停顿。", weight: 1 },
            { text: "【午间快评】仓储物流板块今日分歧明显，{stockName} 投资者同时盯着 K 线和下载速度。", weight: 1 },
            { text: "【市场异动】{stockName} 短线拉锯，资金正在评估“能发”和“什么时候看到”之间的差别。", weight: 1 }
        ],
        dealerNews: [
            { type: "accumulate", text: "【市场传闻】{stockName} 低位出现持续买盘，仓储物流资金疑似吸筹。", weight: 1 },
            { type: "accumulate", text: "【盘口细节】{stockName} 低位承接稳定，疑似有资金押注云仓节点扩容。", weight: 1 },
            { type: "pump", text: "【异动观察】{stockName} 放量走强，云仓分发概念突然升温。", weight: 1 },
            { type: "pump", text: "【物流异动】{stockName} 快速拉升，市场传闻备用线路测试顺利。", weight: 1 },
            { type: "wash", text: "【盘口观察】{stockName} 盘中急震，疑似物流板块洗盘。", weight: 1 },
            { type: "wash", text: "【盘中观察】{stockName} 上下震荡，像下载速度在 0KB 和满速之间反复横跳。", weight: 1 },
            { type: "smash", text: "【异动观察】{stockName} 被大单砸盘，文件分发板块承压。", weight: 1 },
            { type: "smash", text: "【盘口急报】{stockName} 遭遇抛压，市场担心群文件接口又要开始考验耐心。", weight: 1 },
            { type: "support", text: "【盘口观察】{stockName} 下方买盘增强，疑似有资金维护仓储估值。", weight: 1 },
            { type: "support", text: "【资金动向】{stockName} 下方出现托单，像有人在进度条旁边默默按住不让它掉线。", weight: 1 },
            { type: "distribution", text: "【市场传闻】{stockName} 高位放量滞涨，部分物流资金疑似出货。", weight: 1 },
            { type: "distribution", text: "【交易观察】{stockName} 高位换手活跃，部分资金疑似趁文件还没堵车先撤退。", weight: 1 }
        ]
    },
    {
        stockId: "MGW",
        positiveNews: [
            { text: "【社区快讯】{stockName} 签到活跃度提升，论坛积分生态获得资金关注。", weight: 1 },
            { text: "【文娱扩张】{stockName} 推出机器人一键签到服务，社区留存预期改善。", weight: 1 },
            { text: "【内容生态】{stockName} 社区讨论升温，文娱板块短线获得资金青睐。", weight: 1 },
            { text: "【用户增长】{stockName} 绑定账号数量提升，市场看好社区签到自动化渗透率。", weight: 1 },
            { text: "【活动预热】{stockName} 策划新一轮论坛活动，投资者期待积分消费场景扩张。", weight: 1 },
            { text: "【生态联动】{stockName} 网站签到与机器人指令打通，社区活跃数据出现改善迹象。", weight: 1 },
            { text: "【内容爆发】{stockName} 热门帖子带动访问量上升，文娱板块人气回暖。", weight: 1 }
        ],
        negativeNews: [
            { text: "【运营压力】{stockName} 签到接口偶发失败，社区活跃预期短线下修。", weight: 1 },
            { text: "【插件事故】{stockName} WordPress 桥接服务出现波动，用户增长遭遇考验。", weight: 1 },
            { text: "【内容降温】{stockName} 社区话题热度回落，文娱板块承压。", weight: 1 },
            { text: "【登录摩擦】{stockName} 绑定码被部分用户误当抽奖码，运营效率短线承压。", weight: 1 },
            { text: "【接口告警】{stockName} 网站 API 偶发超时，市场担忧签到体验稳定性。", weight: 1 },
            { text: "【社区争议】{stockName} 群友要求签到奖励翻倍，财务模型受到挑战。", weight: 1 },
            { text: "【活跃回落】{stockName} 今日水帖数量不及预期，文娱业务情绪降温。", weight: 1 }
        ],
        volatileNews: [
            { text: "【社区异动】{stockName} 签到、积分、论坛活跃度波动，资金分歧扩大。", weight: 1 },
            { text: "【盘中观察】{stockName} 受社区活动影响震荡加剧，短线方向不明。", weight: 1 },
            { text: "【文娱观察】{stockName} 今日热度忽高忽低，像群友想签到但忘了绑定账号。", weight: 1 },
            { text: "【市场快评】{stockName} 多空围绕“自动签到能带来多少留存”展开激烈讨论。", weight: 1 },
            { text: "【盘面异动】{stockName} 短线波动放大，资金正在等待下一次社区活动公告。", weight: 1 }
        ],
        dealerNews: [
            { type: "accumulate", text: "【市场传闻】{stockName} 低位出现神秘买盘，社区文娱资金疑似吸筹。", weight: 1 },
            { type: "accumulate", text: "【盘口细节】{stockName} 低位买盘持续，疑似有资金提前埋伏社区活动。", weight: 1 },
            { type: "pump", text: "【异动观察】{stockName} 放量拉升，麻瓜屋社区概念升温。", weight: 1 },
            { type: "pump", text: "【文娱异动】{stockName} 快速走强，市场传闻论坛活动预约人数超预期。", weight: 1 },
            { type: "wash", text: "【盘口观察】{stockName} 快速震荡，疑似主力清洗短线筹码。", weight: 1 },
            { type: "wash", text: "【盘中观察】{stockName} 盘中反复震荡，像用户在登录页和绑定页之间来回切换。", weight: 1 },
            { type: "smash", text: "【异动观察】{stockName} 遭遇抛压，社区文娱板块短线走弱。", weight: 1 },
            { type: "smash", text: "【盘口急报】{stockName} 遭遇卖压，市场担忧今日签到热度不够热闹。", weight: 1 },
            { type: "support", text: "【盘口观察】{stockName} 下方承接增强，疑似有资金看好社区生态。", weight: 1 },
            { type: "support", text: "【资金动向】{stockName} 低位出现托单，像老用户在评论区默默顶帖。", weight: 1 },
            { type: "distribution", text: "【市场传闻】{stockName} 高位换手加剧，部分文娱资金疑似兑现。", weight: 1 },
            { type: "distribution", text: "【交易观察】{stockName} 高位成交放大，部分资金疑似活动还没开始就先领奖离场。", weight: 1 }
        ]
    }
];
var LEGACY_STOCK_ID = "MAIN";
var DEFAULT_STOCK_ID = "ONION";
var usage = `
<div style="max-width: 800px; font-family: sans-serif; line-height: 1.6;">
  <div style="margin-bottom: 24px;">
    <h1 style="border-bottom: none; margin-bottom: 8px; font-size: 28px;">📈 monetary-bourse</h1>
    <p style="opacity: 0.8; font-size: 14px;">基于货币系统的可视化股票交易所插件，支持自动宏观调控与拟真 K 线形态。</p>
  </div>

  <h3>⚙️ 配置项</h3>
  <ul style="margin-top: 8px; margin-bottom: 20px;">
    <li><b>基础设置</b>：自定义货币单位（需与 monetary 系统一致）、股票名称、初始价格，以及单人最大持仓限额。</li>
    <li><b>股市开关与时间</b>：控制股市启动状态，支持设定每日开市 <code>openHour</code> 与休市 <code>closeHour</code> 实现自动启停。</li>
    <li><b>防刷冻结机制</b>：防止用户低买高卖高频刷单。通过 <code>freezeCostPerMinute</code> 调整资金与排队时间比例；设定 <code>minFreezeTime</code> 与 <code>maxFreezeTime</code> 防止过长或过短排队。可将最小时间设为 0 使小额交易秒成。</li>
    <li><b>手续费与精度</b>：可配置分档卖出手续费 <code>sellFeeTiers</code>（股数越大费率越低）；若你使用的通货不支持小数，请开启 <code>precisionInteger</code>。</li>
    <li><b>宏观调控引擎</b>：调整 <code>biasMax</code> 限制期望偏倚的极端值。此外，可以固定每日定期刷新宏观目标的时刻，以便在人流高峰期制造行情的明确转折。</li>
  </ul>

  <h3>📖 开发者建议</h3>
  <p style="font-size: 14px; opacity: 0.85;">
    部署初期，建议在下方开启 <code>enableDebug</code>，通过 <code>bourse.test.price</code> 或 <code>bourse.test.run</code> 指令生成未来一段时间的模拟量价切片，以此验证当前的参数配置是否符合贵群的市场节奏和购买力水平。调整最佳后再关闭调试选项。
  </p>
</div>
`;
exports.usage = usage;
var Config = import_koishi2.Schema.intersect([
    import_koishi2.Schema.object({
        currency: import_koishi2.Schema.string().default("信用点").description("货币单位名称"),
        stockName: import_koishi2.Schema.string().default("Koishi股份").description("股票名称"),
        initialPrice: import_koishi2.Schema.number().min(0.01).default(1200).description("股票初始价格"),
        stocks: import_koishi2.Schema.array(import_koishi2.Schema.object({
            id: import_koishi2.Schema.string().required().description("股票代码，例如 ONION"),
            name: import_koishi2.Schema.string().required().description("股票名称"),
            initialPrice: import_koishi2.Schema.number().min(0.01).default(100).description("初始价格"),
            volatility: import_koishi2.Schema.number().min(0.1).max(3).step(0.01).default(1).description("波动倍率"),
            maxHoldings: import_koishi2.Schema.number().min(1).step(1).description("该股票单人最大持仓，留空使用全局限制")
        })).role("table").default(DEFAULT_STOCKS).description("多股股票池。ONION 为默认股票，旧 MAIN 数据会映射到 ONION。"),
        maxHoldings: import_koishi2.Schema.number().min(1).step(1).default(1e5).description("单人最大持仓限制")
    }).description("基础设置"),
    import_koishi2.Schema.object({
        marketStatus: import_koishi2.Schema.union(["open", "close", "auto"]).default("auto").description("股市开关状态：open=强制开启，close=强制关闭，auto=按时间自动"),
        tradingDayMode: import_koishi2.Schema.union(["daily", "weekday"]).default("daily").description("交易日模式：daily=每天开市，weekday=仅工作日开市")
    }).description("股市开关"),
    import_koishi2.Schema.object({
        openHour: import_koishi2.Schema.number().min(0).max(23).step(1).default(8).description("开市时间 (小时)"),
        closeHour: import_koishi2.Schema.number().min(0).max(23).step(1).default(23).description("休市时间 (小时)")
    }).description("交易时间"),
    import_koishi2.Schema.object({
        freezeCostPerMinute: import_koishi2.Schema.number().min(1).default(1000).description("每多少货币计为1分钟冻结时间，数值越大到账越快"),
        minFreezeTime: import_koishi2.Schema.number().min(0).default(1).description("最小冻结时间(分钟)"),
        maxFreezeTime: import_koishi2.Schema.number().min(0).default(30).description("单笔最大交易冻结时间(分钟)"),
        maxPendingQueueMinutes: import_koishi2.Schema.number().min(0).default(60).description("同一用户同类挂单最多排队等待分钟数，防止连续下单排到几小时后")
    }).description("冻结机制"),
    import_koishi2.Schema.object({
        sellFeeTiers: import_koishi2.Schema.array(import_koishi2.Schema.object({
            minAmount: import_koishi2.Schema.number().min(1).step(1).description("起始股数（含）"),
            feePercent: import_koishi2.Schema.number().min(0).max(100).step(0.01).description("手续费比例（%）")
        })).role("table").default([
            { minAmount: 1, feePercent: 3 },
            { minAmount: 100, feePercent: 2 },
            { minAmount: 1000, feePercent: 1.5 }
        ]).description("卖出手续费分档（按股数越大费率越低匹配）"),
        precisionInteger: import_koishi2.Schema.boolean().default(true).description("是否将所有计数精度设置为整数")
    }).description("手续费与精度"),
    import_koishi2.Schema.object({
        fixedUpdateTime: import_koishi2.Schema.boolean().default(false).description("是否固定宏观目标的更新时间"),
        fixedUpdateHour: import_koishi2.Schema.number().min(0).max(23).step(1).default(9).description("固定更新时间（小时，仅 fixedUpdateTime 为 true 时生效）"),
        biasMax: import_koishi2.Schema.number().min(0.1).max(0.9).step(0.01).default(0.45).description("宏观期望上下偏倚的最大值"),
        manualControlMaxMovePercent: import_koishi2.Schema.number().min(10).max(99).step(1).default(90).description("管理员 stock.control 单次目标最大涨跌幅百分比"),
        manualControlSettleToTarget: import_koishi2.Schema.boolean().default(true).description("手动调控到期时是否将价格结算到目标价"),
        priceStabilizerEnabled: import_koishi2.Schema.boolean().default(true).description("启用自动行情稳定器，减少无人互动时持续单边阴跌。"),
        priceAnchorPullStrength: import_koishi2.Schema.number().min(0).max(0.2).step(1e-3).default(0.018).description("自动行情向股票初始价温和回归的强度。"),
        maxPriceStabilizerReturn: import_koishi2.Schema.number().min(0).max(0.05).step(1e-3).default(0.006).description("稳定器单次最多影响涨跌幅。"),
        maxAutoTickMovePercent: import_koishi2.Schema.number().min(0.5).max(20).step(0.1).default(3.5).description("非手动行情单次刷新最大涨跌幅百分比，防止 K 线突然跳崖。"),
        lowPriceProtectionRatio: import_koishi2.Schema.number().min(0.1).max(1).step(0.01).default(0.72).description("股价低于初始价该比例时，自动事件会减少继续利空。")
    }).description("宏观调控高级设置"),
    import_koishi2.Schema.object({
        baseVolume: import_koishi2.Schema.number().min(0).step(1).default(1200).description("每次行情刷新生成的基础成交量"),
        enableTradeImpact: import_koishi2.Schema.boolean().default(true).description("玩家买卖会形成短期买卖压力并影响价格"),
        tradeImpactStrength: import_koishi2.Schema.number().min(0).max(2).step(0.01).default(0.45).description("买卖压力影响强度"),
        tradeImpactDecayMinutes: import_koishi2.Schema.number().min(1).max(1440).step(1).default(45).description("买卖压力衰减时间（分钟）"),
        maxTradeImpactReturn: import_koishi2.Schema.number().min(0).max(0.05).step(1e-3).default(0.012).description("单次行情刷新中，买卖压力最多影响的涨跌幅")
    }).description("成交量与交易影响"),
    import_koishi2.Schema.object({
        dividendIntervalDays: import_koishi2.Schema.number().min(1).step(1).default(7).description("分红结算周期（天）"),
        maxDividendRate: import_koishi2.Schema.number().min(0).max(1).step(1e-4).default(5e-4).description("最大分红期望利润率（0-1，超出部分用于除息而非派发）")
    }).description("分红机制"),
    import_koishi2.Schema.object({
        dividendBroadcastChannels: import_koishi2.Schema.array(import_koishi2.Schema.string()).default([]).description("分红播报的频道/群聊 ID 列表（支持 onebot:123 或 123）")
    }).description("分红播报"),
    import_koishi2.Schema.object({
        enableProfitTracking: import_koishi2.Schema.boolean().default(true).description("记录用户卖出股票后的累计净收益"),
        profitRankLimit: import_koishi2.Schema.number().min(1).max(50).step(1).default(10).description("收益排行榜显示人数")
    }).description("收益排行扩展"),
    import_koishi2.Schema.object({
        newsDeviationThreshold: import_koishi2.Schema.number().min(0.05).max(1).step(0.01).default(0.15).description("触发新闻的偏离度阈值（例如 0.15 表示当新目标价与当前价相差 15% 以上时触发）"),
        broadcastChannels: import_koishi2.Schema.array(import_koishi2.Schema.string()).default([]).description("播报新闻的频道/群聊 ID 列表（为空则只在后台输出日志，不发送群消息）"),
        positiveNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
            text: import_koishi2.Schema.string().description("新闻文本"),
            weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
        })).role("table").default([
            {
                text: "【财经快讯】{stockName} 宣布取得重大技术突破，预期利润大增！",
                weight: 1
            },
            {
                text: "【市场异动】神秘巨头入局，{stockName} 获大额资本注资！",
                weight: 1
            }
        ]).description("利好新闻列表（可用 {stockName} 作为股票名称的占位符）"),
        negativeNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
            text: import_koishi2.Schema.string().description("新闻文本"),
            weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
        })).role("table").default([
            {
                text: "【黑天鹅】{stockName} 遭遇大规模不可抗力打击，市场恐慌情绪蔓延！",
                weight: 1
            },
            {
                text: "【行业悲报】{stockName} 最新季度财报严重不及预期，高管集体减持！",
                weight: 1
            }
        ]).description("利空新闻列表（可用 {stockName} 作为股票名称的占位符）"),
        stockNewsProfiles: import_koishi2.Schema.array(import_koishi2.Schema.object({
            stockId: import_koishi2.Schema.string().required().description("股票代码，例如 ONION、DF、ZIP、MGW"),
            positiveNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
                text: import_koishi2.Schema.string().description("利好新闻文本"),
                weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
            })).role("table").default([]).description("该股票专属利好新闻"),
            negativeNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
                text: import_koishi2.Schema.string().description("利空新闻文本"),
                weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
            })).role("table").default([]).description("该股票专属利空新闻"),
            volatileNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
                text: import_koishi2.Schema.string().description("波动新闻文本"),
                weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
            })).role("table").default([]).description("该股票专属中性波动新闻"),
            manualPositiveNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
                text: import_koishi2.Schema.string().description("手动上调新闻文本"),
                weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
            })).role("table").default([]).description("管理员手动上调时优先使用"),
            manualNegativeNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
                text: import_koishi2.Schema.string().description("手动下调新闻文本"),
                weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
            })).role("table").default([]).description("管理员手动下调时优先使用"),
            manualVolatileNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
                text: import_koishi2.Schema.string().description("手动波动新闻文本"),
                weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
            })).role("table").default([]).description("管理员手动波动时优先使用"),
            dealerNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
                type: import_koishi2.Schema.union(["accumulate", "pump", "wash", "smash", "support", "distribution"]).description("庄家事件类型"),
                text: import_koishi2.Schema.string().description("庄家播报文本"),
                weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
            })).role("table").default([]).description("该股票专属庄家播报")
        })).role("table").default(DEFAULT_STOCK_NEWS_PROFILES).description("按股票代码定制新闻池。未配置或留空时使用内置默认文案，再兜底全局新闻池。"),
        showNewsMarketData: import_koishi2.Schema.boolean().default(false).description("新闻播报是否追加当前价、目标价和涨跌幅等调控数据。"),
        manualPositiveNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
            text: import_koishi2.Schema.string().description("新闻文本"),
            weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
        })).role("table").default([
            {
                text: "【洋葱公司快讯】洋葱公司发布跨时代 AI「DeepFunk 5.6」，市场称其可能改变群聊生产力，市值预期上升。",
                weight: 1
            },
            {
                text: "【新品发布】洋葱公司推出「DeepFunk 5.6」，号称能自动识别 Mod 缺失并顺手泡杯咖啡，{stockName} 获得资金关注。",
                weight: 1
            },
            {
                text: "【技术突破】洋葱实验室宣布完成新一代 AI 模型训练，机构上调 {stockName} 未来预期。",
                weight: 1
            },
            {
                text: "【生态扩张】洋葱公司宣布进军自动补档、群聊金融与虚拟女仆三大赛道，预计未来 {hours} 小时估值中枢{direction}。",
                weight: 1
            },
            {
                text: "【产品发布】洋葱公司推出「OnionGPT Mini」，主打低成本、高幻觉、强整活，{stockName} 获得资金关注。",
                weight: 1
            },
            {
                text: "【行业传闻】麻瓜资本疑似增持 {stockName}，称其“虽然经常报错，但想象空间巨大”。",
                weight: 1
            },
            {
                text: "【技术突破】洋葱实验室宣布 OCR 识别率提升 0.01%，分析师认为这是跨时代进展。",
                weight: 1
            },
            {
                text: "【生态合作】洋葱公司与“鹅厂云文件部”达成神秘合作，市场押注文件发送业务迎来改善。",
                weight: 1
            },
            {
                text: "【财经快讯】洋葱公司宣布进军 AI、Mod、抽奖、股票、签到五大赛道，投资者表示听不懂但很看好。",
                weight: 1
            },
            {
                text: "【机构研报】葱花证券上调 {stockName} 评级，理由是“群友活跃度看起来不像假的”。",
                weight: 1
            },
            {
                text: "【新品热卖】DeepFunk 5.6 预售火爆，首批用户反馈“虽然没用明白，但感觉很高级”。",
                weight: 1
            },
            {
                text: "【市场异动】洋葱公司被曝正在研发“自动补档机器人”，相关概念股短线走强。",
                weight: 1
            },
            {
                text: "【重大进展】洋葱公司宣布解决了一个存在三天的 Bug，市场认为公司治理能力显著提升。",
                weight: 1
            },
            {
                text: "【财报预告】洋葱公司称本季度收入主要来自抽奖、手续费与群友冲动消费，利润预期改善。",
                weight: 1
            },
            {
                text: "【产业升级】洋葱公司推出“群聊金融基础设施”，支持签到、银行、股票、抽奖一体化运营。",
                weight: 1
            },
            {
                text: "【战略发布】洋葱公司宣布“All in 群友经济”，市场认为其商业模式逐渐清晰。",
                weight: 1
            },
            {
                text: "【市场传闻】某神秘大户连续买入 {stockName}，疑似提前知道机器人不会跑路。",
                weight: 1
            },
            {
                text: "【技术大会】洋葱开发者大会宣布延期，但 PPT 已经做好，市场仍给予乐观预期。",
                weight: 1
            }
        ]).description("手动上调时播报的趣味利好新闻（支持 {stockName}/{currentPrice}/{targetPrice}/{changePercent}/{hours}/{direction}）"),
        manualNegativeNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
            text: import_koishi2.Schema.string().description("新闻文本"),
            weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
        })).role("table").default([
            {
                text: "【产品事故】DeepFunk 5.6 被曝将「zipmod」识别成「芝士馍」，市场信心短暂受挫。",
                weight: 1
            },
            {
                text: "【接口异常】洋葱公司文件传输业务遭遇 QQ 神秘风控，投资者担忧短线营收增长放缓。",
                weight: 1
            },
            {
                text: "【研发延迟】DeepFunk 5.6 发布会因机器人忘记重启插件推迟，{stockName} 短线预期遭到下修。",
                weight: 1
            },
            {
                text: "【运营事故】洋葱公司抽奖系统疑似诞生连续欧皇，普通投资者信心下降，市值预期{direction}。",
                weight: 1
            },
            {
                text: "【接口异常】洋葱公司文件传输业务再次遭遇鹅厂神秘风控，市场担忧交付能力。",
                weight: 1
            },
            {
                text: "【产品事故】洋葱公司机器人在关键时刻忘记重启插件，{stockName} 承压走弱。",
                weight: 1
            },
            {
                text: "【财务疑云】洋葱公司抽奖系统被质疑“欧的更欧，非的更非”，散户情绪降温。",
                weight: 1
            },
            {
                text: "【行业悲报】麻瓜屋签到业务增长不及预期，分析师称“大家还是喜欢手动点”。",
                weight: 1
            },
            {
                text: "【运营事故】洋葱公司发布会现场演示 OCR，结果把小数点识别没了，股价承压。",
                weight: 1
            },
            {
                text: "【市场传闻】洋葱公司核心功能疑似依赖玄学重启，机构下调短线预期。",
                weight: 1
            },
            {
                text: "【黑天鹅】群文件接口突然抽风，洋葱公司云端补齐业务遭遇短线冲击。",
                weight: 1
            },
            {
                text: "【监管关注】虚拟交易所被质疑“涨跌全靠管理员心情”，市场波动加剧。",
                weight: 1
            },
            {
                text: "【业绩压力】洋葱公司称“问题不大”，但投资者发现这句话通常代表问题很大。",
                weight: 1
            },
            {
                text: "【技术回撤】DeepFunk 5.6 更新后识别率疑似下降，研发团队表示“先别急”。",
                weight: 1
            },
            {
                text: "【市场担忧】连续欧皇事件引发群友情绪波动，抽奖业务口碑承压。",
                weight: 1
            },
            {
                text: "【库存危机】洋葱公司临时文件夹堆积如山，市场担忧存储成本失控。",
                weight: 1
            },
            {
                text: "【舆情发酵】群友质疑股票走势“太像被手动控制”，洋葱交易所回应称一切正常。",
                weight: 1
            },
            {
                text: "【战略调整】洋葱公司宣布暂缓所有宏大计划，优先解决“为什么文件发不出去”。",
                weight: 1
            }
        ]).description("手动下调时播报的趣味利空新闻（支持 {stockName}/{currentPrice}/{targetPrice}/{changePercent}/{hours}/{direction}）"),
        manualVolatileNews: import_koishi2.Schema.array(import_koishi2.Schema.object({
            text: import_koishi2.Schema.string().description("新闻文本"),
            weight: import_koishi2.Schema.number().min(1).step(1).default(1).description("权重")
        })).role("table").default([
            {
                text: "【盘中观察】{stockName} 今日波动加剧，市场正在等待 DeepFunk 5.6 的下一次解释。",
                weight: 1
            },
            {
                text: "【市场分歧】多空双方围绕“机器人到底有没有睡醒”展开激烈博弈。",
                weight: 1
            },
            {
                text: "【交易所提示】{stockName} 进入高波动观察区，短线可能出现剧烈震荡。",
                weight: 1
            },
            {
                text: "【资金动向】群友资金在抽奖、股票、银行之间快速流动，市场情绪复杂。",
                weight: 1
            },
            {
                text: "【午间快评】葱花证券称，{stockName} 基本面稳定，主要风险来自管理员突然有想法。",
                weight: 1
            },
            {
                text: "【盘面异动】{stockName} 出现放量波动，疑似有群友刚看懂怎么玩股票。",
                weight: 1
            },
            {
                text: "【市场观察】洋葱公司暂无重大公告，但群里气氛突然变得很像牛市。",
                weight: 1
            },
            {
                text: "【交易提醒】近期市场受签到收益、抽奖回流与手动调控影响，波动或将扩大。",
                weight: 1
            }
        ]).description("自动公司新闻触发中性震荡时播报的趣味新闻（支持 {stockName}/{currentPrice}/{targetPrice}/{changePercent}/{hours}/{direction}）")
    }).description("新闻播报机制"),
    import_koishi2.Schema.object({
        autoCompanyNewsEnabled: import_koishi2.Schema.boolean().default(true).description("启用自动公司新闻事件。"),
        autoCompanyNewsIntervalDays: import_koishi2.Schema.number().min(1).max(30).step(1).default(2).description("自动公司新闻触发间隔，单位：现实天。"),
        autoCompanyNewsEffectHours: import_koishi2.Schema.number().min(1).max(72).step(1).default(12).description("新闻对 K 线趋势的影响时长，单位：小时。"),
        autoCompanyNewsMinMovePercent: import_koishi2.Schema.number().min(1).max(50).step(1).default(16).description("新闻目标涨跌幅下限，百分比。"),
        autoCompanyNewsMaxMovePercent: import_koishi2.Schema.number().min(1).max(50).step(1).default(28).description("新闻目标涨跌幅上限，百分比。"),
        autoCompanyNewsPositiveRate: import_koishi2.Schema.number().min(0).max(1).step(0.01).default(0.55).description("非波动新闻中，自动新闻为利好的概率。"),
        autoCompanyNewsVolatileRate: import_koishi2.Schema.number().min(0).max(1).step(0.01).default(0.15).description("自动新闻为中性波动事件的概率。")
    }).description("自动公司新闻事件"),
    import_koishi2.Schema.object({
        dealerEnabled: import_koishi2.Schema.boolean().default(true).description("启用系统庄家事件。"),
        dealerIntervalHours: import_koishi2.Schema.number().min(1).max(168).step(1).default(12).description("每支股票庄家事件间隔小时数。"),
        dealerEffectHours: import_koishi2.Schema.number().min(1).max(48).step(1).default(4).description("庄家事件影响持续小时数。"),
        dealerIntensityMinPercent: import_koishi2.Schema.number().min(1).max(50).step(1).default(3).description("庄家事件最小目标涨跌幅百分比。"),
        dealerIntensityMaxPercent: import_koishi2.Schema.number().min(1).max(80).step(1).default(12).description("庄家事件最大目标涨跌幅百分比。")
    }).description("系统庄家"),
    import_koishi2.Schema.object({
        enableDebug: import_koishi2.Schema.boolean().default(false).description("启用调试模式（开启后可使用调试指令）")
    }).description("开发者选项")
]);
exports.Config = Config;
function apply(ctx, config) {
    ctx.model.extend("bourse_holding", {
        id: "unsigned",
        userId: "string",
        uid: "unsigned",
        stockId: "string",
        amount: "integer",
        totalCost: "double"
        // 买入总成本
    }, { primary: ["userId", "stockId"] });
    ctx.model.extend("bourse_pending", {
        id: "unsigned",
        userId: "string",
        uid: "unsigned",
        stockId: "string",
        type: "string",
        amount: "integer",
        price: "double",
        cost: "double",
        buyCost: "double",
        startTime: "timestamp",
        endTime: "timestamp"
    }, { autoInc: true });
    ctx.model.extend("bourse_history", {
        id: "unsigned",
        stockId: "string",
        price: "double",
        volume: "double",
        time: "timestamp"
    }, { autoInc: true });
    ctx.model.extend("bourse_state", {
        key: "string",
        lastCycleStart: "timestamp",
        startPrice: "double",
        targetPrice: "double",
        trendFactor: "double",
        mode: "string",
        endTime: "timestamp",
        marketOpenStatus: "string",
        lastDividendDate: "timestamp",
        lastAutoNewsDate: "timestamp",
        lastDealerDate: "timestamp"
    }, { primary: "key" });
    ctx.model.extend("dividend_log", {
        id: "unsigned",
        date: "timestamp",
        userId: "string",
        amount: "double"
    }, { primary: "id", autoInc: true });
    ctx.model.extend("user_trade_history", {
        user_id: "string",
        uid: "unsigned",
        total_profit: "double",
        total_count: "integer",
        last_trade_at: "timestamp"
    }, { primary: "user_id" });
    const stocks = resolveStockDefinitions(config);
    const stockMap = new Map(stocks.map((stock) => [stock.id, stock]));
    const defaultStock = stockMap.get(DEFAULT_STOCK_ID) || stocks[0];
    const stockId = defaultStock.id;
    const stockNewsProfileMap = resolveStockNewsProfiles(config);
    function resolveStock(input) {
        const id = normalizeStockId(input || stockId);
        return stockMap.get(id) || null;
    }
    __name(resolveStock, "resolveStock");
    function getStockName(id) {
        return resolveStock(id)?.name || normalizeStockId(id);
    }
    __name(getStockName, "getStockName");
    function getStockNewsProfile(input) {
        const stock = resolveStock(input) || defaultStock;
        return stockNewsProfileMap.get(stock.id) || null;
    }
    __name(getStockNewsProfile, "getStockNewsProfile");
    function pickWeighted(items) {
        const list = Array.isArray(items) ? items.filter((item) => item && Number(item.weight) > 0) : [];
        if (list.length === 0)
            return null;
        const totalWeight = list.reduce((sum, item) => sum + Number(item.weight || 0), 0);
        if (totalWeight <= 0)
            return null;
        let roll = Math.random() * totalWeight;
        for (const item of list) {
            roll -= Number(item.weight || 0);
            if (roll < 0)
                return item;
        }
        return list[list.length - 1];
    }
    __name(pickWeighted, "pickWeighted");
    function resolveStockNewsPool(stockInput, profileKeys, fallbackPools) {
        const profile = getStockNewsProfile(stockInput);
        for (const key of profileKeys) {
            const items = profile?.[key];
            if (Array.isArray(items) && items.length > 0)
                return items;
        }
        for (const items of fallbackPools) {
            if (Array.isArray(items) && items.length > 0)
                return items;
        }
        return [];
    }
    __name(resolveStockNewsPool, "resolveStockNewsPool");
    function resolveDealerNewsText(stockInput, event) {
        const profile = getStockNewsProfile(stockInput);
        const stockItems = Array.isArray(profile?.dealerNews) ? profile.dealerNews.filter((item) => item.type === event.type) : [];
        const selectedStockItem = pickWeighted(stockItems);
        if (selectedStockItem?.text)
            return selectedStockItem.text;
        const fallbackItems = dealerEvents.filter((item) => item.type === event.type).map((item) => ({
            text: item.text,
            weight: 1
        }));
        return pickWeighted(fallbackItems)?.text || event.text;
    }
    __name(resolveDealerNewsText, "resolveDealerNewsText");
    function getStateKey(input) {
        return `macro_state:${normalizeStockId(input || stockId)}`;
    }
    __name(getStateKey, "getStateKey");
    function getStateKeys(input) {
        const id = normalizeStockId(input || stockId);
        return id === DEFAULT_STOCK_ID ? [getStateKey(id), "macro_state"] : [getStateKey(id)];
    }
    __name(getStateKeys, "getStateKeys");
    async function getMacroState(input) {
        for (const key of getStateKeys(input)) {
            const [state] = await ctx.database.get("bourse_state", { key });
            if (state)
                return state;
        }
        return null;
    }
    __name(getMacroState, "getMacroState");
    async function upsertMacroState(input, fields) {
        const key = getStateKey(input);
        const [existing] = await ctx.database.get("bourse_state", { key });
        const { key: _inputKey, ...cleanFields } = fields;
        const payload = { key, ...cleanFields };
        if (!existing)
            await ctx.database.create("bourse_state", payload);
        else {
            const { key: _key, ...updateFields } = payload;
            await ctx.database.set("bourse_state", { key }, updateFields);
        }
    }
    __name(upsertMacroState, "upsertMacroState");
    const patternNames = Object.keys(kLinePatterns);
    const runtimes = /* @__PURE__ */ new Map();
    function fmtPrice(value) {
        return config.precisionInteger ? Math.round(value) : Number(value.toFixed(2));
    }
    __name(fmtPrice, "fmtPrice");
    function fmtAmount(value) {
        return config.precisionInteger ? Math.round(value) : Number(value.toFixed(2));
    }
    __name(fmtAmount, "fmtAmount");
    function createRuntime(stock) {
        const now = /* @__PURE__ */ new Date();
        const currentPrice = fmtPrice(stock.initialPrice || config.initialPrice || 100);
        return {
            stock,
            currentPrice,
            tradePressure: 0,
            tradeVolumeBucket: 0,
            lastTradePressureAt: now,
            dailyOpenPrice: null,
            wasMarketOpen: false,
            currentPattern: patternNames[Math.floor(Math.random() * patternNames.length)],
            patternStartPrice: currentPrice,
            lastPatternSwitchTime: now,
            nextPatternSwitchTime: new Date(now.getTime() + (1 + Math.random() * 5) * 3600 * 1e3)
        };
    }
    __name(createRuntime, "createRuntime");
    function getRuntime(input) {
        const stock = resolveStock(input) || defaultStock;
        let runtime = runtimes.get(stock.id);
        if (!runtime) {
            runtime = createRuntime(stock);
            runtimes.set(stock.id, runtime);
        }
        return runtime;
    }
    __name(getRuntime, "getRuntime");
    function getCurrentPrice(stockInput) {
        return getRuntime(stockInput).currentPrice;
    }
    __name(getCurrentPrice, "getCurrentPrice");
    function getDailyOpenPrice(stockInput) {
        return getRuntime(stockInput).dailyOpenPrice;
    }
    __name(getDailyOpenPrice, "getDailyOpenPrice");
    function clampNumber(value, min, max) {
        return Math.max(min, Math.min(max, Number(value) || 0));
    }
    __name(clampNumber, "clampNumber");
    function getAnchorPrice(stockInput) {
        const runtime = getRuntime(stockInput);
        return Math.max(1, Number(runtime.stock.initialPrice || config.initialPrice || runtime.currentPrice || 1));
    }
    __name(getAnchorPrice, "getAnchorPrice");
    function getAnchorDeviation(stockInput) {
        const runtime = getRuntime(stockInput);
        return (getAnchorPrice(stockInput) - runtime.currentPrice) / Math.max(1, runtime.currentPrice);
    }
    __name(getAnchorDeviation, "getAnchorDeviation");
    function getLowPriceProtectionRatio() {
        return clampNumber(config.lowPriceProtectionRatio ?? 0.72, 0.1, 1);
    }
    __name(getLowPriceProtectionRatio, "getLowPriceProtectionRatio");
    function shouldProtectLowPrice(stockInput) {
        const runtime = getRuntime(stockInput);
        return runtime.currentPrice < getAnchorPrice(stockInput) * getLowPriceProtectionRatio();
    }
    __name(shouldProtectLowPrice, "shouldProtectLowPrice");
    function decayTradePressure(stockInput, now = /* @__PURE__ */ new Date()) {
        const runtime = getRuntime(stockInput);
        const elapsedMinutes = Math.max(0, (now.getTime() - runtime.lastTradePressureAt.getTime()) / 6e4);
        if (elapsedMinutes > 0) {
            const decayMinutes = Math.max(1, Number(config.tradeImpactDecayMinutes) || 45);
            runtime.tradePressure *= Math.exp(-elapsedMinutes / decayMinutes);
            if (Math.abs(runtime.tradePressure) < 1e-4)
                runtime.tradePressure = 0;
            runtime.lastTradePressureAt = now;
        }
        return runtime.tradePressure;
    }
    __name(decayTradePressure, "decayTradePressure");
    function applyTradeImpact(stockInput, type, amount, value) {
        const runtime = getRuntime(stockInput);
        const volume = Math.max(0, Number(amount) || 0);
        runtime.tradeVolumeBucket += volume;
        if (!config.enableTradeImpact)
            return;
        const signed = type === "buy" ? 1 : -1;
        const valueScale = Math.max(1, Number(runtime.stock.initialPrice) || runtime.currentPrice || 1);
        const normalized = Math.log10(Math.max(0, Number(value) || 0) / valueScale + 1);
        const amountBoost = Math.log10(volume + 1) / 4;
        decayTradePressure(runtime.stock.id);
        runtime.tradePressure += signed * Math.min(2.5, normalized + amountBoost);
        runtime.tradePressure = Math.max(-6, Math.min(6, runtime.tradePressure));
        logger.info(`交易影响: stock=${runtime.stock.id}, type=${type}, amount=${amount}, value=${value}, pressure=${runtime.tradePressure.toFixed(3)}, volumeBucket=${runtime.tradeVolumeBucket}`);
    }
    __name(applyTradeImpact, "applyTradeImpact");
    function consumeTradeVolume(stockInput) {
        const runtime = getRuntime(stockInput);
        const volume = runtime.tradeVolumeBucket;
        runtime.tradeVolumeBucket = 0;
        return volume;
    }
    __name(consumeTradeVolume, "consumeTradeVolume");
    function hasDatabaseTable(tableName) {
        const tables = ctx.database?.tables || ctx.model?.tables;
        return !!tables && Object.prototype.hasOwnProperty.call(tables, tableName);
    }
    __name(hasDatabaseTable, "hasDatabaseTable");
    async function resolveUserDisplayNames(userIds, session) {
        const nameMap = /* @__PURE__ */ new Map();
        if (!userIds.length)
            return nameMap;
        if (hasDatabaseTable("username")) {
            try {
                const query = {
                    userId: { $in: userIds }
                };
                if (session?.platform)
                    query.platform = session.platform;
                if (session?.channelId)
                    query.channelId = session.channelId;
                const users = await ctx.database.get("username", query);
                for (const user of users) {
                    if (user.userId && user.username)
                        nameMap.set(user.userId, user.username);
                }
            }
            catch (err) {
                logger.warn("读取 username 表失败，收益排行将使用用户ID。", err);
            }
        }
        if (hasDatabaseTable("deerpipe")) {
            try {
                const rows = await ctx.database.get("deerpipe", { userid: { $in: userIds } });
                for (const row of rows) {
                    if (row.userid && row.username && !nameMap.has(row.userid)) {
                        nameMap.set(row.userid, row.username);
                    }
                }
            }
            catch (err) {
                logger.warn("读取 deerpipe 表失败，收益排行将使用用户ID。", err);
            }
        }
        return nameMap;
    }
    __name(resolveUserDisplayNames, "resolveUserDisplayNames");
    async function recordSellProfit(txn) {
        if (!config.enableProfitTracking)
            return;
        if (!txn?.userId || txn.profit === void 0 || txn.profit === null) {
            logger.warn(`收益追踪: 卖出订单缺少必要字段 ${JSON.stringify(txn)}`);
            return;
        }
        const profit = fmtAmount(Number(txn.profit));
        if (Number.isNaN(profit))
            return;
        const [history] = await ctx.database.get("user_trade_history", { user_id: txn.userId });
        if (history) {
            await ctx.database.set("user_trade_history", { user_id: txn.userId }, {
                uid: txn.uid,
                total_profit: fmtAmount(Number(history.total_profit || 0) + profit),
                total_count: Number(history.total_count || 0) + 1,
                last_trade_at: /* @__PURE__ */ new Date()
            });
        }
        else {
            await ctx.database.create("user_trade_history", {
                user_id: txn.userId,
                uid: txn.uid,
                total_profit: profit,
                total_count: 1,
                last_trade_at: /* @__PURE__ */ new Date()
            });
        }
    }
    __name(recordSellProfit, "recordSellProfit");
    ctx.on("bourse/sell-settled", recordSellProfit);
    async function migrateLegacyMainStock() {
        const legacyHoldings = await ctx.database.get("bourse_holding", { stockId: LEGACY_STOCK_ID });
        for (const holding of legacyHoldings) {
            const [existing] = await ctx.database.get("bourse_holding", {
                userId: holding.userId,
                stockId: DEFAULT_STOCK_ID
            });
            if (existing) {
                await ctx.database.set("bourse_holding", { userId: holding.userId, stockId: DEFAULT_STOCK_ID }, {
                    amount: Number(existing.amount || 0) + Number(holding.amount || 0),
                    totalCost: fmtAmount(Number(existing.totalCost || 0) + Number(holding.totalCost || 0)),
                    uid: existing.uid || holding.uid
                });
            }
            else {
                await ctx.database.create("bourse_holding", {
                    userId: holding.userId,
                    uid: holding.uid,
                    stockId: DEFAULT_STOCK_ID,
                    amount: holding.amount,
                    totalCost: holding.totalCost
                });
            }
            await ctx.database.remove("bourse_holding", {
                userId: holding.userId,
                stockId: LEGACY_STOCK_ID
            });
        }
        await ctx.database.set("bourse_pending", { stockId: LEGACY_STOCK_ID }, { stockId: DEFAULT_STOCK_ID });
        await ctx.database.set("bourse_history", { stockId: LEGACY_STOCK_ID }, { stockId: DEFAULT_STOCK_ID });
    }
    __name(migrateLegacyMainStock, "migrateLegacyMainStock");
    ctx.command("stock.profitrank", "查看累计卖出收益排行", { authority: 1 }).alias("stock.收益排行").action(async ({ session }) => {
        if (!config.enableProfitTracking)
            return "收益追踪未启用。";
        const limit = Math.max(1, Math.min(Number(config.profitRankLimit) || 10, 50));
        let records = await ctx.database.get("user_trade_history", {}, { sort: { total_profit: "desc" }, limit });
        if (!records.length)
            return "暂无卖出收益记录。";
        const userIds = records.map((record) => record.user_id);
        const nameMap = await resolveUserDisplayNames(userIds, session);
        const lines = ["累计卖出收益排行："];
        for (let i = 0; i < records.length; i++) {
            const record = records[i];
            const displayName = nameMap.get(record.user_id) || `用户 ${record.user_id}`;
            const profit = fmtAmount(Number(record.total_profit || 0));
            const count = Number(record.total_count || 0);
            lines.push(`${i + 1}. ${displayName} - ${profit} ${config.currency}（${count} 次）`);
        }
        return lines.join("\n");
    });
    ctx.on("ready", async () => {
        await migrateLegacyMainStock();
        for (const stock of stocks) {
            const runtime = getRuntime(stock.id);
            const history = await ctx.database.get("bourse_history", { stockId: stock.id }, { limit: 1, sort: { time: "desc" } });
            if (history.length > 0) {
                runtime.currentPrice = fmtPrice(history[0].price);
            }
            else {
                await ctx.database.create("bourse_history", {
                    stockId: stock.id,
                    price: runtime.currentPrice,
                    volume: Math.max(1, Number(config.baseVolume) || 1200),
                    time: /* @__PURE__ */ new Date()
                });
            }
        }
        const allHoldings = await ctx.database.get("bourse_holding", {});
        const withoutUid = allHoldings.filter((h2) => !h2.uid);
        if (withoutUid.length > 0) {
            logger.info(`迁移: 发现 ${withoutUid.length} 条持仓记录缺少 uid，开始修复...`);
            const allPending = await ctx.database.get("bourse_pending", {});
            const uidMap = /* @__PURE__ */ new Map();
            for (const p of allPending) {
                if (p.userId && p.uid && !uidMap.has(p.userId)) {
                    uidMap.set(p.userId, p.uid);
                }
            }
            const userTableUidMap = /* @__PURE__ */ new Map();
            try {
                const userTable = ctx.database.tables;
                if (userTable && "user" in userTable) {
                    const allUsers = await ctx.database.get("user", {});
                    for (const u of allUsers) {
                        if (u.id !== void 0 && u.id !== null) {
                            const strId = String(u.id);
                            if (!userTableUidMap.has(strId)) {
                                userTableUidMap.set(strId, Number(u.id));
                            }
                        }
                    }
                }
            }
            catch {
            }
            let fixed = 0;
            for (const h2 of withoutUid) {
                const pendingUid = uidMap.get(h2.userId);
                if (pendingUid) {
                    await ctx.database.set("bourse_holding", { userId: h2.userId, stockId: normalizeStockId(h2.stockId || stockId) }, { uid: pendingUid });
                    fixed++;
                    continue;
                }
                let userUid = userTableUidMap.get(h2.userId);
                if (!userUid) {
                    const numMatch = h2.userId.match(/(\d+)$/);
                    if (numMatch) {
                        userUid = userTableUidMap.get(numMatch[1]);
                    }
                }
                if (userUid) {
                    await ctx.database.set("bourse_holding", { userId: h2.userId, stockId: normalizeStockId(h2.stockId || stockId) }, { uid: userUid });
                    fixed++;
                    continue;
                }
                const numericMatch = h2.userId.match(/(\d+)$/);
                const candidateUid = numericMatch ? Number(numericMatch[1]) : null;
                if (candidateUid && candidateUid > 0) {
                    try {
                        const monRecords = await ctx.database.get("monetary", {
                            uid: candidateUid,
                            currency: config.currency
                        });
                        if (monRecords.length > 0) {
                            await ctx.database.set("bourse_holding", { userId: h2.userId, stockId: normalizeStockId(h2.stockId || stockId) }, { uid: candidateUid });
                            fixed++;
                            logger.info(`迁移: 通过 userId 尾部数字推断 uid=${candidateUid} -> userId=${h2.userId}`);
                            continue;
                        }
                    }
                    catch {
                    }
                }
                logger.warn(`迁移: 无法为用户 ${h2.userId} 解析 uid，将在首次买入时自动修复`);
            }
            if (fixed > 0) {
                logger.info(`迁移: 成功修复 ${fixed}/${withoutUid.length} 条记录`);
            }
        }
    });
    let __testNow = null;
    ctx.setInterval(async () => {
        const isOpen = await isMarketOpen();
        for (const stock of stocks) {
            const runtime = getRuntime(stock.id);
            if (isOpen && !runtime.wasMarketOpen) {
                runtime.dailyOpenPrice = runtime.currentPrice;
            }
            runtime.wasMarketOpen = isOpen;
        }
        if (!isOpen)
            return;
        for (const stock of stocks) {
            await updatePrice(stock.id);
        }
        await processPendingTransactions();
        await checkAndExecuteDividend();
        for (const stock of stocks) {
            await checkAndTriggerAutoCompanyNews(stock.id);
            await checkAndTriggerDealer(stock.id);
        }
        const oneMonthAgo = new Date(Date.now() - 30 * 24 * 3600 * 1e3);
        await ctx.database.remove("bourse_history", {
            time: { $lt: oneMonthAgo }
        });
    }, 2 * 60 * 1e3);
    async function isMarketOpen(stockInput) {
        if (config.marketStatus === "open")
            return true;
        if (config.marketStatus === "close")
            return false;
        const state = await getMacroState(stockInput || stockId);
        if (state && state.marketOpenStatus) {
            if (state.marketOpenStatus === "open")
                return true;
            if (state.marketOpenStatus === "close")
                return false;
        }
        const now = /* @__PURE__ */ new Date();
        const day = now.getDay();
        const hour = now.getHours();
        if (config.tradingDayMode === "weekday" && (day === 0 || day === 6))
            return false;
        if (hour < config.openHour || hour >= config.closeHour)
            return false;
        return true;
    }
    __name(isMarketOpen, "isMarketOpen");
    async function getCashBalance(uid, currency) {
        if (uid === void 0 || uid === null || typeof uid !== "number" || Number.isNaN(uid)) {
            logger.warn(`getCashBalance: 无效的uid: ${uid}`);
            return 0;
        }
        try {
            const records = await ctx.database.get("monetary", { uid, currency });
            logger.info(`getCashBalance: uid=${uid}, currency=${currency}, records=${JSON.stringify(records)}`);
            if (records && records.length > 0) {
                const value = Number(records[0].value || 0);
                return Number.isNaN(value) ? 0 : value;
            }
            return 0;
        }
        catch (err) {
            logger.error(`getCashBalance 失败: uid=${uid}, currency=${currency}`, err);
            return 0;
        }
    }
    __name(getCashBalance, "getCashBalance");
    async function changeCashBalance(uid, currency, delta) {
        if (uid === void 0 || uid === null || typeof uid !== "number" || Number.isNaN(uid)) {
            logger.warn(`changeCashBalance: 无效的uid: ${uid}`);
            return false;
        }
        try {
            const records = await ctx.database.get("monetary", { uid, currency });
            if (!records || records.length === 0) {
                if (delta < 0)
                    return false;
                try {
                    await ctx.database.create("monetary", {
                        uid,
                        currency,
                        value: delta
                    });
                    logger.info(`changeCashBalance: 创建新记录 uid=${uid}, currency=${currency}, value=${delta}`);
                    return true;
                }
                catch (createErr) {
                    logger.error(`changeCashBalance 创建记录失败:`, createErr);
                    return false;
                }
            }
            const current = Number(records[0].value || 0);
            const newValue = fmtAmount(current + delta);
            if (newValue < 0) {
                logger.warn(`changeCashBalance: 余额不足 current=${current}, delta=${delta}`);
                return false;
            }
            await ctx.database.set("monetary", { uid, currency }, { value: newValue });
            logger.info(`changeCashBalance: uid=${uid}, currency=${currency}, ${current} -> ${newValue}`);
            return true;
        }
        catch (err) {
            logger.error(`changeCashBalance 失败: uid=${uid}, currency=${currency}, delta=${delta}`, err);
            return false;
        }
    }
    __name(changeCashBalance, "changeCashBalance");
    async function getBankDemandBalance(uid, currency) {
        if (uid === void 0 || uid === null || typeof uid !== "number" || Number.isNaN(uid))
            return 0;
        try {
            const tables = ctx.database.tables;
            if (!tables || !("monetary_bank_int" in tables)) {
                logger.info("getBankDemandBalance: monetary_bank_int 表不存在");
                return 0;
            }
            const records = await ctx.database.get("monetary_bank_int", {
                uid,
                currency,
                type: "demand"
            });
            logger.info(`getBankDemandBalance: uid=${uid}, currency=${currency}, records=${records.length}`);
            let total = 0;
            for (const record of records) {
                total += Number(record.amount || 0);
            }
            return total;
        }
        catch (err) {
            logger.warn(`getBankDemandBalance 失败: uid=${uid}`, err);
            return 0;
        }
    }
    __name(getBankDemandBalance, "getBankDemandBalance");
    async function deductBankDemand(uid, currency, amount) {
        if (uid === void 0 || uid === null || typeof uid !== "number" || Number.isNaN(uid) || amount <= 0)
            return false;
        try {
            const tables = ctx.database.tables;
            if (!tables || !("monetary_bank_int" in tables))
                return false;
            const demandRecords = await ctx.database.select("monetary_bank_int").where({ uid, currency, type: "demand" }).orderBy("settlementDate", "asc").execute();
            let remaining = fmtAmount(amount);
            for (const record of demandRecords) {
                if (remaining <= 0)
                    break;
                if (record.amount <= remaining) {
                    remaining = fmtAmount(remaining - record.amount);
                    await ctx.database.remove("monetary_bank_int", { id: record.id });
                }
                else {
                    const newAmount = fmtAmount(record.amount - remaining);
                    await ctx.database.set("monetary_bank_int", { id: record.id }, { amount: newAmount });
                    remaining = 0;
                }
            }
            logger.info(`deductBankDemand: uid=${uid}, amount=${amount}, remaining=${remaining}`);
            return remaining === 0;
        }
        catch (err) {
            logger.error(`deductBankDemand 失败:`, err);
            return false;
        }
    }
    __name(deductBankDemand, "deductBankDemand");
    async function pay(uid, cost, currency) {
        logger.info(`pay: uid=${uid}, cost=${cost}, currency=${currency}`);
        const cash = await getCashBalance(uid, currency);
        const bankDemand = await getBankDemandBalance(uid, currency);
        logger.info(`pay: 现金=${cash}, 活期=${bankDemand}, 需要=${cost}`);
        if (cash + bankDemand < cost) {
            const msg = `资金不足！需要 ${cost.toFixed(2)}，当前现金 ${cash.toFixed(2)} + 活期 ${bankDemand.toFixed(2)}`;
            logger.warn(`pay 失败: ${msg}, uid=${uid}`);
            return { success: false, msg };
        }
        let remainingCost = fmtAmount(cost);
        const cashDeduct = fmtAmount(Math.min(cash, remainingCost));
        if (cashDeduct > 0) {
            const success = await changeCashBalance(uid, currency, -cashDeduct);
            if (!success) {
                logger.error(`pay 失败: 扣除现金失败 uid=${uid}, cost=${cashDeduct}`);
                return { success: false, msg: "扣除现金失败，请重试" };
            }
            remainingCost = fmtAmount(remainingCost - cashDeduct);
        }
        if (remainingCost > 0) {
            const success = await deductBankDemand(uid, currency, remainingCost);
            if (!success) {
                logger.error(`pay 失败: 银行活期扣款失败 uid=${uid}, cost=${remainingCost}`);
                if (cashDeduct > 0)
                    await changeCashBalance(uid, currency, cashDeduct);
                return { success: false, msg: "银行活期扣款失败" };
            }
        }
        return { success: true };
    }
    __name(pay, "pay");
    async function sendBroadcast(channels, message, label) {
        if (!channels || channels.length === 0)
            return;
        for (const raw of channels) {
            const target = parseChannelTarget(raw);
            if (!target) {
                logger.warn(`${label}: 无效频道配置 ${raw}`);
                continue;
            }
            const bot = target.platform ? ctx.bots.find((b) => b.platform === target.platform) : ctx.bots[0];
            if (!bot) {
                logger.warn(`${label}: 未找到可用 bot (${raw})`);
                continue;
            }
            try {
                await bot.sendMessage(target.channelId, message);
            }
            catch (err) {
                logger.warn(`${label}: 发送失败 channel=${raw}`, err);
            }
        }
    }
    __name(sendBroadcast, "sendBroadcast");
    async function broadcastMacroNews(stockInput, targetPrice, basePrice, options) {
        const stock = resolveStock(stockInput) || defaultStock;
        const deviation = (targetPrice - basePrice) / basePrice;
        const neutral = options?.newsType === "neutral";
        if (!neutral && Math.abs(deviation) < config.newsDeviationThreshold)
            return;
        const manual = Boolean(options?.manual);
        let newsPool;
        if (neutral) {
            newsPool = resolveStockNewsPool(stock.id, manual ? ["manualVolatileNews", "volatileNews"] : ["volatileNews", "manualVolatileNews"], [config.manualVolatileNews]);
        }
        else if (deviation > 0) {
            newsPool = resolveStockNewsPool(stock.id, manual ? ["manualPositiveNews", "positiveNews"] : ["positiveNews", "manualPositiveNews"], manual ? [config.manualPositiveNews, config.positiveNews] : [config.positiveNews]);
        }
        else {
            newsPool = resolveStockNewsPool(stock.id, manual ? ["manualNegativeNews", "negativeNews"] : ["negativeNews", "manualNegativeNews"], manual ? [config.manualNegativeNews, config.negativeNews] : [config.negativeNews]);
        }
        const selected = pickWeighted(newsPool);
        if (!selected)
            return;
        const newsText = formatNewsText(selected.text, {
            stockName: stock.name,
            currentPrice: basePrice,
            targetPrice,
            changePercent: deviation * 100,
            hours: options?.hours || 0,
            direction: neutral ? "震荡" : deviation > 0 ? "上升" : "下调"
        });
        logger.info(`触发宏观新闻播报: ${newsText} (偏离度=${(deviation * 100).toFixed(2)}%)`);
        const message = config.showNewsMarketData
            ? `${newsText}\n（当前价 ${Number(basePrice.toFixed(2))}，预期${neutral ? "震荡" : deviation > 0 ? "上修" : "下调"} ${Math.abs(deviation * 100).toFixed(2)}%）`
            : newsText;
        await sendBroadcast(config.broadcastChannels, message, "新闻播报");
    }
    __name(broadcastMacroNews, "broadcastMacroNews");
    function formatNewsText(text, values) {
        return String(text || "")
            .replace(/\{stockName\}/g, values.stockName)
            .replace(/\{currentPrice\}/g, Number(values.currentPrice.toFixed(2)).toString())
            .replace(/\{targetPrice\}/g, Number(values.targetPrice.toFixed(2)).toString())
            .replace(/\{changePercent\}/g, Number(values.changePercent.toFixed(2)).toString())
            .replace(/\{hours\}/g, String(values.hours || 0))
            .replace(/\{direction\}/g, values.direction);
    }
    __name(formatNewsText, "formatNewsText");
    async function applyNewsDrivenTrend(stockInput, targetPrice, durationHours, reason, options) {
        const runtime = getRuntime(stockInput);
        const targetStockId = runtime.stock.id;
        const currentPrice = runtime.currentPrice;
        const now = __testNow ?? /* @__PURE__ */ new Date();
        const existing = await ctx.database.get("bourse_state", { key: getStateKey(targetStockId) });
        const direction = options?.forceCategory || (targetPrice >= currentPrice ? "bullish" : "bearish");
        const newState = {
            key: getStateKey(targetStockId),
            lastCycleStart: now,
            startPrice: currentPrice,
            targetPrice: fmtPrice(targetPrice),
            trendFactor: 0,
            mode: "manual",
            endTime: new Date(now.getTime() + durationHours * 3600 * 1e3),
            lastAutoNewsDate: options?.autoNews ? now : existing[0]?.lastAutoNewsDate
        };
        if (existing.length === 0) {
            await ctx.database.create("bourse_state", newState);
        }
        else {
            const { key, ...updateFields } = newState;
            await ctx.database.set("bourse_state", { key: getStateKey(targetStockId) }, updateFields);
        }
        switchKLinePattern(targetStockId, reason, targetPrice, 0, direction);
        await broadcastMacroNews(targetStockId, targetPrice, currentPrice, {
            manual: true,
            hours: durationHours,
            newsType: options?.newsType
        });
    }
    __name(applyNewsDrivenTrend, "applyNewsDrivenTrend");
    async function checkAndTriggerAutoCompanyNews(stockInput) {
        if (!config.autoCompanyNewsEnabled)
            return;
        const runtime = getRuntime(stockInput);
        const targetStockId = runtime.stock.id;
        const currentPrice = runtime.currentPrice;
        const now = __testNow ?? /* @__PURE__ */ new Date();
        const intervalDays = Math.max(1, Number(config.autoCompanyNewsIntervalDays) || 2);
        const intervalMs = intervalDays * 24 * 3600 * 1e3;
        let state = await getMacroState(targetStockId);
        if (!state) {
            await ctx.database.create("bourse_state", {
                key: getStateKey(targetStockId),
                lastCycleStart: now,
                startPrice: currentPrice,
                targetPrice: currentPrice,
                trendFactor: 0,
                mode: "auto",
                endTime: new Date(now.getTime() + 7 * 24 * 3600 * 1e3),
                lastAutoNewsDate: now
            });
            return;
        }
        if (!state.lastAutoNewsDate) {
            await ctx.database.set("bourse_state", { key: getStateKey(targetStockId) }, { lastAutoNewsDate: now });
            return;
        }
        const lastDate = new Date(state.lastAutoNewsDate);
        if (now.getTime() - lastDate.getTime() < intervalMs)
            return;
        const volatileRate = Math.max(0, Math.min(1, Number(config.autoCompanyNewsVolatileRate) || 0.15));
        const newsRoll = Math.random();
        const neutral = newsRoll < volatileRate;
        const basePositiveRate = Math.max(0, Math.min(1, Number(config.autoCompanyNewsPositiveRate) || 0.55));
        const anchorDeviation = config.priceStabilizerEnabled ? getAnchorDeviation(targetStockId) : 0;
        const adjustedPositiveRate = clampNumber(basePositiveRate + clampNumber(anchorDeviation * 0.45, -0.3, 0.3), 0.15, 0.85);
        let direction = neutral ? 0 : Math.random() < adjustedPositiveRate ? 1 : -1;
        if (direction < 0 && config.priceStabilizerEnabled && shouldProtectLowPrice(targetStockId)) {
            direction = Math.random() < 0.7 ? 1 : 0;
        }
        const minPercent = Math.max(Number(config.newsDeviationThreshold || 0) * 100 + 1, Number(config.autoCompanyNewsMinMovePercent) || 16);
        const maxPercent = Math.max(minPercent, Number(config.autoCompanyNewsMaxMovePercent) || 28);
        const effectiveNeutral = neutral || direction === 0;
        const movePercent = effectiveNeutral ? Math.max(2, Math.min(8, minPercent / 2)) : minPercent + Math.random() * (maxPercent - minPercent);
        const neutralDirection = Math.random() < 0.5 ? 1 : -1;
        const rawTarget = currentPrice * (1 + (effectiveNeutral ? neutralDirection : direction) * movePercent / 100);
        const dayBase = runtime.dailyOpenPrice ?? currentPrice;
        const upper = Math.min(currentPrice * 1.5, dayBase * 1.5);
        const lower = Math.max(currentPrice * 0.5, dayBase * 0.5);
        const targetPrice = Math.max(lower, Math.min(upper, rawTarget));
        const durationHours = Math.max(1, Math.min(72, Number(config.autoCompanyNewsEffectHours) || 12));
        await applyNewsDrivenTrend(targetStockId, targetPrice, durationHours, "自动公司新闻", {
            autoNews: true,
            newsType: effectiveNeutral ? "neutral" : void 0,
            forceCategory: effectiveNeutral ? "neutral" : void 0
        });
        logger.info(`自动公司新闻触发: direction=${effectiveNeutral ? "neutral" : direction > 0 ? "positive" : "negative"}, target=${targetPrice.toFixed(2)}, duration=${durationHours}h`);
    }
    __name(checkAndTriggerAutoCompanyNews, "checkAndTriggerAutoCompanyNews");
    const dealerEvents = [
        { type: "accumulate", direction: 1, category: "bullish", text: "【市场传闻】{stockName} 盘中出现神秘买盘，疑似有资金正在悄悄吸筹。" },
        { type: "pump", direction: 1, category: "bullish", text: "【异动观察】{stockName} 突然放量拉升，市场情绪明显升温。" },
        { type: "wash", direction: -1, category: "bearish", text: "【市场传闻】{stockName} 出现快速洗盘，部分短线筹码被震出。" },
        { type: "smash", direction: -1, category: "bearish", text: "【异动观察】{stockName} 遭遇大单砸盘，盘口波动加剧。" },
        { type: "support", direction: 1, category: "bullish", text: "【盘口观察】{stockName} 下方疑似有资金护盘，跌势暂缓。" },
        { type: "distribution", direction: -1, category: "bearish", text: "【市场传闻】{stockName} 高位出现密集换手，疑似有资金正在出货。" }
    ];
    function selectDealerEvent(stockInput) {
        if (!config.priceStabilizerEnabled) {
            return dealerEvents[Math.floor(Math.random() * dealerEvents.length)];
        }
        const anchorDeviation = getAnchorDeviation(stockInput);
        const lowProtection = shouldProtectLowPrice(stockInput);
        const weighted = dealerEvents.map((event) => {
            let weight = 1;
            if (event.direction < 0 && anchorDeviation > 0) {
                weight *= lowProtection ? 0.12 : Math.max(0.35, 1 - anchorDeviation * 0.65);
            }
            if (event.direction > 0 && anchorDeviation < 0) {
                weight *= Math.max(0.35, 1 + anchorDeviation * 0.45);
            }
            if (event.type === "support" && anchorDeviation > 0)
                weight *= lowProtection ? 3 : 1.6;
            if (event.type === "accumulate" && anchorDeviation > 0)
                weight *= lowProtection ? 2.2 : 1.4;
            return { event, weight };
        });
        const total = weighted.reduce((sum, item) => sum + item.weight, 0);
        let roll = Math.random() * total;
        for (const item of weighted) {
            roll -= item.weight;
            if (roll <= 0)
                return item.event;
        }
        return weighted[weighted.length - 1].event;
    }
    __name(selectDealerEvent, "selectDealerEvent");
    async function checkAndTriggerDealer(stockInput) {
        if (!config.dealerEnabled)
            return;
        const runtime = getRuntime(stockInput);
        const targetStockId = runtime.stock.id;
        const now = __testNow ?? /* @__PURE__ */ new Date();
        const intervalHours = Math.max(1, Number(config.dealerIntervalHours) || 12);
        const intervalMs = intervalHours * 3600 * 1e3;
        let state = await getMacroState(targetStockId);
        if (!state) {
            await upsertMacroState(targetStockId, {
                lastCycleStart: now,
                startPrice: runtime.currentPrice,
                targetPrice: runtime.currentPrice,
                trendFactor: 0,
                mode: "auto",
                endTime: new Date(now.getTime() + 7 * 24 * 3600 * 1e3),
                lastDealerDate: now
            });
            return;
        }
        if (!state.lastDealerDate) {
            await ctx.database.set("bourse_state", { key: getStateKey(targetStockId) }, { lastDealerDate: now });
            return;
        }
        const lastDate = new Date(state.lastDealerDate);
        if (now.getTime() - lastDate.getTime() < intervalMs)
            return;
        const event = selectDealerEvent(targetStockId);
        const minPercent = Math.max(1, Number(config.dealerIntensityMinPercent) || 3);
        const maxPercent = Math.max(minPercent, Number(config.dealerIntensityMaxPercent) || 12);
        const movePercent = minPercent + Math.random() * (maxPercent - minPercent);
        const targetPrice = fmtPrice(Math.max(1, runtime.currentPrice * (1 + event.direction * movePercent / 100)));
        await applyNewsDrivenTrend(targetStockId, targetPrice, Math.max(1, Number(config.dealerEffectHours) || 4), "系统庄家", {
            manual: true,
            newsType: void 0,
            forceCategory: event.category
        });
        await ctx.database.set("bourse_state", { key: getStateKey(targetStockId) }, { lastDealerDate: now });
        const dealerText = resolveDealerNewsText(targetStockId, event);
        const message = formatNewsText(dealerText, {
            stockName: runtime.stock.name,
            currentPrice: runtime.currentPrice,
            targetPrice,
            changePercent: (targetPrice - runtime.currentPrice) / runtime.currentPrice * 100,
            hours: config.dealerEffectHours,
            direction: event.direction > 0 ? "上升" : "下调"
        });
        await sendBroadcast(config.broadcastChannels, message, "庄家播报");
        logger.info(`系统庄家触发: stock=${targetStockId}, type=${event.type}, target=${targetPrice}`);
    }
    __name(checkAndTriggerDealer, "checkAndTriggerDealer");
    const patternsByCategory = {
        bullish: [],
        bearish: [],
        neutral: []
    };
    for (const [name2, pattern] of Object.entries(kLinePatterns)) {
        patternsByCategory[pattern.category].push(name2);
    }
    function selectPatternByExpectation(expectedPrice, curPrice, cycleProgress) {
        const deviation = (expectedPrice - curPrice) / curPrice;
        let bullishProb = 0.33, bearishProb = 0.33, neutralProb = 0.34;
        const deviationThreshold = 0.05;
        if (Math.abs(deviation) > deviationThreshold) {
            const adjustmentStrength = Math.min(Math.abs(deviation) / 0.3, 1);
            const maxBias = config.biasMax;
            if (deviation > 0) {
                bullishProb = 0.33 + adjustmentStrength * maxBias;
                bearishProb = 0.33 - adjustmentStrength * maxBias * 0.7;
                neutralProb = 1 - bullishProb - bearishProb;
            }
            else {
                bearishProb = 0.33 + adjustmentStrength * maxBias;
                bullishProb = 0.33 - adjustmentStrength * maxBias * 0.7;
                neutralProb = 1 - bullishProb - bearishProb;
            }
        }
        else {
            neutralProb = 0.5;
            bullishProb = 0.25;
            bearishProb = 0.25;
        }
        if (cycleProgress > 0.8) {
            const endBoost = (cycleProgress - 0.8) / 0.2 * 0.2;
            if (deviation > 0)
                bullishProb += endBoost;
            else if (deviation < 0)
                bearishProb += endBoost;
            const total = bullishProb + bearishProb + neutralProb;
            bullishProb /= total;
            bearishProb /= total;
            neutralProb /= total;
        }
        const rand = Math.random();
        let category;
        if (rand < bullishProb)
            category = "bullish";
        else if (rand < bullishProb + bearishProb)
            category = "bearish";
        else
            category = "neutral";
        const patterns = patternsByCategory[category];
        const selected = patterns[Math.floor(Math.random() * patterns.length)];
        logger.info(`selectPatternByExpectation: deviation=${(deviation * 100).toFixed(2)}%, selected=${category}/${selected}`);
        return selected;
    }
    __name(selectPatternByExpectation, "selectPatternByExpectation");
    function selectPatternFromCategory(category) {
        const patterns = patternsByCategory[category] || patternNames;
        return patterns[Math.floor(Math.random() * patterns.length)];
    }
    __name(selectPatternFromCategory, "selectPatternFromCategory");
    function switchKLinePattern(stockInput, reason, expectedPrice, cycleProgress, forceCategory) {
        const runtime = getRuntime(stockInput);
        const oldPattern = runtime.currentPattern;
        if (forceCategory) {
            runtime.currentPattern = selectPatternFromCategory(forceCategory);
        }
        else if (expectedPrice !== void 0 && cycleProgress !== void 0) {
            runtime.currentPattern = selectPatternByExpectation(expectedPrice, runtime.currentPrice, cycleProgress);
        }
        else {
            runtime.currentPattern = patternNames[Math.floor(Math.random() * patternNames.length)];
        }
        runtime.patternStartPrice = runtime.currentPrice;
        const now = /* @__PURE__ */ new Date();
        runtime.lastPatternSwitchTime = now;
        const minDuration = 1 * 3600 * 1e3;
        const randomDuration = Math.random() * 5 * 3600 * 1e3;
        runtime.nextPatternSwitchTime = new Date(now.getTime() + minDuration + randomDuration);
        const oldInfo = kLinePatterns[oldPattern];
        const newInfo = kLinePatterns[runtime.currentPattern];
        logger.info(`${runtime.stock.id} ${reason}切换K线模型: ${oldInfo?.name || oldPattern} -> ${newInfo.name}(${runtime.currentPattern}), 下次随机切换: ${runtime.nextPatternSwitchTime.toLocaleString()}`);
    }
    __name(switchKLinePattern, "switchKLinePattern");
    async function updatePrice(stockInput = stockId) {
        const runtime = getRuntime(stockInput);
        const targetStockId = runtime.stock.id;
        let currentPrice = runtime.currentPrice;
        let state = await getMacroState(targetStockId);
        const now = __testNow ?? /* @__PURE__ */ new Date();
        if (state) {
            if (!state.lastCycleStart)
                state.lastCycleStart = new Date(Date.now() - 7 * 24 * 3600 * 1e3);
            if (!(state.lastCycleStart instanceof Date))
                state.lastCycleStart = new Date(state.lastCycleStart);
            if (!state.endTime)
                state.endTime = new Date(state.lastCycleStart.getTime() + 7 * 24 * 3600 * 1e3);
            if (!(state.endTime instanceof Date))
                state.endTime = new Date(state.endTime);
        }
        let needNewState = false;
        if (!state) {
            needNewState = true;
        }
        else {
            const endTime = state.endTime || new Date(state.lastCycleStart.getTime() + 7 * 24 * 3600 * 1e3);
            if (now > endTime) {
                if (state.mode === "manual" && config.manualControlSettleToTarget) {
                    currentPrice = fmtPrice(Math.max(1, Number(state.targetPrice) || currentPrice));
                    runtime.currentPrice = currentPrice;
                }
                needNewState = true;
            }
        }
        const createAutoState = /* @__PURE__ */ __name(async () => {
            let endTime;
            if (config.fixedUpdateTime) {
                endTime = new Date(now);
                endTime.setHours(config.fixedUpdateHour, 0, 0, 0);
                if (endTime <= now) {
                    endTime.setDate(endTime.getDate() + 1);
                }
            }
            else {
                const durationHours = 7 * 24;
                endTime = new Date(now.getTime() + durationHours * 3600 * 1e3);
            }
            const fluctuation = 0.22;
            const anchorDeviation = config.priceStabilizerEnabled ? getAnchorDeviation(targetStockId) : 0;
            const anchorBias = clampNumber(anchorDeviation * 0.35, -0.18, 0.18);
            const targetRatio = 1 + anchorBias + (Math.random() * 2 - 1) * fluctuation;
            let targetPrice2 = currentPrice * targetRatio;
            targetPrice2 = Math.max(currentPrice * 0.5, Math.min(currentPrice * 1.5, targetPrice2));
            const newState = {
                key: getStateKey(targetStockId),
                lastCycleStart: now,
                startPrice: currentPrice,
                targetPrice: targetPrice2,
                trendFactor: 0,
                // 不再使用线性趋势因子
                mode: "auto",
                endTime
            };
            await upsertMacroState(targetStockId, newState);
            state = newState;
        }, "createAutoState");
        if (needNewState) {
            await createAutoState();
            await broadcastMacroNews(targetStockId, state.targetPrice, currentPrice);
        }
        const basePrice = state.startPrice;
        const targetPrice = state.targetPrice;
        const totalDuration = state.endTime.getTime() - state.lastCycleStart.getTime();
        const elapsed = now.getTime() - state.lastCycleStart.getTime();
        const cycleProgress = Math.max(0, Math.min(1, elapsed / totalDuration));
        const timeSinceLastSwitch = now.getTime() - runtime.lastPatternSwitchTime.getTime();
        const forceSwitchDuration = 30 * 3600 * 1e3;
        if (now >= runtime.nextPatternSwitchTime || timeSinceLastSwitch > forceSwitchDuration) {
            switchKLinePattern(targetStockId, "随机时间", targetPrice, cycleProgress);
        }
        const patternDuration = runtime.nextPatternSwitchTime.getTime() - runtime.lastPatternSwitchTime.getTime();
        const patternElapsed = now.getTime() - runtime.lastPatternSwitchTime.getTime();
        const patternProgress = Math.max(0, Math.min(1, patternElapsed / patternDuration));
        const pattern = kLinePatterns[runtime.currentPattern];
        if (!pattern) {
            logger.warn(`updatePrice: 未知的K线模型 ${runtime.currentPattern}`);
            return;
        }
        const patternValue = pattern.fn(patternProgress);
        const prevPatternValue = pattern.fn(Math.max(0, patternProgress - 0.02));
        const patternDelta = patternValue - prevPatternValue;
        const deviation = (targetPrice - currentPrice) / currentPrice;
        const deviationMultiplier = 1 + Math.abs(deviation) * 2;
        let patternReturn = patternDelta * 0.15 * deviationMultiplier;
        const trackPrice = basePrice + (targetPrice - basePrice) * cycleProgress;
        const trackDeviation = (trackPrice - currentPrice) / currentPrice;
        const isManualControl = state.mode === "manual";
        const controlDirection = Math.sign(targetPrice - basePrice);
        if (isManualControl && controlDirection !== 0) {
            const adversePattern = controlDirection > 0 ? patternReturn < 0 : patternReturn > 0;
            patternReturn *= adversePattern ? 0.25 : 0.75;
        }
        const endPhaseBoost = cycleProgress > 0.8 ? (cycleProgress - 0.8) / 0.2 * (isManualControl ? 0.12 : 0.05) : 0;
        const reversionStrength = (isManualControl ? 0.1 : 0.02) + endPhaseBoost;
        const reversionReturn = trackDeviation * reversionStrength;
        const u1 = Math.max(1e-6, Math.random());
        const u2 = Math.random();
        const normalRandom = Math.sqrt(-2 * Math.log(u1)) * Math.cos(2 * Math.PI * u2);
        const dayStart = new Date(now);
        dayStart.setHours(config.openHour, 0, 0, 0);
        const dayEnd = new Date(now);
        dayEnd.setHours(config.closeHour, 0, 0, 0);
        const dayDuration = dayEnd.getTime() - dayStart.getTime();
        const dayElapsed = now.getTime() - dayStart.getTime();
        const dayProgress = Math.max(0, Math.min(1, dayElapsed / dayDuration));
        const morningVol = Math.exp(-8 * dayProgress);
        const afternoonVol = Math.exp(-8 * (1 - dayProgress));
        const volatility = 0.3 + morningVol * 0.5 + afternoonVol * 0.4;
        let randomReturn = normalRandom * 65e-4 * volatility;
        if (isManualControl && controlDirection !== 0) {
            const adverseRandom = controlDirection > 0 ? randomReturn < 0 : randomReturn > 0;
            randomReturn *= adverseRandom ? 0.35 : 0.75;
        }
        const pressure = decayTradePressure(targetStockId, now);
        const impactStrength = Math.max(0, Math.min(2, Number(config.tradeImpactStrength) || 0));
        const maxImpactReturn = Math.max(0, Math.min(0.05, Number(config.maxTradeImpactReturn) || 0));
        const tradeImpactReturn = config.enableTradeImpact ? Math.tanh(pressure) * maxImpactReturn * impactStrength : 0;
        const anchorDeviation = getAnchorDeviation(targetStockId);
        const stabilizerStrength = clampNumber(config.priceAnchorPullStrength ?? 0.018, 0, 0.2);
        const stabilizerMax = clampNumber(config.maxPriceStabilizerReturn ?? 0.006, 0, 0.05);
        const stabilizerReturn = config.priceStabilizerEnabled && !isManualControl
            ? clampNumber(anchorDeviation * stabilizerStrength, -stabilizerMax, stabilizerMax)
            : 0;
        let totalReturn = patternReturn + reversionReturn + randomReturn + tradeImpactReturn + stabilizerReturn;
        if (!isManualControl) {
            const maxAutoTickReturn = clampNumber(config.maxAutoTickMovePercent ?? 3.5, 0.5, 20) / 100;
            totalReturn = clampNumber(totalReturn, -maxAutoTickReturn, maxAutoTickReturn);
        }
        let newPrice = currentPrice * (1 + totalReturn);
        if (isManualControl && controlDirection !== 0) {
            const pullStrength = cycleProgress > 0.95 ? 0.85 : cycleProgress > 0.85 ? 0.55 : 0.18 + cycleProgress * 0.22;
            newPrice += (trackPrice - newPrice) * pullStrength;
            const guardBase = Math.min(currentPrice, trackPrice);
            const guardTop = Math.max(currentPrice, trackPrice);
            if (controlDirection > 0) {
                newPrice = Math.max(newPrice, guardBase * 0.995);
            }
            else {
                newPrice = Math.min(newPrice, guardTop * 1.005);
            }
        }
        const dayBase = runtime.dailyOpenPrice ?? basePrice;
        const weekUpper = basePrice * 1.5;
        const weekLower = basePrice * 0.5;
        const dayUpper = dayBase * 1.3;
        const dayLower = dayBase * 0.7;
        let upperLimit = Math.min(weekUpper, dayUpper);
        let lowerLimit = Math.max(weekLower, dayLower);
        if (isManualControl && controlDirection !== 0) {
            const manualMaxMoveRatio = resolveManualControlMaxMoveRatio(config);
            upperLimit = Math.max(upperLimit, basePrice * (1 + manualMaxMoveRatio), targetPrice * 1.02);
            lowerLimit = Math.min(lowerLimit, Math.max(1, basePrice * (1 - manualMaxMoveRatio)), Math.max(1, targetPrice * 0.98));
        }
        if (newPrice > upperLimit * 0.95) {
            const overshoot = (newPrice - upperLimit * 0.95) / (upperLimit * 0.05);
            newPrice = upperLimit * 0.95 + upperLimit * 0.05 * Math.tanh(overshoot);
        }
        if (newPrice < lowerLimit * 1.05) {
            const undershoot = (lowerLimit * 1.05 - newPrice) / (lowerLimit * 0.05);
            newPrice = lowerLimit * 1.05 - lowerLimit * 0.05 * Math.tanh(undershoot);
        }
        newPrice = Math.max(lowerLimit, Math.min(upperLimit, newPrice));
        if (newPrice < 1)
            newPrice = 1;
        newPrice = fmtPrice(newPrice);
        runtime.currentPrice = newPrice;
        const tradeVolume = consumeTradeVolume(targetStockId);
        const baseVolume = Math.max(0, Number(config.baseVolume) || 0);
        const activityMultiplier = 0.45 + volatility + Math.min(2.5, Math.abs(totalReturn) * 160);
        const generatedVolume = Math.round(baseVolume * activityMultiplier);
        const volume = Math.max(0, fmtAmount(generatedVolume + tradeVolume));
        await ctx.database.create("bourse_history", {
            stockId: targetStockId,
            price: newPrice,
            volume,
            time: /* @__PURE__ */ new Date()
        });
    }
    __name(updatePrice, "updatePrice");
    async function capLongPendingOrders(extraQuery = {}) {
        const queueLimitMs = resolveMaxPendingQueueMs(config);
        if (queueLimitMs <= 0)
            return;
        const now = /* @__PURE__ */ new Date();
        const maxEndTime = new Date(now.getTime() + queueLimitMs);
        const pending = await ctx.database.get("bourse_pending", extraQuery);
        for (const order of pending) {
            const endTime = order.endTime instanceof Date ? order.endTime : new Date(order.endTime);
            if (endTime > maxEndTime) {
                await ctx.database.set("bourse_pending", { id: order.id }, { endTime: maxEndTime });
            }
        }
    }
    __name(capLongPendingOrders, "capLongPendingOrders");
    async function processPendingTransactions() {
        const now = /* @__PURE__ */ new Date();
        await capLongPendingOrders();
        const pending = await ctx.database.get("bourse_pending", {
            endTime: { $lte: now }
        });
        for (const txn of pending) {
            const txnStockId = normalizeStockId(txn.stockId || stockId);
            if (txn.type === "buy") {
                const holding = await ctx.database.get("bourse_holding", {
                    userId: txn.userId,
                    stockId: txnStockId
                });
                if (holding.length === 0) {
                    await ctx.database.create("bourse_holding", {
                        userId: txn.userId,
                        uid: txn.uid,
                        stockId: txnStockId,
                        amount: txn.amount,
                        totalCost: fmtAmount(txn.cost)
                    });
                }
                else {
                    let existingCost = holding[0].totalCost;
                    if (!existingCost || existingCost <= 0) {
                        existingCost = fmtAmount(holding[0].amount * txn.price);
                        logger.info(`processPendingTransactions: 旧持仓无成本记录，使用交易价格估算: ${holding[0].amount}股 * ${txn.price} = ${existingCost}`);
                    }
                    const newTotalCost = fmtAmount(existingCost + txn.cost);
                    await ctx.database.set("bourse_holding", { userId: txn.userId, stockId: txnStockId }, {
                        amount: holding[0].amount + txn.amount,
                        totalCost: newTotalCost,
                        uid: txn.uid
                        // 确保 uid 始终是最新的
                    });
                }
            }
            else if (txn.type === "sell") {
                if (txn.uid !== void 0 && txn.uid !== null && typeof txn.uid === "number" && !Number.isNaN(txn.uid)) {
                    const amount = fmtAmount(txn.cost);
                    const success = await changeCashBalance(txn.uid, config.currency, amount);
                    if (!success) {
                        logger.error(`processPendingTransactions 失败: 卖出结算充值失败 txn.id=${txn.id}, uid=${txn.uid}, amount=${amount}`);
                    }
                    else {
                        const buyCost = Number(txn.buyCost || 0);
                        const profit = buyCost > 0 ? fmtAmount(amount - buyCost) : 0;
                        ctx.emit("bourse/sell-settled", {
                            id: txn.id,
                            userId: txn.userId,
                            uid: txn.uid,
                            stockId: txn.stockId,
                            type: "sell",
                            amount: txn.amount,
                            price: txn.price,
                            cost: amount,
                            buyCost,
                            profit,
                            startTime: txn.startTime,
                            endTime: txn.endTime
                        });
                    }
                }
                else {
                    logger.warn(`processPendingTransactions 警告: 卖出订单缺少有效uid, txn.id=${txn.id}`);
                }
            }
            await ctx.database.remove("bourse_pending", { id: txn.id });
        }
    }
    __name(processPendingTransactions, "processPendingTransactions");
    async function checkAndExecuteDividend() {
        const now = __testNow ?? /* @__PURE__ */ new Date();
        const intervalMs = config.dividendIntervalDays * 24 * 3600 * 1e3;
        for (const stock of stocks) {
            const runtime = getRuntime(stock.id);
            let state = await getMacroState(stock.id);
            if (state && state.lastDividendDate) {
                const lastDate = new Date(state.lastDividendDate);
                if (now.getTime() - lastDate.getTime() < intervalMs)
                    continue;
            }
            else {
                await upsertMacroState(stock.id, {
                    lastCycleStart: new Date(Date.now() - 7 * 24 * 3600 * 1e3),
                    startPrice: runtime.currentPrice,
                    targetPrice: runtime.currentPrice,
                    trendFactor: 0,
                    mode: "auto",
                    endTime: new Date(Date.now() + 7 * 24 * 3600 * 1e3),
                    lastDividendDate: now
                });
                logger.info(`分红引擎: ${stock.id} 首次初始化，将在下个周期执行首次分红`);
                continue;
            }
            const allHoldings = await ctx.database.get("bourse_holding", { stockId: stock.id });
            const totalHoldings = allHoldings.reduce((sum, h2) => sum + Number(h2.amount || 0), 0);
            if (allHoldings.length === 0 || totalHoldings === 0) {
                await ctx.database.set("bourse_state", { key: getStateKey(stock.id) }, { lastDividendDate: now });
                logger.info(`分红引擎: ${stock.id} 无持仓记录，跳过本次分红`);
                continue;
            }
            const currentPrice = runtime.currentPrice;
            const totalMarketValue = fmtAmount(totalHoldings * currentPrice);
            const totalCost = fmtAmount(allHoldings.reduce((sum, h2) => sum + Number(h2.totalCost || 0), 0));
            const totalProfit = fmtAmount(totalMarketValue - totalCost);
            const edpr = totalMarketValue > 0 ? totalProfit / totalMarketValue : 0;
            if (edpr <= 0) {
                await ctx.database.set("bourse_state", { key: getStateKey(stock.id) }, { lastDividendDate: now });
                logger.info(`分红引擎: ${stock.id} 亏损（EDPR=${(edpr * 100).toFixed(2)}%），跳过本次分红`);
                continue;
            }
            const priceDropRate = edpr;
            const effectiveDividendRate = Math.min(edpr, config.maxDividendRate);
            let totalDividendPaid = 0;
            let successCount = 0;
            let failCount = 0;
            const successRecords = [];
            for (const holding of allHoldings) {
                const dividendAmount = fmtAmount(holding.amount * effectiveDividendRate * currentPrice);
                if (dividendAmount <= 0)
                    continue;
                if (!holding.uid) {
                    failCount++;
                    logger.warn(`分红引擎: ${stock.id} 用户 ${holding.userId} 缺少 uid`);
                    continue;
                }
                const success = await changeCashBalance(holding.uid, config.currency, dividendAmount);
                if (success) {
                    totalDividendPaid += dividendAmount;
                    successCount++;
                    successRecords.push({ userId: holding.userId, amount: dividendAmount });
                }
                else
                    failCount++;
            }
            if (config.dividendBroadcastChannels && config.dividendBroadcastChannels.length > 0 && successCount > 0) {
                const summary = `【分红播报】${stock.name}（${stock.id}）参与人数: ${successCount} | 派息率: ${(effectiveDividendRate * 100).toFixed(2)}% | 总派息: ${totalDividendPaid.toFixed(2)} ${config.currency}`;
                await sendBroadcast(config.dividendBroadcastChannels, summary, "分红播报");
                const detailLines = successRecords.map((record) => {
                    const ratio = totalDividendPaid > 0 ? record.amount / totalDividendPaid * 100 : 0;
                    return `- ${record.userId}：占比 ${ratio.toFixed(2)}% | ${record.amount.toFixed(2)} ${config.currency}`;
                });
                for (const chunk of chunkLines("【分红明细】", detailLines, 10)) {
                    await sendBroadcast(config.dividendBroadcastChannels, chunk, "分红明细");
                }
            }
            const oldPrice = runtime.currentPrice;
            runtime.currentPrice = fmtPrice(Math.max(1, runtime.currentPrice * (1 - priceDropRate)));
            await ctx.database.create("bourse_history", {
                stockId: stock.id,
                price: runtime.currentPrice,
                volume: Math.max(1, Math.round((Number(config.baseVolume) || 1200) * 1.2)),
                time: now
            });
            const targetRatio = 1 + (Math.random() * 2 - 1) * 0.25;
            const newTargetPrice = Math.max(runtime.currentPrice * 0.5, Math.min(runtime.currentPrice * 1.5, runtime.currentPrice * targetRatio));
            const newEndTime = config.fixedUpdateTime ? new Date(now) : new Date(now.getTime() + 7 * 24 * 3600 * 1e3);
            if (config.fixedUpdateTime) {
                newEndTime.setHours(config.fixedUpdateHour, 0, 0, 0);
                if (newEndTime <= now)
                    newEndTime.setDate(newEndTime.getDate() + 1);
            }
            await ctx.database.set("bourse_state", { key: getStateKey(stock.id) }, {
                startPrice: runtime.currentPrice,
                targetPrice: fmtPrice(newTargetPrice),
                lastCycleStart: now,
                endTime: newEndTime,
                lastDividendDate: now
            });
            switchKLinePattern(stock.id, "分红除息");
            logger.info(`分红引擎: ${stock.id} 执行完毕 | 除息前=${oldPrice} -> 除息后=${runtime.currentPrice} | 成功=${successCount} | 失败=${failCount}`);
        }
    }
    __name(checkAndExecuteDividend, "checkAndExecuteDividend");
    async function getPriceHistory(stockInput = stockId, limit = 100) {
        const targetStockId = normalizeStockId(stockInput || stockId);
        const historyData = await ctx.database.get("bourse_history", {
            stockId: targetStockId
        }, {
            sort: { time: "desc" },
            limit
        });
        return historyData.reverse().map((h2) => ({
            time: new Date(h2.time).toLocaleTimeString("zh-CN", {
                hour: "2-digit",
                minute: "2-digit"
            }),
            price: h2.price,
            volume: Number(h2.volume || 0),
            timestamp: new Date(h2.time).getTime()
        }));
    }
    __name(getPriceHistory, "getPriceHistory");
    const setWasMarketOpen = /* @__PURE__ */ __name((value) => {
        for (const runtime of runtimes.values())
            runtime.wasMarketOpen = value;
    }, "setWasMarketOpen");
    const setTestNow = /* @__PURE__ */ __name((value) => {
        __testNow = value;
    }, "setTestNow");
    registerStockCommands({
        ctx,
        config,
        logger,
        stockId,
        stocks,
        resolveStock,
        getStockName,
        getCurrentPrice,
        fmtPrice,
        fmtAmount,
        isMarketOpen,
        getPriceHistory,
        processPendingTransactions,
        capLongPendingOrders,
        renderStockImage,
        renderTradeResultImage,
        renderHoldingImage,
        pay,
        applyTradeImpact
    });
    registerAdminCommands({
        ctx,
        config,
        logger,
        stockId,
        stocks,
        resolveStock,
        getStockName,
        getCurrentPrice,
        getDailyOpenPrice,
        setWasMarketOpen,
        isMarketOpen,
        switchKLinePattern,
        broadcastMacroNews
    });
    registerTestCommands({
        ctx,
        config,
        logger,
        getCurrentPrice,
        setTestNow,
        updatePrice,
        getDailyOpenPrice
    });
}
__name(apply, "apply");
