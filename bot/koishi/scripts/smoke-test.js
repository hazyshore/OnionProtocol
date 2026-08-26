'use strict'

const assert = require('node:assert/strict')
const crypto = require('node:crypto')
const dns = require('node:dns')
const fs = require('node:fs')
const http = require('node:http')
const Module = require('node:module')

const originalLoad = Module._load
const capturedWorkerArgs = []

Module._load = function patchedLoad(request, parent, isMain) {
  if (request === 'tesseract.js') {
    return {
      createWorker: async (...args) => {
        capturedWorkerArgs.push(args)
        return {
          recognize: async () => ({
            data: { text: 'Missing zipmod: 42_hair\nMissing shader: xukmi/EyeWPlusTess' },
          }),
          terminate: async () => {},
        }
      },
    }
  }
  return originalLoad.call(this, request, parent, isMain)
}

const plugin = require('../koishi-plugin-onion-protocol/lib/index.js')

function createMockContext(extra = {}) {
  const commands = new Map()
  const middlewares = []

  function makeCommand(name, config = {}) {
    const record = {
      name,
      description: '',
      authorityValue: config && config.authority != null ? config.authority : null,
      usageText: '',
      actionHandler: null,
    }
    commands.set(name, record)
    return {
      authority(value) {
        record.authorityValue = value
        return this
      },
      usage(value) {
        record.usageText = value
        return this
      },
      action(handler) {
        record.actionHandler = handler
        return this
      },
      alias(...names) {
        record.aliases = names
        return this
      },
    }
  }

  return {
    ...extra,
    model: extra.model || {
      tables: {},
      extend(name, fields, options) {
        this.tables[name] = { fields, options }
      },
    },
    commands,
    middlewares,
    middleware(handler) {
      middlewares.push(handler)
      return () => {
        const index = middlewares.indexOf(handler)
        if (index >= 0) middlewares.splice(index, 1)
      }
    },
    command(name, ...args) {
      const description = typeof args[0] === 'string' ? args[0] : ''
      const config = typeof args[0] === 'string' ? args[1] : args[0]
      const command = makeCommand(name, config)
      commands.get(name).description = description
      return command
    },
  }
}

function baseConfig(overrides = {}) {
  return {
    publicAuthority: 0,
    adminAuthority: 3,
    cloudBaseUrl: '',
    memberKey: '',
    deviceHash: '',
    requestTimeoutMs: 10000,
    requestRetryCount: 2,
    preferIpv4: true,
    enableMonetary: false,
    queryCost: 0,
    downloadCost: 0,
    monetaryCurrency: 'default',
    enableEconomy: true,
    economyAllowedChannelIds: [],
    economyAllowedChannelHint: '',
    economyDeniedMessage: '小游戏功能仅在洋葱协议-小游戏群开放，请前往741189001群使用。',
    economyTimezoneOffsetMinutes: 480,
    economyDailyResetHour: 0,
    bankDailyInterestBps: 10,
    bankMaxSettleDays: 30,
    transferMinAmount: 1,
    lotteryEnabled: true,
    lotteryCost: 10,
    lotteryDailyLimit: 100,
    lotteryMaxBatchCount: 100,
    lotteryTenDrawCount: 10,
    lotteryPityMisses: 9,
    lotteryLuckyWinMultiplier: 1.5,
    lotteryDynamicWeightEnabled: true,
    lotteryLuckBalanceDecay: 0.98,
    lotteryLossBoostStep: 100,
    lotteryLossBoostRate: 0.05,
    lotteryLossBoostMax: 0.5,
    lotteryProfitNerfStep: 1000,
    lotteryJackpotNerfRate: 0.1,
    lotteryJackpotNerfMax: 0.8,
    lotteryJackpotShieldDraws: 300,
    lotteryJackpotShieldWeightRate: 0.01,
    lotteryPrizes: [
      { name: '未中奖', probability: 60, reward: 0 },
      { name: '安慰奖', probability: 15, reward: 5 },
      { name: '小奖', probability: 12, reward: 10 },
      { name: '中奖', probability: 7, reward: 25 },
      { name: '大奖', probability: 4, reward: 80 },
      { name: '豪华奖', probability: 1.9, reward: 150 },
      { name: '欧皇奖', probability: 0.1, reward: 10000 },
    ],
    signEnabled: true,
    signMinReward: 100,
    signMaxReward: 150,
    loanEnabled: true,
    loanMaxPrincipal: 50,
    loanMaxDebt: 100,
    loanDailyInterestBps: 2000,
    loanMaxSettleDays: 30,
    shopEnabled: true,
    shopItems: [
      { id: 'lottery_ticket', name: '免费抽奖券', price: 80, description: '使用后免费单抽一次。', enabled: true },
      { id: 'ten_lottery_ticket', name: '十连券', price: 700, description: '使用后免费十连抽一次。', enabled: true },
      { id: 'lucky_charm', name: '幸运护符', price: 120, description: '使用后让下一次抽奖有奖励概率提升。', enabled: true },
      { id: 'download_coupon', name: '下载免消费券', price: 150, description: '下载 Mod 时抵扣一次下载消费。', enabled: true },
    ],
    rankLimit: 10,
    enableImageOcr: true,
    ocrEngine: 'rapidocr',
    ocrServiceUrl: 'https://ocr.example.invalid/ocr',
    ocrUploadField: 'image_file',
    ocrLanguage: 'eng+chi_sim+jpn+kor',
    ocrLangPath: 'tessdata',
    ocrCachePath: 'data/tesseract',
    ocrGzip: true,
    ocrTimeoutMs: 180000,
    ocrMaxImageBytes: 8 * 1024 * 1024,
    ocrPreprocess: true,
    recentImageTtlMs: 10 * 60 * 1000,
    pendingDownloadTtlMs: 10 * 60 * 1000,
    sendFileMode: 'koishi-file',
    allowGroupFileSend: false,
    sendFilenameMode: 'zip-for-zipmod',
    sentFileKeepMs: 1000,
    mguawuEnabled: false,
    mguawuApiBaseUrl: 'https://mguawu.org',
    mguawuApiSecret: '',
    mguawuTimeoutMs: 20000,
    mguawuSignWithLocalSign: true,
    mguawuExchangeSinglePointLimit: 5,
    mguawuExchangeDailyPointLimit: 5,
    mguawuExchangeMonthlyPointLimit: 50,
    ...overrides,
  }
}

function economyDay(config = {}) {
  const offsetMinutes = Number.isFinite(Number(config.economyTimezoneOffsetMinutes))
    ? Number(config.economyTimezoneOffsetMinutes)
    : 480
  const resetHour = Number.isFinite(Number(config.economyDailyResetHour))
    ? Math.min(23, Math.max(0, Number(config.economyDailyResetHour)))
    : 0
  return Math.floor((Date.now() + offsetMinutes * 60 * 1000 - resetHour * 60 * 60 * 1000) / (24 * 60 * 60 * 1000))
}

function createSession(overrides = {}) {
  return {
    platform: 'qq',
    userId: 'test-user',
    channelId: 'test-channel',
    user: { id: 10001, authority: 0 },
    ...overrides,
  }
}

function createEconomyContext(initialWallet = {}) {
  const tables = {
    monetary: [],
    onion_bank: [],
    onion_economy_daily: [],
    onion_economy_log: [],
    onion_loan: [],
    onion_lottery_state: [],
    onion_inventory: [],
    onion_economy_profile: [],
    onion_mguawu_binding: [],
    onion_mguawu_exchange: [],
    binding: [],
    deerpipe: [],
    user: [],
  }
  for (const [uid, value] of Object.entries(initialWallet)) {
    tables.monetary.push({ uid: Number(uid), currency: 'default', value: Number(value) })
    tables.user.push({ id: Number(uid) })
  }
  let logId = 1

  function matchQuery(row, query) {
    if (query == null || typeof query !== 'object') return row.id === query
    return Object.entries(query).every(([key, value]) => row[key] === value)
  }

  function primaryQuery(table, row) {
    if (table === 'monetary') return { uid: row.uid, currency: row.currency }
    if (table === 'onion_bank') return { uid: row.uid, currency: row.currency }
    if (table === 'onion_economy_daily') return { uid: row.uid, currency: row.currency, day: row.day }
    if (table === 'onion_loan') return { uid: row.uid, currency: row.currency }
    if (table === 'onion_lottery_state') return { uid: row.uid, currency: row.currency }
    if (table === 'onion_inventory') return { uid: row.uid, currency: row.currency, itemId: row.itemId }
    if (table === 'onion_economy_profile') return { uid: row.uid, currency: row.currency }
    if (table === 'onion_mguawu_binding') return { uid: row.uid }
    if (table === 'onion_mguawu_exchange') return { requestId: row.requestId }
    if (table === 'binding') return { aid: row.aid, pid: row.pid }
    if (table === 'deerpipe') return { userid: row.userid }
    if (table === 'user') return { id: row.id }
    return { id: row.id }
  }

  const database = {
    async get(table, query, fields) {
      const rows = (tables[table] || []).filter((row) => matchQuery(row, query))
      if (!fields) return rows.map((row) => ({ ...row }))
      return rows.map((row) => {
        const picked = {}
        for (const field of fields) picked[field] = row[field]
        return picked
      })
    },
    async create(table, data) {
      const row = { ...data }
      if (table === 'onion_economy_log') row.id = logId++
      tables[table] ||= []
      tables[table].push(row)
      return { ...row }
    },
    async set(table, query, data) {
      const rows = tables[table] || []
      for (const row of rows) {
        if (matchQuery(row, query)) Object.assign(row, typeof data === 'function' ? data(row) : data)
      }
    },
    async remove(table, query) {
      const rows = tables[table] || []
      tables[table] = rows.filter((row) => !matchQuery(row, query))
    },
    async getUser(_platform, pid) {
      const uid = Number(pid)
      return Number.isFinite(uid) && tables.user.some((row) => row.id === uid) ? { id: uid } : null
    },
  }
  const monetary = {
    async cost(uid, amount, currency = 'default') {
      let [row] = await database.get('monetary', { uid, currency })
      if (!row || Number(row.value || 0) < amount) throw new Error('insufficient balance.')
      const actual = tables.monetary.find((item) => item.uid === uid && item.currency === currency)
      actual.value -= amount
    },
    async gain(uid, amount, currency = 'default') {
      let actual = tables.monetary.find((item) => item.uid === uid && item.currency === currency)
      if (!actual) {
        actual = { uid, currency, value: 0 }
        tables.monetary.push(actual)
      }
      actual.value += amount
      if (!tables.user.some((row) => row.id === uid)) tables.user.push({ id: uid })
    },
  }
  return { ctx: createMockContext({ database, monetary }), tables }
}

async function main() {
  const originalFetch = global.fetch
  const originalNow = Date.now
  const originalRandom = Math.random

  try {
    assert.deepEqual(plugin.inject, { optional: ['database', 'monetary', 'http'] })

    const ctx = createMockContext()
    plugin.apply(ctx, baseConfig())

    if (typeof dns.getDefaultResultOrder === 'function') {
      assert.equal(dns.getDefaultResultOrder(), 'ipv4first')
    }

    assert(ctx.commands.has('op [input:text]'), 'op router command should be registered')
    assert(ctx.commands.has('op.ping'), 'op.ping command should be registered')
    assert(ctx.commands.has('op.help'), 'op.help command should be registered')
    assert(ctx.commands.has('op.guid <guid:text>'), 'op.guid command should be registered')
    assert(ctx.commands.has('op.shader <name:text>'), 'op.shader command should be registered')
    assert(ctx.commands.has('op.ocr [text:text]'), 'op.ocr command should be registered')
    assert(ctx.commands.has('op.coin'), 'op.coin command should be registered')
    assert(ctx.commands.has('op.bank [input:text]'), 'op.bank command should be registered')
    assert(ctx.commands.has('op.bank.in <amount:text>'), 'op.bank.in command should be registered')
    assert(ctx.commands.has('op.bank.out <amount:text>'), 'op.bank.out command should be registered')
    assert(ctx.commands.has('op.pay <input:text>'), 'op.pay command should be registered')
    assert(ctx.commands.has('op.sign'), 'op.sign command should be registered')
    assert(ctx.commands.has('op.loan [amount:text]'), 'op.loan command should be registered')
    assert(ctx.commands.has('op.repay <amount:text>'), 'op.repay command should be registered')
    assert(ctx.commands.has('op.lottery [count:text]'), 'op.lottery command should be registered')
    assert(ctx.commands.has('op.lottery.prob'), 'op.lottery.prob command should be registered')
    assert(ctx.commands.has('op.lottery.probability'), 'op.lottery.probability command should be registered')
    assert(ctx.commands.has('op.shop [input:text]'), 'op.shop command should be registered')
    assert(ctx.commands.has('op.bag [input:text]'), 'op.bag command should be registered')
    assert(ctx.commands.has('op.use <item:text>'), 'op.use command should be registered')
    assert(ctx.commands.has('op.rank [type:text]'), 'op.rank command should be registered')
    assert(ctx.commands.has('op.name [name:text]'), 'op.name command should be registered')
    assert(ctx.commands.has('op.mguawu [input:text]'), 'op.mguawu command should be registered')
    assert(ctx.commands.has('op.mguawu.bind <code:text>'), 'op.mguawu.bind command should be registered')
    assert(ctx.commands.has('op.mguawu.sign'), 'op.mguawu.sign command should be registered')
    assert(ctx.commands.has('op.mguawu.exchange <amount:text>'), 'op.mguawu.exchange command should be registered')
    assert(ctx.commands.has('op.mguawu.status'), 'op.mguawu.status command should be registered')
    assert(ctx.commands.has('op.mguawu.unbind'), 'op.mguawu.unbind command should be registered')
    assert(ctx.commands.has('op.filetest [size:text]'), 'op.filetest command should be registered')
    assert(ctx.commands.has('op.send <id:text>'), 'op.send command should be registered')

    const argv = { session: createSession() }
    const op = ctx.commands.get('op [input:text]').actionHandler
    assert.equal(await op(argv, 'ping'), 'OnionProtocol 机器人在线')
    const helpReply = await op(argv, 'help')
    assert.match(helpReply, /OnionProtocol 指令：/)
    assert.match(helpReply, /op guid <GUID>  查询云端 Mod 收录状态/)
    assert.match(helpReply, /op coin  查询当前洋葱币/)
    assert.match(helpReply, /op bank  查看钱包和银行余额/)
    assert.match(helpReply, /op 抽奖概率  查看当前奖项概率和保底概率/)
    assert.match(helpReply, /op shop  查看积分商店/)
    assert.match(helpReply, /op rank \[类型\]  查看排行榜/)
    assert.match(helpReply, /op name 昵称  设置排行榜显示名/)
    assert.match(helpReply, /op mguawu  查看麻瓜屋绑定状态/)
    assert.match(helpReply, /op mguawu exchange 1000  用洋葱币兑换网站积分/)
    assert.match(await op(argv, 'guid com.example.mod'), /云端查询暂未接入/)
    assert.match(await op(argv, 'shader xukmi\/EyeWPlusTess'), /Shader 云端查询暂未接入/)
    assert.match(await op(argv, 'ocr'), /用法：op ocr/)
    assert.match(await op(argv, 'send 1'), /权限不足/)
    assert.match(await op(argv, 'coin'), /洋葱币系统未启用/)

    const filetest = ctx.commands.get('op.filetest [size:text]').actionHandler
    assert.match(await filetest({ session: argv.session }), /文件发送当前未开启/)

    const economyUnavailable = await op(argv, 'bank')
    assert.match(economyUnavailable, /洋葱币系统未启用/)

    const { ctx: floatCtx, tables: floatTables } = createEconomyContext({ 10001: 99.19999999999999 })
    plugin.apply(floatCtx, baseConfig())
    const floatOp = floatCtx.commands.get('op [input:text]').actionHandler
    floatTables.onion_bank.push({
      uid: 10001,
      currency: 'default',
      balance: 28.000000000000004,
      interestRemainder: 0,
      settledDay: economyDay(baseConfig()),
      updatedAt: new Date(),
    })
    assert.equal(await floatOp(argv, 'coin'), '当前洋葱币：99.2')
    assert.equal(await floatOp(argv, 'bank'), '钱包：99.2\n银行：28\n日利率：0.10%')

    const { ctx: economyCtx, tables: economyTables } = createEconomyContext({ 10001: 1000, 10002: 100 })
    assert.equal(baseConfig().lotteryDailyLimit, 100)
    assert.equal(baseConfig().lotteryMaxBatchCount, 100)
    plugin.apply(economyCtx, baseConfig({ lotteryDailyLimit: 10 }))
    const economyOp = economyCtx.commands.get('op [input:text]').actionHandler
    assert.equal(await economyOp(argv, 'bank'), '钱包：1000\n银行：0\n日利率：0.10%')
    assert.equal(await economyOp(argv, 'bank in 100'), '存款成功：100')
    assert.equal(economyTables.monetary.find((row) => row.uid === 10001).value, 900)
    assert.equal(economyTables.onion_bank.find((row) => row.uid === 10001).balance, 100)
    assert.equal(await economyOp(argv, 'bank out 40'), '取款成功：40')
    assert.equal(economyTables.monetary.find((row) => row.uid === 10001).value, 940)
    assert.equal(economyTables.onion_bank.find((row) => row.uid === 10001).balance, 60)
    assert.equal(await economyOp(argv, 'bank out 999'), '银行余额不足。')

    const { ctx: limitedCtx } = createEconomyContext({ 10001: 1000 })
    plugin.apply(limitedCtx, baseConfig({
      economyAllowedChannelIds: ['game-channel'],
      economyAllowedChannelHint: '小游戏群',
    }))
    const limitedOp = limitedCtx.commands.get('op [input:text]').actionHandler
    assert.equal(
      await limitedOp({ session: createSession({ channelId: 'other-channel' }) }, 'lottery'),
      '小游戏功能仅在洋葱协议-小游戏群开放，请前往741189001群使用。',
    )
    assert.equal(
      await limitedOp({ session: createSession({ channelId: 'other-channel' }) }, 'coin'),
      '当前洋葱币：1000',
    )
    assert.equal(
      await limitedOp({ session: createSession({ channelId: 'other-channel' }) }, 'bank'),
      '钱包：1000\n银行：0\n日利率：0.10%',
    )
    Math.random = () => 0
    assert.equal(
      await limitedOp({ session: createSession({ channelId: 'game-channel' }) }, 'lottery'),
      '花费 10 洋葱币进行抽奖。\n抽奖结果：未中奖，获得 0',
    )
    assert.equal(
      await limitedOp({ session: createSession({ channelId: 'other-channel', user: { id: 10002, authority: 0 } }) }, 'sign'),
      '签到成功：获得 100 洋葱币。\n到账洋葱币：100\n当前欠款：0',
    )
    assert.match(
      await limitedOp({ session: createSession({ channelId: 'other-channel' }) }, 'rank coin'),
      /洋葱币排行榜：/,
    )
    assert.match(
      await limitedOp({ session: createSession({ channelId: 'other-channel' }) }, 'guid com.example.mod'),
      /云端查询暂未接入/,
    )

    const { ctx: combinedSignCtx, tables: combinedSignTables } = createEconomyContext({ 10001: 0 })
    plugin.apply(combinedSignCtx, baseConfig({
      mguawuEnabled: true,
      mguawuApiBaseUrl: 'https://mguawu.example.invalid',
      mguawuApiSecret: 'mguawu-secret',
    }))
    const combinedSignOp = combinedSignCtx.commands.get('op [input:text]').actionHandler
    Math.random = () => 0
    assert.equal(
      await combinedSignOp(argv, 'sign'),
      '签到成功：获得 100 洋葱币。\n到账洋葱币：100\n当前欠款：0',
    )
    combinedSignTables.onion_economy_daily.length = 0
    combinedSignTables.onion_mguawu_binding.push({
      uid: 10001,
      platform: 'qq',
      platformUserId: 'test-user',
      wpUserId: 88,
      displayName: '麻瓜屋用户',
      boundAt: new Date(),
      lastSignAt: null,
    })
    let combinedSignFetchCount = 0
    global.fetch = async (url, options) => {
      combinedSignFetchCount += 1
      assert.match(url, /\/sign\?_op=/)
      assert.equal(options.headers['x-mguawu-secret'], 'mguawu-secret')
      const body = JSON.parse(options.body)
      assert.equal(body.wp_user_id, 88)
      return {
        ok: true,
        text: async () => JSON.stringify({
          success: true,
          message: '签到成功！ 积分+5 经验值+2',
          points: 5,
          integral: 2,
        }),
      }
    }
    assert.equal(
      await combinedSignOp(argv, 'sign'),
      '签到成功：获得 100 洋葱币。\n到账洋葱币：100\n当前欠款：0\n麻瓜屋签到成功：积分+5 经验值+2',
    )
    assert.equal(combinedSignFetchCount, 1)
    assert(combinedSignTables.onion_mguawu_binding[0].lastSignAt instanceof Date)

    const { ctx: aliasCtx } = createEconomyContext({ 10001: 1000 })
    plugin.apply(aliasCtx, baseConfig())
    const aliasOp = aliasCtx.commands.get('op [input:text]').actionHandler
    const bankIn = aliasCtx.commands.get('op.bank.in <amount:text>').actionHandler
    const bankOut = aliasCtx.commands.get('op.bank.out <amount:text>').actionHandler
    assert.equal(await bankIn(argv, '100'), '存款成功：100')
    assert.equal(await bankOut(argv, '100'), '取款成功：100')
    assert.equal(await bankIn(argv, '100'), '存款成功：100')
    assert.equal(await aliasOp({
      session: createSession({ content: '取钱 100' }),
    }, 'bank out'), '取款成功：100')
    assert.equal(await bankIn(argv, '100'), '存款成功：100')
    assert.equal(await aliasOp({
      session: createSession({ content: '取钱 100' }),
    }, 'bank op.bank.out'), '取款成功：100')
    assert.equal(await aliasOp({
      session: createSession({ content: 'op bank out --123' }),
    }, 'bank out --123'), '金额必须是正整数。')
    assert.equal(await aliasOp({
      session: createSession({ content: 'op bank out -666abc' }),
    }, 'bank out -666abc'), '金额必须是正整数。')
    assert.equal(await aliasOp({
      session: createSession({ content: 'op bank in 10.5' }),
    }, 'bank in 10.5'), '金额必须是正整数。')
    assert.equal(await aliasOp({
      session: createSession({ content: 'op bank out 0.00' }),
    }, 'bank out 0.00'), '金额必须是正整数。')

    const bankRecord = economyTables.onion_bank.find((row) => row.uid === 10001)
    bankRecord.balance = 10000
    bankRecord.interestRemainder = 0
    bankRecord.settledDay = economyDay(baseConfig()) - 2
    assert.equal(await economyOp(argv, 'bank'), '钱包：940\n银行：10020\n日利率：0.10%')
    assert.equal(await economyOp(argv, 'bank'), '钱包：940\n银行：10020\n日利率：0.10%')
    bankRecord.settledDay = economyDay(baseConfig()) - 100
    assert.equal(await economyOp(argv, 'bank'), '钱包：940\n银行：10320\n日利率：0.10%')

    assert.equal(await economyOp(argv, 'pay 10002 20'), '转账成功：已向目标转账 20')
    assert.equal(economyTables.monetary.find((row) => row.uid === 10001).value, 920)
    assert.equal(economyTables.monetary.find((row) => row.uid === 10002).value, 120)
    assert.equal(await economyOp(argv, 'pay 999999 20'), '未找到转账目标。请使用 @用户 或 Koishi 用户 ID。')

    const { ctx: loanCtx, tables: loanTables } = createEconomyContext({ 10001: 0 })
    plugin.apply(loanCtx, baseConfig())
    const loanOp = loanCtx.commands.get('op [input:text]').actionHandler
    assert.equal(await loanOp(argv, 'loan'), '可借额度：50\n当前欠款：0\n每日利息：20.00%')
    assert.equal(await loanOp(argv, 'loan 50'), '借款成功：50\n当前欠款：50\n每日利息：20.00%\n每日签到收入会优先偿还欠款。')
    assert.equal(loanTables.monetary.find((row) => row.uid === 10001).value, 50)
    assert.equal(await loanOp(argv, 'loan 10'), '还有欠款未还，不能继续借钱。')
    Math.random = () => 0
    assert.equal(await loanOp(argv, 'sign'), '签到成功：获得 100 洋葱币。\n偿还欠款：50\n到账洋葱币：50\n当前欠款：0')
    assert.equal(await loanOp(argv, 'sign'), '今日已签到。')
    const loanRecord = loanTables.onion_loan.find((row) => row.uid === 10001)
    loanRecord.debt = 50
    loanRecord.interestRemainder = 0
    loanRecord.settledDay = economyDay(baseConfig()) - 1
    assert.equal(await loanOp(argv, 'loan'), '可借额度：50\n当前欠款：60\n每日利息：20.00%')
    assert.equal(await loanOp(argv, 'repay 20'), '还款成功：20\n剩余欠款：40')
    assert.equal(loanTables.monetary.find((row) => row.uid === 10001).value, 80)

    const { ctx: resetCtx } = createEconomyContext({ 10001: 0 })
    plugin.apply(resetCtx, baseConfig())
    const resetOp = resetCtx.commands.get('op [input:text]').actionHandler
    Date.now = () => Date.UTC(2026, 6, 4, 15, 59, 59)
    Math.random = () => 0
    assert.equal(await resetOp(argv, 'sign'), '签到成功：获得 100 洋葱币。\n到账洋葱币：100\n当前欠款：0')
    assert.equal(await resetOp(argv, 'sign'), '今日已签到。')
    Date.now = () => Date.UTC(2026, 6, 4, 16, 0, 0)
    assert.equal(await resetOp(argv, 'sign'), '签到成功：获得 100 洋葱币。\n到账洋葱币：100\n当前欠款：0')
    Date.now = originalNow

    const { ctx: tenCtx, tables: tenTables } = createEconomyContext({ 10001: 1000 })
    plugin.apply(tenCtx, baseConfig({ lotteryDailyLimit: 20 }))
    const tenOp = tenCtx.commands.get('op [input:text]').actionHandler
    Math.random = () => 0
    assert.equal(await tenOp(argv, 'lottery 10'), '花费 100 洋葱币进行 10 连抽。\n抽奖结果：未中奖 x9，安慰奖 x1，获得 5\n保底触发：1 次')
    assert.equal(tenTables.monetary.find((row) => row.uid === 10001).value, 905)
    assert.equal(await tenOp(argv, 'lottery 2'), '花费 20 洋葱币进行 2 连抽。\n抽奖结果：未中奖 x2，获得 0')

    const { ctx: hundredCtx, tables: hundredTables } = createEconomyContext({ 10001: 2000 })
    plugin.apply(hundredCtx, baseConfig({ lotteryDailyLimit: 100, lotteryMaxBatchCount: 100 }))
    const hundredOp = hundredCtx.commands.get('op [input:text]').actionHandler
    Math.random = () => 0
    assert.equal(await hundredOp(argv, 'lottery 100'), '花费 1000 洋葱币进行 100 连抽。\n抽奖结果：未中奖 x90，安慰奖 x10，获得 50\n保底触发：10 次')
    assert.equal(hundredTables.monetary.find((row) => row.uid === 10001).value, 1050)
    assert.equal(await hundredOp(argv, 'lottery 101'), '用法：op lottery 或 op lottery <次数>，单次最多 100 次。')

    const { ctx: dynamicCtx, tables: dynamicTables } = createEconomyContext({ 10001: 1000, 10002: 1000 })
    plugin.apply(dynamicCtx, baseConfig())
    const dynamicOp = dynamicCtx.commands.get('op [input:text]').actionHandler
    dynamicTables.onion_lottery_state.push({ uid: 10001, currency: 'default', missCount: 0, luckyDraws: 0, luckBalance: -1000, updatedAt: new Date() })
    Math.random = () => 0.55
    const lossBoostReply = await dynamicOp(argv, 'lottery')
    assert.equal(lossBoostReply, '花费 10 洋葱币进行抽奖。\n抽奖结果：安慰奖，获得 5')
    assert.doesNotMatch(lossBoostReply, /保底|冷却|削弱/)
    assert(dynamicTables.onion_lottery_state.find((row) => row.uid === 10001).luckBalance < -900)
    dynamicTables.onion_lottery_state.push({ uid: 10002, currency: 'default', missCount: 0, luckyDraws: 0, luckBalance: 10000, updatedAt: new Date() })
    Math.random = () => 0.999
    const jackpotNerfReply = await dynamicOp({ session: createSession({ user: { id: 10002, authority: 0 } }) }, 'lottery')
    assert.equal(jackpotNerfReply, '花费 10 洋葱币进行抽奖。\n抽奖结果：豪华奖，获得 150\n欧皇降临！获得 150 洋葱币。')
    assert.doesNotMatch(jackpotNerfReply, /保底|冷却|削弱/)
    dynamicTables.onion_lottery_state.push({ uid: 10003, currency: 'default', missCount: 0, luckyDraws: 0, luckBalance: 0, jackpotShieldDraws: 300, updatedAt: new Date() })
    dynamicTables.monetary.push({ uid: 10003, currency: 'default', value: 1000 })
    dynamicTables.user.push({ id: 10003 })
    Math.random = () => 0.999
    const shieldReply = await dynamicOp({ session: createSession({ user: { id: 10003, authority: 0 } }) }, 'lottery')
    assert.equal(shieldReply, '花费 10 洋葱币进行抽奖。\n抽奖结果：豪华奖，获得 150\n欧皇降临！获得 150 洋葱币。')
    assert.equal(dynamicTables.onion_lottery_state.find((row) => row.uid === 10003).jackpotShieldDraws, 299)
    assert.doesNotMatch(shieldReply, /保底|冷却|削弱/)

    const lotteryProbabilityReply = await economyOp(argv, '抽奖概率')
    assert.match(lotteryProbabilityReply, /抽奖概率：/)
    assert.match(lotteryProbabilityReply, /保底抽数：连续 9 次未中奖后，下次抽奖触发保底。/)
    assert.match(lotteryProbabilityReply, /奖项 \| 概率 \| 保底概率 \| 奖励/)
    assert.match(lotteryProbabilityReply, /未中奖 \| 60% \| - \| 0/)
    assert.match(lotteryProbabilityReply, /安慰奖 \| 15% \| 37\.5% \| 5/)
    assert.match(lotteryProbabilityReply, /中奖 \| 7% \| 17\.5% \| 25/)
    assert.match(lotteryProbabilityReply, /欧皇奖 \| 0\.1% \| 0\.25% \| 10000/)
    assert.equal(await economyCtx.commands.get('op.lottery.prob').actionHandler(argv), lotteryProbabilityReply)
    assert.equal(await economyOp(argv, 'lottery prob'), lotteryProbabilityReply)

    Math.random = () => 0.999
    assert.equal(await economyOp(argv, 'lottery'), '花费 10 洋葱币进行抽奖。\n抽奖结果：欧皇奖，获得 10000\n欧皇降临！获得 10000 洋葱币。')
    assert.equal(economyTables.monetary.find((row) => row.uid === 10001).value, 10910)
    assert.equal(economyTables.onion_lottery_state.find((row) => row.uid === 10001).jackpotShieldDraws, 300)
    for (let index = 0; index < 9; index++) {
      Math.random = () => 0
      assert.equal(await economyOp(argv, 'lottery'), '花费 10 洋葱币进行抽奖。\n抽奖结果：未中奖，获得 0')
    }
    assert.equal(economyTables.onion_lottery_state.find((row) => row.uid === 10001).jackpotShieldDraws, 291)
    assert.equal(await economyOp(argv, 'lottery'), '今日抽奖次数已用完。每日上限：10')

    const { ctx: shopCtx, tables: shopTables } = createEconomyContext({ 10001: 3000, 10002: 5000, 10003: 200 })
    plugin.apply(shopCtx, baseConfig({ lotteryDailyLimit: 60 }))
    const shopOp = shopCtx.commands.get('op [input:text]').actionHandler
    assert.match(await shopOp(argv, 'shop'), /商品ID \| 名称 \| 价格 \| 用途/)
    assert.match(await shopOp(argv, 'shop'), /lucky_charm \| 幸运护符 \| 120/)
    assert.equal(await shopOp(argv, 'bag'), '背包为空。')
    assert.equal(await shopOp(argv, 'shop buy lucky_charm'), '购买成功：幸运护符 x1，消费 120 洋葱币')
    assert.equal(shopTables.monetary.find((row) => row.uid === 10001).value, 2880)
    assert.equal(shopTables.onion_inventory.find((row) => row.uid === 10001 && row.itemId === 'lucky_charm').count, 1)
    assert.match(await shopOp(argv, 'bag'), /幸运护符 x1[\s\S]*ID：lucky_charm/)
    assert.equal(await shopOp(argv, 'use lucky_charm'), '使用成功：幸运护符 x1\n幸运护符已准备，下次抽奖自动生效。')
    assert.equal(shopTables.onion_lottery_state.find((row) => row.uid === 10001).luckyDraws, 1)
    Math.random = () => 0.6
    assert.equal(await shopOp(argv, 'lottery'), '花费 10 洋葱币进行抽奖。\n幸运护符生效：本次有奖励概率提升。\n抽奖结果：安慰奖，获得 5')
    assert.equal(shopTables.onion_lottery_state.find((row) => row.uid === 10001).luckyDraws, 0)
    assert.equal(await shopOp(argv, 'shop buy lottery_ticket'), '购买成功：免费抽奖券 x1，消费 80 洋葱币')
    Math.random = () => 0
    assert.equal(await shopOp(argv, 'use lottery_ticket'), '使用成功：免费抽奖券 x1\n使用免费券进行抽奖。\n抽奖结果：未中奖，获得 0')
    assert.equal(await shopOp(argv, 'shop buy ten_lottery_ticket'), '购买成功：十连券 x1，消费 700 洋葱币')
    assert.equal(await shopOp(argv, 'use ten_lottery_ticket'), '使用成功：十连券 x1\n使用免费券进行 10 连抽。\n抽奖结果：未中奖 x9，安慰奖 x1，获得 5\n保底触发：1 次')
    assert.equal(await shopOp(argv, 'shop buy download_coupon'), '购买成功：下载免消费券 x1，消费 150 洋葱币')
    assert.match(await shopOp(argv, 'bag'), /下载免消费券 x1[\s\S]*ID：download_coupon/)
    assert.equal(await shopOp({ session: createSession({ user: { id: 10003, authority: 0 } }) }, 'shop buy ten_lottery_ticket'), '洋葱币不足，无法购买。本次需要 700 洋葱币。')
    shopTables.user.find((row) => row.id === 10002).name = '群友二号'
    shopTables.onion_bank.push({ uid: 10002, currency: 'default', balance: 2000, interestRemainder: 0, settledDay: economyDay(baseConfig()), updatedAt: new Date() })
    shopTables.onion_bank.push({ uid: 10001, currency: 'default', balance: 500, interestRemainder: 0, settledDay: economyDay(baseConfig()), updatedAt: new Date() })
    shopTables.onion_economy_profile.push({ uid: 10002, currency: 'default', signCount: 8, lotteryCount: 20, rareCount: 2, totalSpent: 2000, shopSpent: 0, lotteryReward: 0, updatedAt: new Date() })
    shopTables.binding.push({ aid: 10002, pid: 'qq-openid-10002' })
    shopTables.deerpipe.push({ userid: 'qq-openid-10002', username: '鹿管昵称' })
    assert.match(await shopOp(argv, 'rank coin'), /1\. 鹿管昵称 - 5000/)
    assert.match(await shopOp(argv, 'rank bank'), /1\. 鹿管昵称 - 2000/)
    assert.match(await shopOp(argv, 'rank sign'), /1\. 鹿管昵称 - 8/)
    assert.match(await shopOp(argv, 'rank lottery'), /1\. 鹿管昵称 - 20/)
    assert.match(await shopOp(argv, 'rank rare'), /1\. 鹿管昵称 - 2/)
    assert.match(await shopOp(argv, 'rank spend'), /1\. 鹿管昵称 - 2000/)
    assert.equal(await shopOp(argv, 'name'), '当前昵称未设置。用法：op name 昵称')
    assert.equal(await shopOp(argv, 'name 群友一号'), '昵称已设置：群友一号')
    assert.equal(shopTables.onion_economy_profile.find((row) => row.uid === 10001).displayName, '群友一号')
    assert.equal(shopTables.onion_economy_profile.find((row) => row.uid === 10001).displayNameManual, true)
    shopTables.onion_bank.find((row) => row.uid === 10001).balance = 7000
    assert.match(await shopOp({ session: createSession({ username: '自动昵称', userId: 'qq-openid-10001' }) }, 'rank bank'), /1\. 群友一号 - 7000/)
    assert.match(await shopOp(argv, 'rank bank'), /1\. 群友一号 - 7000/)
    assert.equal(await shopOp(argv, 'name clear'), '昵称已清除。')
    assert.equal(shopTables.onion_economy_profile.find((row) => row.uid === 10001).displayNameManual, false)

    const { ctx: mguawuDisabledCtx } = createEconomyContext({ 10001: 0 })
    plugin.apply(mguawuDisabledCtx, baseConfig())
    const mguawuDisabledOp = mguawuDisabledCtx.commands.get('op [input:text]').actionHandler
    assert.equal(await mguawuDisabledOp(argv, 'mguawu'), '麻瓜屋桥接未配置。')

    const { ctx: mguawuCtx, tables: mguawuTables } = createEconomyContext({ 10001: 5000 })
    plugin.apply(mguawuCtx, baseConfig({
      mguawuEnabled: true,
      mguawuApiBaseUrl: 'https://mguawu.example.invalid',
      mguawuApiSecret: 'mguawu-secret',
    }))
    const mguawuOp = mguawuCtx.commands.get('op [input:text]').actionHandler
    const mguawuRequests = []
    const mguawuFetch = async (url, options) => {
      mguawuRequests.push({ url, options })
      assert.equal(options.headers['x-mguawu-secret'], 'mguawu-secret')
      assert.equal(options.headers['user-agent'], 'Mozilla/5.0')
      assert.equal(options.headers.accept, 'application/json, text/plain, */*')
      assert.equal(options.headers.connection, 'close')
      assert.equal(options.headers.referer, 'https://mguawu.example.invalid/')
      const body = JSON.parse(options.body)
      if (url.includes('/bind')) {
        assert.equal(body.code, 'ABC123')
        return {
          ok: true,
          text: async () => JSON.stringify({
            success: true,
            user: { id: 88, display_name: '麻瓜屋用户' },
          }),
        }
      }
      if (url.includes('/status')) {
        assert.equal(body.wp_user_id, 88)
        return {
          ok: true,
          text: async () => JSON.stringify({ success: true, signed_today: false }),
        }
      }
      if (url.includes('/sign')) {
        assert.equal(body.wp_user_id, 88)
        return {
          ok: true,
          text: async () => JSON.stringify({
            success: true,
            message: '签到成功！ 积分+5 经验值+2',
            points: 5,
            integral: 2,
          }),
        }
      }
      if (url.includes('/exchange')) {
        assert.match(body.request_id, /^opx-[0-9a-f-]{36}$/)
        assert.equal(body.wp_user_id, 88)
        assert.equal(body.koishi_uid, 10001)
        assert.equal(body.platform, 'qq')
        assert.equal(body.platform_user_id, 'test-user')
        assert.equal(body.onion_coins, 2000)
        return {
          ok: true,
          text: async () => JSON.stringify({
            success: true,
            request_id: body.request_id,
            onion_coins: 2000,
            website_points: 2,
            points_balance: 102,
          }),
        }
      }
      if (url.includes('/unbind')) {
        assert.equal(body.wp_user_id, 88)
        return {
          ok: true,
          text: async () => JSON.stringify({ success: true }),
        }
      }
      throw new Error(`unexpected mguawu url: ${url}`)
    }
    global.fetch = mguawuFetch
    assert.equal(await mguawuOp(argv, 'mguawu sign'), '请先登录麻瓜屋生成绑定码，然后发送：op mguawu bind <绑定码>')
    assert.equal(await mguawuOp(argv, 'mguawu bind ABC123'), '麻瓜屋绑定成功：麻瓜屋用户')
    assert.equal(mguawuTables.onion_mguawu_binding[0].wpUserId, 88)
    assert.equal(
      await mguawuOp(argv, 'mguawu status'),
      '麻瓜屋账号：麻瓜屋用户\n今日签到：未签到\n兑换比例：1000 洋葱币 = 1 网站积分\n今日可兑换：5/5 网站积分\n本月可兑换：50/50 网站积分\n兑换状态：正常',
    )
    assert.equal(
      await mguawuOp(argv, 'mguawu exchange 999'),
      '用法：op mguawu exchange <洋葱币>（必须是 1000 的整数倍）',
    )
    assert.equal(
      await mguawuCtx.commands.get('op.mguawu.exchange <amount:text>').actionHandler(argv, '2000'),
      '兑换成功：-2000 洋葱币，+2 网站积分。\n网站积分余额：102',
    )
    assert.equal(mguawuTables.monetary.find((row) => row.uid === 10001).value, 3000)
    assert.equal(mguawuTables.onion_mguawu_exchange.length, 1)
    assert.equal(mguawuTables.onion_mguawu_exchange[0].status, 'completed')
    assert.equal(
      await mguawuOp(argv, 'mguawu exchange 6000'),
      '单次最多兑换 5 网站积分（需要 5000 洋葱币）。',
    )
    assert.equal(
      await mguawuOp(argv, 'mguawu exchange 4000'),
      '今日最多还可兑换 3 网站积分。',
    )
    assert.equal(mguawuTables.monetary.find((row) => row.uid === 10001).value, 3000)

    global.fetch = async () => ({
      ok: true,
      text: async () => JSON.stringify({ success: false, message: '兑换暂时关闭' }),
    })
    assert.equal(
      await mguawuOp(argv, 'mguawu exchange 1000'),
      '麻瓜屋请求失败：兑换暂时关闭\n兑换未完成，1000 洋葱币已退回。',
    )
    assert.equal(mguawuTables.monetary.find((row) => row.uid === 10001).value, 3000)
    assert.equal(mguawuTables.onion_mguawu_exchange[1].status, 'refunded')

    global.fetch = async () => {
      throw new Error('temporary network failure')
    }
    const uncertainExchangeReply = await mguawuOp(argv, 'mguawu exchange 1000')
    assert.match(
      uncertainExchangeReply,
      /^洋葱币已扣除，但网站到账状态暂未确认。[\s\S]*待确认请求：opx-[0-9a-f-]{36}[\s\S]*网络原因：/,
    )
    assert.equal(mguawuTables.monetary.find((row) => row.uid === 10001).value, 2000)
    assert.equal(mguawuTables.onion_mguawu_exchange[2].status, 'charged')

    global.fetch = async (_url, options) => {
      const body = JSON.parse(options.body)
      return {
        ok: true,
        text: async () => JSON.stringify({
          success: true,
          request_id: body.request_id,
          onion_coins: 1000,
          website_points: 1,
          points_balance: 103,
        }),
      }
    }
    assert.equal(
      await mguawuOp(argv, 'mguawu exchange 1000'),
      '兑换成功：-1000 洋葱币，+1 网站积分。\n网站积分余额：103',
    )
    assert.equal(mguawuTables.monetary.find((row) => row.uid === 10001).value, 2000)
    assert.equal(mguawuTables.onion_mguawu_exchange[2].status, 'completed')

    global.fetch = mguawuFetch
    assert.equal(await mguawuOp(argv, 'mguawu sign'), '麻瓜屋签到成功：积分+5 经验值+2')
    assert(mguawuTables.onion_mguawu_binding[0].lastSignAt instanceof Date)

    mguawuTables.onion_mguawu_binding[0].lastSignAt = null
    let alreadySignedFetchCount = 0
    global.fetch = async (url, options) => {
      assert.equal(options.headers['x-mguawu-secret'], 'mguawu-secret')
      assert.equal(options.headers['user-agent'], 'Mozilla/5.0')
      assert.equal(options.headers.accept, 'application/json, text/plain, */*')
      assert.equal(options.headers.connection, 'close')
      assert.equal(options.headers.referer, 'https://mguawu.example.invalid/')
      if (url.includes('/sign')) {
        alreadySignedFetchCount += 1
        return {
          ok: true,
          text: async () => JSON.stringify({ success: true, already_signed: true, message: '今日已签到' }),
        }
      }
      if (url.includes('/unbind')) return { ok: true, text: async () => JSON.stringify({ success: true }) }
      throw new Error(`unexpected mguawu url: ${url}`)
    }
    assert.equal(await mguawuOp(argv, '麻瓜屋签到'), '今日已在麻瓜屋签到。')
    assert(mguawuTables.onion_mguawu_binding[0].lastSignAt instanceof Date)
    assert.equal(await mguawuOp(argv, '麻瓜屋签到'), '今日已在麻瓜屋签到。')
    assert.equal(alreadySignedFetchCount, 1)
    assert.equal(await mguawuCtx.commands.get('op.mguawu.unbind').actionHandler(argv), '麻瓜屋解绑成功。')
    assert.equal(mguawuTables.onion_mguawu_binding.length, 0)

    global.fetch = async () => ({
      ok: false,
      text: async () => JSON.stringify({ success: false, message: '密钥错误' }),
    })
    assert.equal(await mguawuOp(argv, 'mguawu bind BAD'), '麻瓜屋请求失败：密钥错误')

    const { ctx: mguawuHttpCtx } = createEconomyContext({ 10001: 0 })
    const mguawuHttpCalls = []
    mguawuHttpCtx.http = {
      async post(url, body, options) {
        mguawuHttpCalls.push({ url, body, options })
        assert.equal(options.headers['x-mguawu-secret'], 'mguawu-secret')
        assert.equal(options.headers['user-agent'], 'Mozilla/5.0')
        assert.equal(options.headers.connection, 'close')
        return { success: true, user: { id: 99, display_name: 'HTTP 用户' } }
      },
    }
    plugin.apply(mguawuHttpCtx, baseConfig({
      mguawuEnabled: true,
      mguawuApiBaseUrl: 'https://mguawu.example.invalid',
      mguawuApiSecret: 'mguawu-secret',
    }))
    global.fetch = async () => {
      throw new Error('fetch should not be used when ctx.http is available')
    }
    const mguawuHttpOp = mguawuHttpCtx.commands.get('op [input:text]').actionHandler
    assert.equal(await mguawuHttpOp(argv, 'mguawu bind HTTP123'), '麻瓜屋绑定成功：HTTP 用户')
    assert.equal(mguawuHttpCalls.length, 1)
    assert.match(mguawuHttpCalls[0].url, /^https:\/\/mguawu\.example\.invalid\/wp-json\/mguawu-koishi\/v1\/bind\?_op=/)

    let fallbackHits = 0
    const fallbackServer = http.createServer((request, response) => {
      fallbackHits += 1
      assert.equal(request.method, 'POST')
      assert.equal(request.headers['x-mguawu-secret'], 'mguawu-secret')
      assert.match(request.url, /^\/wp-json\/mguawu-koishi\/v1\/bind\?_op=/)
      response.writeHead(200, { 'content-type': 'application/json' })
      response.end(JSON.stringify({
        success: true,
        user: { id: 100, display_name: 'IPv4 备用通道用户' },
      }))
    })
    await new Promise((resolve, reject) => {
      fallbackServer.once('error', reject)
      fallbackServer.listen(0, '127.0.0.1', resolve)
    })
    try {
      const fallbackPort = fallbackServer.address().port
      const { ctx: mguawuFallbackCtx } = createEconomyContext({ 10001: 0 })
      let failedPrimaryCalls = 0
      mguawuFallbackCtx.http = {
        async post() {
          failedPrimaryCalls += 1
          throw new Error('fetch primary transport failed')
        },
      }
      plugin.apply(mguawuFallbackCtx, baseConfig({
        mguawuEnabled: true,
        mguawuApiBaseUrl: `http://127.0.0.1:${fallbackPort}`,
        mguawuApiSecret: 'mguawu-secret',
      }))
      const mguawuFallbackOp = mguawuFallbackCtx.commands.get('op [input:text]').actionHandler
      assert.equal(await mguawuFallbackOp(argv, 'mguawu bind IPV4'), '麻瓜屋绑定成功：IPv4 备用通道用户')
      assert.equal(failedPrimaryCalls, 1)
      assert.equal(fallbackHits, 1)
    } finally {
      await new Promise((resolve) => fallbackServer.close(resolve))
    }

    let capturedRequest
    const capturedRequests = []
    global.fetch = async (url, options) => {
      capturedRequest = { url, options }
      capturedRequests.push(capturedRequest)
      const body = JSON.parse(options.body)
      const results = []
      for (const req of body.requirements || []) {
        const normalizedGuid = String(req.guid || '').replace(/\s+/g, ' ')
        if (
          req.guid === 'missing_guid'
          || req.guid === 'giuls.hc'
          || req.guid === 'giu_s.hc'
          || req.guid === 'giu_s.hc_eye_ashes'
          || req.guid === 'eye_ashes'
          || req.guid === 'eyelashes'
          || req.guid === 'giuls.hc_eyelashes'
          || req.guid === 'AntYpanst'
          || req.guid === 'antypanst'
          || req.guid === 'Ant_panst'
          || req.guid === 'ant_panst'
          || req.guid === 'anty.panst'
          || req.guid === '[纸鸢]A_iceSwimwear'
          || req.guid === '[纸鸢]a_iceswimwear'
          || req.guid === '[纸莺]A_iceSwimwear'
          || req.guid === '[纸莺]a_iceswimwear'
          || req.guid === '[纸莺]AliceSwimwear'
          || req.guid === '[纸莺]aliceswimwear'
        ) {
          results.push({ kind: 'guid', guid: req.guid, status: 'not_found' })
        } else if (req.guid === '[纸鸢]AliceSwimwear') {
          results.push({ kind: 'guid', guid: req.guid, status: 'not_found' })
        } else if (req.guid === '[纸鸢]aliceswimwear') {
          results.push({
            kind: 'guid',
            guid: req.guid,
            status: 'available',
            count: 1,
            name: '[纸鸢]AliceSwimwear',
            version: '1.1',
            author: '纸鸢',
            size: 6679429,
          })
        } else if (req.guid === 'AntY.panst') {
          results.push({
            kind: 'guid',
            guid: req.guid,
            status: 'available',
            count: 1,
            name: 'AntY.panst',
            version: '1.0',
            author: 'アラストル',
            size: 1024,
          })
        } else if (normalizedGuid === 'giuls.hc eyelashes') {
          results.push({
            kind: 'guid',
            guid: normalizedGuid,
            status: 'available',
            count: 1,
            name: 'giuls.hc eyelashes',
            version: '1.0',
            author: 'giuls',
            size: 1024,
          })
        } else if (req.guid === 'Theresa_C7' || req.guid === 'theresa_c7') {
          results.push({
            kind: 'guid',
            guid: req.guid,
            status: 'multi_candidate',
            candidates: [{ sha256: 'a'.repeat(64) }, { sha256: 'b'.repeat(64) }],
          })
        } else {
          results.push({
            kind: 'guid',
            guid: req.guid,
            status: 'available',
            count: 1,
            name: 'Test Mod',
            version: '1.0',
            author: 'Tester',
            size: 2048,
          })
        }
      }
      for (const shader of body.shaders || []) {
        results.push({
          kind: 'shader',
          shader_name: shader,
          status: 'available',
          name: 'Test Shader Pack',
          author: 'Shader Author',
          size: 4096,
        })
      }
      return {
        ok: true,
        text: async () => JSON.stringify({ api_version: 2, results }),
      }
    }

    const cloudCtx = createMockContext({
      database: {
        get: async (table, query, fields) => {
          assert.equal(table, 'monetary')
          assert.deepEqual(fields, ['value'])
          if (query.uid === 10001 && query.currency === 'default') return [{ value: 123 }]
          if (query.uid === 10001 && query.currency === 'coin') return [{ value: 456 }]
          return []
        },
      },
    })
    plugin.apply(cloudCtx, baseConfig({
      cloudBaseUrl: 'https://example.invalid/api',
      memberKey: 'member-test-key',
    }))
    const cloudOp = cloudCtx.commands.get('op [input:text]').actionHandler
    assert.equal(await cloudOp(argv, 'coin'), '当前洋葱币：123')

    const reply = await cloudOp(argv, 'guid com.example.mod')
    assert.match(reply, /云端已收录：com\.example\.mod/)
    assert.match(reply, /名称：Test Mod/)
    assert.match(reply, /可发送：是/)
    assert.match(reply, /可下载序号：1/)
    assert.match(reply, /请回复本消息：下载 <序号>/)
    assert.equal(capturedRequest.url, 'https://example.invalid/api/resolve')
    assert.deepEqual(JSON.parse(capturedRequest.options.body), {
      api_version: 2,
      requirements: [{ guid: 'com.example.mod' }],
      shaders: [],
      session: {
        userId: 'test-user',
        channelId: 'test-channel',
        platform: 'qq',
      },
    })
    assert.equal(capturedRequest.options.headers.authorization, 'Bearer member-test-key')
    assert.equal(capturedRequest.options.headers['x-onion-member-key'], 'member-test-key')
    assert.equal(capturedRequest.options.headers['x-api-key'], 'member-test-key')
    assert.equal(capturedRequest.options.headers['user-agent'], 'OnionProtocol CloudMirror/1.0')
    assert.match(capturedRequest.options.headers.accept, /application\/json/)
    assert.match(capturedRequest.options.headers['x-onion-device'], /^[a-f0-9]{64}$/)

    const normalCloudFetch = global.fetch
    let retryAttempts = 0
    global.fetch = async (url, options) => {
      retryAttempts += 1
      if (retryAttempts === 1) throw new Error('fetch failed')
      return normalCloudFetch(url, options)
    }
    const retryReply = await cloudOp({ session: createSession({ channelId: 'retry-channel' }) }, 'guid retry_guid')
    assert.match(retryReply, /云端已收录：retry_guid/)
    assert.equal(retryAttempts, 2)
    global.fetch = normalCloudFetch

    global.fetch = async () => {
      const error = new Error('fetch failed')
      error.cause = {
        code: 'ETIMEDOUT',
        syscall: 'connect',
        address: '203.0.113.10',
        port: 443,
      }
      throw error
    }
    const failedCloudReply = await cloudOp({ session: createSession({ channelId: 'fail-channel' }) }, 'guid fail_guid')
    assert.match(failedCloudReply, /查询失败：OnionProtocol 云端请求失败：fetch failed/)
    assert.match(failedCloudReply, /ETIMEDOUT connect 203\.0\.113\.10:443/)
    global.fetch = normalCloudFetch

    const guidDownloadReply = await cloudCtx.middlewares[0]({
      ...createSession(),
      content: '下载1',
      quote: { content: reply },
    }, async () => 'NEXT')
    assert.match(guidDownloadReply, /已确认下载项：GUID com\.example\.mod/)
    assert.match(guidDownloadReply, /群文件发送当前未开启/)

    assert.equal(await cloudOp(argv, 'guid missing_guid'), '云端未收录：missing_guid')
    const lowercaseFallbackReply = await cloudOp(argv, 'guid [纸鸢]AliceSwimwear')
    assert.match(lowercaseFallbackReply, /云端已收录：\[纸鸢\]AliceSwimwear/)
    assert.match(lowercaseFallbackReply, /名称：\[纸鸢\]AliceSwimwear/)
    const lowercaseFallbackRequests = capturedRequests.slice(-2)
    assert.deepEqual(JSON.parse(lowercaseFallbackRequests[0].options.body).requirements, [
      { guid: '[纸鸢]AliceSwimwear' },
    ])
    assert.deepEqual(JSON.parse(lowercaseFallbackRequests[1].options.body).requirements, [
      { guid: '[纸鸢]aliceswimwear' },
    ])

    const diagReply = await cloudOp(argv, 'diag [纸鸢]aliceswimwear')
    assert.match(diagReply, /OnionProtocol 诊断 v0\.5\.25/)
    assert.match(diagReply, /Endpoint：https:\/\/example\.invalid\/api/)
    assert.match(diagReply, /\[纸鸢\]aliceswimwear -> available/)
    assert.doesNotMatch(diagReply, /member-test-key/)

    const inlineImageCommandReply = await cloudOp(argv, 'ocr<img>')
    assert.doesNotMatch(inlineImageCommandReply, /未知 OnionProtocol 命令/)
    assert.match(inlineImageCommandReply, /没有从文本中识别到可查询的 GUID 或 Shader。/)

    const ocrReply = await cloudOp(argv, 'ocr Missing zipmod: 42_hair\nMissing shader: xukmi/EyeWPlusTess')
    assert.match(ocrReply, /识别到 GUID：1/)
    assert.match(ocrReply, /识别到 Shader：1/)
    assert.match(ocrReply, /GUID: 42_hair \| 云端已收录/)
    assert.match(ocrReply, /Shader: xukmi\/EyeWPlusTess \| 云端已收录/)
    assert.match(ocrReply, /可下载序号：1、2/)
    assert.match(ocrReply, /请回复本消息：下载 <序号>/)

    const downloadReply = await cloudCtx.middlewares[0]({
      ...createSession(),
      content: '下载1',
      quote: { content: ocrReply },
    }, async () => 'NEXT')
    assert.match(downloadReply, /已确认下载项：GUID 42_hair/)
    assert.match(downloadReply, /群文件发送当前未开启/)

    const otherUserDownloadReply = await cloudCtx.middlewares[0]({
      ...createSession({ userId: 'other-user', user: { id: 10002, authority: 0 } }),
      content: '下载1',
      quote: { content: ocrReply },
    }, async () => 'NEXT')
    assert.match(otherUserDownloadReply, /已确认下载项：GUID 42_hair/)

    const unicodeReply = await cloudOp(argv, 'ocr - 纸鸢：[纸鸢]AliceSwimwear\n缺失项：[作者]テスト衣装01')
    assert.match(unicodeReply, /识别到 GUID：5/)
    assert.match(unicodeReply, /GUID: \[纸鸢\]AliceSwimwear \| 云端未收录/)
    assert.match(unicodeReply, /GUID: \[纸鸢\]aliceswimwear \| 云端已收录/)
    assert.doesNotMatch(unicodeReply, /GUID: 纸鸢：/)
    assert.match(unicodeReply, /GUID: \[作者\]テスト衣装01 \| 云端已收录/)
    const ocrLowercaseFallbackRequests = capturedRequests.slice(-2)
    assert.deepEqual(JSON.parse(ocrLowercaseFallbackRequests[0].options.body).requirements, [
      { guid: '[纸鸢]AliceSwimwear' },
      { guid: '[纸鸢]A_iceSwimwear' },
      { guid: '[纸鸢]aliceswimwear' },
      { guid: '[纸鸢]a_iceswimwear' },
      { guid: '[作者]テスト衣装01' },
    ])
    assert.deepEqual(JSON.parse(ocrLowercaseFallbackRequests[1].options.body).requirements, [
      { guid: '[纸鸢]aliceswimwear' },
      { guid: '[纸鸢]a_iceswimwear' },
    ])

    const similarAuthorReply = await cloudOp(argv, 'ocr - 纸莺：[纸莺]AliceSwimwear')
    assert.match(similarAuthorReply, /GUID: \[纸莺\]AliceSwimwear \| 云端未收录/)
    assert.match(similarAuthorReply, /GUID: \[纸鸢\]aliceswimwear \| 云端已收录/)
    assert.match(similarAuthorReply, /GUID: \[纸鸢\]AliceSwimwear \| 云端未收录/)

    const studioItemReply = await cloudOp(argv, 'ocr [267][ao_head][30091] converted to WTF studio item [269][ao_head][30092] converted to WTF studio item [149][ao_waist][7] converted to WTF studio item')
    assert.match(studioItemReply, /识别到 GUID：2/)
    assert.match(studioItemReply, /GUID: ao_head \| 云端已收录/)
    assert.match(studioItemReply, /GUID: ao_waist \| 云端已收录/)
    assert.doesNotMatch(studioItemReply, /convertedtoWTFstudioitem/)

    const noSpaceGuidReply = await cloudOp(argv, 'ocr 纸鸢：Theresa_C7 Theresa C7')
    assert.match(noSpaceGuidReply, /识别到 GUID：2/)
    assert.match(noSpaceGuidReply, /GUID: Theresa_C7 \| 多候选：2 \| 可选：1-1、1-2/)
    assert.match(noSpaceGuidReply, /GUID: theresa_c7 \| 多候选：2 \| 可选：2-1、2-2/)
    assert.match(noSpaceGuidReply, /可下载序号：1-1、1-2、2-1、2-2/)
    assert.match(noSpaceGuidReply, /请回复本消息：下载 <序号>/)
    assert.doesNotMatch(noSpaceGuidReply, /GUID: Theresa C7/)

    const ambiguousDownloadReply = await cloudCtx.middlewares[0]({
      ...createSession(),
      content: '下载1',
      quote: { content: noSpaceGuidReply },
    }, async () => 'NEXT')
    assert.match(ambiguousDownloadReply, /没有可下载的序号：1/)
    assert.match(ambiguousDownloadReply, /当前可下载序号：1-1、1-2/)

    const candidateDownloadReply = await cloudCtx.middlewares[0]({
      ...createSession(),
      content: '下载 1-2',
      quote: { content: noSpaceGuidReply },
    }, async () => 'NEXT')
    assert.match(candidateDownloadReply, /已确认下载项：GUID Theresa_C7 \(候选 2\)/)

    const dottedGuidReply = await cloudOp(argv, 'ocr Outdated zipmod! Some items are missing! - アラストル Ant Y: AntYpanst')
    assert.match(dottedGuidReply, /GUID: AntY\.panst \| 云端已收录/)
    assert.doesNotMatch(dottedGuidReply, /GUID: Ant_panst \| 云端已收录/)
    const dottedGuidRequests = capturedRequests.slice(-2)
    assert.deepEqual(JSON.parse(dottedGuidRequests[0].options.body).requirements, [
      { guid: 'AntY.panst' },
      { guid: 'anty.panst' },
      { guid: 'AntYpanst' },
      { guid: 'antypanst' },
    ])

    const spacedGuidReply = await cloudOp(argv, 'ocr Missing zipmod: [giuls.hc eyelashes]')
    assert.match(spacedGuidReply, /GUID: giuls\.hc eyelashes \| 云端已收录/)
    assert.doesNotMatch(spacedGuidReply, /GUID: giuls\.hc \| 云端已收录/)
    const spacedGuidRequest = capturedRequests[capturedRequests.length - 1]
    assert.deepEqual(JSON.parse(spacedGuidRequest.options.body).requirements, [
      { guid: 'giuls.hc eyelashes' },
    ])

    const standaloneSpacedGuidReply = await cloudOp(argv, 'ocr [giuls.hc eyelashes]')
    assert.match(standaloneSpacedGuidReply, /识别到 GUID：1/)
    assert.match(standaloneSpacedGuidReply, /GUID: giuls\.hc eyelashes \| 云端已收录/)
    assert.doesNotMatch(standaloneSpacedGuidReply, /GUID: giuls\.hc \| 云端/)
    const standaloneSpacedGuidRequest = capturedRequests[capturedRequests.length - 1]
    assert.deepEqual(JSON.parse(standaloneSpacedGuidRequest.options.body).requirements, [
      { guid: 'giuls.hc eyelashes' },
    ])

    const splitSpacedGuidReply = await cloudOp(argv, 'ocr giuls.hc\neyelashes')
    assert.match(splitSpacedGuidReply, /GUID: giuls\.hc eyelashes \| 云端已收录/)
    assert.doesNotMatch(splitSpacedGuidReply, /GUID: giuls\.hc \| 云端已收录/)
    const splitSpacedGuidRequest = capturedRequests[capturedRequests.length - 1]
    assert.deepEqual(JSON.parse(splitSpacedGuidRequest.options.body).requirements, [
      { guid: 'giu_s.hc' },
      { guid: 'giuls.hc' },
      { guid: 'giuls.hc eyelashes' },
    ])

    const splitBracketSpacedGuidReply = await cloudOp(argv, 'ocr [giuls.hc\neyelashes]')
    assert.match(splitBracketSpacedGuidReply, /GUID: giuls\.hc eyelashes \| 云端已收录/)

    const whitespaceRepairReply = await cloudOp(argv, 'ocr 纸鸢：Theresa C7')
    assert.match(whitespaceRepairReply, /识别到 GUID：2/)
    assert.match(whitespaceRepairReply, /GUID: Theresa_C7 \| 多候选：2 \| 可选：1-1、1-2/)
    assert.match(whitespaceRepairReply, /GUID: theresa_c7 \| 多候选：2 \| 可选：2-1、2-2/)
    assert.deepEqual(JSON.parse(capturedRequest.options.body).requirements, [
      { guid: 'Theresa_C7' },
      { guid: 'theresa_c7' },
    ])

    const koreanReply = await cloudOp(argv, 'ocr 缺失项：[작가]수영복01')
    assert.match(koreanReply, /GUID: \[작가\]수영복01 \| 云端已收录/)

    const japaneseParenReply = await cloudOp(argv, 'ocr [senoo123.HINO shop_PureLove(ピュアラブ)]')
    assert.match(japaneseParenReply, /识别到 GUID：2/)
    assert.match(japaneseParenReply, /GUID: senoo123\.HINO shop_PureLove\(ピュアラブ\) \| 云端已收录/)
    assert.match(japaneseParenReply, /GUID: senoo123\.hino shop_purelove\(ピュアラブ\) \| 云端已收录/)
    assert.doesNotMatch(japaneseParenReply, /GUID: HINO \|/)
    const japaneseParenRequest = capturedRequests[capturedRequests.length - 1]
    assert.deepEqual(JSON.parse(japaneseParenRequest.options.body).requirements, [
      { guid: 'senoo123.HINO shop_PureLove(ピュアラブ)' },
      { guid: 'senoo123.hino shop_purelove(ピュアラブ)' },
    ])

    const shaderLoadReply = await cloudOp(argv, 'ocr Could not load shader: Custom/DistanceAlphaBlend')
    assert.match(shaderLoadReply, /识别到 Shader：1/)
    assert.match(shaderLoadReply, /Shader: Custom\/DistanceAlphaBlend \| 云端已收录/)

    const spacedShaderLoadReply = await cloudOp(argv, 'ocr Could not load shader Custom DistanceAlphaBlend')
    assert.match(spacedShaderLoadReply, /识别到 Shader：1/)
    assert.match(spacedShaderLoadReply, /Shader: Custom\/DistanceAlphaBlend \| 云端已收录/)

    const noisyReply = await cloudOp(argv, 'ocr JTXMisSing Zipmodl|Someyitemsy are) missing MNewBie)] Saelhairk11')
    assert.match(noisyReply, /GUID: Sae_hair_1_1 \| 云端已收录/)

    global.fetch = async (url, options) => {
      if (url === 'https://example.invalid/missing.png') {
        return {
          ok: true,
          headers: new Map([
            ['content-type', 'image/png'],
            ['content-length', '4'],
          ]),
          arrayBuffer: async () => new Uint8Array([1, 2, 3, 4]).buffer,
        }
      }
      if (url === 'https://ocr.example.invalid/ocr') {
        assert.equal(options.method, 'POST')
        return {
          ok: true,
          text: async () => JSON.stringify({
            text: 'Missing zipmod: 42_hair\nMissing shader: xukmi/EyeWPlusTess',
            items: [
              { text: 'Missing zipmod: 42_hair', score: 0.95 },
              { text: 'Missing shader: xukmi/EyeWPlusTess', score: 0.9 },
            ],
          }),
        }
      }
      capturedRequest = { url, options }
      return {
        ok: true,
        text: async () => JSON.stringify({
          api_version: 2,
          results: [
            { kind: 'guid', guid: '42_hair', status: 'available', name: '42_hair' },
            { kind: 'shader', shader_name: 'xukmi/EyeWPlusTess', status: 'available', name: 'Shader Pack' },
          ],
        }),
      }
    }

    const imageOcrReply = await cloudOp(argv, 'ocr https://example.invalid/missing.png')
    assert.match(imageOcrReply, /识别到 GUID：1/)
    assert.match(imageOcrReply, /GUID: 42_hair \| 云端已收录/)

    await cloudCtx.middlewares[0]({
      ...createSession(),
      content: '<img src="https://example.invalid/missing.png"/>',
    }, async () => {})
    const cachedImageReply = await cloudOp(argv, 'ocr')
    assert.match(cachedImageReply, /GUID: 42_hair \| 云端已收录/)

    await cloudCtx.middlewares[0]({
      ...createSession({ userId: 'qq-official-user' }),
      content: '',
      event: {
        message: {
          elements: [{
            type: 'message.image',
            attrs: { fileUrl: 'https://example.invalid/missing.png' },
          }],
        },
      },
    }, async () => {})
    const officialImageReply = await cloudOp({ session: createSession({ userId: 'qq-official-user' }) }, 'ocr')
    assert.match(officialImageReply, /GUID: 42_hair \| 云端已收录/)

    const fallbackCtx = createMockContext()
    plugin.apply(fallbackCtx, baseConfig({
      cloudBaseUrl: 'https://example.invalid/api',
      memberKey: 'member-test-key',
      ocrEngine: 'auto',
    }))
    global.fetch = async (url, options) => {
      if (url === 'https://example.invalid/missing.png') {
        return {
          ok: true,
          headers: new Map([
            ['content-type', 'image/png'],
            ['content-length', '4'],
          ]),
          arrayBuffer: async () => new Uint8Array([1, 2, 3, 4]).buffer,
        }
      }
      if (url === 'https://ocr.example.invalid/ocr') return { ok: false, text: async () => 'offline' }
      capturedRequest = { url, options }
      return {
        ok: true,
        text: async () => JSON.stringify({
          api_version: 2,
          results: [
            { kind: 'guid', guid: '42_hair', status: 'available', name: '42_hair' },
            { kind: 'shader', shader_name: 'xukmi/EyeWPlusTess', status: 'available', name: 'Shader Pack' },
          ],
        }),
      }
    }
    const fallbackOp = fallbackCtx.commands.get('op [input:text]').actionHandler
    const fallbackOcrReply = await fallbackOp(argv, 'ocr https://example.invalid/missing.png')
    assert.match(fallbackOcrReply, /GUID: 42_hair \| 云端已收录/)
    assert.equal(capturedWorkerArgs[0][0], 'eng+chi_sim+jpn+kor')
    assert.equal(capturedWorkerArgs[0][2].langPath.endsWith('/tessdata'), true)
    assert.equal(capturedWorkerArgs[0][2].cachePath.endsWith('/data/tesseract'), true)
    assert.equal(capturedWorkerArgs[0][2].gzip, true)

    const downloadBuffer = Buffer.from('fake zipmod payload')
    const downloadSha256 = crypto.createHash('sha256').update(downloadBuffer).digest('hex')
    let sendCost = 0
    const sendCtx = createMockContext({
      monetary: {
        cost: async (uid, amount, currency) => {
          assert.equal(uid, 10001)
          assert.equal(amount, 5)
          assert.equal(currency, 'default')
          sendCost += amount
        },
        gain: async () => {
          throw new Error('unexpected refund')
        },
      },
    })
    plugin.apply(sendCtx, baseConfig({
      cloudBaseUrl: 'https://example.invalid/api',
      memberKey: 'member-test-key',
      allowGroupFileSend: true,
      enableMonetary: true,
      downloadCost: 5,
    }))
    global.fetch = async (url, options) => {
      if (url === 'https://example.invalid/api/resolve') {
        return {
          ok: true,
          text: async () => JSON.stringify({
            api_version: 2,
            results: [{
              kind: 'guid',
              guid: '42_hair',
              status: 'available',
              name: '42_hair.zipmod',
              sha256: downloadSha256,
              ticket: 'ticket-42',
            }],
          }),
        }
      }
      if (url === 'https://example.invalid/api/download') {
        assert.equal(JSON.parse(options.body).ticket, 'ticket-42')
        return {
          ok: true,
          text: async () => JSON.stringify({ download_url: 'https://cdn.example.invalid/42_hair.zipmod' }),
        }
      }
      if (url === 'https://cdn.example.invalid/42_hair.zipmod') {
        return {
          ok: true,
          arrayBuffer: async () => downloadBuffer.buffer.slice(downloadBuffer.byteOffset, downloadBuffer.byteOffset + downloadBuffer.byteLength),
        }
      }
      throw new Error(`unexpected fetch: ${url}`)
    }
    const sentFiles = []
    let sentDownloadFilePath = ''
    const sendSession = createSession({
      content: '下载1',
      send: async (fragment) => {
        const text = String(fragment)
        sentFiles.push(text)
        const match = text.match(/file:\/\/\/([^"'\s>]+)/)
        if (match && !sentDownloadFilePath) {
          sentDownloadFilePath = decodeURIComponent(match[1]).replace(/\//g, process.platform === 'win32' ? '\\' : '/')
        }
        return ['message-id']
      },
    })
    const sendOp = sendCtx.commands.get('op [input:text]').actionHandler
    const sendOcrReply = await sendOp({ session: sendSession }, 'ocr Missing zipmod: 42_hair')
    assert.match(sendOcrReply, /可下载序号：1/)
    const sendDownloadReply = await sendCtx.middlewares[0]({
      ...sendSession,
      quote: { content: sendOcrReply },
    }, async () => 'NEXT')
    assert.match(sendDownloadReply, /已消费 5 洋葱币。/)
    assert.match(sendDownloadReply, /已提交发送：42_hair\.zipmod/)
    assert.match(sendDownloadReply, /发送文件名：42_hair\.zip/)
    assert.equal(sendCost, 5)
    assert.equal(sentFiles.length, 3)
    assert.match(sentFiles[0], /开始下载：42_hair\.zipmod/)
    assert.match(sentFiles[1], /正在上传群文件/)
    assert.match(sentFiles[2], /42_hair\.zip/)
    assert.ok(sentDownloadFilePath, 'download file path should be captured from file element')
    assert.equal(fs.existsSync(sentDownloadFilePath), true, 'download file should be kept briefly after send returns')

    const filetestReply = await sendCtx.commands.get('op.filetest [size:text]').actionHandler({ session: sendSession })
    assert.equal(filetestReply, '测试文件已提交发送。')
    assert.equal(sentFiles.length, 4)
    assert.match(sentFiles[3], /file/)
    const largeFiletestReply = await sendCtx.commands.get('op.filetest [size:text]').actionHandler({ session: sendSession }, '6')
    assert.equal(largeFiletestReply, '测试文件已提交发送：onion-filetest-6mb.bin（6 MB）')
    assert.equal(sentFiles.length, 5)
    assert.match(sentFiles[4], /onion-filetest-6mb\.bin/)
    const zipmodFiletestReply = await sendCtx.commands.get('op.filetest [size:text]').actionHandler({ session: sendSession }, 'zipmod 6')
    assert.equal(zipmodFiletestReply, '测试文件已提交发送：onion-filetest-6mb.zipmod（6 MB）')
    assert.equal(sentFiles.length, 6)
    assert.match(sentFiles[5], /onion-filetest-6mb\.zipmod/)

    let retryCost = 0
    const retryCtx = createMockContext({
      monetary: {
        cost: async (uid, amount, currency) => {
          assert.equal(uid, 10001)
          assert.equal(amount, 5)
          assert.equal(currency, 'default')
          retryCost += amount
        },
        gain: async () => {
          throw new Error('retry send should not refund on success')
        },
      },
    })
    plugin.apply(retryCtx, baseConfig({
      cloudBaseUrl: 'https://example.invalid/api',
      memberKey: 'member-test-key',
      allowGroupFileSend: true,
      enableMonetary: true,
      downloadCost: 5,
    }))
    const retrySentFiles = []
    let retryFileAttempts = 0
    const retrySession = createSession({
      content: '下载1',
      send: async (fragment) => {
        const text = String(fragment)
        retrySentFiles.push(text)
        if (/file:\/\//.test(text)) {
          retryFileAttempts += 1
          if (retryFileAttempts === 1) throw new Error('Internal Server Error')
        }
        return ['message-id']
      },
    })
    const retryOp = retryCtx.commands.get('op [input:text]').actionHandler
    const retryOcrReply = await retryOp({ session: retrySession }, 'ocr Missing zipmod: 42_hair')
    const retryDownloadReply = await retryCtx.middlewares[0]({
      ...retrySession,
      quote: { content: retryOcrReply },
    }, async () => 'NEXT')
    assert.match(retryDownloadReply, /已消费 5 洋葱币。/)
    assert.match(retryDownloadReply, /发送文件名：onion_mod_[a-f0-9]{12}\.bin/)
    assert.match(retryDownloadReply, /已自动换用兼容文件名重试/)
    assert.equal(retryCost, 5)
    assert.equal(retryFileAttempts, 2)
    assert.equal(retrySentFiles.some((text) => /上传失败，正在换用兼容文件名重试/.test(text)), true)

    let emptyResultCost = 0
    const emptyResultCtx = createMockContext({
      monetary: {
        cost: async (uid, amount, currency) => {
          assert.equal(uid, 10001)
          assert.equal(amount, 5)
          assert.equal(currency, 'default')
          emptyResultCost += amount
        },
        gain: async () => {
          throw new Error('empty-result retry should not refund on success')
        },
      },
    })
    plugin.apply(emptyResultCtx, baseConfig({
      cloudBaseUrl: 'https://example.invalid/api',
      memberKey: 'member-test-key',
      allowGroupFileSend: true,
      enableMonetary: true,
      downloadCost: 5,
    }))
    const emptyResultSentFiles = []
    let emptyResultFileAttempts = 0
    const emptyResultSession = createSession({
      content: '下载1',
      send: async (fragment) => {
        const text = String(fragment)
        emptyResultSentFiles.push(text)
        if (/file:\/\//.test(text)) {
          emptyResultFileAttempts += 1
          if (emptyResultFileAttempts === 1) return []
        }
        return ['message-id']
      },
    })
    const emptyResultOp = emptyResultCtx.commands.get('op [input:text]').actionHandler
    const emptyResultOcrReply = await emptyResultOp({ session: emptyResultSession }, 'ocr Missing zipmod: 42_hair')
    const emptyResultDownloadReply = await emptyResultCtx.middlewares[0]({
      ...emptyResultSession,
      quote: { content: emptyResultOcrReply },
    }, async () => 'NEXT')
    assert.match(emptyResultDownloadReply, /发送文件名：onion_mod_[a-f0-9]{12}\.bin/)
    assert.match(emptyResultDownloadReply, /已自动换用兼容文件名重试/)
    assert.equal(emptyResultCost, 5)
    assert.equal(emptyResultFileAttempts, 2)
    assert.equal(emptyResultSentFiles.some((text) => /上传未返回消息编号，正在换用兼容文件名重试/.test(text)), true)

    let failCost = 0
    let failGain = 0
    const failCtx = createMockContext({
      monetary: {
        cost: async (uid, amount, currency) => {
          assert.equal(uid, 10001)
          assert.equal(amount, 5)
          assert.equal(currency, 'default')
          failCost += amount
        },
        gain: async (uid, amount, currency) => {
          assert.equal(uid, 10001)
          assert.equal(amount, 5)
          assert.equal(currency, 'default')
          failGain += amount
        },
      },
    })
    plugin.apply(failCtx, baseConfig({
      cloudBaseUrl: 'https://example.invalid/api',
      memberKey: 'member-test-key',
      allowGroupFileSend: true,
      enableMonetary: true,
      downloadCost: 5,
    }))
    const failSession = createSession({
      content: '下载1',
      send: async () => {
        throw new Error('group file storage full')
      },
    })
    const failOp = failCtx.commands.get('op [input:text]').actionHandler
    const failOcrReply = await failOp({ session: failSession }, 'ocr Missing zipmod: 42_hair')
    const failDownloadReply = await failCtx.middlewares[0]({
      ...failSession,
      quote: { content: failOcrReply },
    }, async () => 'NEXT')
    assert.equal(failDownloadReply, '文件发送失败：群文件已满，请清理群文件。\n已退回本次下载消费。')
    assert.doesNotMatch(failDownloadReply, /下载链接/)
    assert.doesNotMatch(failDownloadReply, /https?:\/\//)
    assert.equal(failCost, 5)
    assert.equal(failGain, 5)

    const { ctx: couponCtx, tables: couponTables } = createEconomyContext({ 10001: 1000 })
    couponTables.onion_inventory.push({ uid: 10001, currency: 'default', itemId: 'download_coupon', count: 1, updatedAt: new Date() })
    plugin.apply(couponCtx, baseConfig({
      cloudBaseUrl: 'https://example.invalid/api',
      memberKey: 'member-test-key',
      allowGroupFileSend: true,
      enableMonetary: true,
      downloadCost: 5,
    }))
    const couponSentFiles = []
    const couponSession = createSession({
      content: '下载1',
      send: async (fragment) => {
        couponSentFiles.push(String(fragment))
        return ['message-id']
      },
    })
    const couponOp = couponCtx.commands.get('op [input:text]').actionHandler
    const couponOcrReply = await couponOp({ session: couponSession }, 'ocr Missing zipmod: 42_hair')
    const couponDownloadReply = await couponCtx.middlewares[0]({
      ...couponSession,
      quote: { content: couponOcrReply },
    }, async () => 'NEXT')
    assert.match(couponDownloadReply, /已使用下载免消费券。/)
    assert.match(couponDownloadReply, /已提交发送：42_hair\.zipmod/)
    assert.equal(couponSentFiles.length, 3)
    assert.match(couponSentFiles[0], /开始下载：42_hair\.zipmod/)
    assert.match(couponSentFiles[1], /正在上传群文件/)
    assert.match(couponSentFiles[2], /file/)
    assert.equal(couponTables.monetary.find((row) => row.uid === 10001).value, 1000)
    assert.equal(couponTables.onion_inventory.find((row) => row.uid === 10001 && row.itemId === 'download_coupon').count, 0)

    const { ctx: couponFailCtx, tables: couponFailTables } = createEconomyContext({ 10001: 1000 })
    couponFailTables.onion_inventory.push({ uid: 10001, currency: 'default', itemId: 'download_coupon', count: 1, updatedAt: new Date() })
    plugin.apply(couponFailCtx, baseConfig({
      cloudBaseUrl: 'https://example.invalid/api',
      memberKey: 'member-test-key',
      allowGroupFileSend: true,
      enableMonetary: true,
      downloadCost: 5,
    }))
    const couponFailSession = createSession({
      content: '下载1',
      send: async () => {
        throw new Error('group file storage full')
      },
    })
    const couponFailOp = couponFailCtx.commands.get('op [input:text]').actionHandler
    const couponFailOcrReply = await couponFailOp({ session: couponFailSession }, 'ocr Missing zipmod: 42_hair')
    const couponFailDownloadReply = await couponFailCtx.middlewares[0]({
      ...couponFailSession,
      quote: { content: couponFailOcrReply },
    }, async () => 'NEXT')
    assert.equal(couponFailDownloadReply, '文件发送失败：群文件已满，请清理群文件。\n下载免消费券已恢复。')
    assert.equal(couponFailTables.onion_inventory.find((row) => row.uid === 10001 && row.itemId === 'download_coupon').count, 1)

    const internalErrorCtx = createMockContext()
    plugin.apply(internalErrorCtx, baseConfig({ allowGroupFileSend: true }))
    const internalErrorReply = await internalErrorCtx.commands.get('op.filetest [size:text]').actionHandler({
      session: createSession({
        send: async () => {
          throw new Error('Internal Server Error')
        },
      }),
    }, '6')
    assert.match(internalErrorReply, /测试文件发送失败：QQ 官方适配器上传文件失败/)

    const multiBuffer = Buffer.from('fake multi candidate zipmod')
    const multiSha256 = crypto.createHash('sha256').update(multiBuffer).digest('hex')
    const multiCtx = createMockContext()
    plugin.apply(multiCtx, baseConfig({
      cloudBaseUrl: 'https://example.invalid/api',
      memberKey: 'member-test-key',
      allowGroupFileSend: true,
    }))
    const multiFetchCalls = []
    global.fetch = async (url, options = {}) => {
      multiFetchCalls.push({ url, options })
      if (url === 'https://example.invalid/api/resolve') {
        return {
          ok: true,
          text: async () => JSON.stringify({
            api_version: 2,
            results: [{
              kind: 'guid',
              guid: 'Theresa_C7',
              status: 'multi_candidate',
              candidates: [{ sha256: multiSha256, name: 'Chosen.zipmod', size: multiBuffer.length }],
            }],
          }),
        }
      }
      if (url === 'https://example.invalid/api/resolve/candidate') {
        assert.deepEqual(JSON.parse(options.body), {
          kind: 'guid',
          sha256: multiSha256,
          guid: 'Theresa_C7',
        })
        return {
          ok: true,
          text: async () => JSON.stringify({
            kind: 'guid',
            guid: 'Theresa_C7',
            status: 'available',
            name: 'Chosen.zipmod',
            sha256: multiSha256,
            ticket: 'ticket-chosen',
          }),
        }
      }
      if (url === 'https://example.invalid/api/download') {
        assert.equal(JSON.parse(options.body).ticket, 'ticket-chosen')
        return {
          ok: true,
          text: async () => JSON.stringify({ download_url: 'https://example.invalid/download/ticket/ticket-chosen' }),
        }
      }
      if (url === 'https://example.invalid/download/ticket/ticket-chosen') {
        assert.equal(options.headers.authorization, 'Bearer member-test-key')
        assert.equal(options.headers['x-onion-member-key'], 'member-test-key')
        assert.equal(options.headers['x-api-key'], 'member-test-key')
        assert.match(options.headers['x-onion-device'], /^[a-f0-9]{64}$/)
        return {
          ok: true,
          arrayBuffer: async () => multiBuffer.buffer.slice(multiBuffer.byteOffset, multiBuffer.byteOffset + multiBuffer.byteLength),
        }
      }
      throw new Error(`unexpected fetch: ${url}`)
    }
    const multiSentFiles = []
    const multiSession = createSession({
      content: '下载 1-1',
      send: async (fragment) => {
        multiSentFiles.push(String(fragment))
        return ['message-id']
      },
    })
    const multiOp = multiCtx.commands.get('op [input:text]').actionHandler
    const multiOcrReply = await multiOp({ session: multiSession }, 'ocr 纸鸢：Theresa_C7')
    assert.match(multiOcrReply, /可下载序号：1-1/)
    const multiDownloadReply = await multiCtx.middlewares[0]({
      ...multiSession,
      quote: { content: multiOcrReply },
    }, async () => 'NEXT')
    assert.match(multiDownloadReply, /已提交发送：Chosen\.zipmod/)
    assert.equal(multiSentFiles.length, 3)
    assert.match(multiSentFiles[0], /开始下载：Chosen\.zipmod/)
    assert.match(multiSentFiles[1], /正在上传群文件/)
    assert.match(multiSentFiles[2], /file/)
    assert.equal(multiFetchCalls.some((call) => call.url === 'https://example.invalid/api/resolve/candidate'), true)
  } finally {
    global.fetch = originalFetch
    Date.now = originalNow
    Math.random = originalRandom
    Module._load = originalLoad
  }

  console.log('Koishi OnionProtocol plugin smoke test passed.')
}

main().catch((error) => {
  console.error(error)
  process.exit(1)
})
