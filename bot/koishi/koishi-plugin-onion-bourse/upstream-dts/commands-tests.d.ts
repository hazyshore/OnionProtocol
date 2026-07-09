import type { Context, Logger } from "koishi";
import type { Config } from "./index";
type TestCommandDeps = {
    ctx: Context;
    config: Config;
    logger: Logger;
    getCurrentPrice: () => number;
    setTestNow: (value: Date | null) => void;
    updatePrice: () => Promise<void>;
    getDailyOpenPrice: () => number | null;
};
export declare function registerTestCommands(deps: TestCommandDeps): void;
export {};
