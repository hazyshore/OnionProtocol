'use strict'

const { DEFAULT_LOTTERY_PRIZES, DEFAULT_SHOP_ITEMS } = require('./config')
const mguawu = require('./mguawu')

const DAY_MS = 24 * 60 * 60 * 1000
const bankLocks = new Map()

function normalizeArg(value) {
  return String(value || '').trim()
}

function registerEconomyTables(ctx) {
  if (!ctx || !ctx.model || typeof ctx.model.extend !== 'function') return
  ctx.model.extend('onion_bank', {
    uid: 'unsigned',
    currency: 'string',
    balance: 'unsigned',
    interestRemainder: 'double',
    settledDay: 'integer',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency'],
  })
  ctx.model.extend('onion_economy_daily', {
    uid: 'unsigned',
    currency: 'string',
    day: 'integer',
    lotteryCount: 'unsigned',
    signClaimed: 'unsigned',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency', 'day'],
  })
  ctx.model.extend('onion_loan', {
    uid: 'unsigned',
    currency: 'string',
    debt: 'unsigned',
    interestRemainder: 'double',
    settledDay: 'integer',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency'],
  })
  ctx.model.extend('onion_lottery_state', {
    uid: 'unsigned',
    currency: 'string',
    missCount: 'unsigned',
    luckyDraws: 'unsigned',
    luckBalance: 'double',
    jackpotShieldDraws: 'unsigned',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency'],
  })
  ctx.model.extend('onion_inventory', {
    uid: 'unsigned',
    currency: 'string',
    itemId: 'string',
    count: 'unsigned',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency', 'itemId'],
  })
  ctx.model.extend('onion_economy_profile', {
    uid: 'unsigned',
    currency: 'string',
    displayName: 'string',
    displayNameManual: 'boolean',
    platformUserId: 'string',
    signCount: 'unsigned',
    lotteryCount: 'unsigned',
    rareCount: 'unsigned',
    totalSpent: 'unsigned',
    shopSpent: 'unsigned',
    lotteryReward: 'unsigned',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency'],
  })
  ctx.model.extend('onion_economy_log', {
    id: 'unsigned',
    uid: 'unsigned',
    targetUid: 'unsigned',
    currency: 'string',
    type: 'string',
    amount: 'integer',
    balance: 'integer',
    detail: 'text',
    createdAt: 'timestamp',
  }, {
    autoInc: true,
  })
}

async function routeEconomyCommand(ctx, config, argv, name, arg) {
  if (!isEconomyCommandName(name)) return ''
  if (!isGlobalEconomyCommandName(name)) {
    const channelReply = checkEconomyChannelAccess(config, argv && argv.session)
    if (channelReply) return channelReply
  }
  await touchProfileIdentity(ctx, config, argv && argv.session)
  if (name === 'coin') return handleBalance(ctx, config, argv.session)
  if (name === 'bank') return handleBank(ctx, config, argv.session, arg)
  if (name === 'pay' || name === '转账') return handleTransfer(ctx, config, argv.session, arg)
  if (name === '抽奖概率' || name === 'lottery-prob' || name === 'lottery-probability') return handleLotteryProbability(config)
  if (name === 'lottery' || name === '抽奖') return handleLottery(ctx, config, argv.session, arg)
  if (name === 'sign' || name === '签到') return handleSign(ctx, config, argv.session)
  if (name === 'loan' || name === '借钱') return handleLoan(ctx, config, argv.session, arg)
  if (name === 'repay' || name === '还款') return handleRepay(ctx, config, argv.session, arg)
  if (name === 'shop' || name === '商店') return handleShop(ctx, config, argv.session, arg)
  if (name === 'bag' || name === '背包') return handleBag(ctx, config, argv.session, arg)
  if (name === 'use' || name === '使用') return handleUseItem(ctx, config, argv.session, arg)
  if (name === 'rank' || name === '排行榜') return handleRank(ctx, config, argv.session, arg)
  if (name === 'name' || name === '昵称') return handleDisplayName(ctx, config, argv.session, arg)
  if (name === '购买') return handleShop(ctx, config, argv.session, `buy ${arg || ''}`)
  return ''
}

function isEconomyCommandName(name) {
  return [
    'coin',
    'bank',
    'pay',
    '转账',
    '抽奖概率',
    'lottery-prob',
    'lottery-probability',
    'lottery',
    '抽奖',
    'sign',
    '签到',
    'loan',
    '借钱',
    'repay',
    '还款',
    'shop',
    '商店',
    'bag',
    '背包',
    'use',
    '使用',
    'rank',
    '排行榜',
    'name',
    '昵称',
    '购买',
  ].includes(name)
}

function isGlobalEconomyCommandName(name) {
  return ['coin', 'bank', 'sign', '签到', 'rank', '排行榜'].includes(name)
}

function checkEconomyChannelAccess(config, session) {
  const allowed = getEconomyAllowedChannelIds(config)
  if (!allowed.length) return ''
  const channelIds = getSessionChannelIds(session)
  if (channelIds.some((id) => allowed.includes(id))) return ''
  const customMessage = normalizeArg(config.economyDeniedMessage)
  if (customMessage) return customMessage
  const hint = normalizeArg(config.economyAllowedChannelHint) || '指定群聊'
  return `小游戏功能仅在${hint}开放，请前往${hint}使用。`
}

function getEconomyAllowedChannelIds(config) {
  const source = Array.isArray(config.economyAllowedChannelIds)
    ? config.economyAllowedChannelIds
    : String(config.economyAllowedChannelIds || '').split(/[,，\s]+/)
  const ids = []
  for (const item of source) {
    const id = normalizeArg(item)
    if (id && !ids.includes(id)) ids.push(id)
  }
  return ids
}

function getSessionChannelIds(session) {
  return [
    session && session.channelId,
    session && session.guildId,
    session && session.channel && session.channel.id,
    session && session.event && session.event.channel && session.event.channel.id,
    session && session.event && session.event.guild && session.event.guild.id,
  ].map((id) => normalizeArg(id)).filter(Boolean)
}

async function handleBalance(ctx, config, session) {
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID，无法查询洋葱币。'
  if (!ctx || !ctx.database || typeof ctx.database.get !== 'function') {
    return '洋葱币系统未启用，无法查询洋葱币。'
  }

  const currency = getCurrency(config)
  try {
    const value = await getWalletBalance(ctx, uid, currency)
    return `当前洋葱币：${formatMoney(value)}`
  } catch (error) {
    return `洋葱币查询失败：${error && error.message || String(error)}`
  }
}

async function chargeMonetary(ctx, config, session, amount, actionName) {
  if (!config.enableMonetary || !amount) return ''
  const ready = requireMonetary(ctx, false)
  if (ready) return ready
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID，无法扣除洋葱币。'
  try {
    await ctx.monetary.cost(uid, amount, getCurrency(config))
    return ''
  } catch (_) {
    return `洋葱币不足，无法${actionName}。本次需要 ${amount} 洋葱币。`
  }
}

async function chargeQuery(ctx, config, session) {
  return chargeMonetary(ctx, config, session, Number(config.queryCost || 0), '查询')
}

async function chargeDownload(ctx, config, session) {
  return chargeMonetary(ctx, config, session, Number(config.downloadCost || 0), '下载')
}

async function refundDownload(ctx, config, session, amount) {
  if (!config.enableMonetary || !amount) return true
  if (!ctx || !ctx.monetary || typeof ctx.monetary.gain !== 'function') return false
  const uid = getSessionUid(session)
  if (uid == null) return false
  try {
    await ctx.monetary.gain(uid, amount, getCurrency(config))
    return true
  } catch (_) {
    return false
  }
}

async function prepareDownloadPayment(ctx, config, session) {
  const amount = Math.max(0, Number(config.downloadCost || 0))
  if (!config.enableMonetary || !amount) return { ok: true, cost: 0, couponUsed: false }
  const ready = requireMonetary(ctx, false)
  if (ready) return { ok: false, message: ready }
  const uid = getSessionUid(session)
  if (uid == null) return { ok: false, message: '无法识别你的 Koishi 用户 ID，无法扣除洋葱币。' }
  const currency = getCurrency(config)
  return withUserLock(config, uid, async () => {
    if (ctx.database && typeof ctx.database.get === 'function') {
      const coupon = await getInventoryItem(ctx, uid, currency, 'download_coupon')
      if (Number(coupon.count || 0) > 0) {
        await addInventoryItem(ctx, uid, currency, 'download_coupon', -1)
        await logEconomy(ctx, { uid, currency, type: 'download_coupon_use', amount: 0, detail: 'download_coupon' })
        return { ok: true, cost: 0, couponUsed: true, uid, currency, itemId: 'download_coupon' }
      }
    }
    try {
      await ctx.monetary.cost(uid, amount, currency)
      return { ok: true, cost: amount, couponUsed: false, uid, currency }
    } catch (_) {
      return { ok: false, message: `洋葱币不足，无法下载。本次需要 ${amount} 洋葱币。` }
    }
  })
}

async function refundDownloadPayment(ctx, config, session, payment) {
  if (!payment || !payment.ok) return true
  const uid = payment.uid || getSessionUid(session)
  const currency = payment.currency || getCurrency(config)
  if (payment.couponUsed) {
    try {
      await addInventoryItem(ctx, uid, currency, payment.itemId || 'download_coupon', 1)
      return true
    } catch (_) {
      return false
    }
  }
  return refundDownload(ctx, config, session, Number(payment.cost || 0))
}

function formatDownloadPaymentLine(payment) {
  if (!payment || !payment.ok) return ''
  if (payment.couponUsed) return '已使用下载免消费券。'
  return Number(payment.cost || 0) ? `已消费 ${formatMoney(payment.cost)} 洋葱币。` : ''
}

async function handleBank(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'

  const text = normalizeArg(arg)
  if (!text) {
    return withUserLock(config, uid, async () => {
      await settleInterest(ctx, config, uid)
      const currency = getCurrency(config)
      const wallet = await getWalletBalance(ctx, uid, currency)
      const bank = await getBankRecord(ctx, config, uid)
      return [
        `钱包：${formatMoney(wallet)}`,
        `银行：${formatMoney(bank.balance)}`,
        `日利率：${formatInterestRate(config)}`,
      ].join('\n')
    })
  }

  const [action, ...rest] = text.split(/\s+/)
  const lowered = action.toLowerCase()
  const depositActions = ['in', 'op.bank.in', 'bank.in', '存', '存入', 'deposit']
  const withdrawActions = ['out', 'op.bank.out', 'bank.out', '取', '取出', 'withdraw']
  const aliasOnlyAction = depositActions.includes(lowered) || withdrawActions.includes(lowered)
  const amount = parsePositiveInteger(rest.join(' ') || action)
    || aliasOnlyAction && parseTrailingAmount(session && session.content)
  if (depositActions.includes(lowered)) {
    return depositBank(ctx, config, session, amount)
  }
  if (withdrawActions.includes(lowered)) {
    return withdrawBank(ctx, config, session, amount)
  }
  return '用法：op bank | op bank in 100 | op bank out 100'
}

async function depositBank(ctx, config, session, amount) {
  const uid = getSessionUid(session)
  if (!amount) return '金额必须是正整数。'
  return withUserLock(config, uid, async () => {
    await settleInterest(ctx, config, uid)
    const currency = getCurrency(config)
    try {
      await ctx.monetary.cost(uid, amount, currency)
    } catch (_) {
      return `洋葱币不足，无法存款。本次需要 ${amount} 洋葱币。`
    }
    try {
      const record = await getBankRecord(ctx, config, uid)
      await saveBankRecord(ctx, {
        ...record,
        balance: Number(record.balance || 0) + amount,
        updatedAt: new Date(),
      })
      await logEconomy(ctx, { uid, currency, type: 'bank_deposit', amount, balance: record.balance + amount })
      return `存款成功：${amount}`
    } catch (error) {
      await safeGain(ctx, uid, amount, currency)
      return `存款失败：${error && error.message || String(error)}`
    }
  })
}

async function withdrawBank(ctx, config, session, amount) {
  const uid = getSessionUid(session)
  if (!amount) return '金额必须是正整数。'
  return withUserLock(config, uid, async () => {
    await settleInterest(ctx, config, uid)
    const currency = getCurrency(config)
    const record = await getBankRecord(ctx, config, uid)
    if (Number(record.balance || 0) < amount) return '银行余额不足。'
    const next = {
      ...record,
      balance: Number(record.balance || 0) - amount,
      updatedAt: new Date(),
    }
    await saveBankRecord(ctx, next)
    try {
      await ctx.monetary.gain(uid, amount, currency)
      await logEconomy(ctx, { uid, currency, type: 'bank_withdraw', amount: -amount, balance: next.balance })
      return `取款成功：${amount}`
    } catch (error) {
      await saveBankRecord(ctx, record)
      return `取款失败：${error && error.message || String(error)}`
    }
  })
}

async function handleTransfer(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'

  const parsed = parseTransferArg(arg)
  if (!parsed) return '用法：op pay @用户 100'
  const minAmount = Math.max(1, Number(config.transferMinAmount || 1))
  if (parsed.amount < minAmount) return `转账金额不能低于 ${minAmount}。`

  const target = await resolveTargetUid(ctx, session, parsed.target)
  if (!target.uid) return '未找到转账目标。请使用 @用户 或 Koishi 用户 ID。'
  if (target.uid === uid) return '不能给自己转账。'

  return withMultiUserLock(config, [uid, target.uid], async () => {
    await settleInterest(ctx, config, uid)
    const currency = getCurrency(config)
    try {
      await ctx.monetary.cost(uid, parsed.amount, currency)
    } catch (_) {
      return `洋葱币不足，无法转账。本次需要 ${parsed.amount} 洋葱币。`
    }
    try {
      await ctx.monetary.gain(target.uid, parsed.amount, currency)
      await logEconomy(ctx, {
        uid,
        targetUid: target.uid,
        currency,
        type: 'transfer',
        amount: parsed.amount,
        detail: target.label,
      })
      return `转账成功：已向目标转账 ${parsed.amount}`
    } catch (error) {
      await safeGain(ctx, uid, parsed.amount, currency)
      return `转账失败：${error && error.message || String(error)}`
    }
  })
}

async function handleLottery(ctx, config, session, arg) {
  if (isLotteryProbabilityArg(arg)) return handleLotteryProbability(config)
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.lotteryEnabled) return '抽奖当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const count = parseLotteryCount(arg, config)
  if (!count) return formatLotteryUsage(config)

  return withUserLock(config, uid, async () => {
    const currency = getCurrency(config)
    await settleInterest(ctx, config, uid)
    await settleLoan(ctx, config, uid)
    const limitReply = await checkLotteryDailyLimit(ctx, config, uid, currency, count)
    if (limitReply) return limitReply
    const cost = Math.max(1, Number(config.lotteryCost || 10))
    const totalCost = cost * count

    try {
      await ctx.monetary.cost(uid, totalCost, currency)
    } catch (_) {
      return `洋葱币不足，无法抽奖。本次需要 ${totalCost} 洋葱币。`
    }

    try {
      return await performLottery(ctx, config, uid, currency, count, {
        cost: totalCost,
        logType: 'lottery',
      })
    } catch (error) {
      await safeGain(ctx, uid, totalCost, currency)
      return `抽奖失败：${error && error.message || String(error)}`
    }
  })
}

function handleLotteryProbability(config) {
  const prizes = normalizePrizes(config.lotteryPrizes)
  const totalWeight = prizes.reduce((sum, item) => sum + Number(item.weight || 0), 0)
  const winPrizes = prizes.filter((item) => Number(item.reward || 0) > 0)
  const winWeight = winPrizes.reduce((sum, item) => sum + Number(item.weight || 0), 0)
  const pityMisses = Math.max(0, Number(config.lotteryPityMisses || 0))
  const pityText = pityMisses
    ? `保底抽数：连续 ${pityMisses} 次未中奖后，下次抽奖触发保底。`
    : '保底抽数：未开启。'
  const lines = [
    '抽奖概率：',
    pityText,
    '奖项 | 概率 | 保底概率 | 奖励',
  ]
  for (const prize of prizes) {
    const probability = totalWeight ? Number(prize.weight || 0) / totalWeight * 100 : 0
    const pityProbability = Number(prize.reward || 0) > 0 && winWeight
      ? formatPercent(Number(prize.weight || 0) / winWeight * 100)
      : '-'
    lines.push(`${prize.name} | ${formatPercent(probability)} | ${pityProbability} | ${Number(prize.reward || 0)}`)
  }
  return lines.join('\n')
}

async function performLottery(ctx, config, uid, currency, count, options = {}) {
  const state = await getLotteryState(ctx, uid, currency)
  const lucky = Number(state.luckyDraws || 0) > 0
  const draw = drawLottery(config, count, state, { lucky, state })
  const cost = Math.max(0, Number(options.cost || 0))
  const nextLuckBalance = updateLotteryLuckBalance(config, state, draw.totalReward - cost, count)
  if (draw.totalReward > 0) await ctx.monetary.gain(uid, draw.totalReward, currency)
  await saveLotteryState(ctx, {
    ...state,
    missCount: draw.missCount,
    luckyDraws: Math.max(0, Number(state.luckyDraws || 0) - (lucky ? 1 : 0)),
    luckBalance: nextLuckBalance,
    jackpotShieldDraws: draw.jackpotShieldDraws,
    updatedAt: new Date(),
  })
  const daily = await getDailyRecord(ctx, config, uid, currency)
  await saveDailyRecord(ctx, {
    ...daily,
    lotteryCount: Number(daily.lotteryCount || 0) + count,
    updatedAt: new Date(),
  })
  await updateProfile(ctx, config, uid, {
    lotteryCount: count,
    rareCount: draw.rareCount,
    totalSpent: cost,
    lotteryReward: draw.totalReward,
  })
  await logEconomy(ctx, {
    uid,
    currency,
    type: options.logType || 'lottery',
    amount: draw.totalReward - cost,
    detail: formatLotterySummary(draw.prizes),
  })
  return formatLotteryReply(cost, count, draw, {
    free: Boolean(options.free),
    lucky,
  })
}

async function checkLotteryDailyLimit(ctx, config, uid, currency, count) {
  const daily = await getDailyRecord(ctx, config, uid, currency)
  const limit = Math.max(0, Number(config.lotteryDailyLimit || 0))
  if (limit && Number(daily.lotteryCount || 0) + count > limit) {
    const remaining = Math.max(0, limit - Number(daily.lotteryCount || 0))
    if (!remaining) return `今日抽奖次数已用完。每日上限：${limit}`
    return `今日抽奖次数不足。本次需要 ${count} 次，今日剩余 ${remaining} 次。每日上限：${limit}`
  }
  return ''
}

async function handleSign(ctx, config, session) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.signEnabled) return '签到当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'

  const localReply = await withUserLock(config, uid, async () => {
    await settleInterest(ctx, config, uid)
    const currency = getCurrency(config)
    const daily = await getDailyRecord(ctx, config, uid, currency)
    if (Number(daily.signClaimed || 0)) return '今日已签到。'

    const reward = randomInt(
      Math.max(0, Number(config.signMinReward || 0)),
      Math.max(0, Number(config.signMaxReward || 0)),
    )
    const loan = await settleLoan(ctx, config, uid)
    const repay = Math.min(Number(loan.debt || 0), reward)
    const income = reward - repay
    if (repay) await saveLoanRecord(ctx, {
      ...loan,
      debt: Number(loan.debt || 0) - repay,
      updatedAt: new Date(),
    })
    if (income) await ctx.monetary.gain(uid, income, currency)
    await saveDailyRecord(ctx, {
      ...daily,
      signClaimed: 1,
      updatedAt: new Date(),
    })
    await logEconomy(ctx, {
      uid,
      currency,
      type: 'sign',
      amount: income,
      detail: repay ? `reward=${reward};repay=${repay}` : `reward=${reward}`,
    })
    await updateProfile(ctx, config, uid, { signCount: 1 })

    const currentLoan = await getLoanRecord(ctx, config, uid)
    return [
      `签到成功：获得 ${reward} 洋葱币。`,
      repay ? `偿还欠款：${repay}` : '',
      `到账洋葱币：${income}`,
      `当前欠款：${formatMoney(currentLoan.debt)}`,
    ].filter(Boolean).join('\n')
  })

  return appendMguawuSignReply(ctx, config, session, localReply)
}

async function appendMguawuSignReply(ctx, config, session, localReply) {
  if (!config.mguawuSignWithLocalSign) return localReply
  if (!config.mguawuEnabled || !config.mguawuApiBaseUrl || !config.mguawuApiSecret) return localReply
  if (!mguawu || typeof mguawu.signBoundAccountIfAvailable !== 'function') return localReply

  const mguawuReply = await mguawu.signBoundAccountIfAvailable(ctx, config, session)
  if (!mguawuReply) return localReply
  return `${localReply}\n${mguawuReply}`
}

async function handleShop(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.shopEnabled) return '商店当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const text = normalizeArg(arg)
  const [action, ...rest] = text.split(/\s+/)
  const normalizedAction = normalizeArg(action).toLowerCase()
  if (!text || normalizedAction === 'list' || normalizedAction === '列表') {
    return formatShopList(config)
  }
  if (normalizedAction === 'buy' || normalizedAction === '购买') {
    const itemId = normalizeArg(rest.join(' '))
    if (!itemId) return '用法：op shop buy <商品ID>'
    return buyShopItem(ctx, config, uid, itemId)
  }
  return '用法：op shop | op shop buy <商品ID>'
}

async function buyShopItem(ctx, config, uid, itemId) {
  const item = findShopItem(config, itemId)
  if (!item) return '找不到该商品，请检查商品 ID。'
  const price = Math.max(1, Math.floor(Number(item.price || 0)))
  const currency = getCurrency(config)
  return withUserLock(config, uid, async () => {
    try {
      await ctx.monetary.cost(uid, price, currency)
    } catch (_) {
      return `洋葱币不足，无法购买。本次需要 ${price} 洋葱币。`
    }
    try {
      await addInventoryItem(ctx, uid, currency, item.id, 1)
      await updateProfile(ctx, config, uid, { totalSpent: price, shopSpent: price })
      await logEconomy(ctx, { uid, currency, type: 'shop_buy', amount: -price, detail: item.id })
      return `购买成功：${item.name} x1，消费 ${price} 洋葱币`
    } catch (error) {
      await safeGain(ctx, uid, price, currency)
      return `购买失败：${error && error.message || String(error)}`
    }
  })
}

async function handleBag(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.shopEnabled) return '背包当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const currency = getCurrency(config)
  const text = normalizeArg(arg)
  if (text) {
    const [action, ...rest] = text.split(/\s+/)
    const normalizedAction = normalizeArg(action).toLowerCase()
    const itemId = normalizedAction === 'detail' || normalizedAction === 'info' || normalizedAction === '查看'
      ? normalizeArg(rest.join(' '))
      : text
    if (!itemId) return '用法：op bag detail <道具ID>'
    return formatBagDetail(ctx, config, uid, currency, itemId)
  }
  const items = await getInventoryItems(ctx, uid, currency)
  const visible = items.filter((item) => Number(item.count || 0) > 0)
  if (!visible.length) return '背包为空。'
  const totalCount = visible.reduce((sum, item) => sum + Number(item.count || 0), 0)
  const state = await getLotteryState(ctx, uid, currency)
  const lines = [
    '洋葱背包',
    `道具总数：${totalCount}`,
  ]
  const luckyDraws = Number(state.luckyDraws || 0)
  if (luckyDraws > 0) lines.push(`幸运护符待生效：${luckyDraws}`)
  const grouped = new Map()
  for (const item of visible) {
    const info = getItemInfo(config, item.itemId)
    const category = getItemCategory(item.itemId)
    if (!grouped.has(category)) grouped.set(category, [])
    grouped.get(category).push({ item, info })
  }
  for (const [category, group] of grouped.entries()) {
    lines.push('', `${category}：`)
    for (const entry of group) {
      const count = Number(entry.item.count || 0)
      lines.push(`${entry.info.name} x${count}`)
      lines.push(`ID：${entry.item.itemId}`)
      lines.push(`用途：${entry.info.description || '道具'}`)
      lines.push(`使用：${getItemUsage(entry.item.itemId)}`)
    }
  }
  lines.push('', '详情：op bag detail <道具ID>')
  return lines.join('\n')
}

async function handleUseItem(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.shopEnabled) return '背包当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const itemId = normalizeArg(arg)
  if (!itemId) return '用法：op use <道具ID>'
  const item = findShopItem(config, itemId)
  if (!item) return '找不到该道具。'
  const currency = getCurrency(config)
  return withUserLock(config, uid, async () => {
    const record = await getInventoryItem(ctx, uid, currency, item.id)
    if (Number(record.count || 0) <= 0) return '你没有该道具。'
    if (item.id === 'lottery_ticket') {
      return useLotteryTicket(ctx, config, uid, currency, item, 1)
    }
    if (item.id === 'ten_lottery_ticket') {
      return useLotteryTicket(ctx, config, uid, currency, item, Math.max(1, Number(config.lotteryTenDrawCount || 10)))
    }
    if (item.id === 'lucky_charm') {
      await addInventoryItem(ctx, uid, currency, item.id, -1)
      const state = await getLotteryState(ctx, uid, currency)
      await saveLotteryState(ctx, {
        ...state,
        luckyDraws: Number(state.luckyDraws || 0) + 1,
        updatedAt: new Date(),
      })
      await logEconomy(ctx, { uid, currency, type: 'item_use', amount: 0, detail: item.id })
      return '使用成功：幸运护符 x1\n幸运护符已准备，下次抽奖自动生效。'
    }
    if (item.id === 'download_coupon') {
      return '下载免消费券会在下载 Mod 时自动使用。'
    }
    if (item.id === 'small_coin_pack') {
      return useCoinPack(ctx, config, uid, currency, item, 80, 120)
    }
    if (item.id === 'medium_coin_pack') {
      return useCoinPack(ctx, config, uid, currency, item, 250, 400)
    }
    if (item.id === 'lottery_bundle') {
      return useBundleItem(ctx, config, uid, currency, item, [
        { itemId: 'lottery_ticket', count: 3 },
      ])
    }
    if (item.id === 'download_bundle') {
      return useBundleItem(ctx, config, uid, currency, item, [
        { itemId: 'download_coupon', count: 2 },
      ])
    }
    if (item.id === 'lucky_bundle') {
      return useBundleItem(ctx, config, uid, currency, item, [
        { itemId: 'lucky_charm', count: 2 },
      ])
    }
    if (item.id === 'mystery_box') {
      return useMysteryBox(ctx, config, uid, currency, item)
    }
    return '该道具暂不支持使用。'
  })
}

async function useLotteryTicket(ctx, config, uid, currency, item, count) {
  if (!config.lotteryEnabled) return '抽奖当前未开启。'
  const limitReply = await checkLotteryDailyLimit(ctx, config, uid, currency, count)
  if (limitReply) return limitReply
  await addInventoryItem(ctx, uid, currency, item.id, -1)
  try {
    const reply = await performLottery(ctx, config, uid, currency, count, {
      cost: 0,
      free: true,
      logType: 'lottery_ticket',
    })
    return `使用成功：${item.name} x1\n${reply}`
  } catch (error) {
    await addInventoryItem(ctx, uid, currency, item.id, 1)
    return `使用失败：${error && error.message || String(error)}`
  }
}

async function useCoinPack(ctx, config, uid, currency, item, minAmount, maxAmount) {
  await addInventoryItem(ctx, uid, currency, item.id, -1)
  const amount = randomInt(minAmount, maxAmount)
  const ok = await safeGain(ctx, uid, amount, currency)
  if (!ok) {
    await addInventoryItem(ctx, uid, currency, item.id, 1)
    return '使用失败：洋葱币发放失败，已返还道具。'
  }
  await logEconomy(ctx, { uid, currency, type: 'item_use', amount, detail: `${item.id};coin=${amount}` })
  return [
    `使用成功：${item.name} x1`,
    `获得洋葱币：${amount}`,
  ].join('\n')
}

async function useBundleItem(ctx, config, uid, currency, item, rewards) {
  await addInventoryItem(ctx, uid, currency, item.id, -1)
  try {
    for (const reward of rewards) {
      await addInventoryItem(ctx, uid, currency, reward.itemId, reward.count)
    }
    await logEconomy(ctx, {
      uid,
      currency,
      type: 'item_use',
      amount: 0,
      detail: `${item.id};${formatItemRewards(config, rewards)}`,
    })
    return [
      `使用成功：${item.name} x1`,
      '获得：',
      ...rewards.map((reward) => {
        const info = getItemInfo(config, reward.itemId)
        return `${info.name} x${reward.count}`
      }),
    ].join('\n')
  } catch (error) {
    for (const reward of rewards) {
      try {
        await addInventoryItem(ctx, uid, currency, reward.itemId, -reward.count)
      } catch (_) {}
    }
    await addInventoryItem(ctx, uid, currency, item.id, 1)
    return `使用失败：${error && error.message || String(error)}`
  }
}

async function useMysteryBox(ctx, config, uid, currency, item) {
  const reward = pickWeighted([
    { name: '洋葱币小补给', weight: 35, coins: [60, 120] },
    { name: '免费抽奖券', weight: 22, items: [{ itemId: 'lottery_ticket', count: 1 }] },
    { name: '下载免消费券', weight: 15, items: [{ itemId: 'download_coupon', count: 1 }] },
    { name: '幸运护符', weight: 13, items: [{ itemId: 'lucky_charm', count: 1 }] },
    { name: '十连券', weight: 8, items: [{ itemId: 'ten_lottery_ticket', count: 1 }] },
    { name: '洋葱币大补给', weight: 5, coins: [250, 500] },
    { name: '综合补给', weight: 2, coins: [80, 160], items: [{ itemId: 'lottery_ticket', count: 2 }, { itemId: 'lucky_charm', count: 1 }] },
  ])
  await addInventoryItem(ctx, uid, currency, item.id, -1)
  const gained = []
  try {
    let amount = 0
    if (reward.coins) {
      amount = randomInt(reward.coins[0], reward.coins[1])
      const ok = await safeGain(ctx, uid, amount, currency)
      if (!ok) throw new Error('洋葱币发放失败')
      gained.push(`洋葱币 ${amount}`)
    }
    if (Array.isArray(reward.items)) {
      for (const entry of reward.items) {
        await addInventoryItem(ctx, uid, currency, entry.itemId, entry.count)
        const info = getItemInfo(config, entry.itemId)
        gained.push(`${info.name} x${entry.count}`)
      }
    }
    await logEconomy(ctx, {
      uid,
      currency,
      type: 'item_use',
      amount,
      detail: `${item.id};${reward.name};${gained.join(',')}`,
    })
    return [
      `使用成功：${item.name} x1`,
      `开启结果：${reward.name}`,
      `获得：${gained.join('，')}`,
    ].join('\n')
  } catch (error) {
    if (Array.isArray(reward.items)) {
      for (const entry of reward.items) {
        try {
          await addInventoryItem(ctx, uid, currency, entry.itemId, -entry.count)
        } catch (_) {}
      }
    }
    await addInventoryItem(ctx, uid, currency, item.id, 1)
    return `使用失败：${error && error.message || String(error)}`
  }
}

async function handleRank(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.shopEnabled) return '排行榜当前未开启。'
  const type = normalizeRankType(arg)
  if (!type) return '用法：op rank [coin/bank/sign/lottery/rare/spend]'
  const currency = getCurrency(config)
  const limit = Math.max(1, Math.min(50, Number(config.rankLimit || 10)))
  const rows = await getRankRows(ctx, currency, type)
  const sorted = rows
    .filter((row) => Number(row.value || 0) > 0)
    .sort((a, b) => Number(b.value || 0) - Number(a.value || 0))
    .slice(0, limit)
  const title = rankTitle(type)
  if (!sorted.length) return `${title}：\n暂无数据。`
  const namedRows = await attachRankDisplayNames(ctx, config, sorted)
  return [
    `${title}：`,
    ...namedRows.map((row, index) => `${index + 1}. ${row.displayName} - ${formatMoney(row.value)}`),
  ].join('\n')
}

async function handleDisplayName(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const currency = getCurrency(config)
  const text = normalizeDisplayName(arg)
  const profile = await getProfile(ctx, config, uid)
  if (!text) {
    return profile.displayName
      ? `当前昵称：${profile.displayName}`
      : '当前昵称未设置。用法：op name 昵称'
  }
  if (/^(clear|reset|delete|清除|重置|删除)$/i.test(text)) {
    await ctx.database.set('onion_economy_profile', { uid, currency }, {
      displayName: '',
      displayNameManual: false,
      platformUserId: profile.platformUserId,
      signCount: profile.signCount,
      lotteryCount: profile.lotteryCount,
      rareCount: profile.rareCount,
      totalSpent: profile.totalSpent,
      shopSpent: profile.shopSpent,
      lotteryReward: profile.lotteryReward,
      updatedAt: new Date(),
    })
    return '昵称已清除。'
  }
  if (text.length > 24) return '昵称太长了，最多 24 个字符。'
  await ctx.database.set('onion_economy_profile', { uid, currency }, {
    displayName: text,
    displayNameManual: true,
    platformUserId: profile.platformUserId || normalizeArg(session && session.userId),
    signCount: profile.signCount,
    lotteryCount: profile.lotteryCount,
    rareCount: profile.rareCount,
    totalSpent: profile.totalSpent,
    shopSpent: profile.shopSpent,
    lotteryReward: profile.lotteryReward,
    updatedAt: new Date(),
  })
  return `昵称已设置：${text}`
}

async function handleLoan(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.loanEnabled) return '借钱当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const amount = parsePositiveInteger(arg)

  return withUserLock(config, uid, async () => {
    const loan = await settleLoan(ctx, config, uid)
    if (!amount) {
      return [
        `可借额度：${Math.max(0, Number(config.loanMaxPrincipal || 50))}`,
        `当前欠款：${formatMoney(loan.debt)}`,
        `每日利息：${formatLoanRate(config)}`,
      ].join('\n')
    }
    const maxPrincipal = Math.max(1, Number(config.loanMaxPrincipal || 50))
    const maxDebt = Math.max(maxPrincipal, Number(config.loanMaxDebt || 100))
    if (amount > maxPrincipal) return `单次最多借款 ${maxPrincipal} 洋葱币。`
    if (Number(loan.debt || 0) > 0) return '还有欠款未还，不能继续借钱。'
    if (Number(loan.debt || 0) + amount > maxDebt) return `最高欠款不能超过 ${maxDebt} 洋葱币。`

    const currency = getCurrency(config)
    try {
      await ctx.monetary.gain(uid, amount, currency)
      await saveLoanRecord(ctx, {
        ...loan,
        debt: Number(loan.debt || 0) + amount,
        updatedAt: new Date(),
      })
      await logEconomy(ctx, { uid, currency, type: 'loan_borrow', amount, balance: amount })
      return [
        `借款成功：${amount}`,
        `当前欠款：${formatMoney(amount)}`,
        `每日利息：${formatLoanRate(config)}`,
        '每日签到收入会优先偿还欠款。',
      ].join('\n')
    } catch (error) {
      return `借款失败：${error && error.message || String(error)}`
    }
  })
}

async function handleRepay(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.loanEnabled) return '借钱当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const amount = parsePositiveInteger(arg)
  if (!amount) return '用法：op repay 20'

  return withUserLock(config, uid, async () => {
    const loan = await settleLoan(ctx, config, uid)
    if (!Number(loan.debt || 0)) return '当前没有欠款。'
    const repay = Math.min(amount, Number(loan.debt || 0))
    const currency = getCurrency(config)
    try {
      await ctx.monetary.cost(uid, repay, currency)
    } catch (_) {
      return `洋葱币不足，无法还款。本次需要 ${repay} 洋葱币。`
    }
    await saveLoanRecord(ctx, {
      ...loan,
      debt: Number(loan.debt || 0) - repay,
      updatedAt: new Date(),
    })
    await logEconomy(ctx, { uid, currency, type: 'loan_repay', amount: -repay, balance: loan.debt - repay })
    return [
      `还款成功：${repay}`,
      `剩余欠款：${formatMoney(Number(loan.debt || 0) - repay)}`,
    ].join('\n')
  })
}

async function settleInterest(ctx, config, uid) {
  const record = await getBankRecord(ctx, config, uid)
  const today = currentDay(config)
  const lastDay = Number(record.settledDay || today)
  const days = Math.min(Math.max(0, today - lastDay), Math.max(0, Number(config.bankMaxSettleDays || 30)))
  if (!days) return { credited: 0, record }

  const bps = Math.max(0, Number(config.bankDailyInterestBps || 0))
  const raw = Number(record.balance || 0) * bps * days / 10000 + Number(record.interestRemainder || 0)
  const credited = Math.floor(raw)
  const interestRemainder = raw - credited
  const next = {
    ...record,
    balance: Number(record.balance || 0) + credited,
    interestRemainder,
    settledDay: today,
    updatedAt: new Date(),
  }
  await saveBankRecord(ctx, next)
  if (credited) {
    await logEconomy(ctx, {
      uid,
      currency: getCurrency(config),
      type: 'bank_interest',
      amount: credited,
      balance: next.balance,
      detail: `${days}d`,
    })
  }
  return { credited, record: next }
}

async function getWalletBalance(ctx, uid, currency) {
  const [data] = await ctx.database.get('monetary', { uid, currency }, ['value'])
  return data && Number.isFinite(Number(data.value)) ? Number(data.value) : 0
}

async function getBankRecord(ctx, config, uid) {
  const currency = getCurrency(config)
  const [record] = await ctx.database.get('onion_bank', { uid, currency })
  if (record) return normalizeBankRecord(record, uid, currency, config)
  const fresh = normalizeBankRecord({
    uid,
    currency,
    balance: 0,
    interestRemainder: 0,
    settledDay: currentDay(config),
    updatedAt: new Date(),
  }, uid, currency, config)
  await ctx.database.create('onion_bank', fresh)
  return fresh
}

function normalizeBankRecord(record, uid, currency, config) {
  return {
    uid,
    currency,
    balance: Math.max(0, Number(record.balance || 0)),
    interestRemainder: Number(record.interestRemainder || 0),
    settledDay: Number(record.settledDay || currentDay(config)),
    updatedAt: record.updatedAt || new Date(),
  }
}

async function saveBankRecord(ctx, record, config) {
  await ctx.database.set('onion_bank', {
    uid: record.uid,
    currency: record.currency,
  }, {
    balance: Math.max(0, Math.floor(Number(record.balance || 0))),
    interestRemainder: Number(record.interestRemainder || 0),
    settledDay: Number(record.settledDay || currentDay(config)),
    updatedAt: record.updatedAt || new Date(),
  })
}

async function getDailyRecord(ctx, config, uid, currency) {
  const day = currentDay(config)
  const [record] = await ctx.database.get('onion_economy_daily', { uid, currency, day })
  if (record) return {
    uid,
    currency,
    day,
    lotteryCount: Number(record.lotteryCount || 0),
    signClaimed: Number(record.signClaimed || 0),
    updatedAt: record.updatedAt || new Date(),
  }
  const fresh = { uid, currency, day, lotteryCount: 0, signClaimed: 0, updatedAt: new Date() }
  await ctx.database.create('onion_economy_daily', fresh)
  return fresh
}

async function saveDailyRecord(ctx, record) {
  await ctx.database.set('onion_economy_daily', {
    uid: record.uid,
    currency: record.currency,
    day: record.day,
  }, {
    lotteryCount: Number(record.lotteryCount || 0),
    signClaimed: Number(record.signClaimed || 0),
    updatedAt: record.updatedAt || new Date(),
  })
}

async function getInventoryItem(ctx, uid, currency, itemId) {
  const [record] = await ctx.database.get('onion_inventory', { uid, currency, itemId })
  if (record) return {
    uid,
    currency,
    itemId,
    count: Math.max(0, Number(record.count || 0)),
    updatedAt: record.updatedAt || new Date(),
  }
  return { uid, currency, itemId, count: 0, updatedAt: new Date() }
}

async function getInventoryItems(ctx, uid, currency) {
  const rows = await ctx.database.get('onion_inventory', { uid, currency })
  return rows.map((row) => ({
    uid,
    currency,
    itemId: String(row.itemId || ''),
    count: Math.max(0, Number(row.count || 0)),
    updatedAt: row.updatedAt || new Date(),
  }))
}

async function addInventoryItem(ctx, uid, currency, itemId, delta) {
  const record = await getInventoryItem(ctx, uid, currency, itemId)
  const next = Math.max(0, Number(record.count || 0) + Number(delta || 0))
  if (record.count || next) {
    await ctx.database.set('onion_inventory', { uid, currency, itemId }, {
      count: next,
      updatedAt: new Date(),
    })
    const [updated] = await ctx.database.get('onion_inventory', { uid, currency, itemId })
    if (updated) return { ...record, count: next, updatedAt: new Date() }
  }
  await ctx.database.create('onion_inventory', {
    uid,
    currency,
    itemId,
    count: next,
    updatedAt: new Date(),
  })
  return { uid, currency, itemId, count: next, updatedAt: new Date() }
}

async function getProfile(ctx, config, uid) {
  const currency = getCurrency(config)
  const [record] = await ctx.database.get('onion_economy_profile', { uid, currency })
  if (record) return normalizeProfile(record, uid, currency)
  const fresh = normalizeProfile({ uid, currency }, uid, currency)
  await ctx.database.create('onion_economy_profile', fresh)
  return fresh
}

function normalizeProfile(record, uid, currency) {
  return {
    uid,
    currency,
    displayName: normalizeArg(record.displayName),
    displayNameManual: Boolean(record.displayNameManual),
    platformUserId: normalizeArg(record.platformUserId),
    signCount: Math.max(0, Number(record.signCount || 0)),
    lotteryCount: Math.max(0, Number(record.lotteryCount || 0)),
    rareCount: Math.max(0, Number(record.rareCount || 0)),
    totalSpent: Math.max(0, Number(record.totalSpent || 0)),
    shopSpent: Math.max(0, Number(record.shopSpent || 0)),
    lotteryReward: Math.max(0, Number(record.lotteryReward || 0)),
    updatedAt: record.updatedAt || new Date(),
  }
}

async function updateProfile(ctx, config, uid, delta) {
  const profile = await getProfile(ctx, config, uid)
  const next = {
    ...profile,
    signCount: profile.signCount + Math.max(0, Number(delta.signCount || 0)),
    lotteryCount: profile.lotteryCount + Math.max(0, Number(delta.lotteryCount || 0)),
    rareCount: profile.rareCount + Math.max(0, Number(delta.rareCount || 0)),
    totalSpent: profile.totalSpent + Math.max(0, Number(delta.totalSpent || 0)),
    shopSpent: profile.shopSpent + Math.max(0, Number(delta.shopSpent || 0)),
    lotteryReward: profile.lotteryReward + Math.max(0, Number(delta.lotteryReward || 0)),
    updatedAt: new Date(),
  }
  await ctx.database.set('onion_economy_profile', { uid, currency: profile.currency }, {
    displayName: next.displayName,
    displayNameManual: next.displayNameManual,
    platformUserId: next.platformUserId,
    signCount: next.signCount,
    lotteryCount: next.lotteryCount,
    rareCount: next.rareCount,
    totalSpent: next.totalSpent,
    shopSpent: next.shopSpent,
    lotteryReward: next.lotteryReward,
    updatedAt: next.updatedAt,
  })
  return next
}

async function touchProfileIdentity(ctx, config, session) {
  if (!ctx || !ctx.database || typeof ctx.database.get !== 'function' || typeof ctx.database.set !== 'function') return
  const uid = getSessionUid(session)
  if (uid == null) return
  const displayName = extractSessionDisplayName(session)
  const platformUserId = normalizeArg(session && session.userId)
  if (!displayName && !platformUserId) return
  try {
    const profile = await getProfile(ctx, config, uid)
    const nextName = profile.displayNameManual ? profile.displayName : displayName || profile.displayName
    const nextPlatformUserId = platformUserId || profile.platformUserId
    if (nextName === profile.displayName && nextPlatformUserId === profile.platformUserId) return
    await ctx.database.set('onion_economy_profile', { uid, currency: profile.currency }, {
      displayName: nextName,
      displayNameManual: profile.displayNameManual,
      platformUserId: nextPlatformUserId,
      signCount: profile.signCount,
      lotteryCount: profile.lotteryCount,
      rareCount: profile.rareCount,
      totalSpent: profile.totalSpent,
      shopSpent: profile.shopSpent,
      lotteryReward: profile.lotteryReward,
      updatedAt: new Date(),
    })
  } catch (_) {}
}

async function getLoanRecord(ctx, config, uid) {
  const currency = getCurrency(config)
  const [record] = await ctx.database.get('onion_loan', { uid, currency })
  if (record) return normalizeLoanRecord(record, uid, currency, config)
  const fresh = normalizeLoanRecord({
    uid,
    currency,
    debt: 0,
    interestRemainder: 0,
    settledDay: currentDay(config),
    updatedAt: new Date(),
  }, uid, currency, config)
  await ctx.database.create('onion_loan', fresh)
  return fresh
}

function normalizeLoanRecord(record, uid, currency, config) {
  return {
    uid,
    currency,
    debt: Math.max(0, Math.floor(Number(record.debt || 0))),
    interestRemainder: Number(record.interestRemainder || 0),
    settledDay: Number(record.settledDay || currentDay(config)),
    updatedAt: record.updatedAt || new Date(),
  }
}

async function saveLoanRecord(ctx, record, config) {
  await ctx.database.set('onion_loan', {
    uid: record.uid,
    currency: record.currency,
  }, {
    debt: Math.max(0, Math.floor(Number(record.debt || 0))),
    interestRemainder: Number(record.interestRemainder || 0),
    settledDay: Number(record.settledDay || currentDay(config)),
    updatedAt: record.updatedAt || new Date(),
  })
}

async function settleLoan(ctx, config, uid) {
  const record = await getLoanRecord(ctx, config, uid)
  const today = currentDay(config)
  const lastDay = Number(record.settledDay || today)
  const days = Math.min(Math.max(0, today - lastDay), Math.max(0, Number(config.loanMaxSettleDays || 30)))
  if (!days || !Number(record.debt || 0)) {
    if (days && !Number(record.debt || 0)) {
      const next = { ...record, settledDay: today, interestRemainder: 0, updatedAt: new Date() }
      await saveLoanRecord(ctx, next)
      return next
    }
    return record
  }

  const bps = Math.max(0, Number(config.loanDailyInterestBps || 0))
  const raw = Number(record.debt || 0) * bps * days / 10000 + Number(record.interestRemainder || 0)
  const interest = Math.floor(raw)
  const interestRemainder = raw - interest
  const maxDebt = Math.max(0, Number(config.loanMaxDebt || 100))
  const nextDebt = maxDebt ? Math.min(maxDebt, Number(record.debt || 0) + interest) : Number(record.debt || 0) + interest
  const next = {
    ...record,
    debt: nextDebt,
    interestRemainder,
    settledDay: today,
    updatedAt: new Date(),
  }
  await saveLoanRecord(ctx, next)
  if (interest) {
    await logEconomy(ctx, {
      uid,
      currency: getCurrency(config),
      type: 'loan_interest',
      amount: interest,
      balance: next.debt,
      detail: `${days}d`,
    })
  }
  return next
}

async function getLotteryState(ctx, uid, currency) {
  const [record] = await ctx.database.get('onion_lottery_state', { uid, currency })
  if (record) return {
    uid,
    currency,
    missCount: Number(record.missCount || 0),
    luckyDraws: Number(record.luckyDraws || 0),
    luckBalance: Number(record.luckBalance || 0),
    jackpotShieldDraws: Number(record.jackpotShieldDraws || 0),
    updatedAt: record.updatedAt || new Date(),
  }
  const fresh = { uid, currency, missCount: 0, luckyDraws: 0, luckBalance: 0, jackpotShieldDraws: 0, updatedAt: new Date() }
  await ctx.database.create('onion_lottery_state', fresh)
  return fresh
}

async function saveLotteryState(ctx, record) {
  await ctx.database.set('onion_lottery_state', {
    uid: record.uid,
    currency: record.currency,
  }, {
    missCount: Number(record.missCount || 0),
    luckyDraws: Number(record.luckyDraws || 0),
    luckBalance: Number(record.luckBalance || 0),
    jackpotShieldDraws: Number(record.jackpotShieldDraws || 0),
    updatedAt: record.updatedAt || new Date(),
  })
}

async function logEconomy(ctx, entry) {
  if (!ctx || !ctx.database || typeof ctx.database.create !== 'function') return
  try {
    await ctx.database.create('onion_economy_log', {
      uid: Number(entry.uid || 0),
      targetUid: Number(entry.targetUid || 0),
      currency: String(entry.currency || 'default'),
      type: String(entry.type || ''),
      amount: Math.trunc(Number(entry.amount || 0)),
      balance: Math.trunc(Number(entry.balance || 0)),
      detail: String(entry.detail || ''),
      createdAt: new Date(),
    })
  } catch (_) {}
}

function formatShopList(config) {
  const items = getShopItems(config)
  if (!items.length) return '商店暂无商品。'
  return [
    '商店：',
    '商品ID | 名称 | 价格 | 用途',
    ...items.map((item) => `${item.id} | ${item.name} | ${Math.max(1, Math.floor(Number(item.price || 0)))} | ${item.description || '道具'}`),
    '购买：op shop buy <商品ID>',
  ].join('\n')
}

function getShopItems(config) {
  const source = mergeShopItemConfig(config)
  return source
    .map((item) => ({
      id: normalizeArg(item && item.id),
      name: normalizeArg(item && item.name),
      price: Math.max(1, Math.floor(Number(item && item.price || 0))),
      description: normalizeArg(item && item.description),
      enabled: item && item.enabled !== false,
    }))
    .filter((item) => item.enabled && item.id && item.name && isKnownShopItem(item.id))
}

function findShopItem(config, itemId) {
  const normalized = normalizeArg(itemId)
  if (!normalized) return null
  return getShopItems(config).find((item) => item.id === normalized || item.name === normalized) || null
}

function isKnownShopItem(itemId) {
  return [
    'lottery_ticket',
    'ten_lottery_ticket',
    'lucky_charm',
    'download_coupon',
    'small_coin_pack',
    'medium_coin_pack',
    'lottery_bundle',
    'download_bundle',
    'lucky_bundle',
    'mystery_box',
  ].includes(itemId)
}

function mergeShopItemConfig(config) {
  const merged = new Map(DEFAULT_SHOP_ITEMS.map((item) => [item.id, { ...item }]))
  if (Array.isArray(config.shopItems)) {
    for (const item of config.shopItems) {
      const id = normalizeArg(item && item.id)
      if (!id || !isKnownShopItem(id)) continue
      merged.set(id, {
        ...(merged.get(id) || {}),
        ...item,
        id,
      })
    }
  }
  return [...merged.values()]
}

function getItemInfo(config, itemId) {
  const normalized = normalizeArg(itemId)
  const shopItem = findShopItem(config, normalized)
  if (shopItem) return shopItem
  const defaultItem = DEFAULT_SHOP_ITEMS.find((item) => item.id === normalized)
  if (defaultItem) return {
    id: defaultItem.id,
    name: defaultItem.name,
    price: Math.max(1, Math.floor(Number(defaultItem.price || 0))),
    description: defaultItem.description || '道具',
    enabled: defaultItem.enabled !== false,
  }
  return {
    id: normalized,
    name: normalized || '未知道具',
    price: 0,
    description: '道具',
    enabled: false,
  }
}

async function formatBagDetail(ctx, config, uid, currency, itemId) {
  const item = getItemInfo(config, itemId)
  if (!item.id || !isKnownShopItem(item.id)) return '找不到该道具。'
  const record = await getInventoryItem(ctx, uid, currency, item.id)
  const lines = [
    `道具：${item.name}`,
    `ID：${item.id}`,
    `分类：${getItemCategory(item.id)}`,
    `数量：${Number(record.count || 0)}`,
    `用途：${item.description || '道具'}`,
    `使用：${getItemUsage(item.id)}`,
    `来源：${getItemSource(item.id)}`,
  ]
  if (item.id === 'lucky_charm') {
    const state = await getLotteryState(ctx, uid, currency)
    lines.push(`状态：${Number(state.luckyDraws || 0)} 次幸运抽奖待生效`)
  } else if (item.id === 'download_coupon') {
    lines.push('状态：下载 Mod 时自动抵扣，不需要手动使用')
  } else if (item.id === 'mystery_box') {
    lines.push('可能获得：洋葱币、免费抽奖券、十连券、下载免消费券、幸运护符')
  }
  return lines.join('\n')
}

function getItemCategory(itemId) {
  if (itemId === 'lottery_ticket' || itemId === 'ten_lottery_ticket' || itemId === 'lucky_charm') return '抽奖道具'
  if (itemId === 'download_coupon') return '下载道具'
  if (itemId === 'small_coin_pack' || itemId === 'medium_coin_pack') return '钱袋'
  if (itemId === 'lottery_bundle' || itemId === 'download_bundle' || itemId === 'lucky_bundle' || itemId === 'mystery_box') return '补给道具'
  return '其他道具'
}

function getItemUsage(itemId) {
  if (itemId === 'download_coupon') return '下载 Mod 时自动使用'
  if (isKnownShopItem(itemId)) return `op use ${itemId}`
  return '暂无'
}

function getItemSource(itemId) {
  if (itemId === 'download_coupon') return '商店购买、下载补给包、神秘洋葱盒'
  if (itemId === 'lottery_ticket') return '商店购买、抽奖补给包、神秘洋葱盒'
  if (itemId === 'lucky_charm') return '商店购买、幸运补给包、神秘洋葱盒'
  if (itemId === 'ten_lottery_ticket') return '商店购买、神秘洋葱盒'
  if (itemId === 'mystery_box') return '商店购买、活动奖励'
  if (isKnownShopItem(itemId)) return '商店购买'
  return '未知'
}

function formatItemRewards(config, rewards) {
  return rewards.map((reward) => {
    const info = getItemInfo(config, reward.itemId)
    return `${info.name} x${reward.count}`
  }).join(',')
}

function pickWeighted(items) {
  const list = Array.isArray(items) ? items.filter((item) => Number(item && item.weight || 0) > 0) : []
  if (!list.length) return null
  const total = list.reduce((sum, item) => sum + Number(item.weight || 0), 0)
  let roll = Math.random() * total
  for (const item of list) {
    roll -= Number(item.weight || 0)
    if (roll < 0) return item
  }
  return list[list.length - 1]
}

async function getRankRows(ctx, currency, type) {
  if (type === 'coin') {
    const rows = await ctx.database.get('monetary', { currency })
    return rows.map((row) => ({ uid: row.uid, value: row.value }))
  }
  if (type === 'bank') {
    const rows = await ctx.database.get('onion_bank', { currency })
    return rows.map((row) => ({ uid: row.uid, value: row.balance }))
  }
  const fieldMap = {
    sign: 'signCount',
    lottery: 'lotteryCount',
    rare: 'rareCount',
    spend: 'totalSpent',
  }
  const field = fieldMap[type]
  const rows = await ctx.database.get('onion_economy_profile', { currency })
  return rows.map((row) => ({ uid: row.uid, value: row[field] }))
}

async function attachRankDisplayNames(ctx, config, rows) {
  const currency = getCurrency(config)
  const result = []
  for (const row of rows) {
    const uid = Number(row.uid || 0)
    const displayName = await resolveRankDisplayName(ctx, uid, currency)
    result.push({
      ...row,
      displayName,
    })
  }
  return result
}

async function resolveRankDisplayName(ctx, uid, currency) {
  if (!uid) return '未知用户'
  let platformUserId = ''
  let cachedProfileName = ''
  try {
    const [profile] = await ctx.database.get('onion_economy_profile', { uid, currency }, ['displayName', 'displayNameManual', 'platformUserId'])
    const profileName = normalizeDisplayName(profile && profile.displayName)
    if (profileName && profile && profile.displayNameManual) return profileName
    cachedProfileName = profileName
    platformUserId = normalizeArg(profile && profile.platformUserId)
  } catch (_) {}
  if (!platformUserId) platformUserId = await resolvePlatformUserId(ctx, uid)
  const deerpipeName = await resolveDeerpipeDisplayName(ctx, platformUserId)
  if (deerpipeName) return deerpipeName
  if (cachedProfileName) return cachedProfileName
  try {
    const [user] = await ctx.database.get('user', { id: uid }, ['id', 'name'])
    const userName = normalizeDisplayName(user && user.name)
    if (userName) return userName
  } catch (_) {}
  return `用户 ${uid}`
}

async function resolvePlatformUserId(ctx, uid) {
  if (!uid || !ctx || !ctx.database || typeof ctx.database.get !== 'function') return ''
  const attempts = [
    { aid: uid },
    { userId: uid },
    { uid },
  ]
  for (const query of attempts) {
    try {
      const [row] = await ctx.database.get('binding', query, ['pid', 'userId', 'userid'])
      const value = normalizeArg(row && (row.pid || row.userId || row.userid))
      if (value) return value
    } catch (_) {}
  }
  return ''
}

async function resolveDeerpipeDisplayName(ctx, platformUserId) {
  const userid = normalizeArg(platformUserId)
  if (!userid || !ctx || !ctx.database || typeof ctx.database.get !== 'function') return ''
  try {
    const [row] = await ctx.database.get('deerpipe', { userid }, ['username'])
    return normalizeDisplayName(row && row.username)
  } catch (_) {
    return ''
  }
}

function extractSessionDisplayName(session) {
  return normalizeDisplayName(
    session && (
      session.user && (session.user.name || session.user.nick || session.user.username)
      || session.author && (session.author.nick || session.author.name || session.author.username)
      || session.username
      || session.nickname
      || session.name
      || session.member && (session.member.nick || session.member.name)
    ),
  )
}

function normalizeDisplayName(value) {
  const text = normalizeArg(value).replace(/[\x00-\x1f\x7f]/g, '').replace(/\s+/g, ' ')
  if (!text) return ''
  if (/^用户\s*\d+$/.test(text)) return ''
  return text
}

function normalizeRankType(value) {
  const text = normalizeArg(value).toLowerCase()
  if (!text || text === 'coin' || text === 'coins' || text === '洋葱币' || text === '钱包') return 'coin'
  if (text === 'bank' || text === '银行') return 'bank'
  if (text === 'sign' || text === '签到') return 'sign'
  if (text === 'lottery' || text === '抽奖') return 'lottery'
  if (text === 'rare' || text === '欧皇') return 'rare'
  if (text === 'spend' || text === '消费') return 'spend'
  return ''
}

function rankTitle(type) {
  const titles = {
    coin: '洋葱币排行榜',
    bank: '银行排行榜',
    sign: '签到排行榜',
    lottery: '抽奖排行榜',
    rare: '欧皇排行榜',
    spend: '消费排行榜',
  }
  return titles[type] || '排行榜'
}

function parseTransferArg(arg) {
  const text = normalizeArg(arg)
  const at = text.match(/<at\s+[^>]*id=["']?([^"'\s/>]+)["']?[^>]*>/i)
  if (at) {
    const rest = text.replace(at[0], ' ').trim()
    const amount = parsePositiveInteger(rest)
    return amount ? { target: at[1], amount } : null
  }
  const parts = text.split(/\s+/).filter(Boolean)
  if (parts.length < 2) return null
  const amount = parsePositiveInteger(parts[parts.length - 1])
  if (!amount) return null
  return { target: parts.slice(0, -1).join(' '), amount }
}

async function resolveTargetUid(ctx, session, target) {
  const raw = normalizeArg(target)
  const numeric = raw.match(/^\d+$/) ? Number(raw) : 0
  if (numeric && ctx && ctx.database && typeof ctx.database.get === 'function') {
    const [user] = await ctx.database.get('user', { id: numeric }, ['id'])
    if (user && user.id != null) return { uid: numeric, label: `用户 ${numeric}` }
  } else if (numeric && numeric <= 2147483647) {
    return { uid: numeric, label: `用户 ${numeric}` }
  }
  if (ctx && ctx.database && typeof ctx.database.getUser === 'function' && session && session.platform) {
    const user = await ctx.database.getUser(session.platform, raw, ['id'])
    if (user && user.id != null) return { uid: Number(user.id), label: `<at id="${raw}"/>` }
  }
  return { uid: 0, label: raw }
}

function pickLotteryPrize(config, options = {}) {
  const prizes = buildLotteryWeights(config, options)
  return pickWeightedPrize(prizes)
}

function pickLotteryWinPrize(config, options = {}) {
  const prizes = buildLotteryWeights(config, options).filter((item) => item.reward > 0)
  return prizes.length ? pickWeightedPrize(prizes) : pickLotteryPrize(config)
}

function pickWeightedPrize(prizes) {
  const total = prizes.reduce((sum, item) => sum + item.weight, 0)
  let roll = Math.random() * total
  for (const prize of prizes) {
    roll -= prize.weight
    if (roll < 0) return prize
  }
  return prizes[prizes.length - 1]
}

function drawLottery(config, count, state, options = {}) {
  let missCount = Number(state.missCount || 0)
  let jackpotShieldDraws = Math.max(0, Math.floor(Number(state.jackpotShieldDraws || 0)))
  let pityCount = 0
  const prizes = []
  for (let index = 0; index < count; index++) {
    const pityReady = Number(config.lotteryPityMisses || 0) > 0 && missCount >= Number(config.lotteryPityMisses || 0)
    const drawOptions = { ...options, state: { ...(options.state || state), jackpotShieldDraws } }
    const prize = pityReady ? pickLotteryWinPrize(config, drawOptions) : pickLotteryPrize(config, drawOptions)
    if (pityReady) pityCount += 1
    prizes.push(prize)
    missCount = Number(prize.reward || 0) > 0 ? 0 : missCount + 1
    if (isJackpotPrize(prize)) {
      jackpotShieldDraws = Math.max(jackpotShieldDraws, getLotteryJackpotShieldDraws(config))
    } else if (jackpotShieldDraws > 0) {
      jackpotShieldDraws -= 1
    }
  }
  return {
    missCount,
    jackpotShieldDraws,
    pityCount,
    prizes,
    rareCount: prizes.filter((item) => isJackpotPrize(item)).length,
    totalReward: prizes.reduce((sum, item) => sum + Number(item.reward || 0), 0),
  }
}

function formatLotteryReply(cost, count, draw, options = {}) {
  const lines = [
    options.free
      ? count > 1 ? `使用免费券进行 ${count} 连抽。` : '使用免费券进行抽奖。'
      : count > 1 ? `花费 ${cost} 洋葱币进行 ${count} 连抽。` : `花费 ${cost} 洋葱币进行抽奖。`,
  ]
  if (options.lucky) lines.push('幸运护符生效：本次有奖励概率提升。')
  if (count === 1) {
    lines.push(`抽奖结果：${draw.prizes[0].name}，获得 ${draw.totalReward}`)
  } else {
    lines.push(`抽奖结果：${formatLotterySummary(draw.prizes)}，获得 ${draw.totalReward}`)
  }
  if (draw.pityCount) lines.push(`保底触发：${draw.pityCount} 次`)
  const rare = draw.prizes.find((item) => isRarePrize(item, draw.prizes))
  if (rare) lines.push(`欧皇降临！获得 ${rare.reward} 洋葱币。`)
  return lines.join('\n')
}

function formatLotterySummary(prizes) {
  const groups = []
  for (const prize of prizes) {
    const group = groups.find((item) => item.name === prize.name)
    if (group) {
      group.count += 1
    } else {
      groups.push({ name: prize.name, count: 1 })
    }
  }
  return groups.map((item) => `${item.name} x${item.count}`).join('，')
}

function isRarePrize(prize, prizes) {
  const maxReward = Math.max(...prizes.map((item) => Number(item.reward || 0)))
  return Number(prize.reward || 0) > 0 && (String(prize.name || '').includes('欧皇') || Number(prize.reward || 0) >= maxReward && maxReward >= 100)
}

function isJackpotPrize(prize) {
  return Number(prize && prize.reward || 0) > 0 && String(prize && prize.name || '').includes('欧皇')
}

function normalizePrizes(prizes) {
  const source = Array.isArray(prizes) && prizes.length ? prizes : DEFAULT_LOTTERY_PRIZES
  const normalized = source
    .map((item) => ({
      name: normalizeArg(item && item.name) || '奖项',
      weight: Math.max(0, Number(item && (item.probability != null ? item.probability : item.weight) || 0)),
      reward: Math.max(0, Math.floor(Number(item && item.reward || 0))),
    }))
    .filter((item) => item.weight > 0)
  return normalized.length ? normalized : DEFAULT_LOTTERY_PRIZES
}

function buildLotteryWeights(config, options = {}) {
  let prizes = normalizePrizes(config.lotteryPrizes)
  prizes = applyDynamicLotteryWeights(prizes, config, options.state)
  if (options.lucky) prizes = applyLuckyWeights(prizes, config)
  return prizes
}

function applyDynamicLotteryWeights(prizes, config, state) {
  if (!config.lotteryDynamicWeightEnabled) return prizes
  const balance = Number(state && state.luckBalance || 0)
  const jackpotShieldNerf = calculateLotteryJackpotShieldNerf(config, state)
  if ((!Number.isFinite(balance) || balance === 0) && !jackpotShieldNerf) return prizes
  const lossBoost = balance < 0 ? calculateLotteryLossBoost(config, -balance) : 0
  const jackpotNerf = Math.max(
    balance > 0 ? calculateLotteryJackpotNerf(config, balance) : 0,
    jackpotShieldNerf,
  )
  if (!lossBoost && !jackpotNerf) return prizes
  return prizes.map((item) => {
    if (Number(item.reward || 0) <= 0) return item
    if (isJackpotPrize(item)) {
      return {
        ...item,
        weight: Number(item.weight || 0) * (1 - jackpotNerf),
      }
    }
    return {
      ...item,
      weight: Number(item.weight || 0) * (1 + lossBoost),
    }
  }).filter((item) => Number(item.weight || 0) > 0)
}

function calculateLotteryLossBoost(config, loss) {
  const step = Math.max(1, Number(config.lotteryLossBoostStep || 100))
  const rate = Math.max(0, Number(config.lotteryLossBoostRate || 0.05))
  const max = Math.max(0, Number(config.lotteryLossBoostMax || 0.5))
  return Math.min(max, Math.floor(Math.max(0, Number(loss || 0)) / step) * rate)
}

function calculateLotteryJackpotNerf(config, profit) {
  const step = Math.max(1, Number(config.lotteryProfitNerfStep || 1000))
  const rate = Math.max(0, Number(config.lotteryJackpotNerfRate || 0.1))
  const max = Math.max(0, Math.min(0.99, Number(config.lotteryJackpotNerfMax || 0.8)))
  return Math.min(max, Math.floor(Math.max(0, Number(profit || 0)) / step) * rate)
}

function calculateLotteryJackpotShieldNerf(config, state) {
  if (!state || Number(state.jackpotShieldDraws || 0) <= 0) return 0
  const rate = clampNumber(Number(config.lotteryJackpotShieldWeightRate || 0.01), 0, 1, 0.01)
  return 1 - rate
}

function getLotteryJackpotShieldDraws(config) {
  return Math.max(0, Math.floor(Number(config.lotteryJackpotShieldDraws || 0)))
}

function updateLotteryLuckBalance(config, state, net, count) {
  if (!config.lotteryDynamicWeightEnabled) return Number(state.luckBalance || 0)
  const decay = Math.max(0, Math.min(1, Number(config.lotteryLuckBalanceDecay || 0.98)))
  const drawCount = Math.max(1, Math.floor(Number(count || 1)))
  const previous = Number(state.luckBalance || 0)
  const decayed = previous * Math.pow(decay, drawCount)
  return clampLotteryLuckBalance(decayed + Number(net || 0), config)
}

function clampLotteryLuckBalance(value, config) {
  const lossLimit = Math.max(1000, Math.max(1, Number(config.lotteryLossBoostStep || 100)) * 50)
  const profitLimit = Math.max(10000, Math.max(1, Number(config.lotteryProfitNerfStep || 1000)) * 50)
  const number = Number.isFinite(Number(value)) ? Number(value) : 0
  return Math.max(-lossLimit, Math.min(profitLimit, number))
}

function applyLuckyWeights(prizes, config) {
  const multiplier = Math.max(1, Number(config.lotteryLuckyWinMultiplier || 1.5))
  return prizes.map((item) => ({
    ...item,
    weight: Number(item.reward || 0) > 0 ? Number(item.weight || 0) * multiplier : Number(item.weight || 0),
  }))
}

function parsePositiveInteger(value) {
  const match = normalizeArg(value).match(/^\d+$/)
  if (!match) return 0
  const amount = Number(match[0])
  return Number.isSafeInteger(amount) && amount > 0 ? amount : 0
}

function parseLotteryCount(value, config) {
  const text = normalizeArg(value)
  if (!text) return 1
  if (/^(10|十连|十连抽|10连|10连抽)$/i.test(text)) return Math.max(1, Number(config.lotteryTenDrawCount || 10))
  const count = parsePositiveInteger(text)
  const max = Math.max(1, Math.floor(Number(config.lotteryMaxBatchCount || config.lotteryDailyLimit || 100)))
  return count > 0 && count <= max ? count : 0
}

function formatLotteryUsage(config) {
  const max = Math.max(1, Math.floor(Number(config.lotteryMaxBatchCount || config.lotteryDailyLimit || 100)))
  return `用法：op lottery 或 op lottery <次数>，单次最多 ${max} 次。`
}

function isLotteryProbabilityArg(value) {
  return /^(prob|probability|概率|抽奖概率)$/i.test(normalizeArg(value))
}

function formatPercent(value) {
  const normalized = Number.isFinite(value) ? value : 0
  return `${normalized.toFixed(2).replace(/\.?0+$/, '')}%`
}

function formatMoney(value) {
  const number = Number(value || 0)
  if (!Number.isFinite(number)) return '0'
  const rounded = Math.round((number + Math.sign(number) * Number.EPSILON) * 100) / 100
  if (Math.abs(rounded - Math.round(rounded)) < 1e-9) return String(Math.round(rounded))
  return rounded.toFixed(2).replace(/\.?0+$/, '')
}

function parseTrailingAmount(value) {
  const match = normalizeArg(value).match(/(?:^|\s)(\d+)\s*$/)
  if (!match) return 0
  return parsePositiveInteger(match[1])
}

function randomInt(min, max) {
  const low = Math.floor(Math.min(min, max))
  const high = Math.floor(Math.max(min, max))
  return low + Math.floor(Math.random() * (high - low + 1))
}

function requireEconomy(ctx, config) {
  if (!config.enableEconomy) return '经济系统当前未开启。'
  return requireMonetary(ctx, true)
}

function requireMonetary(ctx, needDatabase) {
  if (!ctx || !ctx.monetary || typeof ctx.monetary.cost !== 'function' || typeof ctx.monetary.gain !== 'function') {
    return '洋葱币系统未启用，无法执行该操作。请先启用 monetary 插件。'
  }
  if (needDatabase && (!ctx.database || typeof ctx.database.get !== 'function' || typeof ctx.database.set !== 'function' || typeof ctx.database.create !== 'function')) {
    return '数据库未启用，无法使用经济系统。'
  }
  return ''
}

async function safeGain(ctx, uid, amount, currency) {
  try {
    await ctx.monetary.gain(uid, amount, currency)
    return true
  } catch (_) {
    return false
  }
}

async function withUserLock(config, uid, task) {
  return withLock(lockKey(config, uid), task)
}

async function withMultiUserLock(config, uids, task) {
  const keys = [...new Set(uids.map((uid) => lockKey(config, uid)))].sort()
  let run = task
  for (const key of keys.reverse()) {
    const next = run
    run = () => withLock(key, next)
  }
  return run()
}

async function withLock(key, task) {
  const previous = bankLocks.get(key) || Promise.resolve()
  let release
  const current = new Promise((resolve) => {
    release = resolve
  })
  const chained = previous.then(() => current, () => current)
  bankLocks.set(key, chained)
  try {
    await previous.catch(() => {})
    return await task()
  } finally {
    release()
    if (bankLocks.get(key) === chained) bankLocks.delete(key)
  }
}

function lockKey(config, uid) {
  return `${getCurrency(config)}:${uid}`
}

function getSessionUid(session) {
  const uid = session && session.user && session.user.id
  return uid == null ? null : Number(uid)
}

function getCurrency(config) {
  return normalizeArg(config.monetaryCurrency) || 'default'
}

function currentDay(config = {}) {
  const offsetMinutes = Number.isFinite(Number(config.economyTimezoneOffsetMinutes))
    ? Number(config.economyTimezoneOffsetMinutes)
    : 480
  const resetHour = clampNumber(Number(config.economyDailyResetHour), 0, 23, 0)
  const offsetMs = offsetMinutes * 60 * 1000
  const resetMs = resetHour * 60 * 60 * 1000
  return Math.floor((Date.now() + offsetMs - resetMs) / DAY_MS)
}

function clampNumber(value, min, max, fallback) {
  if (!Number.isFinite(value)) return fallback
  return Math.min(max, Math.max(min, value))
}

function formatInterestRate(config) {
  return `${(Number(config.bankDailyInterestBps || 0) / 100).toFixed(2)}%`
}

function formatLoanRate(config) {
  return `${(Number(config.loanDailyInterestBps || 0) / 100).toFixed(2)}%`
}

module.exports = {
  chargeDownload,
  chargeQuery,
  chargeMonetary,
  formatDownloadPaymentLine,
  handleBalance,
  prepareDownloadPayment,
  registerEconomyTables,
  refundDownload,
  refundDownloadPayment,
  routeEconomyCommand,
}
