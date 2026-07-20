'use strict'

const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const root = path.resolve(__dirname, '..')

test('package metadata is the OnionProtocol source-restored fork', () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'))
  assert.equal(manifest.name, 'koishi-plugin-onion-bourse')
  assert.equal(manifest.license, 'GPL-3.0')
  assert.equal(manifest.main, 'lib/index.js')
  assert.equal(manifest.typings, 'lib/index.d.ts')
})

test('built plugin exports expected public interface', () => {
  const plugin = require(path.join(root, 'lib', 'index.js'))
  assert.equal(plugin.name, 'onion-bourse')
  assert.equal(typeof plugin.apply, 'function')
  assert.ok(plugin.Config)
  assert.deepEqual(plugin.inject, {
    required: ['database', 'puppeteer'],
    optional: ['monetary'],
  })
})

test('templates and bundled assets are present', () => {
  assert.ok(fs.existsSync(path.join(root, 'lib', 'templates', 'stock-chart.html')))
  assert.ok(fs.existsSync(path.join(root, 'lib', 'templates', 'holding-card.html')))
  assert.ok(fs.existsSync(path.join(root, 'lib', 'templates', 'trade-result.html')))
  assert.ok(fs.existsSync(path.join(root, 'assets', 'fonts', 'RobotoMono-Regular.ttf')))
  assert.ok(fs.existsSync(path.join(root, 'assets', 'icons', 'stock.svg')))
})

test('core config keys are retained', () => {
  const text = fs.readFileSync(path.join(root, 'src', 'index.ts'), 'utf8')
  for (const key of ['currency', 'stockName', 'initialPrice', 'stocks', 'stockNewsProfiles', 'precisionInteger', 'sellFeeTiers', 'tradingDayMode', 'freezeCostPerMinute', 'minFreezeTime', 'maxFreezeTime', 'maxPendingQueueMinutes', 'manualControlMaxMovePercent', 'manualControlSettleToTarget', 'priceStabilizerEnabled', 'priceAnchorPullStrength', 'maxPriceStabilizerReturn', 'maxAutoTickMovePercent', 'lowPriceProtectionRatio', 'dealerEnabled', 'dealerIntervalHours', 'enableProfitTracking', 'profitRankLimit', 'baseVolume', 'enableTradeImpact', 'tradeImpactStrength']) {
    assert.match(text, new RegExp(`${key}:`))
  }
})

test('bourse expansion profit tracking is integrated', () => {
  const text = fs.readFileSync(path.join(root, 'src', 'index.ts'), 'utf8')
  assert.match(text, /user_trade_history/)
  assert.match(text, /dividend_log/)
  assert.match(text, /bourse\/sell-settled/)
  assert.match(text, /stock\.profitrank/)
  assert.match(text, /stock\.收益排行/)
})

test('market enrichment features are present', () => {
  const text = fs.readFileSync(path.join(root, 'src', 'index.ts'), 'utf8')
  const template = fs.readFileSync(path.join(root, 'src', 'templates', 'stock-chart.html'), 'utf8')
  assert.match(text, /volume: "double"/)
  assert.match(text, /applyTradeImpact/)
  assert.match(text, /tradeImpactReturn/)
  assert.match(text, /bullish_shakeout_rally/)
  assert.match(text, /bearish_false_breakout/)
  assert.match(text, /neutral_pinbar_down/)
  assert.match(template, /const volumes =/)
  assert.match(template, /renderKLineChart/)
})

test('multi-stock runtime and system dealer are integrated', () => {
  const text = fs.readFileSync(path.join(root, 'src', 'index.ts'), 'utf8')
  assert.match(text, /DEFAULT_STOCKS/)
  assert.match(text, /DEFAULT_STOCK_NEWS_PROFILES/)
  assert.match(text, /ONION/)
  assert.match(text, /DeepFunk科技/)
  assert.match(text, /ZipMod物流/)
  assert.match(text, /麻瓜屋文娱/)
  assert.match(text, /云端仓储节点/)
  assert.match(text, /WordPress/)
  assert.match(text, /群聊金融事业群/)
  assert.match(text, /小数点识别准确率/)
  assert.match(text, /IPv4 优先通道/)
  assert.match(text, /绑定码被部分用户误当抽奖码/)
  assert.match(text, /LEGACY_STOCK_ID = "MAIN"/)
  assert.match(text, /macro_state:\$\{targetStockId\}/)
  assert.match(text, /checkAndTriggerDealer/)
  assert.match(text, /庄家播报/)
  assert.match(text, /dealerNews/)
  assert.match(text, /resolveStockNewsProfiles/)
  assert.match(text, /getStockNewsProfile/)
  assert.match(text, /resolveStockNewsPool/)
  assert.match(text, /resolveDealerNewsText/)
  assert.match(text, /getAnchorDeviation/)
  assert.match(text, /shouldProtectLowPrice/)
  assert.match(text, /selectDealerEvent/)
  assert.match(text, /maxAutoTickMovePercent/)
  assert.match(text, /resolveFreezeMinutes/)
  assert.match(text, /resolveMaxPendingQueueMs/)
  assert.match(text, /capLongPendingOrders/)
  assert.match(text, /stock\.buy <input:text>/)
  assert.match(text, /stock\.sell <input:text>/)
  assert.match(text, /stock\.control <input:text>/)
})
