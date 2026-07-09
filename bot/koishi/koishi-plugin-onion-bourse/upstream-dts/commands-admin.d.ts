import type { Context, Logger } from "koishi";
import type { Config } from "./index";
type AdminCommandDeps = {
    ctx: Context;
    config: Config;
    logger: Logger;
    getCurrentPrice: () => number;
    getDailyOpenPrice: () => number | null;
    setWasMarketOpen: (value: boolean) => void;
    isMarketOpen: () => Promise<boolean>;
    switchKLinePattern: (reason: string, expectedPrice?: number, cycleProgress?: number) => void;
    broadcastMacroNews: (targetPrice: number, basePrice: number) => Promise<void>;
};
export declare function registerAdminCommands(deps: AdminCommandDeps): void;
export {};
