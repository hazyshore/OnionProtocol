import { Context, Schema } from "koishi";
export declare const name = "monetary-bourse";
export declare const inject: {
    required: string[];
    optional: string[];
};
interface MonetaryBankInterest {
    id: number;
    uid: number;
    currency: string;
    amount: number;
    type: "demand" | "fixed";
    rate: number;
    cycle: "day" | "week" | "month";
    settlementDate: Date;
    extendRequested: boolean;
    nextRate?: number;
    nextCycle?: "day" | "week" | "month";
}
declare module "koishi" {
    interface Tables {
        bourse_holding: BourseHolding;
        bourse_pending: BoursePending;
        bourse_history: BourseHistory;
        bourse_state: BourseState;
        monetary_bank_int: MonetaryBankInterest;
    }
}
export interface BourseHolding {
    id: number;
    userId: string;
    uid: number;
    stockId: string;
    amount: number;
    totalCost: number;
}
export interface BoursePending {
    id: number;
    userId: string;
    uid: number;
    stockId: string;
    type: "buy" | "sell";
    amount: number;
    price: number;
    cost: number;
    buyCost?: number;
    startTime: Date;
    endTime: Date;
}
export interface BourseHistory {
    id: number;
    stockId: string;
    price: number;
    time: Date;
}
export interface BourseState {
    key: string;
    lastCycleStart: Date;
    startPrice: number;
    targetPrice: number;
    trendFactor: number;
    mode: "auto" | "manual";
    endTime: Date;
    marketOpenStatus?: "open" | "close" | "auto";
    lastDividendDate?: Date;
}
export declare const usage = "\n<div style=\"max-width: 800px; font-family: sans-serif; line-height: 1.6;\">\n  <div style=\"margin-bottom: 24px;\">\n    <h1 style=\"border-bottom: none; margin-bottom: 8px; font-size: 28px;\">\uD83D\uDCC8 monetary-bourse</h1>\n    <p style=\"opacity: 0.8; font-size: 14px;\">\u57FA\u4E8E\u8D27\u5E01\u7CFB\u7EDF\u7684\u53EF\u89C6\u5316\u80A1\u7968\u4EA4\u6613\u6240\u63D2\u4EF6\uFF0C\u652F\u6301\u81EA\u52A8\u5B8F\u89C2\u8C03\u63A7\u4E0E\u62DF\u771F K \u7EBF\u5F62\u6001\u3002</p>\n  </div>\n\n  <h3>\u2699\uFE0F \u914D\u7F6E\u9879</h3>\n  <ul style=\"margin-top: 8px; margin-bottom: 20px;\">\n    <li><b>\u57FA\u7840\u8BBE\u7F6E</b>\uFF1A\u81EA\u5B9A\u4E49\u8D27\u5E01\u5355\u4F4D\uFF08\u9700\u4E0E monetary \u7CFB\u7EDF\u4E00\u81F4\uFF09\u3001\u80A1\u7968\u540D\u79F0\u3001\u521D\u59CB\u4EF7\u683C\uFF0C\u4EE5\u53CA\u5355\u4EBA\u6700\u5927\u6301\u4ED3\u9650\u989D\u3002</li>\n    <li><b>\u80A1\u5E02\u5F00\u5173\u4E0E\u65F6\u95F4</b>\uFF1A\u63A7\u5236\u80A1\u5E02\u542F\u52A8\u72B6\u6001\uFF0C\u652F\u6301\u8BBE\u5B9A\u6BCF\u65E5\u5F00\u5E02 <code>openHour</code> \u4E0E\u4F11\u5E02 <code>closeHour</code> \u5B9E\u73B0\u81EA\u52A8\u542F\u505C\u3002</li>\n    <li><b>\u9632\u5237\u51BB\u7ED3\u673A\u5236</b>\uFF1A\u9632\u6B62\u7528\u6237\u4F4E\u4E70\u9AD8\u5356\u9AD8\u9891\u5237\u5355\u3002\u901A\u8FC7 <code>freezeCostPerMinute</code> \u8C03\u6574\u8D44\u91D1\u4E0E\u6392\u961F\u65F6\u95F4\u6BD4\u4F8B\uFF1B\u8BBE\u5B9A <code>minFreezeTime</code> \u4E0E <code>maxFreezeTime</code> \u9632\u6B62\u8FC7\u957F\u6216\u8FC7\u77ED\u6392\u961F\u3002\u53EF\u5C06\u6700\u5C0F\u65F6\u95F4\u8BBE\u4E3A 0 \u4F7F\u5C0F\u989D\u4EA4\u6613\u79D2\u6210\u3002</li>\n    <li><b>\u624B\u7EED\u8D39\u4E0E\u7CBE\u5EA6</b>\uFF1A\u53EF\u914D\u7F6E\u5206\u6863\u5356\u51FA\u624B\u7EED\u8D39 <code>sellFeeTiers</code>\uFF08\u80A1\u6570\u8D8A\u5927\u8D39\u7387\u8D8A\u4F4E\uFF09\uFF1B\u82E5\u4F60\u4F7F\u7528\u7684\u901A\u8D27\u4E0D\u652F\u6301\u5C0F\u6570\uFF0C\u8BF7\u5F00\u542F <code>precisionInteger</code>\u3002</li>\n    <li><b>\u5B8F\u89C2\u8C03\u63A7\u5F15\u64CE</b>\uFF1A\u8C03\u6574 <code>biasMax</code> \u9650\u5236\u671F\u671B\u504F\u501A\u7684\u6781\u7AEF\u503C\u3002\u6B64\u5916\uFF0C\u53EF\u4EE5\u56FA\u5B9A\u6BCF\u65E5\u5B9A\u671F\u5237\u65B0\u5B8F\u89C2\u76EE\u6807\u7684\u65F6\u523B\uFF0C\u4EE5\u4FBF\u5728\u4EBA\u6D41\u9AD8\u5CF0\u671F\u5236\u9020\u884C\u60C5\u7684\u660E\u786E\u8F6C\u6298\u3002</li>\n  </ul>\n\n  <h3>\uD83D\uDCD6 \u5F00\u53D1\u8005\u5EFA\u8BAE</h3>\n  <p style=\"font-size: 14px; opacity: 0.85;\">\n    \u90E8\u7F72\u521D\u671F\uFF0C\u5EFA\u8BAE\u5728\u4E0B\u65B9\u5F00\u542F <code>enableDebug</code>\uFF0C\u901A\u8FC7 <code>bourse.test.price</code> \u6216 <code>bourse.test.run</code> \u6307\u4EE4\u751F\u6210\u672A\u6765\u4E00\u6BB5\u65F6\u95F4\u7684\u6A21\u62DF\u91CF\u4EF7\u5207\u7247\uFF0C\u4EE5\u6B64\u9A8C\u8BC1\u5F53\u524D\u7684\u53C2\u6570\u914D\u7F6E\u662F\u5426\u7B26\u5408\u8D35\u7FA4\u7684\u5E02\u573A\u8282\u594F\u548C\u8D2D\u4E70\u529B\u6C34\u5E73\u3002\u8C03\u6574\u6700\u4F73\u540E\u518D\u5173\u95ED\u8C03\u8BD5\u9009\u9879\u3002\n  </p>\n</div>\n";
export type SellFeeTier = {
    minAmount: number;
    feePercent: number;
};
export type NewsItem = {
    text: string;
    weight: number;
};
export interface Config {
    currency: string;
    stockName: string;
    initialPrice: number;
    maxHoldings: number;
    openHour: number;
    closeHour: number;
    freezeCostPerMinute: number;
    minFreezeTime: number;
    maxFreezeTime: number;
    marketStatus: "open" | "close" | "auto";
    enableDebug: boolean;
    sellFeeTiers: SellFeeTier[];
    precisionInteger: boolean;
    fixedUpdateTime: boolean;
    fixedUpdateHour: number;
    biasMax: number;
    dividendIntervalDays: number;
    maxDividendRate: number;
    dividendBroadcastChannels: string[];
    newsDeviationThreshold: number;
    broadcastChannels: string[];
    positiveNews: NewsItem[];
    negativeNews: NewsItem[];
}
export declare const Config: Schema<Config>;
export declare function apply(ctx: Context, config: Config): void;
export {};
