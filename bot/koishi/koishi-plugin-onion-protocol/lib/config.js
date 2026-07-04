'use strict'

const { Schema } = require('koishi')

const DEFAULT_OCR_LANGUAGE = 'eng+chi_sim+jpn+kor'
const DEFAULT_OCR_TIMEOUT_MS = 180000
const DEFAULT_RAPID_OCR_URL = 'http://127.0.0.1:8866/ocr'
const PLUGIN_VERSION = '0.4.4'

const DEFAULT_LOTTERY_PRIZES = [
  { name: '未中奖', weight: 700, reward: 0 },
  { name: '安慰奖', weight: 120, reward: 5 },
  { name: '小奖', weight: 90, reward: 10 },
  { name: '中奖', weight: 55, reward: 25 },
  { name: '大奖', weight: 25, reward: 80 },
  { name: '豪华奖', weight: 8, reward: 150 },
  { name: '欧皇奖', weight: 2, reward: 10000 },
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
    cloudBaseUrl: Schema.string()
      .role('link')
      .description('云端 API 地址。'),
    memberKey: Schema.string()
      .role('secret')
      .description('云端查询会员 Key。'),
    deviceHash: Schema.string()
      .description('设备绑定标识。'),
    requestTimeoutMs: Schema.number()
      .default(10000)
      .description('云端请求超时时间。'),
  }).description('云端查询设置'),

  Schema.object({
    enableMonetary: Schema.boolean()
      .default(false)
      .description('启用货币扣费。'),
    queryCost: Schema.number()
      .default(0)
      .description('每次查询消耗货币。'),
    downloadCost: Schema.number()
      .default(0)
      .description('每次下载消耗货币。'),
    monetaryCurrency: Schema.string()
      .default('default')
      .description('货币名称。'),
  }).description('货币设置'),

  Schema.object({
    enableEconomy: Schema.boolean()
      .default(true)
      .description('启用银行、转账和抽奖。'),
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
      .description('每次抽奖消耗货币。'),
    lotteryDailyLimit: Schema.number()
      .default(60)
      .description('每人每日抽奖次数。'),
    lotteryTenDrawCount: Schema.number()
      .default(10)
      .description('十连抽次数。'),
    lotteryPityMisses: Schema.number()
      .default(9)
      .description('连续未中奖多少次后触发保底。'),
    lotteryPrizes: Schema.array(Schema.object({
      name: Schema.string().required().description('奖项名称。'),
      weight: Schema.number().required().description('抽中权重。'),
      reward: Schema.number().default(0).description('奖励货币。'),
    }))
      .default(DEFAULT_LOTTERY_PRIZES)
      .description('固定抽奖奖池。'),
    signEnabled: Schema.boolean()
      .default(true)
      .description('启用每日签到。'),
    signMinReward: Schema.number()
      .default(100)
      .description('签到最小奖励货币。'),
    signMaxReward: Schema.number()
      .default(150)
      .description('签到最大奖励货币。'),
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
  }).description('文件发送设置'),

  Schema.object({
    mguawuEnabled: Schema.boolean()
      .default(false)
      .description('启用麻瓜屋网站签到。'),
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
  }).description('麻瓜屋签到设置'),
])

module.exports = {
  Config,
  DEFAULT_LOTTERY_PRIZES,
  PLUGIN_VERSION,
}
