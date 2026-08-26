'use strict'

const { createHash } = require('node:crypto')
const dns = require('node:dns')
const fs = require('node:fs/promises')
const os = require('node:os')
const path = require('node:path')
const { h } = require('koishi')
const { Config, PLUGIN_VERSION } = require('./config')
const commands = require('./commands')
const economy = require('./economy')
const mguawu = require('./mguawu')

exports.name = 'onion-protocol'
exports.inject = {
  optional: ['database', 'monetary', 'http'],
}

const DEFAULT_RAPID_OCR_URL = 'http://127.0.0.1:8866/ocr'
const CLOUD_USER_AGENT = 'OnionProtocol CloudMirror/1.0'
exports.Config = Config

exports.apply = function apply(ctx, config) {
  configureDnsResultOrder(config)
  const recentImages = new Map()
  const pendingDownloads = new Map()
  economy.registerEconomyTables(ctx)
  mguawu.registerMguawuTables(ctx)

  if (typeof ctx.middleware === 'function') {
    ctx.middleware(async (session, next) => {
      const urls = extractImageUrls(session, '')
      if (urls.length) {
        rememberRecentImage(recentImages, session, urls[0])
      }
      const downloadReply = await handleDownloadReply(ctx, config, session, pendingDownloads)
      if (downloadReply) return downloadReply
      return next()
    })
  }

  ctx.command('op [input:text]', 'OnionProtocol 云端 Mod 查询与 OCR 补齐', {
    authority: config.publicAuthority,
  })
    .usage('使用 op help 查看 OnionProtocol 可用指令。')
    .action(async (argv, input) => commands.routeOpCommand(ctx, config, argv, input, {
      pendingDownloads,
      recentImages,
    }, {
      handleDiag,
      handleFileTest,
      handleGuid,
      handleOcr,
      handleShader,
      routeMguawuCommand: mguawu.routeMguawuCommand,
      routeEconomyCommand: economy.routeEconomyCommand,
    }))

  ctx.command('op.ping', '检查 OnionProtocol 机器人状态', {
    authority: config.publicAuthority,
  })
    .action(() => 'OnionProtocol 机器人在线')

  ctx.command('op.help', '显示 OnionProtocol 命令帮助', {
    authority: config.publicAuthority,
  })
    .action(() => commands.formatHelpText())

  ctx.command('op.filetest [size:text]', '发送 OnionProtocol 测试文件', {
    authority: config.adminAuthority,
  })
    .action(async ({ session }, size) => handleFileTest(config, session, size))

  ctx.command('op.guid <guid:text>', '查询 OnionProtocol 云端 Mod GUID', {
    authority: config.publicAuthority,
  })
    .action((argv, guid) => handleGuid(ctx, config, argv, guid, pendingDownloads))

  ctx.command('op.shader <name:text>', '查询 OnionProtocol 云端 MaterialEditor Shader', {
    authority: config.publicAuthority,
  })
    .action(async ({ session }, name) => {
      const normalized = normalizeArg(name)
      if (!normalized) return '用法：op shader <shader名称>'

      if (!config.cloudBaseUrl) {
        return [
          `Shader: ${normalized}`,
          'Shader 云端查询暂未接入。',
          '下一步：OnionProtocol 查询 API 准备好后配置 cloudBaseUrl。',
        ].join('\n')
      }

      const chargeReply = await chargeQuery(ctx, config, session)
      if (chargeReply) return chargeReply

      const result = await resolveShader(config, normalized, {
        userId: session && session.userId,
        channelId: session && session.channelId,
        platform: session && session.platform,
      })
      return formatLookupReply('Shader', normalized, result)
    })

  ctx.command('op.ocr [text:text]', '识别缺失 Mod 文本', {
    authority: config.publicAuthority,
  })
    .action(async (argv, text) => handleOcr(ctx, config, argv, text, recentImages, pendingDownloads))

  ctx.command('op.coin', '查询 OnionProtocol 当前洋葱币', {
    authority: config.publicAuthority,
  })
    .action(async ({ session }) => economy.handleBalance(ctx, config, session))

  ctx.command('op.bank [input:text]', '查看或操作 OnionProtocol 银行', {
    authority: config.publicAuthority,
  })
    .action(async (argv, input) => economy.routeEconomyCommand(ctx, config, argv, 'bank', input))

  ctx.command('op.bank.in <amount:text>', '存入 OnionProtocol 银行', {
    authority: config.publicAuthority,
  })
    .alias('存钱')
    .action(async (argv, amount) => economy.routeEconomyCommand(ctx, config, argv, 'bank', `in ${amount || ''}`))

  ctx.command('op.bank.out <amount:text>', '从 OnionProtocol 银行取出', {
    authority: config.publicAuthority,
  })
    .alias('取钱')
    .action(async (argv, amount) => economy.routeEconomyCommand(ctx, config, argv, 'bank', `out ${amount || ''}`))

  ctx.command('op.pay <input:text>', '转账 OnionProtocol 洋葱币', {
    authority: config.publicAuthority,
  })
    .action(async (argv, input) => economy.routeEconomyCommand(ctx, config, argv, 'pay', input))

  ctx.command('op.sign', '每日签到领取 OnionProtocol 洋葱币', {
    authority: config.publicAuthority,
  })
    .alias('签到')
    .action(async (argv) => economy.routeEconomyCommand(ctx, config, argv, 'sign', ''))

  ctx.command('op.loan [amount:text]', '查看或申请 OnionProtocol 借款', {
    authority: config.publicAuthority,
  })
    .alias('借钱')
    .action(async (argv, amount) => economy.routeEconomyCommand(ctx, config, argv, 'loan', amount))

  ctx.command('op.repay <amount:text>', '偿还 OnionProtocol 借款', {
    authority: config.publicAuthority,
  })
    .alias('还款')
    .action(async (argv, amount) => economy.routeEconomyCommand(ctx, config, argv, 'repay', amount))

  ctx.command('op.lottery [count:text]', '消耗 OnionProtocol 洋葱币抽奖', {
    authority: config.publicAuthority,
  })
    .action(async (argv, count) => economy.routeEconomyCommand(ctx, config, argv, 'lottery', count))

  ctx.command('op.lottery.prob', '查看 OnionProtocol 抽奖概率', {
    authority: config.publicAuthority,
  })
    .action(async (argv) => economy.routeEconomyCommand(ctx, config, argv, 'lottery-prob', ''))

  ctx.command('op.lottery.probability', '查看 OnionProtocol 抽奖概率', {
    authority: config.publicAuthority,
  })
    .action(async (argv) => economy.routeEconomyCommand(ctx, config, argv, 'lottery-probability', ''))

  ctx.command('op.shop [input:text]', '查看或购买 OnionProtocol 商店商品', {
    authority: config.publicAuthority,
  })
    .alias('商店')
    .action(async (argv, input) => economy.routeEconomyCommand(ctx, config, argv, 'shop', input))

  ctx.command('op.bag [input:text]', '查看 OnionProtocol 背包', {
    authority: config.publicAuthority,
  })
    .alias('背包')
    .action(async (argv, input) => economy.routeEconomyCommand(ctx, config, argv, 'bag', input))

  ctx.command('op.use <item:text>', '使用 OnionProtocol 背包道具', {
    authority: config.publicAuthority,
  })
    .alias('使用')
    .action(async (argv, item) => economy.routeEconomyCommand(ctx, config, argv, 'use', item))

  ctx.command('op.rank [type:text]', '查看 OnionProtocol 排行榜', {
    authority: config.publicAuthority,
  })
    .alias('排行榜')
    .action(async (argv, type) => economy.routeEconomyCommand(ctx, config, argv, 'rank', type))

  ctx.command('op.name [name:text]', '设置 OnionProtocol 排行榜昵称', {
    authority: config.publicAuthority,
  })
    .alias('昵称')
    .action(async (argv, name) => economy.routeEconomyCommand(ctx, config, argv, 'name', name))

  ctx.command('op.mguawu [input:text]', '麻瓜屋账号绑定、签到与积分兑换', {
    authority: config.publicAuthority,
  })
    .alias('麻瓜屋')
    .action(async (argv, input) => mguawu.routeMguawuCommand(ctx, config, argv, 'mguawu', input))

  ctx.command('op.mguawu.bind <code:text>', '绑定麻瓜屋账号', {
    authority: config.publicAuthority,
  })
    .alias('麻瓜屋绑定')
    .action(async (argv, code) => mguawu.routeMguawuCommand(ctx, config, argv, 'mguawu', `bind ${code || ''}`))

  ctx.command('op.mguawu.sign', '执行麻瓜屋网站签到', {
    authority: config.publicAuthority,
  })
    .alias('麻瓜屋签到')
    .action(async (argv) => mguawu.routeMguawuCommand(ctx, config, argv, 'mguawu', 'sign'))

  ctx.command('op.mguawu.exchange <amount:text>', '用洋葱币兑换麻瓜屋网站积分', {
    authority: config.publicAuthority,
  })
    .alias('麻瓜屋兑换')
    .action(async (argv, amount) => mguawu.routeMguawuCommand(ctx, config, argv, 'mguawu', `exchange ${amount || ''}`))

  ctx.command('op.mguawu.status', '查看麻瓜屋绑定状态', {
    authority: config.publicAuthority,
  })
    .alias('麻瓜屋状态')
    .action(async (argv) => mguawu.routeMguawuCommand(ctx, config, argv, 'mguawu', 'status'))

  ctx.command('op.mguawu.unbind', '解除麻瓜屋账号绑定', {
    authority: config.publicAuthority,
  })
    .alias('麻瓜屋解绑')
    .action(async (argv) => mguawu.routeMguawuCommand(ctx, config, argv, 'mguawu', 'unbind'))

  ctx.command('op.diag <guid:text>', '诊断 OnionProtocol 云端 GUID 查询', {
    authority: config.publicAuthority,
  })
    .action(async ({ session }, guid) => handleDiag(config, session, guid))

  ctx.command('op.send <id:text>', '发送已确认的 OnionProtocol 结果', {
    authority: config.adminAuthority,
  })
    .action((_, id) => {
      const normalized = normalizeArg(id)
      if (!normalized) return '用法：op send <编号>'
      if (!config.allowGroupFileSend) {
        return [
          '文件发送当前未开启。',
          '请先验证 QQ 官方适配器的文件发送能力，再启用 allowGroupFileSend。',
        ].join('\n')
      }
      return `已收到发送请求：${normalized}。但文件发送功能尚未实现。`
    })
}

function configureDnsResultOrder(config) {
  if (!config || config.preferIpv4 === false) return
  try {
    if (typeof dns.setDefaultResultOrder === 'function') {
      dns.setDefaultResultOrder('ipv4first')
    }
  } catch (_) {}
}

function normalizeArg(value) {
  return String(value || '').trim()
}

async function handleOcr(ctx, config, argv, text, recentImages, pendingDownloads) {
  const input = normalizeArg(text)
  const session = argv.session
  let imageUrls = extractImageUrls(session, input)
  if (!imageUrls.length && recentImages) {
    const remembered = getRecentImage(recentImages, session, config)
    if (remembered) imageUrls = [remembered]
  }
  let ocrText = input

  if (imageUrls.length) {
    if (!config.enableImageOcr) return '图片 OCR 当前未开启。'
    const imageText = await recognizeImageUrl(config, imageUrls[0])
    if (!imageText.ok) return `图片 OCR 失败：${imageText.message}`
    ocrText = [stripImageReferences(input, imageUrls).trim(), imageText.text].filter(Boolean).join('\n')
  }

  if (!ocrText) {
    return [
      '用法：op ocr <缺失 Mod 文本或图片URL>',
      '示例：op ocr Missing zipmod: 42_hair',
      '也可以发送图片后再发送 op ocr。',
    ].join('\n')
  }

  const extracted = extractLookupTerms(ocrText, config)
  if (!extracted.guids.length && !extracted.shaders.length) {
    const lines = [
      '没有从文本中识别到可查询的 GUID 或 Shader。',
      '可以直接发送：op guid <guid>',
      '或按示例发送：op ocr Missing zipmod: 42_hair',
    ]
    if (imageUrls.length) {
      const preview = ocrText.trim().slice(0, 180)
      if (preview) lines.push(`OCR 原文预览：${preview}`)
    }
    return lines.join('\n')
  }

  if (!config.cloudBaseUrl) {
    return [
      '云端查询暂未接入。',
      `识别到 GUID：${extracted.guids.length ? extracted.guids.join('，') : '无'}`,
      `识别到 Shader：${extracted.shaders.length ? extracted.shaders.join('，') : '无'}`,
    ].join('\n')
  }

  const chargeReply = await chargeQuery(ctx, config, session)
  if (chargeReply) return chargeReply

  const result = await resolveBatch(config, extracted.guids, extracted.shaders, {
    userId: session && session.userId,
    channelId: session && session.channelId,
    platform: session && session.platform,
  })
  const reply = formatOcrReply(extracted, result)
  rememberPendingDownloads(pendingDownloads, session, config, extracted, result, reply)
  return reply
}

function extractImageUrls(session, text) {
  const urls = []
  const add = (value) => {
    const url = String(value || '').trim()
    if (!/^(?:https?:\/\/|data:image\/)/i.test(url)) return
    if (!urls.includes(url)) urls.push(url)
  }

  const rawText = String(text || '')
  for (const match of rawText.matchAll(/https?:\/\/[^\s"'<>]+\.(?:png|jpe?g|webp|bmp|gif)(?:\?[^\s"'<>]*)?/gi)) {
    add(match[0])
  }
  for (const match of rawText.matchAll(/data:image\/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/=]+/g)) {
    add(match[0])
  }
  for (const match of rawText.matchAll(/<(?:img|image)\b[^>]*(?:src|url|file)=["']([^"']+)["'][^>]*>/gi)) {
    add(match[1])
  }

  for (const element of collectSessionElements(session)) addImageElement(element, add)

  for (const content of collectSessionContents(session)) {
    for (const match of content.matchAll(/<(?:img|image)\b[^>]*(?:src|url|file)=["']([^"']+)["'][^>]*>/gi)) {
      add(match[1])
    }
    for (const match of content.matchAll(/data:image\/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/=\r\n]+/g)) {
      add(match[0].replace(/\s+/g, ''))
    }
  }
  collectImageUrlsDeep(session, add)
  return urls
}

function stripImageReferences(text, imageUrls = []) {
  let output = String(text || '')
  output = output.replace(/<(?:img|image)\b[^>]*>/gi, ' ')
  output = output.replace(/data:image\/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/=\r\n]+/g, ' ')
  for (const url of imageUrls) {
    const escaped = escapeRegExp(url)
    output = output.replace(new RegExp(escaped, 'g'), ' ')
  }
  return output.replace(/\s+/g, ' ').trim()
}

function escapeRegExp(text) {
  return String(text || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function collectSessionElements(session) {
  const lists = [
    session && session.elements,
    session && session.event && session.event.message && session.event.message.elements,
    session && session.message && session.message.elements,
    session && session.quote && session.quote.elements,
  ]
  return lists.filter(Array.isArray).flat()
}

function addImageElement(element, add) {
  if (!element || typeof element !== 'object') return
  const type = String(element.type || '').toLowerCase()
  if (type !== 'img' && type !== 'image' && type !== 'mface') return
  const attrs = element.attrs || {}
  add(attrs.src || attrs.url || attrs.file || attrs.path || attrs.href || attrs.source || attrs.download || attrs.fileUrl)
}

function collectImageUrlsDeep(value, add, seen = new Set(), depth = 0) {
  if (value == null || depth > 6) return
  if (typeof value === 'string') {
    for (const match of value.matchAll(/https?:\/\/[^\s"'<>]+\.(?:png|jpe?g|webp|bmp|gif)(?:\?[^\s"'<>]*)?/gi)) add(match[0])
    for (const match of value.matchAll(/data:image\/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/=\r\n]+/g)) add(match[0].replace(/\s+/g, ''))
    return
  }
  if (typeof value !== 'object') return
  if (seen.has(value)) return
  seen.add(value)
  const type = String(value.type || value.kind || '').toLowerCase()
  const keys = ['src', 'url', 'file', 'path', 'href', 'source', 'download', 'fileUrl', 'imageUrl', 'thumb', 'originUrl', 'resource']
  const imageLike = type === 'img' || type === 'image' || type === 'mface' || type === 'message.image'
  if (imageLike) {
    for (const key of keys) add(value[key])
    if (value.attrs && typeof value.attrs === 'object') {
      for (const key of keys) add(value.attrs[key])
    }
  }
  for (const key of ['content', 'elements', 'message', 'event', 'quote', 'attrs', 'data', 'payload']) {
    collectImageUrlsDeep(value[key], add, seen, depth + 1)
  }
  if (Array.isArray(value)) {
    for (const item of value) collectImageUrlsDeep(item, add, seen, depth + 1)
  }
}

function collectSessionContents(session) {
  const values = [
    session && session.content,
    session && session.stripped && session.stripped.content,
    session && session.event && session.event.message && session.event.message.content,
    session && session.message && session.message.content,
    session && session.quote && session.quote.content,
  ]
  return values.map((value) => String(value || '')).filter(Boolean)
}

function recentImageKeys(session) {
  const platform = String(session && session.platform || '')
  const channelId = String(session && session.channelId || session && session.guildId || '')
  const userId = String(session && session.userId || '')
  const keys = []
  const add = (...parts) => {
    const key = parts.map((part) => String(part || '')).join(':')
    if (!key.replace(/:/g, '')) return
    if (!keys.includes(key)) keys.push(key)
  }
  add(platform, channelId, userId)
  add(platform, channelId, '*')
  add(platform, '*', userId)
  add(platform, '*', '*')
  add('*', channelId, userId)
  add('*', channelId, '*')
  add('*', '*', userId)
  return keys
}

function rememberRecentImage(recentImages, session, url) {
  const record = {
    url,
    timestamp: Date.now(),
  }
  for (const key of recentImageKeys(session)) recentImages.set(key, record)
}

function getRecentImage(recentImages, session, config) {
  const ttl = Number(config.recentImageTtlMs || 10 * 60 * 1000)
  for (const key of recentImageKeys(session)) {
    const record = recentImages.get(key)
    if (!record) continue
    if (Date.now() - Number(record.timestamp || 0) > ttl) {
      recentImages.delete(key)
      continue
    }
    return String(record.url || '')
  }
  return ''
}

async function handleDownloadReply(ctx, config, session, pendingDownloads) {
  if (!session) return ''
  const command = parseDownloadReply(session)
  if (!command) return ''
  if (!isReplyToDownloadableResult(session)) return '请回复可下载结果消息，并发送“下载 序号”。'

  const pending = getPendingDownload(pendingDownloads, session, config)
  if (!pending) return '这条下载结果已过期。请重新查询后再下载。'

  const item = pending.items.find((entry) => entry.key === command.key)
  if (!item) {
    const available = pending.items.map((entry) => entry.key).join('、') || '无'
    return `没有可下载的序号：${command.key}\n当前可下载序号：${available}`
  }

  if (!config.allowGroupFileSend) {
    return [
      `已确认下载项：${item.kind} ${item.query}${item.candidateLabel ? ` (${item.candidateLabel})` : ''}`,
      '群文件发送当前未开启。请先验证 QQ 官方适配器文件发送能力，再启用 allowGroupFileSend。',
    ].join('\n')
  }

  if (config.sendFileMode === 'url-only') {
    return '下载链接输出已禁用。请启用群文件发送，或改用 OnionProtocol 客户端补齐。'
  }

  const downloadCost = Number(config.downloadCost || 0)
  if (config.enableMonetary && downloadCost && (!ctx || !ctx.monetary || typeof ctx.monetary.gain !== 'function')) {
    return '洋葱币系统缺少退款接口，无法保证失败退款。请检查 monetary 插件。'
  }

  await sendDownloadStatus(session, `开始下载：${getDownloadItemName(item)}\n文件较大时可能需要一点时间。`)
  const download = await downloadCloudEntry(config, item)
  if (!download.ok) return `下载失败：${download.message}`

  const payment = await prepareDownloadPayment(ctx, config, session)
  if (!payment.ok) {
    await cleanupFile(download.path)
    return payment.message
  }

  try {
    await sendDownloadStatus(session, `下载完成：${download.filename}${download.size ? `（${formatFileSize(download.size)}）` : ''}\n正在上传群文件，请稍候。\nQQ 群文件可能需要较长时间才显示。`)
    const sent = await sendDownloadedFileWithFallbacks(session, download.path, download.filename, config, download.sha256)
    download.sendPaths = sent.extraPaths
    download.sentFilename = sent.filename
    download.sendRetried = sent.retried
  } catch (error) {
    const refunded = await refundDownloadPayment(ctx, config, session, payment)
    await cleanupFile(download.path)
    await cleanupFile(download.sendPath)
    await cleanupFiles(download.sendPaths)
    return [
      formatFileSendFailureMessage(error),
      formatRefundLine(payment, refunded),
    ].filter(Boolean).join('\n')
  }

  scheduleCleanupFile(download.path, config.sentFileKeepMs)
  scheduleCleanupFile(download.sendPath, config.sentFileKeepMs)
  scheduleCleanupFiles(download.sendPaths, config.sentFileKeepMs)
  return [
    formatDownloadPaymentLine(payment),
    formatSubmittedFilenameLine(download.filename, config, download.sentFilename, download.sendRetried),
    'QQ 群文件可能需要 10 分钟以上才显示，请稍后在群文件或聊天中查看。',
  ].filter(Boolean).join('\n')
}

async function handleFileTest(config, session, sizeArg) {
  if (!config.allowGroupFileSend) {
    return '文件发送当前未开启。请先在插件配置中启用 allowGroupFileSend。'
  }
  if (config.sendFileMode === 'url-only') {
    return '下载链接输出已禁用，无法测试文件上传。请改用 koishi-file。'
  }
  let filePath = ''
  try {
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'onion-koishi-filetest-'))
    const spec = parseFileTestSpec(sizeArg)
    const sizeMb = spec.sizeMb
    const basename = spec.spacedName ? 'onion filetest' : 'onion-filetest'
    const filename = sizeMb ? `${basename}-${sizeMb}mb.${spec.extension}` : `${basename}.${spec.extension}`
    filePath = path.join(dir, filename)
    if (spec.realZip) {
      await fs.writeFile(filePath, createStoredZipBuffer('payload.bin', sizeMb ? sizeMb * 1024 * 1024 : 1024))
    } else if (sizeMb) {
      await fs.writeFile(filePath, Buffer.alloc(sizeMb * 1024 * 1024, 0x41))
    } else {
      await fs.writeFile(filePath, [
        'OnionProtocol 文件发送测试',
        `time=${new Date().toISOString()}`,
      ].join('\n'), 'utf8')
    }
    await sendDownloadedFile(session, filePath, filename)
    scheduleCleanupFile(filePath, config.sentFileKeepMs)
    return sizeMb
      ? `测试文件已提交发送：${filename}（${sizeMb} MB）`
      : '测试文件已提交发送。'
  } catch (error) {
    await cleanupFile(filePath)
    return `测试${formatFileSendFailureMessage(error)}`
  }
}

function parseDownloadReply(session) {
  const text = stripKoishiElements(String(session.content || '')).trim()
  const match = text.match(/^(?:下载|发送|发|下|download|send)\s*#?(\d+(?:[-._]\d+)?)\s*$/i)
  if (!match) return null
  return { key: match[1].replace(/[._]/g, '-') }
}

function stripKoishiElements(text) {
  return String(text || '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function isReplyToDownloadableResult(session) {
  const quoteContents = [
    session && session.quote && session.quote.content,
    session && session.quote && session.quote.elements && session.quote.elements.map((element) => element && element.attrs && element.attrs.content).join('\n'),
  ].map((value) => stripKoishiElements(value)).filter(Boolean)
  if (!quoteContents.length) return false
  return quoteContents.some((text) => /识别到\s*GUID|识别到\s*Shader|云端已收录|云端存在多个候选|可下载序号|回复本消息/.test(text))
}

function pendingDownloadKey(session) {
  return [
    String(session && session.platform || ''),
    String(session && (session.channelId || session.guildId) || ''),
  ].join(':')
}

function rememberPendingDownloads(pendingDownloads, session, config, extracted, result, reply) {
  if (!pendingDownloads || !session) return
  const items = collectDownloadableOcrItems(collectOcrItems(extracted, result))
  rememberDownloadItems(pendingDownloads, session, config, items, reply)
}

function rememberLookupDownloads(pendingDownloads, session, config, kind, query, result, reply) {
  const items = collectDownloadableLookupItems(kind, query, result)
  rememberDownloadItems(pendingDownloads, session, config, items, reply)
}

function rememberDownloadItems(pendingDownloads, session, config, items, reply) {
  if (!pendingDownloads || !session) return
  if (!items.length) return
  const key = pendingDownloadKey(session)
  if (!key.replace(/:/g, '')) return
  pendingDownloads.set(key, {
    createdAt: Date.now(),
    expiresAt: Date.now() + Number(config.pendingDownloadTtlMs || 10 * 60 * 1000),
    reply,
    items,
  })
}

function getPendingDownload(pendingDownloads, session, config) {
  if (!pendingDownloads || !session) return null
  const key = pendingDownloadKey(session)
  const pending = pendingDownloads.get(key)
  if (!pending) return null
  const expiresAt = Number(pending.expiresAt || 0)
  const ttl = Number(config.pendingDownloadTtlMs || 10 * 60 * 1000)
  if (expiresAt && Date.now() > expiresAt || Date.now() - Number(pending.createdAt || 0) > ttl) {
    pendingDownloads.delete(key)
    return null
  }
  return pending
}

async function chargeQuery(ctx, config, session) {
  return economy.chargeQuery(ctx, config, session)
}

async function chargeDownload(ctx, config, session) {
  return economy.chargeDownload(ctx, config, session)
}

async function refundDownload(ctx, config, session, amount) {
  return economy.refundDownload(ctx, config, session, amount)
}

async function prepareDownloadPayment(ctx, config, session) {
  return economy.prepareDownloadPayment(ctx, config, session)
}

async function refundDownloadPayment(ctx, config, session, payment) {
  return economy.refundDownloadPayment(ctx, config, session, payment)
}

function formatDownloadPaymentLine(payment) {
  return economy.formatDownloadPaymentLine(payment)
}

async function handleBalance(ctx, config, session) {
  return economy.handleBalance(ctx, config, session)
}

async function chargeMonetary(ctx, config, session, amount, actionName) {
  return economy.chargeMonetary(ctx, config, session, amount, actionName)
}

async function downloadCloudEntry(config, item) {
  const entry = item && item.result || {}
  try {
    const url = await requestCloudDownloadUrl(config, entry)
    const response = await fetch(url, {
      headers: cloudDownloadHeaders(config, url),
    })
    if (!response.ok) {
      const body = await readResponseText(response)
      return { ok: false, message: `HTTP ${response.status}${body ? `：${body.slice(0, 160)}` : ''}` }
    }
    const arrayBuffer = await response.arrayBuffer()
    const buffer = Buffer.from(arrayBuffer)
    const expectedSha256 = normalizeSha256(entry.sha256)
    const actualSha256 = createHash('sha256').update(buffer).digest('hex')
    if (expectedSha256 && expectedSha256 !== actualSha256) {
      return { ok: false, message: 'SHA256 校验失败。' }
    }
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'onion-koishi-mod-'))
    const filename = safeDownloadFilename(entry.name || item.query, item.query)
    const target = path.join(dir, filename)
    await fs.writeFile(target, buffer)
    return { ok: true, path: target, filename, sha256: actualSha256, size: buffer.length }
  } catch (error) {
    return { ok: false, message: formatCloudErrorMessage(error, 'OnionProtocol 云端下载失败') }
  }
}

async function readResponseText(response) {
  try {
    return await response.text()
  } catch (_) {
    return ''
  }
}

async function requestCloudDownloadUrl(config, entry) {
  const direct = normalizeArg(entry.download_url || entry.url)
  if (direct) return direct
  let ticket = normalizeArg(entry.ticket || entry.download_ticket)
  if (!ticket && normalizeSha256(entry.sha256)) {
    await requestCloudCandidateTicket(config, entry)
    const updatedDirect = normalizeArg(entry.download_url || entry.url)
    if (updatedDirect) return updatedDirect
    ticket = normalizeArg(entry.ticket || entry.download_ticket)
  }
  if (!ticket) throw new Error('云端条目没有下载票据。')
  const data = await postJson(config, '/download', {
    ticket,
    guid: entry.guid || entry.expected_guid || entry.primary_guid || '',
    sha256: entry.sha256 || '',
    kind: entry.kind || (entry.shader_name ? 'shader' : 'guid'),
    shader_name: entry.shader_name || entry.shader || entry.expected_shader || '',
  })
  if (!data || data.ok === false) {
    throw new Error(data && data.message || '云端下载 URL 请求失败。')
  }
  const url = normalizeArg(data.download_url || data.url)
  if (!url) throw new Error('云端没有返回下载 URL。')
  return url
}

async function requestCloudCandidateTicket(config, entry) {
  const sha256 = normalizeSha256(entry.sha256)
  if (!sha256) throw new Error('云端候选缺少 SHA256，无法换取下载票据。')
  const kind = normalizeArg(entry.kind || (entry.shader_name || entry.shader || entry.expected_shader ? 'shader' : 'guid')).toLowerCase()
  const payload = {
    kind,
    sha256,
  }
  if (kind === 'shader') {
    payload.shader_name = entry.shader_name || entry.shader || entry.expected_shader || ''
  } else {
    payload.guid = entry.guid || entry.expected_guid || entry.primary_guid || ''
  }
  const data = await postJson(config, '/resolve/candidate', payload)
  if (!data || data.ok === false) {
    throw new Error(data && data.message || '云端候选票据请求失败。')
  }
  entry.ticket = data.ticket || data.download_ticket || entry.ticket || ''
  entry.download_url = data.download_url || data.url || entry.download_url || ''
  entry.guid = data.guid || data.expected_guid || entry.guid
  entry.shader_name = data.shader_name || data.shader || data.expected_shader || entry.shader_name
  entry.primary_guid = data.primary_guid || entry.primary_guid
  entry.name = data.name || entry.name
  entry.sha256 = data.sha256 || entry.sha256
  entry.kind = data.kind || entry.kind
  return entry
}

function cloudDownloadHeaders(config, url) {
  const headers = {
    ...baseCloudHeaders(),
  }
  const memberKey = normalizeArg(config.memberKey)
  if (!memberKey) return headers
  try {
    const downloadHost = new URL(url).host.toLowerCase()
    const endpointHost = new URL(config.cloudBaseUrl).host.toLowerCase()
    if (downloadHost && endpointHost && downloadHost === endpointHost) {
      headers.authorization = `Bearer ${memberKey}`
      headers['x-onion-member-key'] = memberKey
      headers['x-api-key'] = memberKey
      headers['x-onion-device'] = resolveDeviceHash(config)
    }
  } catch (_) {}
  return headers
}

async function sendDownloadedFile(session, filePath, filename) {
  if (!session || typeof session.send !== 'function') {
    throw new Error('当前会话不支持发送消息。')
  }
  const stat = await fs.stat(filePath)
  if (!stat.isFile() || stat.size <= 0) {
    throw new Error('待发送文件不存在或为空。')
  }
  const url = pathToFileUrl(filePath)
  const result = await session.send(h.file(url, { filename }))
  return result
}

async function sendDownloadedFileWithFallbacks(session, filePath, originalFilename, config, sha256) {
  const firstFilename = resolveSendFilename(originalFilename, config)
  const fallbackFilename = resolveFallbackSendFilename(originalFilename, sha256)
  const filenames = [firstFilename]
  if (fallbackFilename && fallbackFilename !== firstFilename) filenames.push(fallbackFilename)
  const extraPaths = []
  let lastError = null

  for (let index = 0; index < filenames.length; index += 1) {
    const filename = filenames[index]
    const prepared = await prepareFileForSend(filePath, originalFilename, filename)
    if (prepared.path !== filePath && !extraPaths.includes(prepared.path)) extraPaths.push(prepared.path)
    try {
      const result = await sendDownloadedFile(session, prepared.path, filename)
      if (index < filenames.length - 1 && isEmptySendResult(result)) {
        await sendDownloadStatus(session, '上传未返回消息编号，正在换用兼容文件名重试。')
        continue
      }
      return { filename, extraPaths, retried: index > 0 }
    } catch (error) {
      lastError = error
      if (!isRetryableFileSendError(error) || index >= filenames.length - 1) throw error
      await sendDownloadStatus(session, '上传失败，正在换用兼容文件名重试。')
    }
  }

  throw lastError || new Error('文件发送失败。')
}

function isEmptySendResult(result) {
  if (result == null) return true
  if (Array.isArray(result)) return result.length <= 0
  return false
}

async function sendDownloadStatus(session, message) {
  if (!session || typeof session.send !== 'function' || !message) return
  try {
    await session.send(message)
  } catch (_) {}
}

function getDownloadItemName(item) {
  const entry = item && item.result || {}
  return safeDownloadFilename(entry.name || item && item.query || 'cloud-mod', item && item.query || 'cloud-mod')
}

function formatFileSize(size) {
  const value = Number(size || 0)
  if (!Number.isFinite(value) || value <= 0) return '0 B'
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1).replace(/\.0$/, '')} KB`
  return `${(value / 1024 / 1024).toFixed(2).replace(/\.00$/, '')} MB`
}

function parseFileTestSpec(value) {
  const text = String(value || '').trim()
  if (!text) return { sizeMb: 0, extension: 'txt', spacedName: false, realZip: false }
  const tokens = text.split(/\s+/).filter(Boolean)
  let sizeMb = 0
  let extension = ''
  let spacedName = false
  let realZip = false
  for (const token of tokens) {
    const sizeMatch = token.match(/^(\d{1,2})(?:m|mb)?$/i)
    if (sizeMatch) {
      const size = Number(sizeMatch[1])
      if (Number.isSafeInteger(size) && size > 0) sizeMb = Math.min(size, 20)
      continue
    }
    if (/^(space|spaces|空格)$/i.test(token)) {
      spacedName = true
      continue
    }
    if (/^(realzip|zipcontent|zipfile|真实zip)$/i.test(token)) {
      realZip = true
      if (!extension) extension = 'zip'
      continue
    }
    const ext = normalizeFileTestExtension(token)
    if (ext) extension = ext
  }
  if (!extension) extension = sizeMb ? 'bin' : 'txt'
  return { sizeMb, extension, spacedName, realZip }
}

function normalizeFileTestExtension(value) {
  const text = String(value || '').trim().replace(/^\./, '').toLowerCase()
  if (!text) return ''
  if (/^(txt|bin|zip|zipmod|dat)$/i.test(text)) return text
  return ''
}

function resolveSendFilename(filename, config) {
  const original = safeDisplayFilename(filename || 'cloud-mod.zipmod')
  const mode = String(config && config.sendFilenameMode || 'zip-for-zipmod')
  if (/\.zipmod$/i.test(original)) {
    if (mode === 'zip-for-zipmod') return original.replace(/\.zipmod$/i, '.zip')
    if (mode === 'bin-for-zipmod') return original.replace(/\.zipmod$/i, '.bin')
  }
  return original
}

function resolveFallbackSendFilename(filename, sha256) {
  const hash = normalizeSha256(sha256).slice(0, 12) || createHash('sha256').update(String(filename || Date.now())).digest('hex').slice(0, 12)
  return `onion_mod_${hash}.bin`
}

function isRetryableFileSendError(error) {
  const message = error && error.message || String(error || '')
  return /Internal Server Error|uploadPrepareGuild|chunkedUpload|sendFile/i.test(message)
}

function formatSubmittedFilenameLine(filename, config, actualFilename, retried) {
  const sendFilename = actualFilename || resolveSendFilename(filename, config)
  const lines = []
  lines.push(`已提交发送：${filename}`)
  if (sendFilename !== filename) {
    lines.push(`发送文件名：${sendFilename}`)
  }
  if (retried) lines.push('已自动换用兼容文件名重试。')
  return lines.join('\n')
}

async function prepareFileForSend(filePath, originalFilename, sendFilename) {
  if (!sendFilename || sendFilename === originalFilename) return { path: filePath }
  const target = path.join(path.dirname(filePath), safeDisplayFilename(sendFilename))
  if (path.resolve(target) === path.resolve(filePath)) return { path: filePath }
  try {
    await fs.link(filePath, target)
  } catch (_) {
    await fs.copyFile(filePath, target)
  }
  return { path: target }
}

function safeDisplayFilename(filename) {
  const text = String(filename || '').trim()
  return path.basename(text)
    .replace(/[\\/:*?"<>|\r\n]+/g, '_')
    .replace(/\s+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_+|_+$/g, '') || 'cloud-mod.zipmod'
}

function createStoredZipBuffer(innerName, payloadSize) {
  const nameBuffer = Buffer.from(String(innerName || 'payload.bin'))
  const payload = Buffer.alloc(Math.max(0, Number(payloadSize) || 0), 0x41)
  const crc = crc32(payload)
  const localHeader = Buffer.alloc(30)
  localHeader.writeUInt32LE(0x04034b50, 0)
  localHeader.writeUInt16LE(20, 4)
  localHeader.writeUInt16LE(0, 6)
  localHeader.writeUInt16LE(0, 8)
  localHeader.writeUInt16LE(0, 10)
  localHeader.writeUInt16LE(0, 12)
  localHeader.writeUInt32LE(crc, 14)
  localHeader.writeUInt32LE(payload.length, 18)
  localHeader.writeUInt32LE(payload.length, 22)
  localHeader.writeUInt16LE(nameBuffer.length, 26)
  localHeader.writeUInt16LE(0, 28)

  const centralHeader = Buffer.alloc(46)
  centralHeader.writeUInt32LE(0x02014b50, 0)
  centralHeader.writeUInt16LE(20, 4)
  centralHeader.writeUInt16LE(20, 6)
  centralHeader.writeUInt16LE(0, 8)
  centralHeader.writeUInt16LE(0, 10)
  centralHeader.writeUInt16LE(0, 12)
  centralHeader.writeUInt16LE(0, 14)
  centralHeader.writeUInt32LE(crc, 16)
  centralHeader.writeUInt32LE(payload.length, 20)
  centralHeader.writeUInt32LE(payload.length, 24)
  centralHeader.writeUInt16LE(nameBuffer.length, 28)
  centralHeader.writeUInt16LE(0, 30)
  centralHeader.writeUInt16LE(0, 32)
  centralHeader.writeUInt16LE(0, 34)
  centralHeader.writeUInt16LE(0, 36)
  centralHeader.writeUInt32LE(0, 38)
  centralHeader.writeUInt32LE(0, 42)

  const centralSize = centralHeader.length + nameBuffer.length
  const centralOffset = localHeader.length + nameBuffer.length + payload.length
  const endHeader = Buffer.alloc(22)
  endHeader.writeUInt32LE(0x06054b50, 0)
  endHeader.writeUInt16LE(0, 4)
  endHeader.writeUInt16LE(0, 6)
  endHeader.writeUInt16LE(1, 8)
  endHeader.writeUInt16LE(1, 10)
  endHeader.writeUInt32LE(centralSize, 12)
  endHeader.writeUInt32LE(centralOffset, 16)
  endHeader.writeUInt16LE(0, 20)

  return Buffer.concat([localHeader, nameBuffer, payload, centralHeader, nameBuffer, endHeader])
}

function crc32(buffer) {
  let crc = 0xffffffff
  for (const byte of buffer) {
    crc ^= byte
    for (let bit = 0; bit < 8; bit += 1) {
      crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0)
    }
  }
  return (crc ^ 0xffffffff) >>> 0
}

function formatFileSendFailureMessage(error) {
  const message = error && error.message || String(error || '未知错误')
  if (/storage full|file storage full|group file storage full|群文件.*满|文件.*满/i.test(message)) {
    return '文件发送失败：群文件已满，请清理群文件。'
  }
  if (/Internal Server Error/i.test(message)) {
    return '文件发送失败：QQ 官方适配器上传文件失败（Internal Server Error）。可能是 QQ 官方文件接口临时异常、文件大小限制、文件审核或群文件权限限制。'
  }
  return `文件发送失败：${message}`
}

function formatRefundLine(payment, refunded) {
  if (!payment || !payment.ok || (!payment.cost && !payment.couponUsed)) return ''
  if (refunded) {
    return payment.couponUsed ? '下载免消费券已恢复。' : '已退回本次下载消费。'
  }
  return '退款失败，请联系管理员核对洋葱币余额。'
}

function pathToFileUrl(filePath) {
  const normalized = path.resolve(filePath).replace(/\\/g, '/')
  return `file:///${normalized.replace(/^\/+/, '')}`
}

async function cleanupFile(filePath) {
  if (!filePath) return
  try {
    await fs.rm(path.dirname(filePath), { recursive: true, force: true })
  } catch (_) {}
}

async function cleanupFiles(filePaths) {
  for (const filePath of filePaths || []) {
    await cleanupFile(filePath)
  }
}

function scheduleCleanupFile(filePath, keepMs) {
  if (!filePath) return
  const delay = Math.max(1000, Number(keepMs) || 10 * 60 * 1000)
  const timer = setTimeout(() => {
    cleanupFile(filePath).catch(() => {})
  }, delay)
  if (typeof timer.unref === 'function') timer.unref()
}

function scheduleCleanupFiles(filePaths, keepMs) {
  for (const filePath of filePaths || []) {
    scheduleCleanupFile(filePath, keepMs)
  }
}

function normalizeSha256(value) {
  const text = String(value || '').trim().toLowerCase()
  return /^[a-f0-9]{64}$/.test(text) ? text : ''
}

function safeDownloadFilename(name, fallback) {
  let filename = path.basename(String(name || '').trim()) || String(fallback || 'cloud-mod')
  filename = filename.replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').replace(/[. ]+$/g, '')
  if (!/\.(zipmod|zip)$/i.test(filename)) filename += '.zipmod'
  return filename || 'cloud-mod.zipmod'
}

async function recognizeImageUrl(config, imageUrl) {
  try {
    const image = await downloadImage(config, imageUrl)
    const text = await withTimeout(
      recognizeImageBuffer(config, image.buffer, image.contentType),
      Number(config.ocrTimeoutMs || DEFAULT_OCR_TIMEOUT_MS),
      '图片 OCR 超时。',
    )
    return { ok: true, text: String(text || '').trim() }
  } catch (error) {
    return { ok: false, message: error && error.message || String(error) }
  }
}

async function downloadImage(config, imageUrl) {
  if (/^data:image\//i.test(imageUrl)) {
    const match = imageUrl.match(/^data:(image\/[A-Za-z0-9.+-]+);base64,(.+)$/i)
    if (!match) throw new Error('图片 data URL 格式不正确。')
    const buffer = Buffer.from(match[2], 'base64')
    const maxBytes = Number(config.ocrMaxImageBytes || 8 * 1024 * 1024)
    if (buffer.byteLength > maxBytes) throw new Error(`图片过大：${buffer.byteLength} bytes`)
    return { buffer, contentType: match[1].toLowerCase() }
  }

  let response
  try {
    response = await fetch(imageUrl)
  } catch (error) {
    throw new Error(`下载图片失败：${error && error.message || String(error)}`)
  }
  if (!response.ok) throw new Error(`下载图片失败：HTTP ${response.status}`)
  const contentType = String(response.headers.get('content-type') || '').toLowerCase()
  if (contentType && !contentType.startsWith('image/')) {
    throw new Error(`图片类型不正确：${contentType}`)
  }
  const maxBytes = Number(config.ocrMaxImageBytes || 8 * 1024 * 1024)
  const contentLength = Number(response.headers.get('content-length') || 0)
  if (contentLength > maxBytes) throw new Error(`图片过大：${contentLength} bytes`)
  const arrayBuffer = await response.arrayBuffer()
  if (arrayBuffer.byteLength > maxBytes) throw new Error(`图片过大：${arrayBuffer.byteLength} bytes`)
  return { buffer: Buffer.from(arrayBuffer), contentType }
}

async function recognizeImageBuffer(config, buffer, contentType = 'image/png') {
  const engine = normalizeArg(config.ocrEngine) || 'rapidocr'
  const serviceUrl = normalizeArg(config.ocrServiceUrl)
  if (engine === 'rapidocr' || engine === 'auto') {
    if (serviceUrl) {
      try {
        return await recognizeImageByExternalService(config, buffer, contentType)
      } catch (error) {
        if (engine !== 'auto') throw error
      }
    } else if (engine !== 'auto') {
      throw new Error('未配置 ocrServiceUrl。')
    }
  }
  return recognizeImageByTesseract(config, buffer)
}

async function recognizeImageByExternalService(config, buffer, contentType) {
  const serviceUrl = normalizeArg(config.ocrServiceUrl) || DEFAULT_RAPID_OCR_URL
  const field = normalizeArg(config.ocrUploadField) || 'image_file'
  const form = new FormData()
  const extension = imageExtensionFromContentType(contentType)
  form.append(field, new Blob([buffer], { type: contentType || 'image/png' }), `image.${extension}`)
  let response
  try {
    response = await fetch(serviceUrl, {
      method: 'POST',
      body: form,
    })
  } catch (error) {
    throw new Error(`访问外部 OCR 服务失败：${serviceUrl}；${error && error.message || String(error)}`)
  }
  const bodyText = await response.text()
  if (!response.ok) {
    throw new Error(`外部 OCR 服务失败：HTTP ${response.status} ${bodyText.slice(0, 120)}`)
  }
  let data
  try {
    data = JSON.parse(bodyText)
  } catch (_) {
    return cleanupOcrServiceText(bodyText)
  }
  return parseExternalOcrText(data)
}

function imageExtensionFromContentType(contentType) {
  const text = String(contentType || '').toLowerCase()
  if (text.includes('jpeg') || text.includes('jpg')) return 'jpg'
  if (text.includes('webp')) return 'webp'
  if (text.includes('bmp')) return 'bmp'
  if (text.includes('gif')) return 'gif'
  return 'png'
}

function parseExternalOcrText(data) {
  const texts = []
  const add = (value) => {
    const text = cleanupOcrServiceText(value)
    if (text && !texts.includes(text)) texts.push(text)
  }
  if (typeof data === 'string') add(data)
  if (data && typeof data === 'object') {
    add(data.text)
    add(data.result)
    add(data.ocr_text)
    add(data.data && data.data.text)
    const collections = [
      data.items,
      data.results,
      data.result,
      data.data,
      data.data && data.data.items,
      data.data && data.data.results,
    ]
    for (const collection of collections) collectExternalOcrTexts(collection, add)
  }
  return texts.join('\n')
}

function collectExternalOcrTexts(value, add) {
  if (!value) return
  if (typeof value === 'string') {
    add(value)
    return
  }
  if (Array.isArray(value)) {
    for (const item of value) collectExternalOcrTexts(item, add)
    return
  }
  if (typeof value === 'object') {
    add(value.text)
    add(value.words)
    add(value.value)
    add(value.label)
    if (Array.isArray(value)) return
    for (const key of ['items', 'results', 'lines', 'data']) collectExternalOcrTexts(value[key], add)
  }
}

function cleanupOcrServiceText(value) {
  return String(value || '').trim()
}

async function recognizeImageByTesseract(config, buffer) {
  const { createWorker } = require('tesseract.js')
  const language = normalizeArg(config.ocrLanguage) || DEFAULT_OCR_LANGUAGE
  const worker = await createWorker(language, undefined, buildOcrWorkerOptions(config))
  try {
    const variants = await buildOcrImageVariants(config, buffer)
    const texts = []
    for (const variant of variants) {
      const recognizeOptions = buildRecognizeOptions(variant)
      const result = await worker.recognize(variant.buffer, recognizeOptions)
      const text = result && result.data && result.data.text || ''
      if (text.trim()) texts.push(text)
    }
    return mergeOcrTexts(texts)
  } finally {
    await worker.terminate()
  }
}

function buildRecognizeOptions(variant) {
  const name = String(variant && variant.name || '')
  const options = { preserve_interword_spaces: '1' }
  const pageSegMode = pickOcrPageSegMode(name)
  if (pageSegMode) options.tessedit_pageseg_mode = pageSegMode
  return options
}

function pickOcrPageSegMode(name) {
  if (name === 'original') return ''
  if (name.startsWith('line-') || name.startsWith('right-') || name.includes('white-text-right')) return '7'
  return '6'
}

function buildOcrWorkerOptions(config) {
  const options = {}
  const langPath = resolveConfiguredPath(config.ocrLangPath)
  const cachePath = resolveConfiguredPath(config.ocrCachePath)
  if (langPath) options.langPath = langPath
  if (cachePath) options.cachePath = cachePath
  if (typeof config.ocrGzip === 'boolean') options.gzip = config.ocrGzip
  return options
}

function resolveConfiguredPath(value) {
  const text = normalizeArg(value)
  if (!text) return ''
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(text) || text.startsWith('file://')) return text
  return path.resolve(process.cwd(), text).replace(/\\/g, '/')
}

async function buildOcrImageVariants(config, buffer) {
  const variants = [{ name: 'original', buffer }]
  if (config.ocrPreprocess === false) return variants

  let sharp
  try {
    sharp = require('sharp')
  } catch (_) {
    return variants
  }

  try {
    const image = sharp(buffer, { failOn: 'none' }).rotate()
    const metadata = await image.metadata()
    const width = Number(metadata.width || 0)
    const height = Number(metadata.height || 0)
    const scale = height && height < 180 ? Math.ceil(180 / height) : 2
    const targetWidth = width ? Math.min(Math.max(width * scale, 900), 3600) : undefined
    const base = sharp(buffer, { failOn: 'none' })
      .rotate()
      .resize(targetWidth ? { width: targetWidth } : undefined)
      .grayscale()
      .normalize()
      .sharpen()

    variants.push({ name: 'gray', buffer: await base.clone().png().toBuffer() })
    variants.push({ name: 'threshold', buffer: await base.clone().threshold(150).png().toBuffer() })
    variants.push({ name: 'invert-threshold', buffer: await base.clone().negate().threshold(125).png().toBuffer() })
    for (const masked of await buildWhiteTextMaskVariants(sharp, buffer, width, height, Math.max(scale, 3))) {
      variants.push(masked)
    }
    if (width > height * 4) {
      const top = Math.max(0, Math.floor(height * 0.08))
      const cropHeight = Math.min(height - top, Math.max(1, Math.floor(height * 0.58)))
      const lineCrop = await sharp(buffer, { failOn: 'none' })
        .rotate()
        .extract({ left: 0, top, width, height: cropHeight })
        .png()
        .toBuffer()
      const lineWidth = Math.min(width * Math.max(scale, 3), 4200)
      const lineBase = sharp(lineCrop, { failOn: 'none' })
        .resize({ width: lineWidth })
        .grayscale()
        .normalize()
        .sharpen()
      variants.push({ name: 'line-gray', buffer: await lineBase.clone().png().toBuffer() })
      variants.push({ name: 'line-threshold', buffer: await lineBase.clone().threshold(150).png().toBuffer() })
      for (const masked of await buildWhiteTextMaskVariants(sharp, lineCrop, width, cropHeight, Math.max(scale, 4))) {
        variants.push({
          name: `line-${masked.name}`,
          buffer: masked.buffer,
        })
      }
    }
    if (width > height * 6) {
      for (const ratio of [0.45, 0.35]) {
        const left = Math.max(0, Math.floor(width * (1 - ratio)))
        const cropWidth = width - left
        const crop = sharp(buffer, { failOn: 'none' })
          .rotate()
          .extract({ left, top: 0, width: cropWidth, height })
          .resize({ width: Math.min(cropWidth * Math.max(scale, 4), 2400) })
          .grayscale()
          .normalize()
          .sharpen()
        variants.push({ name: `right-${ratio}`, buffer: await crop.clone().png().toBuffer() })
        variants.push({ name: `right-${ratio}-threshold`, buffer: await crop.clone().threshold(145).png().toBuffer() })
      }
    }
  } catch (_) {
    return variants
  }
  return variants
}

async function buildWhiteTextMaskVariants(sharp, buffer, width, height, scale) {
  const variants = []
  const build = async (inputBuffer, name, resizeScale) => {
    const source = sharp(inputBuffer, { failOn: 'none' }).ensureAlpha()
    const { data, info } = await source.raw().toBuffer({ resolveWithObject: true })
    const out = Buffer.alloc(info.width * info.height * 4)
    for (let i = 0, j = 0; i < data.length; i += 4, j += 4) {
      const red = data[i]
      const green = data[i + 1]
      const blue = data[i + 2]
      const alpha = data[i + 3]
      const max = Math.max(red, green, blue)
      const min = Math.min(red, green, blue)
      const saturation = max - min
      const brightness = (red + green + blue) / 3
      const isText = alpha > 0 && brightness > 150 && saturation < 115
      const value = isText ? 0 : 255
      out[j] = value
      out[j + 1] = value
      out[j + 2] = value
      out[j + 3] = 255
    }
    return {
      name,
      buffer: await sharp(out, { raw: info }).resize({ width: Math.min(info.width * resizeScale, 4200) }).png().toBuffer(),
    }
  }

  variants.push(await build(buffer, 'white-text-mask', scale))
  if (width > height * 6) {
    for (const ratio of [0.55, 0.45, 0.35]) {
      const left = Math.max(0, Math.floor(width * (1 - ratio)))
      const cropWidth = width - left
      const crop = await sharp(buffer, { failOn: 'none' })
        .rotate()
        .extract({ left, top: 0, width: cropWidth, height })
        .png()
        .toBuffer()
      variants.push(await build(crop, `white-text-right-${ratio}`, Math.max(scale, 4)))
    }
  }
  return variants
}

function mergeOcrTexts(texts) {
  const lines = []
  for (const text of texts) {
    for (const line of String(text || '').split(/\r?\n/)) {
      const normalized = line.trim()
      if (normalized && !lines.includes(normalized)) lines.push(normalized)
    }
  }
  return lines.join('\n')
}

function withTimeout(promise, timeoutMs, message) {
  let timer
  return Promise.race([
    promise.finally(() => clearTimeout(timer)),
    new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(message)), Math.max(1, timeoutMs))
    }),
  ])
}

async function handleGuid(ctx, config, argv, guid, pendingDownloads) {
  const normalized = normalizeArg(guid)
  if (!normalized) return '用法：op guid <guid>'

  if (!config.cloudBaseUrl) {
    return [
      `GUID: ${normalized}`,
      '云端查询暂未接入。',
      '下一步：OnionProtocol 查询 API 准备好后配置 cloudBaseUrl。',
    ].join('\n')
  }

  const session = argv.session
  const chargeReply = await chargeQuery(ctx, config, session)
  if (chargeReply) return chargeReply

  const result = await resolveGuid(config, normalized, {
    userId: session && session.userId,
    channelId: session && session.channelId,
    platform: session && session.platform,
  })
  const downloads = collectDownloadableLookupItems('GUID', normalized, result)
  const reply = appendDownloadHint(formatLookupReply('GUID', normalized, result), downloads)
  rememberLookupDownloads(pendingDownloads, session, config, 'GUID', normalized, result, reply)
  return reply
}

async function handleShader(ctx, config, argv, name) {
  const normalized = normalizeArg(name)
  if (!normalized) return '用法：op shader <shader名称>'

  if (!config.cloudBaseUrl) {
    return [
      `Shader: ${normalized}`,
      'Shader 云端查询暂未接入。',
      '下一步：OnionProtocol 查询 API 准备好后配置 cloudBaseUrl。',
    ].join('\n')
  }

  const session = argv.session
  const chargeReply = await chargeQuery(ctx, config, session)
  if (chargeReply) return chargeReply

  const result = await resolveShader(config, normalized, {
    userId: session && session.userId,
    channelId: session && session.channelId,
    platform: session && session.platform,
  })
  return formatLookupReply('Shader', normalized, result)
}

async function handleDiag(config, session, guid) {
  const normalized = normalizeArg(guid)
  if (!normalized) return '用法：op diag <guid>'
  const lower = buildLowercaseGuidFallback(normalized)
  const requirements = []
  addUniqueExact(requirements, normalized)
  if (lower) addUniqueExact(requirements, lower)
  const endpoint = describeCloudEndpoint(config)
  const deviceHash = resolveDeviceHash(config)
  const lines = [
    `OnionProtocol 诊断 v${PLUGIN_VERSION}`,
    `Endpoint：${endpoint}`,
    `Device：${deviceHash.slice(0, 8)}...`,
    `请求：${requirements.join('，')}`,
  ]
  if (!config.cloudBaseUrl) {
    lines.push('云端 API 未配置。')
    return lines.join('\n')
  }
  const data = await postJson(config, '/resolve', {
    api_version: 2,
    requirements: requirements.map((item) => ({ guid: item })),
    shaders: [],
    session: {
      userId: session && session.userId,
      channelId: session && session.channelId,
      platform: session && session.platform,
    },
  })
  if (!data || data.ok === false) {
    lines.push(`云端错误：${data && (data.message || data.error || data.status) || '未知错误'}`)
    return lines.join('\n')
  }
  const results = Array.isArray(data.results) ? data.results : Array.isArray(data.entries) ? data.entries : []
  lines.push(`返回数量：${results.length}`)
  for (const req of requirements) {
    const entry = pickResolveEntry({ results }, 'guid', req)
    const status = getResolveStatus(entry)
    const name = entry && entry.name ? ` | ${entry.name}` : ''
    const sha = normalizeSha256(entry && entry.sha256) ? ` | sha256 ${String(entry.sha256).slice(0, 8)}...` : ''
    lines.push(`${req} -> ${status}${name}${sha}`)
  }
  return lines.join('\n')
}

async function resolveBatch(config, guids, shaders, sessionInfo) {
  const lookupGuids = buildGuidLookupList(guids)
  const data = await postJson(config, '/resolve', {
    api_version: 2,
    requirements: lookupGuids.map((guid) => ({ guid })),
    shaders,
    session: sessionInfo,
  })
  if (!data || data.ok === false) return data
  const lowerGuids = guids.filter((guid) => {
    const lower = buildLowercaseGuidFallback(guid)
    if (!lower) return false
    const entry = pickResolveEntry(data, 'guid', guid)
    return getResolveStatus(entry) === 'not_found'
  }).map((guid) => buildLowercaseGuidFallback(guid))
  const uniqueLowerGuids = []
  for (const guid of lowerGuids) addUnique(uniqueLowerGuids, guid)
  if (uniqueLowerGuids.length) {
    const fallback = await postJson(config, '/resolve', {
      api_version: 2,
      requirements: uniqueLowerGuids.map((guid) => ({ guid })),
      shaders: [],
      session: sessionInfo,
    })
    mergeResolveResults(data, fallback)
  }
  return data
}

async function resolveGuid(config, guid, sessionInfo) {
  const lookupGuids = buildGuidLookupList([guid])
  const data = await postJson(config, '/resolve', {
    api_version: 2,
    requirements: lookupGuids.map((value) => ({ guid: value })),
    shaders: [],
    session: sessionInfo,
  })
  if (!data || data.ok === false) return data
  const result = pickResolveEntry(data, 'guid', guid)
  const lower = buildLowercaseGuidFallback(guid)
  if (getResolveStatus(result) !== 'not_found' || !lower) return result
  const fallback = await postJson(config, '/resolve', {
    api_version: 2,
    requirements: [{ guid: lower }],
    shaders: [],
    session: sessionInfo,
  })
  if (!fallback || fallback.ok === false) return result
  const fallbackResult = pickResolveEntry(fallback, 'guid', lower)
  return getResolveStatus(fallbackResult) === 'not_found' ? result : fallbackResult
}

async function resolveShader(config, shader, sessionInfo) {
  const data = await postJson(config, '/resolve', {
    api_version: 2,
    requirements: [],
    shaders: [shader],
    session: sessionInfo,
  })
  if (!data || data.ok === false) return data
  return pickResolveEntry(data, 'shader', shader)
}

function extractLookupTerms(text, config = {}) {
  const guids = []
  const shaders = []
  const addGuid = (value) => {
    const values = expandGuidInputValues(value)
    for (const item of values) {
      for (const candidate of expandLookupGuidCandidates(item, config)) addUniqueExact(guids, candidate)
    }
  }
  const addShader = (value) => addUnique(shaders, cleanupCandidate(value))
  const prepared = String(text || '').replace(
    /\s+((?:missing\s+shader|shader|missing\s+zipmod|missing\s+mod|zipmod|guid|mod|缺失(?:的)?(?:mod)?|缺少(?:的)?(?:mod)?|缺失项)\s*[:：=])/gi,
    '\n$1',
  ).replace(/(?<!^)\s*(?=\[\d{1,6}\]\s*\[[^\]\r\n]{1,80}\])/g, '\n')
  const lines = buildLookupLines(prepared)

  for (const rawLine of lines) {
    const line = cleanupCandidate(rawLine)
    if (!line) continue

    const uarCandidates = extractUarMissingCandidates(line)
    for (const candidate of uarCandidates) addGuid(candidate)

    const studioItemCandidates = extractConvertedStudioItemCandidates(line)
    for (const candidate of studioItemCandidates) addGuid(candidate)

    const shaderMatches = extractShaderCandidates(line)
    for (const shader of shaderMatches) addShader(shader)
    if (shaderMatches.length && !uarCandidates.length && !studioItemCandidates.length) continue

    const labeled = line.match(/(?:missing\s+zipmod|missing\s+mod|zipmod|guid|mod|缺失(?:的)?(?:mod)?|缺少(?:的)?(?:mod)?|缺失项)\s*[:：=]\s*(.+)$/i)
    if (labeled) {
      const value = cleanupCandidate(labeled[1])
      if (value && !value.includes('/')) addGuid(value)
      continue
    }

    if (uarCandidates.length || studioItemCandidates.length || looksLikeMissingNoiseLine(line)) continue

    const authorTail = extractAuthorTailCandidate(line)
    if (authorTail) {
      addGuid(authorTail)
      continue
    }

    const spacedPhraseCandidates = extractSpacedGuidPhraseCandidates(line)
    if (spacedPhraseCandidates.length) {
      for (const candidate of spacedPhraseCandidates) addGuid(candidate)
      continue
    }

    const compactMatches = line.match(/(?:\[[^\]\r\n]+\])?[A-Za-z0-9_\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af\u1100-\u11ff\u3130-\u318f][A-Za-z0-9_.\-\(\)（）\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af\u1100-\u11ff\u3130-\u318f·—丨 ]{1,120}/g) || []
    for (const match of compactMatches) {
      const value = cleanupCandidate(match)
      if (looksLikeGuidCandidate(value)) addGuid(value)
    }

    for (const candidate of extractBareOcrNameCandidates(line)) addGuid(candidate)
  }

  return { guids, shaders }
}

function extractShaderCandidates(line) {
  const candidates = []
  const add = (value) => {
    const text = cleanupShaderCandidate(value)
    if (text && text.includes('/') && !candidates.includes(text)) candidates.push(text)
  }
  const text = String(line || '')
  for (const match of text.matchAll(/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.+@-]+/g)) add(match[0])
  const labeled = text.match(/(?:could\s+not\s+load\s+shader|missing\s+shader|shader)\s*[:：=]?\s*(.+)$/i)
  if (labeled) {
    const tail = cleanupShaderCandidate(labeled[1])
    add(tail)
    const parts = tail.split(/\s+/).filter(Boolean)
    if (parts.length >= 2 && /^[A-Za-z0-9_.-]+$/.test(parts[0]) && /^[A-Za-z0-9_.+@-]+$/.test(parts[1])) {
      add(`${parts[0]}/${parts[1]}`)
    }
  }
  return candidates
}

function cleanupShaderCandidate(value) {
  return String(value || '')
    .trim()
    .replace(/^[\s"'`“”‘’《》【】\[\]()（）]+|[\s"'`“”‘’《》【】\[\]()（），,;；。]+$/g, '')
    .replace(/\s*\/\s*/g, '/')
    .replace(/\s+/g, ' ')
}

function buildLookupLines(text) {
  const lines = String(text || '').split(/\r?\n/).map((line) => cleanupCandidate(line)).filter(Boolean)
  const output = [...lines]
  for (let index = 0; index < lines.length - 1; index += 1) {
    const head = cleanupCandidate(lines[index]).replace(/^\[/, '').replace(/\]$/, '')
    if (!/^[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)+$/.test(head)) continue
    const tails = []
    for (let offset = 1; offset <= 3 && index + offset < lines.length; offset += 1) {
      const tail = cleanupCandidate(lines[index + offset]).replace(/^\[/, '').replace(/\]$/, '')
      if (!/^[A-Za-z][A-Za-z0-9]{2,40}$/.test(tail)) break
      tails.push(tail)
      const candidate = `${head} ${tails.join(' ')}`
      if (looksLikeSpacedGuidCandidate(candidate) && !output.includes(candidate)) output.push(candidate)
    }
  }
  return output
}

function extractAuthorTailCandidate(line) {
  const match = String(line || '').match(/^\s*-?\s*([^:：]{1,40})\s*[:：]\s*(.+)$/)
  if (!match) return ''
  const author = cleanupCandidate(match[1])
  const tail = cleanupCandidate(match[2])
  if (!author || !tail) return ''
  if (/^(missing\s+zipmod|missing\s+mod|zipmod|guid|mod|shader|缺失(?:的)?(?:mod)?|缺少(?:的)?(?:mod)?|缺失项)$/i.test(author)) return ''
  if (tail.includes('/')) return ''
  if (hasGuidText(tail)) return tail
  return ''
}

function hasGuidText(value) {
  return /[A-Za-z0-9\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]/.test(String(value || ''))
}

function expandLookupGuidCandidates(value, config) {
  const candidates = []
  const add = (candidate) => {
    const text = cleanupCandidate(candidate)
    if (text && (!hasGuidWhitespace(text) || looksLikeGuidCandidate(text)) && !candidates.includes(text)) {
      candidates.push(text)
    }
  }

  const cleaned = cleanupCandidate(value)
  if (hasGuidWhitespace(cleaned) && looksLikeSpacedGuidCandidate(cleaned)) {
    add(cleaned)
    const lower = buildLowercaseGuidFallback(cleaned)
    if (lower) add(lower)
    return candidates
  }

  for (const candidate of buildKnownOcrRepairs(cleaned)) add(candidate)
  add(cleaned)
  for (const candidate of expandOcrGuidCandidates(cleaned)) add(candidate)
  for (const candidate of [...candidates]) {
    const lower = buildLowercaseGuidFallback(candidate)
    if (lower) add(lower)
  }

  return candidates
}

function expandGuidInputValues(value) {
  const text = unwrapStandaloneGuidBracket(cleanupCandidate(value))
  if (!text) return []
  if (!hasGuidWhitespace(text)) return [text]
  if (looksLikeSpacedGuidCandidate(text)) return [text]
  const values = []
  if (looksLikeGuidCandidate(text)) values.push(text)
  for (const token of extractNoSpaceGuidTokens(text)) {
    if (!values.includes(token)) values.push(token)
  }
  return values
}

function unwrapStandaloneGuidBracket(value) {
  const text = cleanupCandidate(value)
  const match = text.match(/^\[([^\]\r\n]{2,120})\]$/)
  if (!match) return text
  const inner = cleanupCandidate(match[1])
  return inner || text
}

function extractUarMissingCandidates(line) {
  const text = String(line || '')
  if (!/(missing\s*(?:zipmod|mod)|zipmod|items\s+are\s+missing|newbie|newble)/i.test(text)) return []

  const tailMatches = [
    text.match(/(?:newbie|newbiee|newble|newbie\s*)[\s\]\)\}:：|!Il1-]+(.+)$/i),
    text.match(/[-–—]\s*([^:：|]+)\s*[:：|!Il1\s-]+(.+)$/),
    text.match(/missing\s*(?:zipmod|mod)[^:：]*[:：|!Il1\s-]+(.+)$/i),
  ].filter(Boolean)

  const candidates = []
  for (const match of tailMatches) {
    const author = match[2] ? match[1] : ''
    const tail = match[2] || match[1]
    for (const value of buildAuthorSeparatedGuidCandidates(author, tail)) {
      if ((looksLikeGuidCandidate(value) || looksLikeBareNameCandidate(value)) && !candidates.includes(value)) {
        candidates.push(value)
      }
    }
    for (const value of expandOcrGuidCandidates(tail)) {
      if ((looksLikeGuidCandidate(value) || looksLikeBareNameCandidate(value)) && !candidates.includes(value)) {
        candidates.push(value)
      }
    }
  }
  return candidates
}

function buildAuthorSeparatedGuidCandidates(author, tail) {
  const candidates = []
  const cleanedTail = cleanupOcrGuidCandidate(tail)
  if (!author || !cleanedTail || cleanedTail.includes('.')) return candidates

  const authorText = cleanupCandidate(author)
  const match = authorText.match(/([A-Za-z0-9]+(?:\s+[A-Za-z0-9]+){0,3})$/)
  if (!match) return candidates

  const prefix = match[1].replace(/\s+/g, '')
  if (prefix.length < 2) return candidates
  if (!cleanedTail.toLowerCase().startsWith(prefix.toLowerCase())) return candidates

  const rest = cleanedTail.slice(prefix.length).replace(/^[_.-]+/, '')
  if (rest.length < 2) return candidates
  candidates.push(`${cleanedTail.slice(0, prefix.length)}.${rest}`)
  return candidates
}

function extractConvertedStudioItemCandidates(line) {
  const text = String(line || '')
  if (!/converted\s*to\s*WTF\s*studio\s*item/i.test(text)) return []
  const candidates = []
  const rowPattern = /\[\d{1,6}\]\s*((?:\[[^\]\r\n]{1,80}\]\s*){1,4})\s*converted\s*to\s*WTF\s*studio\s*item/gi
  for (const match of text.matchAll(rowPattern)) {
    const parts = []
    for (const part of String(match[1] || '').matchAll(/\[([^\]\r\n]{1,80})\]/g)) {
      const value = cleanupCandidate(part[1])
      if (value) parts.push(value)
    }
    const named = parts.find((part) => /[A-Za-z_\-\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af]/.test(part) && !/^\d+$/.test(part))
    if (named && !candidates.includes(named)) candidates.push(named)
  }
  return candidates
}

function extractNoSpaceGuidTokens(value) {
  const tokens = String(value || '').split(/\s+/).map((item) => cleanupCandidate(item)).filter(Boolean)
  const candidates = tokens.filter((token) => looksLikeGuidCandidate(token) || /^(?:[A-Za-z0-9]+_+[A-Za-z0-9_.-]+|\[[^\]]+\][A-Za-z0-9_.-]+)$/.test(token))
  const hasStrongToken = candidates.some((token) => /[\[\]_.-]/.test(token))
  if (!hasStrongToken && tokens.length >= 2 && tokens.length <= 3 && tokens.every((token) => /^[A-Za-z0-9]+$/.test(token))) {
    candidates.push(tokens.join('_'))
  }
  return candidates
}

function extractSpacedGuidPhraseCandidates(line) {
  const candidates = []
  const add = (candidate) => {
    const value = unwrapStandaloneGuidBracket(cleanupCandidate(candidate))
    if (looksLikeSpacedGuidCandidate(value) && !candidates.includes(value)) candidates.push(value)
  }

  const text = String(line || '')
  for (const match of text.matchAll(/\[([^\]\r\n]{2,120}\s+[^\]\r\n]{2,120})\]/g)) {
    add(match[1])
  }

  const phrasePattern = /(?:^|[^\w.\-\]])([A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)+\s+[A-Za-z][A-Za-z0-9]{2,40}(?:\s+[A-Za-z][A-Za-z0-9]{2,40}){0,2})(?=$|[^\w.\-\[])/g
  for (const match of text.matchAll(phrasePattern)) {
    add(match[1])
  }

  return candidates
}

function looksLikeMissingNoiseLine(line) {
  return /(missing\s*(?:zipmod|mod)|zipmod|items\s+are\s+missing|some\s*items\s*are\s*missing)/i.test(String(line || ''))
}

function expandOcrGuidCandidates(value) {
  const rawRepairs = buildKnownOcrRepairs(value)
  const cleaned = cleanupOcrGuidCandidate(value)
  const repaired = repairOcrGuidSeparators(cleaned)
  return [repaired, cleaned, ...rawRepairs, ...buildKnownOcrRepairs(repaired), ...buildKnownOcrRepairs(cleaned)].filter(Boolean)
}

function cleanupOcrGuidCandidate(value) {
  let text = cleanupCandidate(value)
  text = text
    .replace(/\b[|!Il]\b/g, '1')
    .replace(/\s+/g, '_')
    .replace(/_+/g, '_')
    .replace(/[^A-Za-z0-9_.\-\[\]\(\)（）\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]+/g, '')
    .replace(/^[_.-]+|[_.-]+$/g, '')
  return text
}

function repairOcrGuidSeparators(value) {
  let text = String(value || '')
  if (!text) return ''
  text = text
    .replace(/([A-Za-z])([|!Il])([A-Za-z])/g, '$1_$3')
    .replace(/([A-Za-z])([kKdD])(\d{2,})$/g, '$1_$3')
    .replace(/([A-Za-z])([|!IlkKdD])(\d)/g, '$1_$3')
    .replace(/([A-Za-z]{2,})(hair_\d)/i, '$1_$2')
    .replace(/_(\d)(\d)$/g, '_$1_$2')
    .replace(/_+/g, '_')
    .replace(/^[_.-]+|[_.-]+$/g, '')
  return text
}

function buildKnownOcrRepairs(value) {
  const source = String(value || '')
  if (!source) return []
  const candidates = []
  const add = (candidate) => {
    const text = cleanupCandidate(candidate)
    if (text && !candidates.includes(text)) candidates.push(text)
  }

  const bracketMatch = source.match(/[\(\[]\s*([A-Za-z0-9_.-]{2,})\s*[|Il1]\s*([A-Za-z0-9_.-]{2,})\s*[\)\/\\\s]*$/)
    || source.match(/[\(\[]\s*([A-Za-z0-9_.-]{2,})\s*[\]\)]\s*([A-Za-z0-9_.-]{2,})\s*[\)\/\\\s]*$/)
  if (bracketMatch) add(`[${bracketMatch[1]}]${bracketMatch[2]}`)

  const authorGuidMatch = cleanupCandidate(source).match(/^\[([^\]\r\n]{1,12})\]([A-Za-z0-9_.-]{2,120})$/)
  if (authorGuidMatch) {
    const repairedAuthor = repairKnownOcrAuthorPrefix(authorGuidMatch[1])
    if (repairedAuthor) add(`[${repairedAuthor}]${authorGuidMatch[2]}`)
  }

  let text = source
    .replace(/[\(\[]\s*([A-Za-z0-9_.-]{2,})\s*[|Il1]\s*([A-Za-z0-9_.-]{2,})\s*[\)\/\\]*$/g, '[$1]$2')
    .replace(/[\(\[]\s*([A-Za-z0-9_.-]{2,})\s*[\]\)]\s*([A-Za-z0-9_.-]{2,})\s*[\)\/\\]*$/g, '[$1]$2')
    .replace(/([A-Za-z])\](?=[A-Za-z0-9])/g, '$1_')
    .replace(/([A-Za-z])\[(?=[A-Za-z0-9])/g, '$1_')
    .replace(/Sae[Il1|]?hair/i, 'Sae_hair')
    .replace(/Sael[_-]?hair/i, 'Sae_hair')
    .replace(/Sac[Il1|]?[_-]?hair/i, 'Sae_hair')
    .replace(/SaeT?hair/i, 'Sae_hair')
    .replace(/Soe[_-]?nai/i, 'Sae_hair')
    .replace(/Sacha[_-]?1h/i, 'Sae_hair')
    .replace(/Sac[_-]?hail/i, 'Sae_hair')
    .replace(/Sae_hair[_-]?[kKiIrR]+[_-]?[hijIl1]+$/i, 'Sae_hair_1_1')
    .replace(/Sae_hair[_-]?1[_-]?Rik$/i, 'Sae_hair_1_1')
    .replace(/Sae_hair[_-]?1[_-]?21h?$/i, 'Sae_hair_1_1')
    .replace(/Sae_hair[_-]?1[_-]?4[_-]?1$/i, 'Sae_hair_1_1')
    .replace(/Sae_hair[_-]?1[_-]?41$/i, 'Sae_hair_1_1')
    .replace(/Sae_hair[_-]?1[_-]?[RkK]i[kh]?$/i, 'Sae_hair_1_1')
    .replace(/Sae_hair[_-]?ib$/i, 'Sae_hair_1_1')
  text = repairOcrGuidSeparators(cleanupOcrGuidCandidate(text))
  if (!hasGuidWhitespace(source) || /Sae|Sac|Soe|Sacha/i.test(source)) add(text)

  const hairMatch = text.match(/^(Sae_hair)(?:[_-]?[^A-Za-z0-9]?)*(\d)[_\-]?(?:\d)?1/i)
  if (hairMatch) add(`${hairMatch[1]}_${hairMatch[2]}_1`)
  if (/^Sae_hair/i.test(text) && !/^Sae_hair_\d+_\d+$/i.test(text)) add('Sae_hair_1_1')
  return candidates
}

function repairKnownOcrAuthorPrefix(value) {
  const text = String(value || '').trim()
  if (!text) return ''
  if (/^(?:纸|紙)[鸢鳶驾駕莺鶯鹭鷺鸳鴛茑蔦鸟鳥]$/u.test(text)) return '纸鸢'
  return ''
}

function extractBareOcrNameCandidates(line) {
  const candidates = []
  const matches = String(line || '').match(/\b[A-Z][A-Za-z0-9]{5,80}\b/g) || []
  for (const match of matches) {
    const value = cleanupCandidate(match)
    if (!looksLikeBareNameCandidate(value)) continue
    if (!candidates.includes(value)) candidates.push(value)
  }
  return candidates
}

function looksLikeBareNameCandidate(value) {
  const text = cleanupCandidate(value)
  if (!/^[A-Za-z][A-Za-z0-9]{5,80}$/.test(text)) return false
  if (!/[a-z]/.test(text) || !/[A-Z]/.test(text)) return false
  if (/^(Missing|Some|NewBie|Newbie|Items|Shader|Version|Author|Alice|Koishi)$/i.test(text)) return false
  return true
}

function cleanupCandidate(value) {
  return String(value || '')
    .trim()
    .replace(/^[\s"'`“”‘’《》【】]+|[\s"'`“”‘’《》【】，,;；。]+$/g, '')
    .replace(/\s+/g, ' ')
}

function looksLikeGuidCandidate(value) {
  const text = cleanupCandidate(value)
  if (!text || text.length > 160) return false
  if (hasGuidWhitespace(text) && !looksLikeSpacedGuidCandidate(text)) return false
  if (/^(missing|zipmod|guid|mod|shader|name|version|author)$/i.test(text)) return false
  if (text.includes('/')) return false
  return /[\[\]._\-\(\)（）\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]/.test(text)
}

function looksLikeSpacedGuidCandidate(value) {
  const text = cleanupCandidate(value)
  if (!text || text.length > 120) return false
  if (!hasGuidWhitespace(text)) return false
  if (text.includes('/')) return false
  if (looksLikeMissingNoiseLine(text)) return false
  if (/(?:converted\s*to\s*WTF\s*studio\s*item|items\s+are\s+missing|outdated\s+zipmod)/i.test(text)) return false
  const tokens = text.split(/\s+/).filter(Boolean)
  if (tokens.length < 2 || tokens.length > 5) return false
  const tokenPattern = /^[A-Za-z0-9_.\-\[\]\(\)（）\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]+$/
  if (!tokens.every((token) => tokenPattern.test(token))) return false
  return /[\[\].\(\)（）\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]/.test(text)
}

function addUnique(list, value) {
  const text = cleanupCandidate(value)
  if (!text) return
  if (hasGuidWhitespace(text) && !looksLikeGuidCandidate(text)) return
  const key = normalizeLookupKey(text)
  if (!list.some((item) => normalizeLookupKey(item) === key)) list.push(text)
}

function addUniqueExact(list, value) {
  const text = cleanupCandidate(value)
  if (!text) return
  if (hasGuidWhitespace(text) && !looksLikeGuidCandidate(text)) return
  if (!list.includes(text)) list.push(text)
}

function hasGuidWhitespace(value) {
  return /\s/.test(String(value || ''))
}

function pickResolveEntry(data, kind, query) {
  const results = Array.isArray(data.results)
    ? data.results
    : Array.isArray(data.entries)
      ? data.entries
      : []
  const exact = String(query || '').trim()
  const normalized = normalizeLookupKey(query)
  const valueOf = (item) => {
    if (!item || typeof item !== 'object') return false
    if (kind === 'shader') {
      return item.shader_name || item.shader || item.expected_shader
    }
    return item.guid || item.expected_guid || item.primary_guid
  }
  const exactMatches = results.filter((item) => String(valueOf(item) || '').trim() === exact)
  const matches = exactMatches.length ? exactMatches : results.filter((item) => normalizeLookupKey(valueOf(item)) === normalized)
  const entry = sortResolveMatches(matches)[0]
  if (entry) return entry
  return kind === 'shader'
    ? { kind, shader_name: query, status: 'not_found' }
    : { kind, guid: query, status: 'not_found' }
}

function normalizeLookupKey(value) {
  return String(value || '').trim().toLowerCase()
}

function buildLowercaseGuidFallback(value) {
  const guid = normalizeArg(value)
  if (!guid) return ''
  const lower = guid.toLowerCase()
  return lower === guid ? '' : lower
}

function buildGuidLookupList(guids) {
  const list = []
  const addExact = (value) => {
    const text = cleanupCandidate(value)
    if (!text) return
    if (hasGuidWhitespace(text) && !looksLikeGuidCandidate(text)) return
    if (!list.includes(text)) list.push(text)
  }
  for (const guid of guids || []) {
    addExact(guid)
  }
  return list
}

function describeCloudEndpoint(config) {
  const raw = normalizeArg(config.cloudBaseUrl)
  if (!raw) return '未配置'
  try {
    const url = new URL(raw)
    const pathname = url.pathname === '/' ? '' : url.pathname.replace(/\/+$/, '')
    return `${url.protocol}//${url.host}${pathname}`
  } catch (_) {
    return raw.replace(/\/+$/, '')
  }
}

function getResolveStatus(entry) {
  return String(entry && (entry.status || (entry.found ? 'available' : 'not_found')) || 'not_found')
    .trim()
    .toLowerCase()
}

function sortResolveMatches(matches) {
  const rank = (entry) => {
    const status = getResolveStatus(entry)
    if (status === 'multi_candidate') return 0
    if (status === 'available') return 1
    return 2
  }
  return [...matches].sort((a, b) => rank(a) - rank(b))
}

function mergeResolveResults(target, source) {
  if (!target || !source || source.ok === false) return
  const targetResults = Array.isArray(target.results)
    ? target.results
    : Array.isArray(target.entries)
      ? target.entries
      : null
  const sourceResults = Array.isArray(source.results)
    ? source.results
    : Array.isArray(source.entries)
      ? source.entries
      : []
  if (!targetResults || !sourceResults.length) return
  targetResults.push(...sourceResults)
}

async function postJson(config, path, payload) {
  const retries = Math.max(0, Math.floor(Number(config.requestRetryCount || 0)))
  let last
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    last = await postJsonOnce(config, path, payload)
    if (!shouldRetryCloudResult(last) || attempt >= retries) return last
    await delay(Math.min(1500, 300 * (attempt + 1)))
  }
  return last
}

async function postJsonOnce(config, path, payload) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), config.requestTimeoutMs)
  try {
    const base = config.cloudBaseUrl.replace(/\/+$/, '')
    const headers = {
      ...baseCloudHeaders(),
      'content-type': 'application/json',
    }
    const memberKey = normalizeArg(config.memberKey)
    if (memberKey) {
      headers.authorization = `Bearer ${memberKey}`
      headers['x-onion-member-key'] = memberKey
      headers['x-api-key'] = memberKey
    }
    headers['x-onion-device'] = resolveDeviceHash(config)
    const response = await fetch(base + path, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
      signal: controller.signal,
    })
    const text = await response.text()
    let data
    try {
      data = text ? JSON.parse(text) : {}
    } catch (_) {
      data = { ok: false, message: text }
    }
    if (!response.ok) {
      return {
        ok: false,
        status: response.status,
        message: data.message || data.error || `HTTP ${response.status}`,
      }
    }
    return data
  } catch (error) {
    return {
      ok: false,
      message: formatCloudErrorMessage(error, 'OnionProtocol 云端请求失败'),
    }
  } finally {
    clearTimeout(timer)
  }
}

function baseCloudHeaders() {
  return {
    accept: 'application/json, text/plain, */*',
    'accept-language': 'zh-CN,zh;q=0.9,en;q=0.8',
    'user-agent': CLOUD_USER_AGENT,
  }
}

function formatCloudErrorMessage(error, prefix) {
  if (error && error.name === 'AbortError') return `${prefix}：请求超时。`
  const details = describeFetchError(error)
  return `${prefix}：${details || '未知网络错误'}`
}

function describeFetchError(error) {
  if (!error) return ''
  const parts = []
  const message = normalizeArg(error.message || error)
  if (message) parts.push(message)
  const causeText = describeErrorCause(error.cause)
  if (causeText && !parts.includes(causeText)) parts.push(causeText)
  return parts.join('；')
}

function describeErrorCause(cause) {
  if (!cause) return ''
  if (Array.isArray(cause.errors)) {
    const seen = []
    for (const item of cause.errors) {
      const text = describeErrorCause(item)
      if (text && !seen.includes(text)) seen.push(text)
      if (seen.length >= 3) break
    }
    return seen.join('；')
  }
  const code = normalizeArg(cause.code || cause.errno)
  const syscall = normalizeArg(cause.syscall)
  const address = normalizeArg(cause.address)
  const port = normalizeArg(cause.port)
  const message = normalizeArg(cause.message)
  const endpoint = address ? `${address}${port ? `:${port}` : ''}` : ''
  const details = [code, syscall, endpoint].filter(Boolean).join(' ')
  return details || message
}

function shouldRetryCloudResult(result) {
  if (!result || result.ok !== false) return false
  const status = Number(result.status || 0)
  if (status === 408 || status === 425 || status === 429 || status >= 500) return true
  return /fetch failed|network|timeout|timed out|ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND|ECONNREFUSED|请求超时|请求失败/i.test(String(result.message || ''))
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, Math.max(0, Number(ms || 0))))
}

function resolveDeviceHash(config) {
  const configured = normalizeArg(config.deviceHash).toLowerCase()
  if (/^[a-f0-9]{64}$/.test(configured)) return configured
  const seed = [
    'koishi-plugin-onion-protocol',
    os.hostname(),
    process.cwd(),
  ].join('|')
  return createHash('sha256').update(seed).digest('hex')
}

function formatLookupReply(kind, query, result) {
  if (!result || result.ok === false) {
    return [
      `${kind}: ${query}`,
      `查询失败：${(result && result.message) || '未知错误'}`,
    ].join('\n')
  }

  if (result.reply) return String(result.reply)

  const status = String(result.status || (result.found ? 'available' : 'not_found')).trim().toLowerCase()
  if (status === 'available') {
    const lines = [`云端已收录：${query}`]
    if (result.name) lines.push(`名称：${result.name}`)
    if (result.version) lines.push(`版本：${result.version}`)
    if (result.author) lines.push(`作者：${result.author}`)
    if (result.primary_guid && normalizeLookupKey(result.primary_guid) !== normalizeLookupKey(query)) {
      lines.push(`主 GUID：${result.primary_guid}`)
    }
    lines.push('可发送：是')
    return lines.join('\n')
  }

  if (status === 'not_found') {
    return `云端未收录：${query}`
  }

  if (status === 'multi_candidate') {
    const count = Array.isArray(result.candidates) ? result.candidates.length : result.count
    return [
      `云端存在多个候选：${query}`,
      `候选数量：${count == null ? '未知' : count}`,
      '需要后续选择具体文件后才能发送。',
    ].join('\n')
  }

  const lines = [
    `${kind}: ${query}`,
    `状态：${status}`,
  ]
  if (result.count != null) lines.push(`候选数量：${result.count}`)
  if (result.version) lines.push(`版本：${result.version}`)
  if (result.name) lines.push(`名称：${result.name}`)
  if (result.author) lines.push(`作者：${result.author}`)
  if (result.message) lines.push(String(result.message))
  return lines.join('\n')
}

function formatOcrReply(extracted, result) {
  if (!result || result.ok === false) {
    return `OCR 查询失败：${(result && result.message) || '未知错误'}`
  }

  const lines = [
    `识别到 GUID：${extracted.guids.length}`,
    `识别到 Shader：${extracted.shaders.length}`,
  ]

  const sortedItems = collectOcrItems(extracted, result)
  const downloadableItems = collectDownloadableOcrItems(sortedItems)
  const multiItems = sortedItems.filter((item) => item.status === 'multi_candidate')
  let skippedNotFound = 0
  for (const item of sortedItems) {
    if (item.status === 'not_found' && item.index > 5 && downloadableItems.length) {
      skippedNotFound += 1
      continue
    }
    lines.push(formatOcrItem(item.index, item.kind, item.query, item.result))
  }
  if (skippedNotFound) lines.push(`另有 ${skippedNotFound} 个疑似噪声候选未显示。`)

  if (downloadableItems.length) {
    lines.push(`可补数量：${downloadableItems.length}`)
    lines.push(`可下载序号：${downloadableItems.map((item) => item.key).join('、')}`)
    lines.push('请回复本消息：下载 <序号>')
  } else if (multiItems.length) {
    lines.push('存在多候选项，但没有可下载候选。')
  } else {
    lines.push('云端未收录可补项。')
  }
  return lines.join('\n')
}

function collectOcrItems(extracted, result) {
  const results = Array.isArray(result && result.results)
    ? result.results
    : Array.isArray(result && result.entries)
      ? result.entries
      : []
  const items = []
  for (const guid of extracted.guids) {
    const item = pickResolveEntry({ results }, 'guid', guid)
    const status = getOcrItemStatus(item)
    items.push({ kind: 'GUID', query: guid, result: item, status })
  }
  for (const shader of extracted.shaders) {
    const item = pickResolveEntry({ results }, 'shader', shader)
    const status = getOcrItemStatus(item)
    items.push({ kind: 'Shader', query: shader, result: item, status })
  }
  return sortOcrItems(items).map((item, index) => ({
    ...item,
    index: index + 1,
  }))
}

function sortOcrItems(items) {
  const rank = (status) => {
    if (status === 'available') return 0
    if (status === 'multi_candidate') return 1
    return 2
  }
  return [...items].sort((a, b) => rank(a.status) - rank(b.status))
}

function collectDownloadableOcrItems(items) {
  const downloads = []
  for (const item of items || []) {
    if (item.status === 'available') {
      downloads.push({
        key: String(item.index),
        index: item.index,
        kind: item.kind,
        query: item.query,
        result: item.result,
      })
      continue
    }
    if (item.status !== 'multi_candidate') continue
    const candidates = Array.isArray(item.result && item.result.candidates) ? item.result.candidates : []
    candidates.forEach((candidate, offset) => {
      const result = normalizeCandidateResult(item.result, candidate)
      downloads.push({
        key: `${item.index}-${offset + 1}`,
        index: item.index,
        candidateIndex: offset + 1,
        candidateLabel: `候选 ${offset + 1}`,
        kind: item.kind,
        query: item.query,
        result,
      })
    })
  }
  return downloads
}

function collectDownloadableLookupItems(kind, query, result) {
  const status = getOcrItemStatus(result)
  return collectDownloadableOcrItems([{
    key: '1',
    index: 1,
    kind,
    query,
    result,
    status,
  }])
}

function appendDownloadHint(reply, items) {
  if (!items || !items.length) return reply
  return [
    reply,
    `可下载序号：${items.map((item) => item.key).join('、')}`,
    '请回复本消息：下载 <序号>',
  ].join('\n')
}

function normalizeCandidateResult(parent, candidate) {
  const base = parent && typeof parent === 'object' ? parent : {}
  const item = candidate && typeof candidate === 'object' ? candidate : {}
  return {
    ...base,
    ...item,
    status: 'available',
    kind: item.kind || base.kind,
    guid: item.guid || item.expected_guid || item.primary_guid || base.guid || base.expected_guid || base.primary_guid,
    shader_name: item.shader_name || item.shader || item.expected_shader || base.shader_name || base.shader || base.expected_shader,
  }
}

function formatOcrItem(index, kind, query, result) {
  const status = getOcrItemStatus(result)
  if (status === 'available') {
    const name = result.name ? ` | ${result.name}` : ''
    const author = result.author ? ` | ${result.author}` : ''
    const size = formatBytes(result.size)
    const sizeText = size ? ` | ${size}` : ''
    return `${index}. ${kind}: ${query} | 云端已收录${name}${author}${sizeText}`
  }
  if (status === 'multi_candidate') {
    const candidates = Array.isArray(result.candidates) ? result.candidates : []
    const keys = candidates.map((_, offset) => `${index}-${offset + 1}`)
    const suffix = keys.length ? ` | 可选：${keys.join('、')}` : ''
    return `${index}. ${kind}: ${query} | 多候选：${candidates.length || '多个'}${suffix}`
  }
  return `${index}. ${kind}: ${query} | 云端未收录`
}

function getOcrItemStatus(result) {
  const status = String(result && result.status || 'not_found').toLowerCase()
  if (status === 'available' && result && Array.isArray(result.candidates) && result.candidates.length > 1) {
    return 'multi_candidate'
  }
  return status
}

function formatBytes(value) {
  const size = Number(value || 0)
  if (!Number.isFinite(size) || size <= 0) return ''
  const units = ['B', 'KB', 'MB', 'GB']
  let amount = size
  let index = 0
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024
    index += 1
  }
  const digits = index === 0 ? 0 : amount >= 10 ? 1 : 2
  return `${amount.toFixed(digits)} ${units[index]}`
}
