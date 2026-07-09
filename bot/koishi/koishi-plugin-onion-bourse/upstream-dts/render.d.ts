import { Context, h, Logger } from "koishi";
export declare function injectStaticAssets(template: string): string;
export type PricePoint = {
    time: string;
    price: number;
    timestamp: number;
};
export type KLineOptions = {
    bucketMs: number;
    candleCount?: number;
    endTimestamp?: number;
    includeEmpty?: boolean;
};
type KLineCandle = {
    time: string;
    timeKey: string;
    start: number;
    max: number;
    min: number;
    end: number;
    timestamp: number;
};
export declare function renderHoldingImage(ctx: Context, logger: Logger, username: string, holding: {
    stockName: string;
    amount: number;
    currentPrice: number;
    avgCost: number | null;
    totalCost: number | null;
    marketValue: number;
    profit: number | null;
    profitPercent: number | null;
} | null, pending: {
    type: string;
    typeClass: string;
    amount: number;
    price: number;
    cost: number;
    timeLeft: string;
}[], currency: string): Promise<string | h>;
export declare function renderTradeResultImage(ctx: Context, logger: Logger, tradeType: "buy" | "sell", stockName: string, amount: number, tradePrice: number, totalCost: number, currency: string, priceHistory: PricePoint[], sellInfo?: {
    avgBuyPrice: number | null;
    buyCost: number | null;
    profit: number | null;
    profitPercent: number | null;
    fee: number | null;
    feePercent: number | null;
}, newHolding?: number, tradeMeta?: {
    status?: "pending" | "settled";
    pendingMinutes?: number;
    pendingEndTime?: string | null;
}): Promise<string | h>;
export declare function renderStockImage(ctx: Context, logger: Logger, data: PricePoint[], name: string, viewLabel: string, current: number, high: number, low: number, chartType?: "line" | "kline", klineOptions?: KLineOptions): Promise<string | h>;
export declare function buildKLineData(data: PricePoint[], options: KLineOptions): KLineCandle[];
export {};
