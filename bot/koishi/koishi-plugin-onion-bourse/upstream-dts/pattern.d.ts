export type PatternCategory = "bullish" | "bearish" | "neutral";
interface KLinePatternType {
    fn: (p: number) => number;
    category: PatternCategory;
    name: string;
    description: string;
    endBias: number;
}
export declare const kLinePatterns: Record<string, KLinePatternType>;
export {};
