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
    const { ctx, config, logger: logger2, getCurrentPrice, getDailyOpenPrice, setWasMarketOpen, isMarketOpen, switchKLinePattern, broadcastMacroNews } = deps;
    ctx.command("stock.control <price:number> [hours:number]", "管理员：设置宏观调控目标", { authority: 3 }).action(async ({ session }, price, hours) => {
        if (!price || price <= 0) {
            logger2.warn(`stock.control: 非法目标价格 user=${session.userId}, price=${price}`);
            return "请输入有效的目标价格。";
        }
        const duration = hours || 24;
        const now = /* @__PURE__ */ new Date();
        const endTime = new Date(now.getTime() + duration * 3600 * 1e3);
        const currentPrice = getCurrentPrice();
        const baseStart = currentPrice;
        const dayBase = getDailyOpenPrice() ?? baseStart;
        const upper = Math.min(baseStart * 1.5, dayBase * 1.5);
        const lower = Math.max(baseStart * 0.5, dayBase * 0.5);
        const targetPriceClamped = Math.max(lower, Math.min(upper, price));
        const minutes = duration * 60;
        const trendFactor = (targetPriceClamped - currentPrice) / minutes;
        const newState = {
            key: "macro_state",
            lastCycleStart: now,
            startPrice: currentPrice,
            targetPrice: targetPriceClamped,
            trendFactor,
            mode: "manual",
            endTime
        };
        const existing = await ctx.database.get("bourse_state", {
            key: "macro_state"
        });
        if (existing.length === 0) {
            await ctx.database.create("bourse_state", newState);
        }
        else {
            const { key, ...updateFields } = newState;
            await ctx.database.set("bourse_state", { key: "macro_state" }, updateFields);
        }
        await broadcastMacroNews(targetPriceClamped, currentPrice);
        const hint = targetPriceClamped !== price ? `（已按±50%限幅从${price}调整为${Number(targetPriceClamped.toFixed(2))}）` : "";
        return `宏观调控已设置：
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
        const key = "macro_state";
        const existing = await ctx.database.get("bourse_state", { key });
        if (existing.length === 0) {
            const now = /* @__PURE__ */ new Date();
            await ctx.database.create("bourse_state", {
                key,
                lastCycleStart: now,
                startPrice: config.initialPrice,
                targetPrice: config.initialPrice,
                trendFactor: 0,
                mode: "auto",
                endTime: new Date(now.getTime() + 24 * 3600 * 1e3),
                marketOpenStatus: status
            });
        }
        else {
            await ctx.database.set("bourse_state", { key }, { marketOpenStatus: status });
        }
        if (status === "open" && !wasOpen) {
            switchKLinePattern("管理员开市");
            setWasMarketOpen(true);
        }
        else if (status === "close") {
            setWasMarketOpen(false);
        }
        return `股市状态已设置为: ${status}`;
    });
    ctx.command("stock.pattern", "管理员：强制切换K线模型", { authority: 3 }).action(() => {
        switchKLinePattern("管理员手动");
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
function registerStockCommands(deps) {
    const { ctx, config, logger: logger2, stockId, getCurrentPrice, fmtPrice, fmtAmount, isMarketOpen, getPriceHistory, processPendingTransactions, renderStockImage: renderStockImage2, renderTradeResultImage: renderTradeResultImage2, renderHoldingImage: renderHoldingImage2, pay, applyTradeImpact } = deps;
    ctx.command("stock [interval:string]", "查看股市行情").userFields(["id"]).action(async ({ session }, interval) => {
        if (["buy", "sell", "my"].includes(interval)) {
            const parts = session.content.trim().split(/\s+/).slice(2);
            const rest = parts.join(" ");
            return session.execute(`stock.${interval} ${rest}`);
        }
        const marketOpenNow = await isMarketOpen();
        if (!marketOpenNow && !["day", "week"].includes(interval))
            return "股市目前休市中。（开放时间：工作日 " + config.openHour + ":00 - " + config.closeHour + ":00）";
        let history;
        const now = /* @__PURE__ */ new Date();
        let klineOptions;
        let appendCurrent = true;
        if (interval === "day") {
            const todayOpen = new Date(now);
            todayOpen.setHours(config.openHour, 0, 0, 0);
            const isWeekend = now.getDay() === 0 || now.getDay() === 6;
            const hasMarketOpenToday = marketOpenNow || !isWeekend && now >= todayOpen;
            const dayCandleCount = 12;
            if (hasMarketOpenToday) {
                history = await ctx.database.get("bourse_history", { stockId, time: { $gte: todayOpen } }, { sort: { time: "asc" } });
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
                history = await ctx.database.get("bourse_history", { stockId }, { sort: { time: "desc" }, limit: fallbackLimit });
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
            history = await ctx.database.get("bourse_history", { stockId, time: { $gte: weekAgo } }, { sort: { time: "asc" } });
            klineOptions = {
                bucketMs: 14 * 3600 * 1e3,
                candleCount: 12,
                endTimestamp: now.getTime(),
                includeEmpty: true
            };
        }
        else {
            history = await ctx.database.get("bourse_history", { stockId }, {
                limit: 100,
                sort: { time: "desc" }
            });
            history = history.reverse();
        }
        if (history.length === 0) {
            logger2.warn(`stock: 数据库中未找到 ${stockId} 的行情数据`);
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
        const currentPrice = getCurrentPrice();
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
        const img = await renderStockImage2(ctx, logger2, formattedData, config.stockName, viewLabel, currentPrice, high, low, chartType, klineOptions);
        return img;
    });
    ctx.command("stock.buy <amount:number>", "买入股票").userFields(["id"]).action(async ({ session }, amount) => {
        if (!amount || amount <= 0 || !Number.isInteger(amount)) {
            logger2.warn(`stock.buy: 非法买入数量 user=${session.userId}, amount=${amount}`);
            return "请输入有效的购买股数（整数）。";
        }
        if (!await isMarketOpen())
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
        const currentPrice = getCurrentPrice();
        const cost = fmtAmount(currentPrice * amount);
        const payResult = await pay(uid, cost, config.currency);
        if (!payResult.success) {
            logger2.warn(`stock.buy: 支付失败 user=${session.userId}, amount=${amount}, cost=${cost}, reason=${payResult.msg}`);
            return payResult.msg;
        }
        let freezeMinutes = 0;
        if (config.maxFreezeTime > 0) {
            freezeMinutes = cost / config.freezeCostPerMinute;
            if (freezeMinutes > config.maxFreezeTime)
                freezeMinutes = config.maxFreezeTime;
            if (freezeMinutes < config.minFreezeTime)
                freezeMinutes = config.minFreezeTime;
        }
        const freezeMs = freezeMinutes * 60 * 1e3;
        const userPendingOrders = await ctx.database.get("bourse_pending", { userId: visibleUserId, type: "buy" }, { sort: { endTime: "desc" }, limit: 1 });
        let startTime = /* @__PURE__ */ new Date();
        if (userPendingOrders.length > 0) {
            const lastOrderEndTime = userPendingOrders[0].endTime;
            if (lastOrderEndTime > startTime) {
                startTime = lastOrderEndTime;
            }
        }
        const endTime = new Date(startTime.getTime() + freezeMs);
        await ctx.database.create("bourse_pending", {
            userId: visibleUserId,
            uid,
            stockId,
            type: "buy",
            amount,
            price: currentPrice,
            cost,
            startTime,
            endTime
        });
        applyTradeImpact("buy", amount, cost);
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
            const priceHistory2 = await getPriceHistory();
            const newHoldingData = await ctx.database.get("bourse_holding", {
                userId: visibleUserId,
                stockId
            });
            const newHoldingAmount = newHoldingData.length > 0 ? newHoldingData[0].amount : amount;
            return await renderTradeResultImage2(ctx, logger2, "buy", config.stockName, amount, currentPrice, cost, config.currency, priceHistory2, void 0, newHoldingAmount, tradeMeta);
        }
        const priceHistory = await getPriceHistory();
        const existingHolding = await ctx.database.get("bourse_holding", {
            userId: visibleUserId,
            stockId
        });
        const projectedHolding = (existingHolding.length > 0 ? existingHolding[0].amount : 0) + amount;
        return await renderTradeResultImage2(ctx, logger2, "buy", config.stockName, amount, currentPrice, cost, config.currency, priceHistory, void 0, projectedHolding, tradeMeta);
    });
    ctx.command("stock.sell <amount:number>", "卖出股票").userFields(["id"]).action(async ({ session }, amount) => {
        if (!amount || amount <= 0 || !Number.isInteger(amount)) {
            logger2.warn(`stock.sell: 非法卖出数量 user=${session.userId}, amount=${amount}`);
            return "请输入有效的卖出股数。";
        }
        if (!await isMarketOpen())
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
            stockId
        });
        if (holding.length === 0 || holding[0].amount < amount) {
            const currentAmount = holding.length ? holding[0].amount : 0;
            logger2.warn(`stock.sell: 持仓不足 user=${session.userId}, amount=${amount}, current=${currentAmount}`);
            return `持仓不足！当前持有: ${currentAmount} 股。`;
        }
        const currentPrice = getCurrentPrice();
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
                stockId
            });
        }
        else {
            const newTotalCost = fmtAmount(existingTotalCost - soldCost);
            await ctx.database.set("bourse_holding", { userId: visibleUserId, stockId }, {
                amount: newAmount,
                totalCost: Math.max(0, newTotalCost)
            });
        }
        const gain = fmtAmount(currentPrice * amount);
        const feePercent = resolveSellFeePercent(amount, config.sellFeeTiers);
        const fee = feePercent > 0 ? fmtAmount(gain * feePercent / 100) : 0;
        const netGain = fmtAmount(gain - fee);
        let freezeMinutes = 0;
        if (config.maxFreezeTime > 0) {
            freezeMinutes = netGain / config.freezeCostPerMinute;
            if (freezeMinutes > config.maxFreezeTime)
                freezeMinutes = config.maxFreezeTime;
            if (freezeMinutes < config.minFreezeTime)
                freezeMinutes = config.minFreezeTime;
        }
        const freezeMs = freezeMinutes * 60 * 1e3;
        const userPendingOrders = await ctx.database.get("bourse_pending", { userId: visibleUserId, type: "sell" }, { sort: { endTime: "desc" }, limit: 1 });
        let startTime = /* @__PURE__ */ new Date();
        if (userPendingOrders.length > 0) {
            const lastOrderEndTime = userPendingOrders[0].endTime;
            if (lastOrderEndTime > startTime) {
                startTime = lastOrderEndTime;
            }
        }
        const endTime = new Date(startTime.getTime() + freezeMs);
        await ctx.database.create("bourse_pending", {
            userId: visibleUserId,
            uid,
            stockId,
            type: "sell",
            amount,
            price: currentPrice,
            cost: netGain,
            buyCost: soldCost,
            startTime,
            endTime
        });
        applyTradeImpact("sell", amount, gain);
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
            const priceHistory2 = await getPriceHistory();
            return await renderTradeResultImage2(ctx, logger2, "sell", config.stockName, amount, currentPrice, gain, config.currency, priceHistory2, {
                avgBuyPrice: hasCostRecord ? avgCostPerShare : null,
                buyCost: hasCostRecord ? soldCost : null,
                profit,
                profitPercent,
                fee: fee > 0 ? fee : null,
                feePercent: feePercent > 0 ? feePercent : null
            }, void 0, tradeMeta);
        }
        const priceHistory = await getPriceHistory();
        return await renderTradeResultImage2(ctx, logger2, "sell", config.stockName, amount, currentPrice, gain, config.currency, priceHistory, {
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
        const holdings = await ctx.database.get("bourse_holding", { userId });
        const pending = await ctx.database.get("bourse_pending", { userId });
        let holdingData = null;
        const currentPrice = getCurrentPrice();
        const summary = buildHoldingSummary({
            currentPrice,
            holding: holdings.length ? { amount: holdings[0].amount, totalCost: holdings[0].totalCost } : null,
            pending: pending.map((p) => ({
                type: p.type,
                amount: p.amount,
                price: p.price,
                cost: p.cost,
                buyCost: p.buyCost ?? null
            }))
        });
        if (summary) {
            holdingData = {
                stockName: config.stockName,
                amount: summary.amount,
                currentPrice: fmtPrice(currentPrice),
                avgCost: summary.hasCostData ? fmtPrice(summary.avgCost) : null,
                totalCost: summary.hasCostData ? fmtAmount(summary.totalCost) : null,
                marketValue: fmtAmount(summary.marketValue),
                profit: summary.hasCostData ? fmtAmount(summary.profit) : null,
                profitPercent: summary.hasCostData ? Number(summary.profitPercent.toFixed(2)) : null
            };
        }
        const pendingData = pending.map((p) => {
            const timeLeft = Math.max(0, Math.ceil((p.endTime.getTime() - Date.now()) / 1e3));
            const minutes = Math.floor(timeLeft / 60);
            const seconds = timeLeft % 60;
            return {
                type: p.type === "buy" ? "买入" : "卖出",
                typeClass: p.type,
                amount: p.amount,
                price: fmtPrice(p.price),
                cost: fmtAmount(p.cost),
                timeLeft: `${minutes}分${seconds}秒`
            };
        });
        const img = await renderHoldingImage2(ctx, logger2, session.username, holdingData, pendingData, config.currency);
        return img;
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
            const baseStart = (await ctx.database.get("bourse_state", { key: "macro_state" }))[0]?.startPrice ?? after;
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
        maxHoldings: import_koishi2.Schema.number().min(1).step(1).default(1e5).description("单人最大持仓限制")
    }).description("基础设置"),
    import_koishi2.Schema.object({
        marketStatus: import_koishi2.Schema.union(["open", "close", "auto"]).default("auto").description("股市开关状态：open=强制开启，close=强制关闭，auto=按时间自动")
    }).description("股市开关"),
    import_koishi2.Schema.object({
        openHour: import_koishi2.Schema.number().min(0).max(23).step(1).default(8).description("开市时间 (小时)"),
        closeHour: import_koishi2.Schema.number().min(0).max(23).step(1).default(23).description("休市时间 (小时)")
    }).description("交易时间"),
    import_koishi2.Schema.object({
        freezeCostPerMinute: import_koishi2.Schema.number().min(1).default(100).description("每多少货币计为1分钟冻结时间"),
        minFreezeTime: import_koishi2.Schema.number().min(0).default(10).description("最小冻结时间(分钟)"),
        maxFreezeTime: import_koishi2.Schema.number().min(0).default(1440).description("最大交易冻结时间(分钟)")
    }).description("冻结机制"),
    import_koishi2.Schema.object({
        sellFeeTiers: import_koishi2.Schema.array(import_koishi2.Schema.object({
            minAmount: import_koishi2.Schema.number().min(1).step(1).description("起始股数（含）"),
            feePercent: import_koishi2.Schema.number().min(0).max(100).step(0.01).description("手续费比例（%）")
        })).role("table").default([{ minAmount: 1, feePercent: 0 }]).description("卖出手续费分档（按股数越大费率越低匹配）"),
        precisionInteger: import_koishi2.Schema.boolean().default(false).description("是否将所有计数精度设置为整数")
    }).description("手续费与精度"),
    import_koishi2.Schema.object({
        fixedUpdateTime: import_koishi2.Schema.boolean().default(false).description("是否固定宏观目标的更新时间"),
        fixedUpdateHour: import_koishi2.Schema.number().min(0).max(23).step(1).default(9).description("固定更新时间（小时，仅 fixedUpdateTime 为 true 时生效）"),
        biasMax: import_koishi2.Schema.number().min(0.1).max(0.9).step(0.01).default(0.45).description("宏观期望上下偏倚的最大值")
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
        maxDividendRate: import_koishi2.Schema.number().min(0).max(1).step(0.01).default(0.15).description("最大分红期望利润率（0-1，超出部分用于除息而非派发）")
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
        ]).description("利空新闻列表（可用 {stockName} 作为股票名称的占位符）")
    }).description("新闻播报机制"),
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
        lastDividendDate: "timestamp"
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
    const stockId = "MAIN";
    let currentPrice = Number(config.initialPrice.toFixed(2));
    function fmtPrice(value) {
        return config.precisionInteger ? Math.round(value) : Number(value.toFixed(2));
    }
    __name(fmtPrice, "fmtPrice");
    function fmtAmount(value) {
        return config.precisionInteger ? Math.round(value) : Number(value.toFixed(2));
    }
    __name(fmtAmount, "fmtAmount");
    let tradePressure = 0;
    let tradeVolumeBucket = 0;
    let lastTradePressureAt = /* @__PURE__ */ new Date();
    function decayTradePressure(now = /* @__PURE__ */ new Date()) {
        const elapsedMinutes = Math.max(0, (now.getTime() - lastTradePressureAt.getTime()) / 6e4);
        if (elapsedMinutes > 0) {
            const decayMinutes = Math.max(1, Number(config.tradeImpactDecayMinutes) || 45);
            tradePressure *= Math.exp(-elapsedMinutes / decayMinutes);
            if (Math.abs(tradePressure) < 1e-4)
                tradePressure = 0;
            lastTradePressureAt = now;
        }
        return tradePressure;
    }
    __name(decayTradePressure, "decayTradePressure");
    function applyTradeImpact(type, amount, value) {
        const volume = Math.max(0, Number(amount) || 0);
        tradeVolumeBucket += volume;
        if (!config.enableTradeImpact)
            return;
        const signed = type === "buy" ? 1 : -1;
        const valueScale = Math.max(1, Number(config.initialPrice) || currentPrice || 1);
        const normalized = Math.log10(Math.max(0, Number(value) || 0) / valueScale + 1);
        const amountBoost = Math.log10(volume + 1) / 4;
        decayTradePressure();
        tradePressure += signed * Math.min(2.5, normalized + amountBoost);
        tradePressure = Math.max(-6, Math.min(6, tradePressure));
        logger.info(`交易影响: type=${type}, amount=${amount}, value=${value}, pressure=${tradePressure.toFixed(3)}, volumeBucket=${tradeVolumeBucket}`);
    }
    __name(applyTradeImpact, "applyTradeImpact");
    function consumeTradeVolume() {
        const volume = tradeVolumeBucket;
        tradeVolumeBucket = 0;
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
        const history = await ctx.database.get("bourse_history", { stockId }, { limit: 1, sort: { time: "desc" } });
        if (history.length > 0) {
            currentPrice = fmtPrice(history[0].price);
        }
        else {
            await ctx.database.create("bourse_history", {
                stockId,
                price: currentPrice,
                volume: Math.max(1, Number(config.baseVolume) || 1200),
                time: /* @__PURE__ */ new Date()
            });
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
                    await ctx.database.set("bourse_holding", { userId: h2.userId, stockId }, { uid: pendingUid });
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
                    await ctx.database.set("bourse_holding", { userId: h2.userId, stockId }, { uid: userUid });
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
                            await ctx.database.set("bourse_holding", { userId: h2.userId, stockId }, { uid: candidateUid });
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
    let wasMarketOpen = false;
    let dailyOpenPrice = null;
    let __testNow = null;
    ctx.setInterval(async () => {
        const isOpen = await isMarketOpen();
        if (isOpen && !wasMarketOpen) {
            dailyOpenPrice = currentPrice;
        }
        wasMarketOpen = isOpen;
        if (!isOpen)
            return;
        await updatePrice();
        await processPendingTransactions();
        await checkAndExecuteDividend();
        const oneMonthAgo = new Date(Date.now() - 30 * 24 * 3600 * 1e3);
        await ctx.database.remove("bourse_history", {
            time: { $lt: oneMonthAgo }
        });
    }, 2 * 60 * 1e3);
    async function isMarketOpen() {
        if (config.marketStatus === "open")
            return true;
        if (config.marketStatus === "close")
            return false;
        const states = await ctx.database.get("bourse_state", {
            key: "macro_state"
        });
        const state = states[0];
        if (state && state.marketOpenStatus) {
            if (state.marketOpenStatus === "open")
                return true;
            if (state.marketOpenStatus === "close")
                return false;
        }
        const now = /* @__PURE__ */ new Date();
        const day = now.getDay();
        const hour = now.getHours();
        if (day === 0 || day === 6)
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
    async function broadcastMacroNews(targetPrice, basePrice) {
        const deviation = (targetPrice - basePrice) / basePrice;
        if (Math.abs(deviation) < config.newsDeviationThreshold)
            return;
        const newsPool = deviation > 0 ? config.positiveNews : config.negativeNews;
        if (!newsPool || newsPool.length === 0)
            return;
        const totalWeight = newsPool.reduce((sum, item) => sum + item.weight, 0);
        if (totalWeight <= 0)
            return;
        let roll = Math.random() * totalWeight;
        let selected = newsPool[newsPool.length - 1];
        for (const item of newsPool) {
            roll -= item.weight;
            if (roll < 0) {
                selected = item;
                break;
            }
        }
        const newsText = selected.text.replace(/\{stockName\}/g, config.stockName);
        logger.info(`触发宏观新闻播报: ${newsText} (偏离度=${(deviation * 100).toFixed(2)}%)`);
        await sendBroadcast(config.broadcastChannels, newsText, "新闻播报");
    }
    __name(broadcastMacroNews, "broadcastMacroNews");
    const patternsByCategory = {
        bullish: [],
        bearish: [],
        neutral: []
    };
    for (const [name2, pattern] of Object.entries(kLinePatterns)) {
        patternsByCategory[pattern.category].push(name2);
    }
    const patternNames = Object.keys(kLinePatterns);
    let currentPattern = patternNames[Math.floor(Math.random() * patternNames.length)];
    let patternStartPrice = currentPrice;
    let lastPatternSwitchTime = /* @__PURE__ */ new Date();
    let nextPatternSwitchTime = new Date(Date.now() + (1 + Math.random() * 5) * 3600 * 1e3);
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
    function switchKLinePattern(reason, expectedPrice, cycleProgress) {
        const oldPattern = currentPattern;
        if (expectedPrice !== void 0 && cycleProgress !== void 0) {
            currentPattern = selectPatternByExpectation(expectedPrice, currentPrice, cycleProgress);
        }
        else {
            currentPattern = patternNames[Math.floor(Math.random() * patternNames.length)];
        }
        patternStartPrice = currentPrice;
        const now = /* @__PURE__ */ new Date();
        lastPatternSwitchTime = now;
        const minDuration = 1 * 3600 * 1e3;
        const randomDuration = Math.random() * 5 * 3600 * 1e3;
        nextPatternSwitchTime = new Date(now.getTime() + minDuration + randomDuration);
        const oldInfo = kLinePatterns[oldPattern];
        const newInfo = kLinePatterns[currentPattern];
        logger.info(`${reason}切换K线模型: ${oldInfo?.name || oldPattern} -> ${newInfo.name}(${currentPattern}), 下次随机切换: ${nextPatternSwitchTime.toLocaleString()}`);
    }
    __name(switchKLinePattern, "switchKLinePattern");
    async function updatePrice() {
        let state = (await ctx.database.get("bourse_state", { key: "macro_state" }))[0];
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
            if (now > endTime)
                needNewState = true;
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
            const fluctuation = 0.25;
            const targetRatio = 1 + (Math.random() * 2 - 1) * fluctuation;
            let targetPrice2 = currentPrice * targetRatio;
            targetPrice2 = Math.max(currentPrice * 0.5, Math.min(currentPrice * 1.5, targetPrice2));
            const newState = {
                key: "macro_state",
                lastCycleStart: now,
                startPrice: currentPrice,
                targetPrice: targetPrice2,
                trendFactor: 0,
                // 不再使用线性趋势因子
                mode: "auto",
                endTime
            };
            if (!state)
                await ctx.database.create("bourse_state", newState);
            else {
                const { key, ...updateFields } = newState;
                await ctx.database.set("bourse_state", { key: "macro_state" }, updateFields);
            }
            state = newState;
        }, "createAutoState");
        if (needNewState) {
            await createAutoState();
            await broadcastMacroNews(state.targetPrice, currentPrice);
        }
        const basePrice = state.startPrice;
        const targetPrice = state.targetPrice;
        const totalDuration = state.endTime.getTime() - state.lastCycleStart.getTime();
        const elapsed = now.getTime() - state.lastCycleStart.getTime();
        const cycleProgress = Math.max(0, Math.min(1, elapsed / totalDuration));
        const timeSinceLastSwitch = now.getTime() - lastPatternSwitchTime.getTime();
        const forceSwitchDuration = 30 * 3600 * 1e3;
        if (now >= nextPatternSwitchTime || timeSinceLastSwitch > forceSwitchDuration) {
            switchKLinePattern("随机时间", targetPrice, cycleProgress);
        }
        const patternDuration = nextPatternSwitchTime.getTime() - lastPatternSwitchTime.getTime();
        const patternElapsed = now.getTime() - lastPatternSwitchTime.getTime();
        const patternProgress = Math.max(0, Math.min(1, patternElapsed / patternDuration));
        const pattern = kLinePatterns[currentPattern];
        if (!pattern) {
            logger.warn(`updatePrice: 未知的K线模型 ${currentPattern}`);
            return;
        }
        const patternValue = pattern.fn(patternProgress);
        const prevPatternValue = pattern.fn(Math.max(0, patternProgress - 0.02));
        const patternDelta = patternValue - prevPatternValue;
        const deviation = (targetPrice - currentPrice) / currentPrice;
        const deviationMultiplier = 1 + Math.abs(deviation) * 2;
        const patternReturn = patternDelta * 0.15 * deviationMultiplier;
        const trackPrice = basePrice + (targetPrice - basePrice) * cycleProgress;
        const trackDeviation = (trackPrice - currentPrice) / currentPrice;
        const endPhaseBoost = cycleProgress > 0.8 ? (cycleProgress - 0.8) / 0.2 * 0.05 : 0;
        const reversionStrength = 0.02 + endPhaseBoost;
        const reversionReturn = trackDeviation * reversionStrength;
        const u1 = Math.random();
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
        const randomReturn = normalRandom * 65e-4 * volatility;
        const pressure = decayTradePressure(now);
        const impactStrength = Math.max(0, Math.min(2, Number(config.tradeImpactStrength) || 0));
        const maxImpactReturn = Math.max(0, Math.min(0.05, Number(config.maxTradeImpactReturn) || 0));
        const tradeImpactReturn = config.enableTradeImpact ? Math.tanh(pressure) * maxImpactReturn * impactStrength : 0;
        const totalReturn = patternReturn + reversionReturn + randomReturn + tradeImpactReturn;
        let newPrice = currentPrice * (1 + totalReturn);
        const dayBase = dailyOpenPrice ?? basePrice;
        const weekUpper = basePrice * 1.5;
        const weekLower = basePrice * 0.5;
        const dayUpper = dayBase * 1.3;
        const dayLower = dayBase * 0.7;
        const upperLimit = Math.min(weekUpper, dayUpper);
        const lowerLimit = Math.max(weekLower, dayLower);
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
        currentPrice = newPrice;
        const tradeVolume = consumeTradeVolume();
        const baseVolume = Math.max(0, Number(config.baseVolume) || 0);
        const activityMultiplier = 0.45 + volatility + Math.min(2.5, Math.abs(totalReturn) * 160);
        const generatedVolume = Math.round(baseVolume * activityMultiplier);
        const volume = Math.max(0, fmtAmount(generatedVolume + tradeVolume));
        await ctx.database.create("bourse_history", {
            stockId,
            price: newPrice,
            volume,
            time: /* @__PURE__ */ new Date()
        });
    }
    __name(updatePrice, "updatePrice");
    async function processPendingTransactions() {
        const now = /* @__PURE__ */ new Date();
        const pending = await ctx.database.get("bourse_pending", {
            endTime: { $lte: now }
        });
        for (const txn of pending) {
            if (txn.type === "buy") {
                const holding = await ctx.database.get("bourse_holding", {
                    userId: txn.userId,
                    stockId
                });
                if (holding.length === 0) {
                    await ctx.database.create("bourse_holding", {
                        userId: txn.userId,
                        uid: txn.uid,
                        stockId,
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
                    await ctx.database.set("bourse_holding", { userId: txn.userId, stockId }, {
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
        let state = (await ctx.database.get("bourse_state", { key: "macro_state" }))[0];
        if (state && state.lastDividendDate) {
            const lastDate = new Date(state.lastDividendDate);
            const elapsed = now.getTime() - lastDate.getTime();
            const intervalMs = config.dividendIntervalDays * 24 * 3600 * 1e3;
            if (elapsed < intervalMs)
                return;
        }
        else {
            if (!state) {
                await ctx.database.create("bourse_state", {
                    key: "macro_state",
                    lastCycleStart: new Date(Date.now() - 7 * 24 * 3600 * 1e3),
                    startPrice: currentPrice,
                    targetPrice: currentPrice,
                    trendFactor: 0,
                    mode: "auto",
                    endTime: new Date(Date.now() + 7 * 24 * 3600 * 1e3),
                    lastDividendDate: now
                });
            }
            else {
                await ctx.database.set("bourse_state", { key: "macro_state" }, { lastDividendDate: now });
            }
            logger.info("分红引擎: 首次初始化，将在下个周期执行首次分红");
            return;
        }
        const allHoldings = await ctx.database.get("bourse_holding", {});
        const totalHoldings = allHoldings.reduce((sum, h2) => sum + h2.amount, 0);
        if (allHoldings.length === 0 || totalHoldings === 0) {
            await ctx.database.set("bourse_state", { key: "macro_state" }, { lastDividendDate: now });
            logger.info("分红引擎: 无持仓记录，跳过本次分红");
            return;
        }
        const totalMarketValue = fmtAmount(totalHoldings * currentPrice);
        const totalCost = fmtAmount(allHoldings.reduce((sum, h2) => sum + (h2.totalCost || 0), 0));
        const totalProfit = fmtAmount(totalMarketValue - totalCost);
        const edpr = totalMarketValue > 0 ? totalProfit / totalMarketValue : 0;
        if (edpr <= 0) {
            await ctx.database.set("bourse_state", { key: "macro_state" }, { lastDividendDate: now });
            logger.info(`分红引擎: 大盘亏损（EDPR=${(edpr * 100).toFixed(2)}%），跳过本次分红`);
            return;
        }
        const priceDropRate = edpr;
        const effectiveDividendRate = Math.min(edpr, config.maxDividendRate);
        logger.info(`分红引擎: 开始执行分红 | EDPR=${(edpr * 100).toFixed(2)}% | 除息跌幅=${(priceDropRate * 100).toFixed(2)}% | 实际派息率=${(effectiveDividendRate * 100).toFixed(2)}% | 持仓人数=${allHoldings.length} | 总股数=${totalHoldings}`);
        let totalDividendPaid = 0;
        let successCount = 0;
        let failCount = 0;
        const successRecords = [];
        for (const holding of allHoldings) {
            const dividendAmount = fmtAmount(holding.amount * effectiveDividendRate * currentPrice);
            if (dividendAmount <= 0)
                continue;
            if (!holding.uid) {
                logger.warn(`分红引擎: 用户 ${holding.userId} 缺少 uid，无法派发分红 ${dividendAmount.toFixed(2)}`);
                failCount++;
                continue;
            }
            const success = await changeCashBalance(holding.uid, config.currency, dividendAmount);
            if (success) {
                totalDividendPaid += dividendAmount;
                successCount++;
                successRecords.push({ userId: holding.userId, amount: dividendAmount });
            }
            else {
                logger.warn(`分红引擎: 用户 ${holding.userId} (uid=${holding.uid}) 分红派发失败`);
                failCount++;
            }
        }
        if (config.dividendBroadcastChannels && config.dividendBroadcastChannels.length > 0 && successCount > 0) {
            const summary = `【分红播报】参与人数: ${successCount} | 派息率: ${(effectiveDividendRate * 100).toFixed(2)}% | 总派息: ${totalDividendPaid.toFixed(2)} ${config.currency}`;
            await sendBroadcast(config.dividendBroadcastChannels, summary, "分红播报");
            const detailLines = successRecords.map((record) => {
                const ratio = totalDividendPaid > 0 ? record.amount / totalDividendPaid * 100 : 0;
                return `- ${record.userId}：占比 ${ratio.toFixed(2)}% | ${record.amount.toFixed(2)} ${config.currency}`;
            });
            for (const chunk of chunkLines("【分红明细】", detailLines, 10)) {
                await sendBroadcast(config.dividendBroadcastChannels, chunk, "分红明细");
            }
        }
        const oldPrice = currentPrice;
        currentPrice = fmtPrice(currentPrice * (1 - priceDropRate));
        if (currentPrice < 1)
            currentPrice = 1;
        await ctx.database.create("bourse_history", {
            stockId,
            price: currentPrice,
            volume: Math.max(1, Math.round((Number(config.baseVolume) || 1200) * 1.2)),
            time: now
        });
        const fluctuation = 0.25;
        const targetRatio = 1 + (Math.random() * 2 - 1) * fluctuation;
        let newTargetPrice = currentPrice * targetRatio;
        newTargetPrice = Math.max(currentPrice * 0.5, Math.min(currentPrice * 1.5, newTargetPrice));
        let newEndTime;
        if (config.fixedUpdateTime) {
            newEndTime = new Date(now);
            newEndTime.setHours(config.fixedUpdateHour, 0, 0, 0);
            if (newEndTime <= now)
                newEndTime.setDate(newEndTime.getDate() + 1);
        }
        else {
            newEndTime = new Date(now.getTime() + 7 * 24 * 3600 * 1e3);
        }
        await ctx.database.set("bourse_state", { key: "macro_state" }, {
            startPrice: currentPrice,
            targetPrice: fmtPrice(newTargetPrice),
            lastCycleStart: now,
            endTime: newEndTime,
            lastDividendDate: now
        });
        switchKLinePattern("分红除息");
        logger.info(`分红引擎: 执行完毕 | 除息前股价=${oldPrice} -> 除息后=${currentPrice} (${(-priceDropRate * 100).toFixed(2)}%) | 派发成功=${successCount}人 | 失败=${failCount}人 | 合计派发=${totalDividendPaid.toFixed(2)} ${config.currency}`);
    }
    __name(checkAndExecuteDividend, "checkAndExecuteDividend");
    async function getPriceHistory(limit = 100) {
        const historyData = await ctx.database.get("bourse_history", {
            stockId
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
    const getCurrentPrice = /* @__PURE__ */ __name(() => currentPrice, "getCurrentPrice");
    const getDailyOpenPrice = /* @__PURE__ */ __name(() => dailyOpenPrice, "getDailyOpenPrice");
    const setWasMarketOpen = /* @__PURE__ */ __name((value) => {
        wasMarketOpen = value;
    }, "setWasMarketOpen");
    const setTestNow = /* @__PURE__ */ __name((value) => {
        __testNow = value;
    }, "setTestNow");
    registerStockCommands({
        ctx,
        config,
        logger,
        stockId,
        getCurrentPrice,
        fmtPrice,
        fmtAmount,
        isMarketOpen,
        getPriceHistory,
        processPendingTransactions,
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
