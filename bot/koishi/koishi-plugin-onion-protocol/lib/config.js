'use strict'

const { Schema } = require('koishi')

const DEFAULT_OCR_LANGUAGE = 'eng+chi_sim+jpn+kor'
const DEFAULT_OCR_TIMEOUT_MS = 180000
const DEFAULT_RAPID_OCR_URL = 'http://127.0.0.1:8866/ocr'
const PLUGIN_VERSION = '0.6.0'

const DEFAULT_LOTTERY_PRIZES = [
  { name: '未中奖', probability: 70, reward: 0 },
  { name: '安慰奖', probability: 14, reward: 5 },
  { name: '小奖', probability: 8, reward: 12 },
  { name: '中奖', probability: 4.5, reward: 30 },
  { name: '大奖', probability: 2.2, reward: 80 },
  { name: '豪华奖', probability: 1.27, reward: 180 },
  { name: '欧皇奖', probability: 0.03, reward: 10000 },
]

const DEFAULT_SHOP_ITEMS = [
  { id: 'lottery_ticket', name: '免费抽奖券', price: 80, description: '使用后免费单抽一次。', enabled: true },
  { id: 'ten_lottery_ticket', name: '十连券', price: 700, description: '使用后免费十连抽一次。', enabled: true },
  { id: 'lucky_charm', name: '幸运护符', price: 120, description: '使用后让下一次抽奖有奖励概率提升。', enabled: true },
  { id: 'download_coupon', name: '下载免消费券', price: 150, description: '下载 Mod 时抵扣一次下载消费。', enabled: true },
  { id: 'small_coin_pack', name: '小洋葱钱袋', price: 130, description: '使用后获得 80-120 洋葱币。', enabled: true },
  { id: 'medium_coin_pack', name: '中洋葱钱袋', price: 450, description: '使用后获得 250-400 洋葱币。', enabled: true },
  { id: 'lottery_bundle', name: '抽奖补给包', price: 230, description: '使用后获得免费抽奖券 x3。', enabled: true },
  { id: 'download_bundle', name: '下载补给包', price: 260, description: '使用后获得下载免消费券 x2。', enabled: true },
  { id: 'lucky_bundle', name: '幸运补给包', price: 220, description: '使用后获得幸运护符 x2。', enabled: true },
  { id: 'mystery_box', name: '神秘洋葱盒', price: 220, description: '使用后随机获得一份补给。', enabled: true },
]

const Config = Schema.intersect([
  Schema.object({
    publicAuthority: Schema.number()
      .default(0)
      .description('普通命令的最低权限。'),
    adminAuthority: Schema.number()
      .default(3)
      .description('管理命令的最低权限。'),
  }).description('基础设置'),

  Schema.object({
    browserBaseUrl: Schema.string()
      .role('link')
      .default('http://127.0.0.1:18888')
      .description('恋活资源浏览器地址，例如 http://NAS-IP:18888；Koishi 在 Docker 内时请填写 NAS 局域网 IP。'),
    browserApiKey: Schema.string()
      .role('secret')
      .description('浏览器“Bot 接入”生成的独立 Key，不使用原云端会员 Key。'),
    requestTimeoutMs: Schema.number()
      .default(10000)
      .description('本地浏览器查询请求超时时间。'),
    downloadTimeoutMs: Schema.number()
      .default(15 * 60 * 1000)
      .description('从浏览器下载 Mod 的超时时间，单位毫秒。'),
    requestRetryCount: Schema.number()
      .default(2)
      .description('本地浏览器请求失败后的重试次数。'),
    preferIpv4: Schema.boolean()
      .default(true)
      .description('网络请求优先使用 IPv4。'),
  }).description('浏览器本地仓库接入'),

  Schema.object({
    enableMonetary: Schema.boolean()
      .default(false)
      .description('启用洋葱币扣费。'),
    queryCost: Schema.number()
      .default(0)
      .description('每次查询消耗洋葱币。'),
    downloadCost: Schema.number()
      .default(0)
      .description('每次下载消耗洋葱币。'),
    monetaryCurrency: Schema.string()
      .default('default')
      .description('洋葱币名称。'),
  }).description('洋葱币设置'),

  Schema.object({
    enableEconomy: Schema.boolean()
      .default(true)
      .description('启用银行、转账和抽奖。'),
    economyAllowedChannelIds: Schema.array(Schema.string())
      .default([])
      .description('允许使用小游戏/经济指令的群聊 ID。留空表示所有群都允许。'),
    economyAllowedChannelHint: Schema.string()
      .default('')
      .description('非指定群提示中的群聊名称，例如：小游戏群。'),
    economyDeniedMessage: Schema.string()
      .default('小游戏功能仅在洋葱协议-小游戏群开放，请前往741189001群使用。')
      .description('在非指定群使用小游戏/经济指令时的完整提示。'),
    economyTimezoneOffsetMinutes: Schema.number()
      .default(480)
      .description('经济系统每日重置时区偏移分钟，默认 480 表示 UTC+8。'),
    economyDailyResetHour: Schema.number()
      .default(0)
      .description('经济系统每日重置小时，默认 0 表示每天 0 点。'),
    bankDailyInterestBps: Schema.number()
      .default(10)
      .description('银行每日利率，单位为万分之一。'),
    bankMaxSettleDays: Schema.number()
      .default(30)
      .description('单次最多补结利息天数。'),
    transferMinAmount: Schema.number()
      .default(1)
      .description('转账最小金额。'),
    lotteryEnabled: Schema.boolean()
      .default(true)
      .description('启用抽奖。'),
    lotteryCost: Schema.number()
      .default(10)
      .description('每次抽奖消耗洋葱币。'),
    lotteryDailyLimit: Schema.number()
      .default(100)
      .description('每人每日抽奖次数。'),
    lotteryMaxBatchCount: Schema.number()
      .default(100)
      .description('单次最多连抽次数。'),
    lotteryTenDrawCount: Schema.number()
      .default(10)
      .description('十连抽次数。'),
    lotteryPityMisses: Schema.number()
      .default(9)
      .description('连续未中奖多少次后触发保底。'),
    lotteryLuckyWinMultiplier: Schema.number()
      .default(1.5)
      .description('幸运护符生效时，有奖励奖项的权重倍率。'),
    lotteryDynamicWeightEnabled: Schema.boolean()
      .default(true)
      .description('根据用户近期抽奖盈亏动态微调中奖权重。'),
    lotteryLuckBalanceDecay: Schema.number()
      .default(0.999)
      .description('近期盈亏衰减系数。越接近 1，历史影响越久。'),
    lotteryLossBoostStep: Schema.number()
      .default(1000)
      .description('亏损每达到多少洋葱币，提高一次普通中奖权重。'),
    lotteryLossBoostRate: Schema.number()
      .default(0.35)
      .description('每档亏损提高普通中奖权重比例。'),
    lotteryLossBoostMax: Schema.number()
      .default(3)
      .description('普通中奖权重最高提高比例。'),
    lotteryProfitNerfStep: Schema.number()
      .default(1000)
      .description('盈利每达到多少洋葱币，降低一次欧皇权重。'),
    lotteryJackpotNerfRate: Schema.number()
      .default(0.12)
      .description('每档盈利降低欧皇权重比例。'),
    lotteryJackpotNerfMax: Schema.number()
      .default(0.9)
      .description('欧皇权重最高降低比例。'),
    lotteryJackpotShieldDraws: Schema.number()
      .default(300)
      .description('命中欧皇奖后，隐藏压低欧皇权重的抽数。'),
    lotteryJackpotShieldWeightRate: Schema.number()
      .default(0.01)
      .description('欧皇隐藏保护期间，欧皇权重保留比例。'),
    lotteryPrizes: Schema.array(Schema.object({
      name: Schema.string().required().description('奖项名称。'),
      probability: Schema.number().required().description('百分比概率。所有奖项会按填写数值自动归一化。'),
      reward: Schema.number().default(0).description('奖励洋葱币。'),
    }))
      .default(DEFAULT_LOTTERY_PRIZES)
      .description('固定抽奖奖池。概率可填百分比数值，例如 60 表示约 60%。'),
    signEnabled: Schema.boolean()
      .default(true)
      .description('启用每日签到。'),
    signMinReward: Schema.number()
      .default(100)
      .description('签到最小奖励洋葱币。'),
    signMaxReward: Schema.number()
      .default(150)
      .description('签到最大奖励洋葱币。'),
    loanEnabled: Schema.boolean()
      .default(true)
      .description('启用借钱。'),
    loanMaxPrincipal: Schema.number()
      .default(50)
      .description('单次最高借款。'),
    loanMaxDebt: Schema.number()
      .default(100)
      .description('最高欠款。'),
    loanDailyInterestBps: Schema.number()
      .default(2000)
      .description('借款每日利息，单位为万分之一。'),
    loanMaxSettleDays: Schema.number()
      .default(30)
      .description('单次最多补结欠款利息天数。'),
    shopEnabled: Schema.boolean()
      .default(true)
      .description('启用商店、背包和排行榜。'),
    shopItems: Schema.array(Schema.object({
      id: Schema.string().required().description('商品 ID。'),
      name: Schema.string().required().description('商品名称。'),
      price: Schema.number().required().description('商品价格。'),
      description: Schema.string().default('').description('商品用途。'),
      enabled: Schema.boolean().default(true).description('是否启用。'),
    }))
      .default(DEFAULT_SHOP_ITEMS)
      .description('商店商品配置。商品效果由固定 ID 决定。'),
    rankLimit: Schema.number()
      .default(10)
      .description('排行榜显示人数。'),
  }).description('经济系统设置'),

  Schema.object({
    enableImageOcr: Schema.boolean()
      .default(true)
      .description('启用图片 OCR。'),
    ocrEngine: Schema.union([
      Schema.const('rapidocr').description('使用 RapidOCR 服务。'),
      Schema.const('tesseract').description('使用 Tesseract OCR。'),
      Schema.const('auto').description('自动选择 OCR。'),
    ])
      .default('rapidocr')
      .description('OCR 引擎。'),
    ocrServiceUrl: Schema.string()
      .role('link')
      .default(DEFAULT_RAPID_OCR_URL)
      .description('OCR 服务地址。'),
    ocrUploadField: Schema.string()
      .default('image_file')
      .description('图片上传字段名。'),
    ocrLanguage: Schema.string()
      .default(DEFAULT_OCR_LANGUAGE)
      .description('Tesseract 识别语言。'),
    ocrLangPath: Schema.string()
      .description('Tesseract 语言文件路径。'),
    ocrCachePath: Schema.string()
      .default('data/tesseract')
      .description('Tesseract 缓存目录。'),
    ocrGzip: Schema.boolean()
      .default(true)
      .description('语言文件 gzip 开关。'),
    ocrTimeoutMs: Schema.number()
      .default(DEFAULT_OCR_TIMEOUT_MS)
      .description('OCR 超时时间。'),
    ocrMaxImageBytes: Schema.number()
      .default(8 * 1024 * 1024)
      .description('最大图片大小。'),
    ocrPreprocess: Schema.boolean()
      .default(true)
      .description('启用图片预处理。'),
    recentImageTtlMs: Schema.number()
      .default(10 * 60 * 1000)
      .description('最近图片有效时间。'),
    pendingDownloadTtlMs: Schema.number()
      .default(10 * 60 * 1000)
      .description('下载回复有效时间。'),
  }).description('图片 OCR 设置'),

  Schema.object({
    sendFileMode: Schema.union([
      Schema.const('koishi-file').description('发送文件消息。'),
      Schema.const('url-only').description('旧配置兼容，不会在群聊输出下载链接。'),
    ])
      .default('koishi-file')
      .description('文件发送方式。'),
    allowGroupFileSend: Schema.boolean()
      .default(false)
      .description('允许群内发文件。'),
    sendFilenameMode: Schema.union([
      Schema.const('zip-for-zipmod').description('发送 .zipmod 时改名为 .zip。'),
      Schema.const('original').description('保持原文件名。'),
      Schema.const('bin-for-zipmod').description('发送 .zipmod 时改名为 .bin。'),
    ])
      .default('zip-for-zipmod')
      .description('发送给 QQ 的文件名处理方式。只改展示文件名，不修改文件内容。'),
    sentFileKeepMs: Schema.number()
      .default(60 * 60 * 1000)
      .description('文件发送成功后保留临时文件的时间。QQ 群文件可能延迟十几分钟才显示，建议保留较久。'),
  }).description('文件发送设置'),

  Schema.object({
    mguawuEnabled: Schema.boolean()
      .default(false)
      .description('启用麻瓜屋账号绑定、网站签到与积分兑换。'),
    mguawuApiBaseUrl: Schema.string()
      .role('link')
      .default('https://mguawu.org')
      .description('麻瓜屋网站地址。'),
    mguawuApiSecret: Schema.string()
      .role('secret')
      .description('WordPress 桥接插件 API Secret。'),
    mguawuTimeoutMs: Schema.number()
      .default(20000)
      .description('麻瓜屋 API 请求超时时间。'),
    mguawuSignWithLocalSign: Schema.boolean()
      .default(true)
      .description('执行 op sign 本地签到时，如果用户已绑定麻瓜屋，则顺便执行网站签到。'),
    mguawuExchangeSinglePointLimit: Schema.number()
      .default(5)
      .description('麻瓜屋积分单次最多兑换数量，0 表示不限制。'),
    mguawuExchangeDailyPointLimit: Schema.number()
      .default(5)
      .description('麻瓜屋积分每日最多兑换数量，0 表示不限制。'),
    mguawuExchangeMonthlyPointLimit: Schema.number()
      .default(50)
      .description('麻瓜屋积分每月最多兑换数量，0 表示不限制。'),
  }).description('麻瓜屋桥接设置'),
])

module.exports = {
  Config,
  DEFAULT_LOTTERY_PRIZES,
  DEFAULT_SHOP_ITEMS,
  PLUGIN_VERSION,
}
