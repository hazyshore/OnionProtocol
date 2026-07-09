import type { Context, Logger } from "koishi";
import type { Config } from "./index";
import type { PricePoint } from "./render";
type RenderStockImage = typeof import("./render").renderStockImage;
type RenderTradeResultImage = typeof import("./render").renderTradeResultImage;
type RenderHoldingImage = typeof import("./render").renderHoldingImage;
type StockCommandDeps = {
    ctx: Context;
    config: Config;
    logger: Logger;
    stockId: string;
    getCurrentPrice: () => number;
    fmtPrice: (value: number) => number;
    fmtAmount: (value: number) => number;
    isMarketOpen: () => Promise<boolean>;
    getPriceHistory: (limit?: number) => Promise<PricePoint[]>;
    processPendingTransactions: () => Promise<void>;
    renderStockImage: RenderStockImage;
    renderTradeResultImage: RenderTradeResultImage;
    renderHoldingImage: RenderHoldingImage;
    pay: (uid: number, cost: number, currency: string) => Promise<{
        success: boolean;
        msg?: string;
    }>;
};
export declare function registerStockCommands(deps: StockCommandDeps): void;
export {};
