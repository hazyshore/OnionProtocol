import type { Schema } from 'koishi';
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
    type: 'buy' | 'sell';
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
    volume?: number;
    time: Date;
}
export interface BourseState {
    key: string;
    lastCycleStart: Date;
    startPrice: number;
    targetPrice: number;
    trendFactor: number;
    mode: 'auto' | 'manual';
    endTime: Date;
    marketOpenStatus?: 'open' | 'close' | 'auto';
    lastDividendDate?: Date;
    lastAutoNewsDate?: Date;
    lastDealerDate?: Date;
}
export type SellFeeTier = {
    minAmount: number;
    feePercent: number;
};
export type NewsItem = {
    text: string;
    weight: number;
};
export type DealerNewsItem = {
    type: string;
    text: string;
    weight: number;
};
export type StockNewsProfile = {
    stockId: string;
    positiveNews?: NewsItem[];
    negativeNews?: NewsItem[];
    volatileNews?: NewsItem[];
    manualPositiveNews?: NewsItem[];
    manualNegativeNews?: NewsItem[];
    manualVolatileNews?: NewsItem[];
    dealerNews?: DealerNewsItem[];
};
export type StockDefinition = {
    id: string;
    name: string;
    initialPrice: number;
    volatility: number;
    maxHoldings?: number;
};
export interface OnionBourseConfig {
    currency: string;
    stockName: string;
    initialPrice: number;
    stocks: StockDefinition[];
    maxHoldings: number;
    openHour: number;
    closeHour: number;
    freezeCostPerMinute: number;
    minFreezeTime: number;
    maxFreezeTime: number;
    maxPendingQueueMinutes: number;
    marketStatus: 'open' | 'close' | 'auto';
    tradingDayMode: 'daily' | 'weekday';
    enableDebug: boolean;
    sellFeeTiers: SellFeeTier[];
    precisionInteger: boolean;
    fixedUpdateTime: boolean;
    fixedUpdateHour: number;
    biasMax: number;
    manualControlMaxMovePercent: number;
    manualControlSettleToTarget: boolean;
    priceStabilizerEnabled: boolean;
    priceAnchorPullStrength: number;
    maxPriceStabilizerReturn: number;
    maxAutoTickMovePercent: number;
    lowPriceProtectionRatio: number;
    baseVolume: number;
    enableTradeImpact: boolean;
    tradeImpactStrength: number;
    tradeImpactDecayMinutes: number;
    maxTradeImpactReturn: number;
    dividendIntervalDays: number;
    maxDividendRate: number;
    dividendBroadcastChannels: string[];
    enableProfitTracking: boolean;
    profitRankLimit: number;
    newsDeviationThreshold: number;
    broadcastChannels: string[];
    positiveNews: NewsItem[];
    negativeNews: NewsItem[];
    stockNewsProfiles: StockNewsProfile[];
    showNewsMarketData: boolean;
    manualPositiveNews: NewsItem[];
    manualNegativeNews: NewsItem[];
    manualVolatileNews: NewsItem[];
    autoCompanyNewsEnabled: boolean;
    autoCompanyNewsIntervalDays: number;
    autoCompanyNewsEffectHours: number;
    autoCompanyNewsMinMovePercent: number;
    autoCompanyNewsMaxMovePercent: number;
    autoCompanyNewsPositiveRate: number;
    autoCompanyNewsVolatileRate: number;
    dealerEnabled: boolean;
    dealerIntervalHours: number;
    dealerEffectHours: number;
    dealerIntensityMinPercent: number;
    dealerIntensityMaxPercent: number;
}
export type OnionBourseSchema = Schema<OnionBourseConfig>;
