'use strict'

const assert = require('node:assert/strict')
const crypto = require('node:crypto')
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
    enableMonetary: false,
    queryCost: 0,
    downloadCost: 0,
    monetaryCurrency: 'default',
    enableEconomy: true,
    bankDailyInterestBps: 10,
    bankMaxSettleDays: 30,
    transferMinAmount: 1,
    lotteryEnabled: true,
    lotteryCost: 10,
    lotteryDailyLimit: 60,
    lotteryTenDrawCount: 10,
    lotteryPityMisses: 9,
    lotteryPrizes: [
      { name: '未中奖', weight: 700, reward: 0 },
      { name: '安慰奖', weight: 120, reward: 5 },
      { name: '小奖', weight: 90, reward: 10 },
      { name: '中奖', weight: 55, reward: 25 },
      { name: '大奖', weight: 25, reward: 80 },
      { name: '豪华奖', weight: 8, reward: 150 },
      { name: '欧皇奖', weight: 2, reward: 10000 },
    ],
    signEnabled: true,
    signMinReward: 100,
    signMaxReward: 150,
    loanEnabled: true,
    loanMaxPrincipal: 50,
    loanMaxDebt: 100,
    loanDailyInterestBps: 2000,
    loanMaxSettleDays: 30,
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
    mguawuEnabled: false,
    mguawuApiBaseUrl: 'https://mguawu.org',
    mguawuApiSecret: '',
    mguawuTimeoutMs: 20000,
    ...overrides,
  }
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
    onion_mguawu_binding: [],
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
    if (table === 'onion_mguawu_binding') return { uid: row.uid }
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
    assert(ctx.commands.has('op.mguawu [input:text]'), 'op.mguawu command should be registered')
    assert(ctx.commands.has('op.mguawu.bind <code:text>'), 'op.mguawu.bind command should be registered')
    assert(ctx.commands.has('op.mguawu.sign'), 'op.mguawu.sign command should be registered')
    assert(ctx.commands.has('op.mguawu.status'), 'op.mguawu.status command should be registered')
    assert(ctx.commands.has('op.mguawu.unbind'), 'op.mguawu.unbind command should be registered')
    assert(ctx.commands.has('op.filetest'), 'op.filetest command should be registered')
    assert(ctx.commands.has('op.send <id:text>'), 'op.send command should be registered')

    const argv = { session: createSession() }
    const op = ctx.commands.get('op [input:text]').actionHandler
    assert.equal(await op(argv, 'ping'), 'OnionProtocol 机器人在线')
    const helpReply = await op(argv, 'help')
    assert.match(helpReply, /OnionProtocol 指令：/)
    assert.match(helpReply, /op guid <GUID>  查询云端 Mod 收录状态/)
    assert.match(helpReply, /op coin  查询当前货币/)
    assert.match(helpReply, /op bank  查看钱包和银行余额/)
    assert.match(helpReply, /op mguawu  查看麻瓜屋绑定状态/)
    assert.match(await op(argv, 'guid com.example.mod'), /云端查询暂未接入/)
    assert.match(await op(argv, 'shader xukmi\/EyeWPlusTess'), /Shader 云端查询暂未接入/)
    assert.match(await op(argv, 'ocr'), /用法：op ocr/)
    assert.match(await op(argv, 'send 1'), /权限不足/)
    assert.match(await op(argv, 'coin'), /货币系统未启用/)

    const filetest = ctx.commands.get('op.filetest').actionHandler
    assert.match(await filetest({ session: argv.session }), /文件发送当前未开启/)

    const economyUnavailable = await op(argv, 'bank')
    assert.match(economyUnavailable, /货币系统未启用/)

    const { ctx: economyCtx, tables: economyTables } = createEconomyContext({ 10001: 1000, 10002: 100 })
    assert.equal(baseConfig().lotteryDailyLimit, 60)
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

    const bankRecord = economyTables.onion_bank.find((row) => row.uid === 10001)
    bankRecord.balance = 10000
    bankRecord.interestRemainder = 0
    bankRecord.settledDay = Math.floor(originalNow() / 86400000) - 2
    assert.equal(await economyOp(argv, 'bank'), '钱包：940\n银行：10020\n日利率：0.10%')
    assert.equal(await economyOp(argv, 'bank'), '钱包：940\n银行：10020\n日利率：0.10%')
    bankRecord.settledDay = Math.floor(originalNow() / 86400000) - 100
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
    assert.equal(await loanOp(argv, 'sign'), '签到成功：获得 100 货币。\n偿还欠款：50\n到账货币：50\n当前欠款：0')
    assert.equal(await loanOp(argv, 'sign'), '今日已签到。')
    const loanRecord = loanTables.onion_loan.find((row) => row.uid === 10001)
    loanRecord.debt = 50
    loanRecord.interestRemainder = 0
    loanRecord.settledDay = Math.floor(originalNow() / 86400000) - 1
    assert.equal(await loanOp(argv, 'loan'), '可借额度：50\n当前欠款：60\n每日利息：20.00%')
    assert.equal(await loanOp(argv, 'repay 20'), '还款成功：20\n剩余欠款：40')
    assert.equal(loanTables.monetary.find((row) => row.uid === 10001).value, 80)

    const { ctx: tenCtx, tables: tenTables } = createEconomyContext({ 10001: 1000 })
    plugin.apply(tenCtx, baseConfig({ lotteryDailyLimit: 20 }))
    const tenOp = tenCtx.commands.get('op [input:text]').actionHandler
    Math.random = () => 0
    assert.equal(await tenOp(argv, 'lottery 10'), '花费 100 货币进行 10 连抽。\n抽奖结果：未中奖 x9，安慰奖 x1，获得 5\n保底触发：1 次')
    assert.equal(tenTables.monetary.find((row) => row.uid === 10001).value, 905)
    assert.equal(await tenOp(argv, 'lottery 2'), '用法：op lottery 或 op lottery 10')

    Math.random = () => 0.999
    assert.equal(await economyOp(argv, 'lottery'), '花费 10 货币进行抽奖。\n抽奖结果：欧皇奖，获得 10000\n欧皇降临！获得 10000 货币。')
    assert.equal(economyTables.monetary.find((row) => row.uid === 10001).value, 10910)
    for (let index = 0; index < 9; index++) {
      Math.random = () => 0
      assert.equal(await economyOp(argv, 'lottery'), '花费 10 货币进行抽奖。\n抽奖结果：未中奖，获得 0')
    }
    assert.equal(await economyOp(argv, 'lottery'), '今日抽奖次数已用完。每日上限：10')

    const { ctx: mguawuDisabledCtx } = createEconomyContext({ 10001: 0 })
    plugin.apply(mguawuDisabledCtx, baseConfig())
    const mguawuDisabledOp = mguawuDisabledCtx.commands.get('op [input:text]').actionHandler
    assert.equal(await mguawuDisabledOp(argv, 'mguawu'), '麻瓜屋签到未配置。')

    const { ctx: mguawuCtx, tables: mguawuTables } = createEconomyContext({ 10001: 0 })
    plugin.apply(mguawuCtx, baseConfig({
      mguawuEnabled: true,
      mguawuApiBaseUrl: 'https://mguawu.example.invalid',
      mguawuApiSecret: 'mguawu-secret',
    }))
    const mguawuOp = mguawuCtx.commands.get('op [input:text]').actionHandler
    const mguawuRequests = []
    global.fetch = async (url, options) => {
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
      if (url.includes('/unbind')) {
        assert.equal(body.wp_user_id, 88)
        return {
          ok: true,
          text: async () => JSON.stringify({ success: true }),
        }
      }
      throw new Error(`unexpected mguawu url: ${url}`)
    }
    assert.equal(await mguawuOp(argv, 'mguawu sign'), '请先登录麻瓜屋生成绑定码，然后发送：op mguawu bind <绑定码>')
    assert.equal(await mguawuOp(argv, 'mguawu bind ABC123'), '麻瓜屋绑定成功：麻瓜屋用户')
    assert.equal(mguawuTables.onion_mguawu_binding[0].wpUserId, 88)
    assert.equal(await mguawuOp(argv, 'mguawu status'), '麻瓜屋账号：麻瓜屋用户\n今日签到：未签到')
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
    assert.equal(await cloudOp(argv, 'coin'), '当前货币：123')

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
    assert.match(capturedRequest.options.headers['x-onion-device'], /^[a-f0-9]{64}$/)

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
    assert.match(diagReply, /OnionProtocol 诊断 v0\.4\.4/)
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
    const sendSession = createSession({
      content: '下载1',
      send: async (fragment) => {
        sentFiles.push(String(fragment))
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
    assert.match(sendDownloadReply, /已消费 5 货币。/)
    assert.match(sendDownloadReply, /已发送：42_hair\.zipmod/)
    assert.equal(sendCost, 5)
    assert.equal(sentFiles.length, 1)
    assert.match(sentFiles[0], /file/)

    const filetestReply = await sendCtx.commands.get('op.filetest').actionHandler({ session: sendSession })
    assert.equal(filetestReply, '测试文件已发送。')
    assert.equal(sentFiles.length, 2)
    assert.match(sentFiles[1], /file/)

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
    assert.equal(failDownloadReply, '文件发送失败：群文件已满，请清理群文件。')
    assert.doesNotMatch(failDownloadReply, /下载链接/)
    assert.doesNotMatch(failDownloadReply, /https?:\/\//)
    assert.equal(failCost, 5)
    assert.equal(failGain, 5)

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
    assert.match(multiDownloadReply, /已发送：Chosen\.zipmod/)
    assert.equal(multiSentFiles.length, 1)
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
