declare var name: "onion-bourse";
declare var inject: {
    required: string[];
    optional: string[];
};
declare var usage: string;
declare var Config: import("koishi").Schema<import("./types").OnionBourseConfig>;
declare function apply(ctx: import("koishi").Context, config: import("./types").OnionBourseConfig): void;
export { Config, apply, inject, name, usage };
